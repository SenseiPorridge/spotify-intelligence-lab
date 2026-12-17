# PyInstaller spec. Build from the repo root:  pyinstaller installer/spotify-intelligence-lab.spec
# Needs frontend/dist to exist (npm run build) and installer/app.ico (made by build.ps1).
from pathlib import Path
from PyInstaller.utils.hooks import collect_all, collect_submodules

root = Path(SPECPATH).parent
datas, binaries, hidden = [], [], collect_submodules("sil") + collect_submodules("uvicorn")
for pkg in ("duckdb", "tzdata", "pystray"):
    d, b, h = collect_all(pkg)
    datas += d; binaries += b; hidden += h
datas.append((str(root / "frontend" / "dist"), "frontend_dist"))
icon = root / "installer" / "app.ico"

a = Analysis(
    [str(root / "installer" / "sil_app.py")],
    pathex=[str(root / "backend")],
    datas=datas, binaries=binaries, hiddenimports=hidden,
    excludes=["pytest", "faster_whisper", "tkinter"],
)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="SpotifyIntelligenceLab",
          console=False, icon=str(icon) if icon.exists() else None)
coll = COLLECT(exe, a.binaries, a.datas, name="SpotifyIntelligenceLab")
