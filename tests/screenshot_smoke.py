"""Open the real GTK entry point under Xvfb, then exit cleanly."""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
os.environ.setdefault("SPACEWAR_CENTER_SCREENSHOT", "1")
from spacewar_center.app import SpacewarApplication  # noqa: E402
from gi.repository import GLib  # noqa: E402

app = SpacewarApplication()
GLib.timeout_add(2200, app.quit)
raise SystemExit(app.run(None))
