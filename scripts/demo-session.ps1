$venvPython = Join-Path $PSScriptRoot "..\.venv\Scripts\python.exe"
$toolPython = "D:\Tools\Python311\python.exe"
$codexPython = Join-Path $env:USERPROFILE ".cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe"
if (Test-Path $venvPython) {
  $pythonPath = $venvPython
} elseif (Test-Path $toolPython) {
  $pythonPath = $toolPython
} elseif (Test-Path $codexPython) {
  $pythonPath = $codexPython
} else {
  throw "Python not found. Install Python 3.11+ or run inside Codex runtime."
}

$userId = if ($env:USER_ID) { $env:USER_ID } else { "100001" }
$sessionId = "demo-state-session-v2-$userId"
$messages = @(
  "quote for plate HU-A12345",
  "VIN LSVNV2182E1234567 owner:Zhang San id 110101199001011234 tpl_300w",
  "change plan tpl_300w",
  "query policy"
)

foreach ($message in $messages) {
  Write-Host ">>> $message"
  & $pythonPath services\agent\cli.py --user-id $userId --session-id $sessionId $message
}
