#requires -Version 7.0
<#
Solo GET autenticados. No escala servicios ni modifica infraestructura.
Ejecutar manualmente una vez con Diario en 1 réplica y otra con 2.
Los valores de -Replicas identifican el CSV; no verifican el estado del clúster.
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory)][ValidateSet(1, 2)][int]$Replicas,
    [string]$BaseUrl = 'https://ifyhxevszd.execute-api.us-east-1.amazonaws.com',
    [string]$DirectorioSalida = "$env:USERPROFILE\Downloads"
)
$ErrorActionPreference = 'Stop'
$destinoEft = [Uri]($BaseUrl.TrimEnd('/') + '/api/diario/registros')
if ($destinoEft.Scheme -notin @('http', 'https')) { throw 'La URL debe usar HTTP o HTTPS.' }
if (-not (Test-Path -LiteralPath $DirectorioSalida -PathType Container)) {
    throw 'La carpeta de salida debe existir.'
}
$jwtEft = Read-Host 'Pega el JWT vigente del estudiante ficticio (entrada oculta)' -MaskInput
if ([string]::IsNullOrWhiteSpace($jwtEft)) { throw 'Se requiere un JWT vigente.' }
try {
    $filasEft = foreach ($casoEft in @(@{N=200; C=5}, @{N=400; C=20})) {
        Write-Host "Diario: $Replicas replica(s); $($casoEft.N) GET; concurrencia $($casoEft.C)."
        1..10 | ForEach-Object {
            $calorEft = Invoke-WebRequest -Method Get -Uri $destinoEft.AbsoluteUri `
                -Headers @{Authorization="Bearer $jwtEft"} -SkipHttpErrorCheck -TimeoutSec 15
            if ($calorEft.StatusCode -ne 200) { throw 'Calentamiento sin HTTP 200. Revisar JWT y ruta antes de cargar.' }
        }
        $urlEft = $destinoEft.AbsoluteUri
        $relojTotalEft = [Diagnostics.Stopwatch]::StartNew()
        $muestrasEft = @(1..$casoEft.N | ForEach-Object -Parallel {
            $relojEft = [Diagnostics.Stopwatch]::StartNew()
            try {
                $respuestaEft = Invoke-WebRequest -Method Get -Uri $using:urlEft `
                    -Headers @{Authorization="Bearer $using:jwtEft"} -SkipHttpErrorCheck -TimeoutSec 15
                $codigoEft = [int]$respuestaEft.StatusCode
            } catch { $codigoEft = 0 }
            $relojEft.Stop()
            [pscustomobject]@{ms=$relojEft.Elapsed.TotalMilliseconds; error=($codigoEft -ne 200)}
        } -ThrottleLimit $casoEft.C)
        $relojTotalEft.Stop()
        $ordenEft = @($muestrasEft.ms | Sort-Object)
        $erroresEft = @($muestrasEft | Where-Object error).Count
        [pscustomobject]@{
            fecha_utc=[DateTime]::UtcNow.ToString('o')
            replicas=$Replicas
            peticiones=$muestrasEft.Count
            concurrencia=$casoEft.C
            duracion_s=[Math]::Round($relojTotalEft.Elapsed.TotalSeconds, 3)
            promedio_ms=[Math]::Round(($muestrasEft | Measure-Object ms -Average).Average, 2)
            p95_ms=[Math]::Round($ordenEft[[Math]::Ceiling(0.95*$ordenEft.Count)-1], 2)
            rps=[Math]::Round($muestrasEft.Count/$relojTotalEft.Elapsed.TotalSeconds, 2)
            errores=$erroresEft
            errores_pct=[Math]::Round(100*$erroresEft/$muestrasEft.Count, 2)
        }
    }
    $archivoEft = Join-Path $DirectorioSalida "MindSet_Carga_Diario_r${Replicas}_$(Get-Date -Format yyyyMMdd-HHmmss-fff).csv"
    $filasEft | Export-Csv -LiteralPath $archivoEft -Delimiter ';' -NoTypeInformation -Encoding utf8
    $filasEft | Format-Table replicas, peticiones, concurrencia, promedio_ms, p95_ms, rps, errores, errores_pct -AutoSize
    Write-Host "CSV: $archivoEft"
    Write-Host 'Las métricas incluyen todos los intentos. El calentamiento (10 GET por nivel) queda fuera de las métricas.'
} finally {
    $jwtEft = $null
}
