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

$message = if ($args.Count -gt 0) { $args -join " " } else { "quote for plate HU-A12345" }
$userId = if ($env:USER_ID) { $env:USER_ID } else { "100001" }
& $pythonPath services\agent\cli.py --user-id $userId $message
