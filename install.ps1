# Plaksha HPC MCP - Windows installer (safe to run again; it updates what is there)
# Run from this folder:  powershell -ExecutionPolicy Bypass -File install.ps1
$ErrorActionPreference = "Stop"
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $here

# 1. Find Python 3.10+
$py = $null
foreach ($c in @("py -3", "python", "python3")) {
    try {
        $parts = $c.Split(" ")
        $v = & $parts[0] $parts[1..9] -c "import sys; print(sys.version_info >= (3,10))" 2>$null
        if ($v -eq "True") { $py = $parts; break }
    } catch {}
}
if (-not $py) { Write-Error "Python 3.10+ not found. Install it from https://www.python.org/downloads/ and re-run."; exit 1 }

# 2. Virtual environment + dependencies (exact versions, verified by hash)
if (-not (Test-Path ".venv")) { & $py[0] $py[1..9] -m venv .venv }
$venvPy = Join-Path $here ".venv\Scripts\python.exe"
& $venvPy -m pip install --quiet --require-hashes -r requirements.lock
if ($LASTEXITCODE -ne 0) { Write-Error "Installing dependencies failed."; exit 1 }
Write-Host "Dependencies installed."

# 3. Sign in (asks for your password the first time only; it is not saved)
& $venvPy setup.py @args
if ($LASTEXITCODE -ne 0) { Write-Error "Setup failed."; exit 1 }

# 4. Register with Claude Code for all projects
$server = Join-Path $here "server.py"
if (Get-Command claude -ErrorAction SilentlyContinue) {
    try { claude mcp remove plaksha-hpc -s user 2>$null | Out-Null } catch {}
    claude mcp add --scope user plaksha-hpc -- "$venvPy" "$server"
    if ($LASTEXITCODE -ne 0) { Write-Error "Could not register with Claude Code."; exit 1 }
    Write-Host "`nDone! Restart Claude Code, then try: 'check my HPC jobs'."
} else {
    Write-Host "`nClaude Code CLI not found. Register manually later with:"
    Write-Host "  claude mcp add --scope user plaksha-hpc -- `"$venvPy`" `"$server`""
}
Write-Host "For other agents, see 'Other agents' in README.md."
