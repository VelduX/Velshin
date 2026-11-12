"""Desktop launcher: runs the server without a console and shows the tracker in its own window.

Closing the window closes the program. The site stays reachable in any browser while it runs.
"""
import ctypes
import json
import shutil
import socket
import subprocess
import sys
import time
import urllib.request
from ctypes import wintypes
from pathlib import Path

import hotkeys
from server import HOST, PORT

ROOT = Path(__file__).parent
CREATE_NO_WINDOW = 0x08000000
START_TIMEOUT = 60  # includes the time to answer the Windows prompt
STOP_TIMEOUT = 8
WINDOW_TIMEOUT = 30
SW_HIDE = 0
WINDOW_TITLE = "VelShin"
BROWSER_WINDOW_CLASS = "Chrome_WidgetWin_1"
CACHE_FOLDERS = ("Cache", "Code Cache", "GPUCache")
# parts Edge downloaded before BROWSER_FLAGS stopped it; nothing in the app needs them
COMPONENT_FOLDERS = ("component_crx_cache", "EdgeOnnxRuntimeDirectML", "WidevineCdm", "Edge Wallet", "Edge Shopping", "Subresource Filter")
PROFILES = ("app-profile", "mini-profile")
CODE_FILES = [ROOT / name for name in ("server.py", "tracker.py", "overlay.py", "hotkeys.py", "route.py", "appsample.py", "sounds.py")]


def is_running():
    with socket.socket() as probe:
        probe.settimeout(0.3)
        return probe.connect_ex((HOST, PORT)) == 0


def server_status():
    with urllib.request.urlopen(f"http://{HOST}:{PORT}/api/position", timeout=3) as response:
        return json.load(response)


def is_current(status):
    """A server is reusable only when it has admin rights and runs the code on disk."""
    newest = max(path.stat().st_mtime for path in CODE_FILES)
    return status.get("admin", False) and status.get("started", 0) >= newest


def start_server():
    """Asks Windows for admin rights: the game runs as admin, so without them keys are invisible."""
    python = Path(sys.executable).with_name("python.exe")
    arguments = "-X utf8 server.py --no-browser --log"
    result = ctypes.windll.shell32.ShellExecuteW(None, "runas", str(python), arguments, str(ROOT), SW_HIDE)
    if result <= 32:  # refused: run anyway, tracking still works without the keys
        subprocess.Popen([str(python), *arguments.split()], cwd=ROOT, creationflags=CREATE_NO_WINDOW)


def stop_server():
    request = urllib.request.Request(f"http://{HOST}:{PORT}/api/shutdown", method="POST")
    try:
        urllib.request.urlopen(request, timeout=3).read()
    except OSError:
        pass
    deadline = time.time() + STOP_TIMEOUT
    while is_running() and time.time() < deadline:
        time.sleep(0.2)


def clear_page_cache():
    """The windows keep their own browser profiles, which could otherwise show an old version or grow without end."""
    for profile in PROFILES:
        for folder in CACHE_FOLDERS:
            shutil.rmtree(ROOT / "data" / profile / "Default" / folder, ignore_errors=True)
        for folder in COMPONENT_FOLDERS:
            shutil.rmtree(ROOT / "data" / profile / folder, ignore_errors=True)
    for photo in (ROOT / "data" / "photos").glob("*.png"):  # stored at full size before photos became small JPEGs
        photo.unlink(missing_ok=True)


def find_window():
    user32 = ctypes.windll.user32
    user32.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
    user32.FindWindowW.restype = wintypes.HWND
    return user32.FindWindowW(BROWSER_WINDOW_CLASS, WINDOW_TITLE)


def wait_for_window_to_close():
    """Watches the window itself: the browser process can exit while its window stays open."""
    deadline = time.time() + WINDOW_TIMEOUT
    while not find_window() and time.time() < deadline:
        time.sleep(0.25)
    while find_window():
        time.sleep(1)


def main():
    if find_window():  # already open, so this launch has nothing to do
        ctypes.windll.user32.SetForegroundWindow(find_window())
        return
    if is_running() and not is_current(server_status()):
        stop_server()
    if not is_running():
        start_server()
    deadline = time.time() + START_TIMEOUT
    while not is_running():
        if time.time() > deadline:
            ctypes.windll.user32.MessageBoxW(None, "Program başlatılamadı. data/server.log dosyasına bak.", WINDOW_TITLE, 0x10)
            return
        time.sleep(0.2)

    clear_page_cache()
    subprocess.Popen([
        hotkeys.find_browser(), f"--app=http://{HOST}:{PORT}/", "--window-size=1500,950",
        f"--user-data-dir={ROOT / 'data' / 'app-profile'}", *hotkeys.BROWSER_FLAGS,
    ])
    wait_for_window_to_close()
    stop_server()


if __name__ == "__main__":
    main()
