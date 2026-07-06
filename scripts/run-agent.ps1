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

$message = if ($args.Count -gt 0) { $args -join " " } else { "quote for plate HU-A12345" }
& $pythonPath services\agent\cli.py $message
