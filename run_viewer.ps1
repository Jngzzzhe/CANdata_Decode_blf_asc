$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$python = Join-Path $root ".venv\Scripts\python.exe"

if (-not (Test-Path $python)) {
    Write-Host "Virtual environment not found. Create it first:"
    Write-Host "& 'C:\Users\Jngzzzhe\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe' -m venv .venv"
    Write-Host ".\.venv\Scripts\python.exe -m pip install -r requirements.txt"
    exit 1
}

& $python (Join-Path $root "app.py")
