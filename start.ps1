# Windows: first run sets everything up, later runs just start the app.
# Usage (PowerShell, in this folder):  ./start.ps1
$ErrorActionPreference = "Stop"
if (-not (Test-Path .venv)) { py -3.13 -m venv .venv }
& .\.venv\Scripts\python -m pip install -q -r backend\requirements.txt
if (-not (Test-Path frontend\dist)) {
  Push-Location frontend; npm install; npm run build; Pop-Location
}
Start-Process "http://127.0.0.1:8765"
$env:PYTHONPATH = "backend"
& .\.venv\Scripts\python -m sil serve
