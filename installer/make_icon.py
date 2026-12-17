"""Write installer/app.ico (same artwork as the tray icon)."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from sil.launcher import _tray_icon_image

img = _tray_icon_image().resize((256, 256))
img.save(Path(__file__).with_name("app.ico"), sizes=[(16, 16), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
