$ErrorActionPreference = "Stop"

$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$BundledPython = "C:\Users\Jngzzzhe\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe"
$VenvPython = Join-Path $Root ".venv\Scripts\python.exe"

if (-not (Test-Path $VenvPython)) {
    if (-not (Test-Path $BundledPython)) {
        throw "Bundled Python not found: $BundledPython"
    }
    & $BundledPython -m venv (Join-Path $Root ".venv")
}

& $VenvPython -m pip install --upgrade pip
& $VenvPython -m pip install -r (Join-Path $Root "requirements.txt")
& $VenvPython -m pip uninstall -y can
& $VenvPython -m pip install --force-reinstall python-can

Write-Host ""
Write-Host "Install complete. Run:"
Write-Host ".\.venv\Scripts\python.exe app.py"
