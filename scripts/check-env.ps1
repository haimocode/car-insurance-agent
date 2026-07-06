$codexRoot = Join-Path $env:USERPROFILE ".cache\codex-runtimes\codex-primary-runtime\dependencies"

$tools = @(
  @{ Name = "Git"; Command = "git"; Fallback = Join-Path $codexRoot "native\git\cmd\git.exe" },
  @{ Name = "Node.js"; Command = "node"; Fallback = Join-Path $codexRoot "node\bin\node.exe" },
  @{ Name = "pnpm"; Command = "pnpm"; Fallback = Join-Path $codexRoot "bin\pnpm.cmd" },
  @{ Name = "Go"; Command = "go"; Fallback = "" },
  @{ Name = "Docker"; Command = "docker"; Fallback = "" },
  @{ Name = "Python"; Command = "python"; Fallback = Join-Path $codexRoot "python\python.exe" }
)

foreach ($tool in $tools) {
  $cmd = Get-Command $tool.Command -ErrorAction SilentlyContinue
  if ($cmd) {
    Write-Host ("[OK] {0}: {1}" -f $tool.Name, $cmd.Source)
  } elseif ($tool.Fallback -and (Test-Path $tool.Fallback)) {
    Write-Host ("[OK] {0}: {1}" -f $tool.Name, $tool.Fallback)
  } else {
    Write-Host ("[MISS] {0}: command '{1}' not found in PATH" -f $tool.Name, $tool.Command)
  }
}

Write-Host ""
Write-Host "Run 'docker compose up -d' after Docker is installed to start Redis, Milvus, MinIO, etcd, and Attu."
