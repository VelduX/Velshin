"""Shared paths and subprocess helpers for both source runs and frozen EXE builds."""
import os
import sys
from pathlib import Path

FROZEN = bool(getattr(sys, "frozen", False))
SRC_DIR = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
ASSET_DIR = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
ICON_DIR = ASSET_DIR / "assets"
USER_DIR = Path(sys.executable).resolve().parent if FROZEN else Path(__file__).resolve().parent.parent
DATA_DIR = USER_DIR / "data"
DEBUG = ("--debug" in sys.argv) or (os.environ.get("VELSHIN_DEBUG") == "1")

MODE_SCRIPTS = {
    "server": "server.py",
    "overlay": "overlay.py",
    "wheelguard": "wheelguard.py",
    "appsample": "appsample.py",
    "sync": "sync_map.py",
    "mosaic": "build_mosaic.py",
}


def spawn_command(mode, *extra):
    """Command list to launch one of Velshin's helper modes in either source or frozen EXE builds."""
    if FROZEN:
        return [sys.executable, f"--{mode}", *extra]
    script = MODE_SCRIPTS[mode]
    python = Path(sys.executable).with_name("python.exe") if mode == "server" else Path(sys.executable)
    prefix = [str(python), "-X", "utf8"] if mode == "server" else [str(python)]
    return [*prefix, str(SRC_DIR / script), *extra]
