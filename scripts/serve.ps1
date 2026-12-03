# Launch from the installed virtual environment without changing execution policy.
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$python = Join-Path $root '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $python)) {
    throw 'Create .venv and install the server extras first.'
}
& $python -m marketing_web_analytics.server.app @args
exit $LASTEXITCODE
