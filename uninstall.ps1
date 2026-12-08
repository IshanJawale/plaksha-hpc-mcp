# Plaksha HPC MCP - Windows uninstaller: removes this computer's access to the cluster.
# Run from this folder:  powershell -ExecutionPolicy Bypass -File uninstall.ps1
$ErrorActionPreference = "Stop"
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $here
$venvPy = Join-Path $here ".venv\Scripts\python.exe"
if (-not (Test-Path $venvPy)) { Write-Error "Not installed in this folder (no .venv)."; exit 1 }

& $venvPy setup.py --uninstall @args
if ($LASTEXITCODE -ne 0) { Write-Error "Uninstall did not finish; nothing else was removed."; exit 1 }

if (Get-Command claude -ErrorAction SilentlyContinue) {
    try { claude mcp remove plaksha-hpc -s user 2>$null | Out-Null } catch {}
}
Write-Host "Done. Remove 'plaksha-hpc' from any other agent's settings, then delete this folder."
