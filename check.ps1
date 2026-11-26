# Runs every test in the repo. Usage:  .\check.ps1
# Exit code is non-zero if anything fails.
$ErrorActionPreference = "Stop"
Set-Location -Path $PSScriptRoot

$python = if (Test-Path ".venv\Scripts\python.exe") { ".venv\Scripts\python.exe" } else { "python" }

# Guard: no secrets tracked by git.
$tracked = git ls-files -- .env 2>$null
if ($tracked) { Write-Error ".env is tracked by git. Remove it: git rm --cached .env"; exit 1 }

& $python -m pytest tests -q
exit $LASTEXITCODE
