# Windows: first run sets everything up, later runs just start the app.
# Usage (PowerShell, in this folder):  ./start.ps1
$ErrorActionPreference = "Stop"

function Find-Python {
  # Accept Python 3.13 or newer. Try the py launcher first, then plain python.
  $candidates = @()
  if (Get-Command py -ErrorAction SilentlyContinue) {
    foreach ($v in "3.15", "3.14", "3.13") { $candidates += ,@("py", "-$v") }
  }
  if (Get-Command python -ErrorAction SilentlyContinue) { $candidates += ,@("python") }
  foreach ($c in $candidates) {
    try {
      $exe = $c[0]; $rest = @($c | Select-Object -Skip 1)
      $ok = & $exe @rest -c "import sys; print(int(sys.version_info >= (3, 13)))" 2>$null
      if ($ok -eq "1") { return ,$c }
    } catch { }
  }
  return $null
}

if (-not (Test-Path .venv)) {
  $py = Find-Python
  if (-not $py) {
    Write-Host "Python 3.13 or newer was not found. Install it from https://www.python.org/downloads/windows/ (tick 'Add python.exe to PATH'), then run this again." -ForegroundColor Red
    exit 1
  }
  $exe = $py[0]; $rest = @($py | Select-Object -Skip 1)
  & $exe @rest -m venv .venv
}
& .\.venv\Scripts\python -m pip install -q -r backend\requirements.txt
if ($env:SIL_VOICE_MODEL) {
  # Optional voice questions (Whisper on this PC): only installed when turned on.
  $voiceReq = if ($env:SIL_VOICE_DEVICE -in @("cuda", "auto")) { "backend\requirements-voice-gpu.txt" } else { "backend\requirements-voice.txt" }
  & .\.venv\Scripts\python -m pip install -q -r $voiceReq
}
if (-not (Test-Path frontend\dist)) {
  if (-not (Get-Command npm -ErrorAction SilentlyContinue)) {
    Write-Host "Node.js was not found. Install the LTS version from https://nodejs.org, reopen PowerShell, and run this again." -ForegroundColor Red
    exit 1
  }
  Push-Location frontend; npm install; npm run build; Pop-Location
}
Start-Process "http://127.0.0.1:8765"
$env:PYTHONPATH = "backend"
& .\.venv\Scripts\python -m sil serve
