param(
    [string]$TailscaleExe = "C:\Program Files\Tailscale\tailscale.exe"
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$envFile = Join-Path $root ".env.infrastructure"

if (-not (Test-Path -LiteralPath $TailscaleExe)) {
    throw "Tailscale is not installed at $TailscaleExe."
}

$tailscaleIp = (& $TailscaleExe ip -4 | Select-Object -First 1).Trim()
if (-not $tailscaleIp) {
    throw "Tailscale is not logged in. Run 'tailscale up' and complete authentication first."
}

function New-Secret([int]$bytes = 32) {
    $buffer = New-Object byte[] $bytes
    $generator = [System.Security.Cryptography.RandomNumberGenerator]::Create()
    try {
        $generator.GetBytes($buffer)
    } finally {
        $generator.Dispose()
    }
    return [Convert]::ToBase64String($buffer).Replace("+", "-").Replace("/", "_").TrimEnd("=")
}

if (Test-Path -LiteralPath $envFile) {
    Write-Host ".env.infrastructure already exists; leaving existing credentials unchanged."
} else {
    @(
        "SHARED_HOST_BIND=$tailscaleIp"
        "REDIS_PASSWORD=$(New-Secret)"
        "MINIO_ROOT_USER=carinsurance"
        "MINIO_ROOT_PASSWORD=$(New-Secret)"
        "GRAFANA_ADMIN_PASSWORD=$(New-Secret)"
    ) | Set-Content -LiteralPath $envFile -Encoding utf8
    Write-Host "Created .env.infrastructure with private credentials."
}

$values = @{}
Get-Content -LiteralPath $envFile | ForEach-Object {
    if ($_ -match '^([^#=]+)=(.*)$') {
        $values[$matches[1]] = $matches[2]
    }
}
$status = & $TailscaleExe status --json | ConvertFrom-Json
$remoteDns = if ($status.Self.DNSName) { $status.Self.DNSName.TrimEnd('.') } else { "" }
$remoteHost = $tailscaleIp
$remoteEnv = Join-Path $root ".env.remote"
@(
    "SHARED_DEPENDENCY_HOST=$remoteHost"
    "SHARED_DEPENDENCY_DNS=$remoteDns"
    "REDIS_URL=redis://:$($values.REDIS_PASSWORD)@$remoteHost`:6379/0"
    "MILVUS_HOST=$remoteHost"
    "MILVUS_PORT=19530"
    "MILVUS_ADDRESS=$remoteHost`:19530"
    "MILVUS_COLLECTION=insurance_knowledge_chunks_v500_673b2b5b521b"
    "OTEL_EXPORTER_OTLP_ENDPOINT=http://$remoteHost`:4317"
) | Set-Content -LiteralPath $remoteEnv -Encoding utf8

function Set-EnvValue([string]$path, [string]$name, [string]$value) {
    $lines = if (Test-Path -LiteralPath $path) { @(Get-Content -LiteralPath $path) } else { @() }
    $replacement = "$name=$value"
    $found = $false
    $updated = foreach ($line in $lines) {
        if ($line -match "^$([regex]::Escape($name))=") {
            $found = $true
            $replacement
        } else {
            $line
        }
    }
    if (-not $found) { $updated += $replacement }
    $updated | Set-Content -LiteralPath $path -Encoding utf8
}

$localEnv = Join-Path $root ".env"
Set-EnvValue $localEnv "REDIS_URL" "redis://:$($values.REDIS_PASSWORD)@127.0.0.1`:6379/0"
Set-EnvValue $localEnv "MILVUS_HOST" "127.0.0.1"
Set-EnvValue $localEnv "MILVUS_PORT" "19530"
Set-EnvValue $localEnv "MILVUS_ADDRESS" "127.0.0.1:19530"
Set-EnvValue $localEnv "OTEL_EXPORTER_OTLP_ENDPOINT" "http://127.0.0.1`:4317"

Write-Host "Shared dependency address: $tailscaleIp"
Write-Host "Created .env.remote for secure transfer to the second device."
Write-Host "Start with: powershell -ExecutionPolicy Bypass -File scripts\start-shared-dependencies.ps1"
