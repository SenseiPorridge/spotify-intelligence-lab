# Builds the Windows app and installer. Needs Python 3.13+, Node.js, and (for the installer) Inno Setup 6.
# Run:  powershell -ExecutionPolicy Bypass -File installer\build.ps1
$ErrorActionPreference = "Stop"
Set-Location (Join-Path $PSScriptRoot "..")
if (-not (Test-Path .venv-build)) { py -3 -m venv .venv-build }
& .\.venv-build\Scripts\python -m pip install -q -r installer\requirements-build.txt
Push-Location frontend; npm ci; npm run build; Pop-Location
& .\.venv-build\Scripts\python installer\make_icon.py
& .\.venv-build\Scripts\pyinstaller --noconfirm --clean installer\spotify-intelligence-lab.spec
$iscc = Get-Command iscc -ErrorAction SilentlyContinue
if (-not $iscc) { $iscc = "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe" } else { $iscc = $iscc.Source }
if (Test-Path $iscc) { & $iscc installer\installer.iss; Write-Host "Installer: dist-installer\SpotifyIntelligenceLab-Setup.exe" }
else { Write-Host "Inno Setup not found; portable app is in dist\SpotifyIntelligenceLab (install Inno Setup 6 for the installer)." }
