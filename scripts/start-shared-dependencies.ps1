$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$envFile = Join-Path $root ".env.infrastructure"

if (-not (Test-Path -LiteralPath $envFile)) {
    throw "Missing .env.infrastructure. Run scripts\initialize-shared-dependencies.ps1 first."
}

Push-Location $root
try {
    docker compose --env-file .env.infrastructure up -d
    docker compose --env-file .env.infrastructure ps
} finally {
    Pop-Location
}
