$python = Get-Command python -ErrorAction SilentlyContinue
if (-not $python) {
  $fallback = Join-Path $env:USERPROFILE ".cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe"
  if (Test-Path $fallback) {
    $pythonPath = $fallback
  } else {
    throw "Python not found. Install Python 3.11+ or run inside Codex runtime."
  }
} else {
  $pythonPath = $python.Source
}

$sessionId = "demo-state-session-v2"
$messages = @(
  "quote for plate HU-A12345",
  "VIN LSVNV2182E1234567 owner:Zhang San id 110101199001011234 tpl_300w",
  "change plan tpl_300w",
  "query policy"
)

foreach ($message in $messages) {
  Write-Host ">>> $message"
  & $pythonPath services\agent\cli.py --session-id $sessionId $message
}
