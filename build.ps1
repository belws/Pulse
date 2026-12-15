$ErrorActionPreference = 'Stop'
Push-Location $PSScriptRoot
try {
    python -m PyInstaller --clean --noconfirm --onefile --windowed --name Pulse --version-file version.txt --icon pulse.ico --add-data "pulse.ico:." pulse.py
    if ($LASTEXITCODE -ne 0) { throw "Pulse build failed" }
} finally {
    Pop-Location
}
