#requires -Version 7.0
# Completa solo claves ausentes/vacías del .env local. Nunca imprime ni reemplaza secretos existentes.
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$path = Join-Path $root '.env'
if (-not (Test-Path -LiteralPath $path)) {
    throw 'Crear primero .env desde .env.example y configurar la contraseña PostgreSQL correcta.'
}
& git -C $root check-ignore --quiet -- .env
if ($LASTEXITCODE -ne 0) { throw '.env debe estar ignorado por Git.' }

$original = [IO.File]::ReadAllText($path)
$updated = $original
foreach ($key in 'JWT_SECRET','INTERNAL_API_KEY') {
    $pattern = '(?m)^' + $key + '=([^\r\n]*)'
    $match = [regex]::Match($updated, $pattern)
    $value = $match.Groups[1].Value.Trim().Trim('"').Trim("'")
    if ([string]::IsNullOrWhiteSpace($value)) {
        $value = [Convert]::ToBase64String([Security.Cryptography.RandomNumberGenerator]::GetBytes(32))
        if ($match.Success) { $updated = [regex]::Replace($updated, $pattern, "$key=$value") }
        else {
            if (-not $updated.EndsWith("`n")) { $updated += "`r`n" }
            $updated += "$key=$value`r`n"
        }
        Write-Host "$key preparada (valor oculto)."
    }
    else { Write-Host "$key existente conservada."
    }
    if ($key -eq 'JWT_SECRET') {
        try { $bytes = [Convert]::FromBase64String($value) }
        catch { throw 'JWT_SECRET no es Base64 válido; corregirla manualmente.' }
        if ($bytes.Length -lt 32) { throw 'JWT_SECRET requiere al menos 32 bytes.' }
    }
    elseif ($value.Length -lt 32) { throw 'INTERNAL_API_KEY requiere al menos 32 caracteres.' }
}
if ($updated -cne $original) {
    [IO.File]::WriteAllText("$path.tmp", $updated, [Text.UTF8Encoding]::new($false))
    [IO.File]::Move("$path.tmp", $path, $true)
}
Write-Host 'Contraseña PostgreSQL y demás configuraciones conservadas.'
