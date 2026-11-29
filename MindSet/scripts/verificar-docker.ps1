#requires -Version 7.0
<#
Prueba local con datos ficticios nuevos. No elimina registros ni modifica cuentas existentes.
Necesita Docker Compose y acceso de operador a PostgreSQL para promover SOLO su administrador de prueba.
Las contraseñas y JWT se generan/utilizan en memoria y no se imprimen ni se guardan.
-ProcesarCita habilita temporalmente el adaptador síncrono existente; finalmente restaura la configuración.
-VerificarPersistencia reinicia los cinco contenedores de MindSet y vuelve a consultar los registros creados.
#>
param(
    [switch]$ProcesarCita,
    [switch]$VerificarPersistencia
)

$ErrorActionPreference = 'Stop'
$composeRoot = Split-Path -Parent $PSScriptRoot
$checks = [Collections.Generic.List[string]]::new()

function Confirmar([bool]$Condicion, [string]$Descripcion) {
    if (-not $Condicion) { throw "Falló: $Descripcion" }
    $checks.Add($Descripcion)
    Write-Host "OK: $Descripcion"
}

function Compose {
    & docker compose @args | Out-Host
    if ($LASTEXITCODE -ne 0) { throw 'Falló un comando Docker Compose.' }
}

function Api {
    param([string]$Metodo, [string]$Url, $Cuerpo, [string]$Token, [int]$Estado = 200,
          [hashtable]$Cabeceras = @{})
    $headers = @{} + $Cabeceras
    if ($Token) { $headers.Authorization = "Bearer $Token" }
    $options = @{
        Method = $Metodo; Uri = $Url; Headers = $headers
        SkipHttpErrorCheck = $true; TimeoutSec = 30
    }
    if ($null -ne $Cuerpo) {
        $options.ContentType = 'application/json; charset=utf-8'
        $options.Body = $Cuerpo | ConvertTo-Json -Compress
    }
    $response = Invoke-WebRequest @options
    if ([int]$response.StatusCode -ne $Estado) {
        throw "HTTP inesperado en $Metodo $Url : $($response.StatusCode), esperado $Estado."
    }
    if ($Estado -ge 200 -and $Estado -lt 300 -and $response.Content) {
        # PowerShell devuelve bytes para el tipo application/vnd.spring-boot.actuator.v3+json.
        $content = if ($response.Content -is [byte[]]) {
            [Text.Encoding]::UTF8.GetString($response.Content)
        } else { [string]$response.Content }
        return $content | ConvertFrom-Json
    }
}

function Sql([string]$Base, [string]$Consulta) {
    $result = & docker compose exec -T postgres psql -U postgres -d $Base -v ON_ERROR_STOP=1 -Atc $Consulta
    if ($LASTEXITCODE -ne 0) { throw "Falló la comprobación SQL en $Base." }
    return ($result -join "`n").Trim()
}

function Salud {
    foreach ($port in 8081..8084) {
        $health = Api -Metodo GET -Url "http://localhost:$port/actuator/health"
        Confirmar ($health.status -eq 'UP') "Salud y conexión de datos en puerto $port"
        Confirmar ('components' -notin $health.PSObject.Properties.Name -and 'details' -notin $health.PSObject.Properties.Name) "Salud sin detalles internos en puerto $port"
    }
}

Push-Location -LiteralPath $composeRoot
try {
    Compose config --quiet
    Salud
    foreach ($db in 'usuarios_db','diario_emocional_db','profesionales_db','solicitudes_cita_db') {
        Confirmar ((Sql $db 'SELECT 1') -eq '1') "PostgreSQL accesible: $db"
    }
    $volumeBefore = (& docker inspect mindset-postgres-1 --format '{{range .Mounts}}{{if eq .Destination "/var/lib/postgresql/data"}}{{.Name}}{{end}}{{end}}').Trim()
    Confirmar ($volumeBefore -eq 'mindset_postgres_data') 'Volumen original de MindSet'

    $runId = [Guid]::NewGuid().ToString('N')
    $password = [Convert]::ToBase64String([Security.Cryptography.RandomNumberGenerator]::GetBytes(24))
    $adminMail = "docker-admin-$runId@mindset.invalid"
    $studentMail = "docker-estudiante-$runId@mindset.invalid"
    $professionalMail = "docker-profesional-$runId@mindset.invalid"

    # La única promoción afecta al ID y correo recién creados por esta ejecución.
    $admin = Api -Metodo POST -Url 'http://localhost:8081/api/usuarios/registro' -Cuerpo @{correo=$adminMail;contrasena=$password} -Estado 201
    Confirmar ($admin.rol -eq 'ESTUDIANTE') 'Registro público conserva rol ESTUDIANTE'
    Get-Content -LiteralPath (Join-Path $PSScriptRoot 'promover-admin-desarrollo.sql') -Raw |
        & docker compose exec -T postgres psql -U postgres -d usuarios_db -v "usuario_id=$($admin.id)" -v "correo=$adminMail" -v confirmar=SI_PROMOVER | Out-Null
    if ($LASTEXITCODE -ne 0) { throw 'No se pudo preparar el administrador ficticio.' }
    $adminToken = (Api -Metodo POST -Url 'http://localhost:8081/api/usuarios/login' -Cuerpo @{correo=$adminMail;contrasena=$password}).token

    $student = Api -Metodo POST -Url 'http://localhost:8081/api/usuarios/registro' -Cuerpo @{correo=$studentMail;contrasena=$password} -Estado 201
    $studentToken = (Api -Metodo POST -Url 'http://localhost:8081/api/usuarios/login' -Cuerpo @{correo=$studentMail;contrasena=$password}).token
    $account = Api -Metodo GET -Url 'http://localhost:8081/api/usuarios/mi-cuenta' -Token $studentToken
    Confirmar ($account.id -eq $student.id) 'Usuarios: login JWT y cuenta propia'
    Api -Metodo GET -Url 'http://localhost:8082/api/diario/registros' -Estado 401
    Api -Metodo POST -Url 'http://localhost:8081/api/usuarios/profesionales' -Token $studentToken -Cuerpo @{correo=$professionalMail;contrasena=$password} -Estado 403
    Api -Metodo GET -Url "http://localhost:8081/interno/usuarios/$($student.id)/profesional-vigente" -Token $adminToken -Estado 401
    Confirmar $true '401 sin JWT, 403 por rol y rechazo interno sin clave técnica'

    $professional = Api -Metodo POST -Url 'http://localhost:8081/api/usuarios/profesionales' -Token $adminToken -Cuerpo @{correo=$professionalMail;contrasena=$password} -Estado 201
    Confirmar ($professional.rol -eq 'PROFESIONAL') 'Alta profesional por administrador'
    $professionalToken = (Api -Metodo POST -Url 'http://localhost:8081/api/usuarios/login' -Cuerpo @{correo=$professionalMail;contrasena=$password}).token
    $profile = Api -Metodo POST -Url 'http://localhost:8083/api/profesionales/mi-perfil' -Token $professionalToken -Cuerpo @{nombre='Profesional Docker';especialidad='Orientación';descripcion='Perfil ficticio de verificación Docker';activo=$true} -Estado 201
    $profiles = @(Api -Metodo GET -Url 'http://localhost:8083/api/profesionales' -Token $studentToken)
    Confirmar (@($profiles | Where-Object usuarioId -EQ $professional.id).Count -eq 1) 'Profesionales consulta realmente la vigencia en Usuarios'

    # Elegir un intervalo posterior a los horarios existentes evita reservar disponibilidad ajena.
    $startText = Sql profesionales_db "SELECT to_char((GREATEST(COALESCE(MAX(fin), now()), now()) + interval '2 days') AT TIME ZONE 'UTC', 'YYYY-MM-DD HH24:MI:SS') FROM horarios"
    $start = [DateTimeOffset]::Parse($startText, [Globalization.CultureInfo]::InvariantCulture, [Globalization.DateTimeStyles]::AssumeUniversal)
    $end = $start.AddMinutes(30)
    $from = $start.UtcDateTime.ToString('yyyy-MM-ddTHH:mm:ssZ')
    $until = $end.UtcDateTime.ToString('yyyy-MM-ddTHH:mm:ssZ')
    $slot = Api -Metodo POST -Url 'http://localhost:8083/api/profesionales/mis-horarios' -Token $professionalToken -Cuerpo @{inicio=$from;fin=$until} -Estado 201
    Confirmar ($slot.id -gt 0 -and -not $slot.reservado) 'Disponibilidad ficticia creada sin alterar horarios previos'

    $diary = Api -Metodo POST -Url 'http://localhost:8082/api/diario/registros' -Token $studentToken -Cuerpo @{estadoEmocional=3;comentario="Verificación Docker $runId"} -Estado 201
    $diaryRead = Api -Metodo GET -Url "http://localhost:8082/api/diario/registros/$($diary.id)" -Token $studentToken
    Confirmar ($diaryRead.id -eq $diary.id) 'Diario: crear y consultar con JWT emitido por Usuarios'
    $request = Api -Metodo POST -Url 'http://localhost:8084/api/citas/solicitudes' -Token $studentToken -Cuerpo @{desde=$from;hasta=$until} -Estado 201
    Confirmar ($request.estado -eq 'PENDIENTE') 'Citas: solicitud pública inicialmente PENDIENTE'

    if ($ProcesarCita) {
        $previousFlag = [Environment]::GetEnvironmentVariable('PROCESAMIENTO_LOCAL_HABILITADO','Process')
        try {
            [Environment]::SetEnvironmentVariable('PROCESAMIENTO_LOCAL_HABILITADO','true','Process')
            Compose up -d --no-build --no-deps --wait --wait-timeout 180 ms-citas
            $envText = [IO.File]::ReadAllText((Join-Path $composeRoot '.env'))
            $key = [regex]::Match($envText, '(?m)^INTERNAL_API_KEY=([^\r\n]+)').Groups[1].Value.Trim().Trim('"').Trim("'")
            if ($key.Length -lt 32) { throw 'Falta la clave técnica local.' }
            $internalHeaders = @{'X-MindSet-Internal-Key'=$key}
            $request = Api -Metodo POST -Url "http://localhost:8084/interno/solicitudes/$($request.id)/procesar" -Cabeceras $internalHeaders
            Confirmar ($request.estado -eq 'CONFIRMADA' -and $request.horarioId -eq $slot.id) 'Citas -> Profesionales -> Usuarios: reserva real confirmada'
            $repeat = Api -Metodo POST -Url "http://localhost:8084/interno/solicitudes/$($request.id)/procesar" -Cabeceras $internalHeaders
            Confirmar ($repeat.horarioId -eq $request.horarioId -and $repeat.estado -eq 'CONFIRMADA') 'Repetir procesamiento conserva la reserva'
        }
        finally {
            [Environment]::SetEnvironmentVariable('PROCESAMIENTO_LOCAL_HABILITADO',$previousFlag,'Process')
            Compose up -d --no-build --no-deps --wait --wait-timeout 180 ms-citas
        }
    }

    if ($VerificarPersistencia) {
        Compose restart
        Compose up -d --no-build --wait --wait-timeout 240
        Salud
        $volumeAfter = (& docker inspect mindset-postgres-1 --format '{{range .Mounts}}{{if eq .Destination "/var/lib/postgresql/data"}}{{.Name}}{{end}}{{end}}').Trim()
        Confirmar ($volumeAfter -eq $volumeBefore) 'Reinicio conserva el mismo volumen PostgreSQL'
        $diaryAfter = Api -Metodo GET -Url "http://localhost:8082/api/diario/registros/$($diary.id)" -Token $studentToken
        $requestAfter = Api -Metodo GET -Url "http://localhost:8084/api/citas/solicitudes/$($request.id)" -Token $studentToken
        $profileAfter = Api -Metodo GET -Url "http://localhost:8083/api/profesionales/$($professional.id)" -Token $studentToken
        Confirmar ($diaryAfter.comentario -eq $diary.comentario -and $requestAfter.estado -eq $request.estado -and $profileAfter.usuarioId -eq $professional.id) 'Diario, profesional, cita y JWT sobreviven al reinicio'
    }

    [pscustomobject]@{
        ejecucion=$runId; verificaciones=$checks.Count; resultado='CORRECTO'
        estudianteId=$student.id; profesionalId=$professional.id
        registroId=$diary.id; solicitudId=$request.id; estado=$request.estado
        volumen=$volumeBefore
    }
}
finally { Pop-Location }
