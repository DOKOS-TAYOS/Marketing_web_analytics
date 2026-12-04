# Run once from Windows PowerShell, without elevation. WSL may ask for sudo.
[CmdletBinding()]
param(
    [string]$Distribution = "",
    [ValidateSet("auto", "89", "120", "89;120")]
    [string]$Architecture = "auto",
    [ValidateRange(1, 32)]
    [int]$Jobs = 4,
    [ValidatePattern('^[A-Za-z0-9._/-]+$')]
    [string]$Ref = "c3e91d61a262592ee475a3f8fd4c48253a0e4432"
)
$ErrorActionPreference = "Stop"
if (-not (Get-Command wsl.exe -ErrorAction SilentlyContinue)) {
    throw "WSL is required. Install WSL2 and an Ubuntu distribution first."
}
$wslArgs = @()
if ($Distribution) { $wslArgs += @("--distribution", $Distribution) }
& wsl.exe @wslArgs --exec true
if ($LASTEXITCODE -ne 0) { throw "Start and initialize your WSL2 distribution first." }
$scriptPath = Join-Path $PSScriptRoot "install_llama_wsl.sh"
$linuxPath = (& wsl.exe @wslArgs --exec wslpath -a -u $scriptPath)
if ($LASTEXITCODE -ne 0 -or -not $linuxPath) { throw "Cannot resolve installer in WSL." }
$linuxPath = ($linuxPath -join "").Trim()
# Remove CR from a Windows checkout without writing into the Linux installation.
& wsl.exe @wslArgs --exec bash -c 'set -e; script=$(mktemp); trap "rm -f -- \"$script\"" EXIT; tr -d "\r" < "$1" > "$script"; shift; bash "$script" "$@"' bash $linuxPath $Architecture "$Jobs" $Ref
if ($LASTEXITCODE -ne 0) { throw "llama.cpp setup failed. Review the WSL output above." }
Write-Host "Setup finished. Configure [ai.llama_cpp.launch] and start the application normally."
