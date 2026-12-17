#!/usr/bin/env sh
# macOS/Linux equivalent of start.ps1
set -e
[ -d .venv ] || python3 -m venv .venv
.venv/bin/python -m pip install -q -r backend/requirements.txt
[ -z "$SIL_VOICE_MODEL" ] || .venv/bin/python -m pip install -q -r backend/requirements-voice.txt
[ -d frontend/dist ] || (cd frontend && npm install && npm run build)
PYTHONPATH=backend .venv/bin/python -m sil serve
