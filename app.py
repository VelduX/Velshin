"""System Tray launcher & unified entry point for both source runs and the packaged Velshin.exe.

Runs Velshin in the Windows System Tray so the in-game overlay stays alive on both single-monitor
and dual-monitor setups without forcing a large background window open. The companion map window
can be opened anytime from the tray icon (and closing it never stops the overlay).
"""
import ctypes
import json
import os
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
from ctypes import wintypes
from pathlib import Path

_SRC_DIR = Path(__file__).resolve().parent / "src"
if not getattr(sys, "frozen", False) and str(_SRC_DIR) not in sys.path:
    sys.path.insert(0, str(_SRC_DIR))

import paths

ROOT = paths.USER_DIR
ASSETS = paths.ASSET_DIR
CREATE_NO_WINDOW = 0x08000000
START_TIMEOUT = 60  # includes the time to answer the Windows UAC prompt
FIRST_RUN_TIMEOUT = 600  # first launch downloads HoYoLAB pins + map mosaics
STOP_TIMEOUT = 8
SW_HIDE = 0
WINDOW_TITLE = "Velshin"
BROWSER_WINDOW_CLASS = "Chrome_WidgetWin_1"
CACHE_FOLDERS = ("Cache", "Code Cache", "GPUCache")
# parts Edge downloaded before BROWSER_FLAGS stopped it; nothing in the app needs them
COMPONENT_FOLDERS = ("component_crx_cache", "EdgeOnnxRuntimeDirectML", "WidevineCdm", "Edge Wallet", "Edge Shopping", "Subresource Filter")
PROFILES = ("app-profile", "mini-profile")
CODE_FILES = [paths.SRC_DIR / name for name in ("server.py", "tracker.py", "overlay.py", "panels.py", "hotkeys.py", "route.py", "appsample.py", "sounds.py", "tray.py", "updater.py", "akasha.py", "artifact_scan.py", "optimizer.py")]


def dispatch_helper():
    """Handles sub-process modes so a single packaged Velshin.exe can run every component."""
    args = sys.argv[1:]
    if not args:
        return False
    mode = args[0]
    if mode == "--server":
        paths.DATA_DIR.mkdir(parents=True, exist_ok=True)
        if "--log" in args:
            sys.stdout = sys.stderr = open(paths.DATA_DIR / "server.log", "w", encoding="utf8", buffering=1)
        elif sys.stdout is None:
            sys.stdout = sys.stderr = open(os.devnull, "w", encoding="utf8")
        else:
            sys.stdout.reconfigure(encoding="utf8")
        import server
        server.main()
        return True
    if mode == "--overlay":
        if sys.stdout is None:
            sys.stdout = sys.stderr = open(os.devnull, "w", encoding="utf8")
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
        import overlay
        overlay.Overlay(args[1]).run()
        return True
    if mode == "--wheelguard":
        import wheelguard
        wheelguard.main()
        return True
    if mode == "--appsample":
        if sys.stdout is None:
            sys.stdout = sys.stderr = open(os.devnull, "w", encoding="utf8")
        import appsample
        appsample.build_links()
        return True
    if mode == "--sync":
        if sys.stdout is None:
            sys.stdout = sys.stderr = open(os.devnull, "w", encoding="utf8")
        import sync_map
        sync_map.main()
        return True
    if mode == "--mosaic":
        if sys.stdout is None:
            sys.stdout = sys.stderr = open(os.devnull, "w", encoding="utf8")
        import build_mosaic
        build_mosaic.main()
        return True
    return False


def is_running(host, port):
    with socket.socket() as probe:
        probe.settimeout(0.3)
        return probe.connect_ex((host, port)) == 0


def api_get(host, port, path, timeout=3):
    try:
        with urllib.request.urlopen(f"http://{host}:{port}{path}", timeout=timeout) as response:
            return json.load(response)
    except (OSError, ValueError):
        return None


def api_post(host, port, path, body=None, timeout=5):
    try:
        data = json.dumps(body).encode("utf8") if body is not None else b""
        req = urllib.request.Request(f"http://{host}:{port}{path}", data=data, method="POST")
        with urllib.request.urlopen(req, timeout=timeout) as response:
            return json.load(response)
    except (OSError, ValueError):
        return None


def is_current(status):
    """A server is reusable only when it has admin rights and runs the code on disk."""
    if not status:
        return False
    if paths.FROZEN:
        return status.get("admin", False)
    newest = max(path.stat().st_mtime for path in CODE_FILES if path.exists())
    return status.get("admin", False) and status.get("started", 0) >= newest


def start_server():
    """Asks Windows for admin rights: the game runs as admin, so without them keys are invisible."""
    paths.DATA_DIR.mkdir(parents=True, exist_ok=True)
    extra = ["--no-browser", "--log"]
    if paths.DEBUG:
        extra.append("--debug")
    if paths.FROZEN:
        exe = sys.executable
        arguments = subprocess.list2cmdline(["--server", *extra])
        cmd = [exe, "--server", *extra]
    else:
        exe = str(Path(sys.executable).with_name("python.exe"))
        server_script = str(paths.SRC_DIR / "server.py")
        arguments = subprocess.list2cmdline(["-X", "utf8", server_script, *extra])
        cmd = [exe, "-X", "utf8", server_script, *extra]
    shell32 = ctypes.windll.shell32
    shell32.ShellExecuteW.argtypes = [wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.LPCWSTR, ctypes.c_int]
    shell32.ShellExecuteW.restype = ctypes.c_void_p
    result = shell32.ShellExecuteW(None, "runas", exe, arguments, str(ROOT), SW_HIDE) or 0
    if result <= 32:  # refused: run anyway, tracking still works without the keys
        subprocess.Popen(cmd, cwd=ROOT, creationflags=CREATE_NO_WINDOW)


def stop_server(host, port):
    api_post(host, port, "/api/shutdown", timeout=3)
    deadline = time.time() + STOP_TIMEOUT
    while is_running(host, port) and time.time() < deadline:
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


def brand_window(hwnd):
    """Applies Velshin's own icon (titlebar + taskbar) and native Windows dark titlebar so it never looks like Edge."""
    if not hwnd:
        return
    user32 = ctypes.windll.user32
    ico_path = paths.ICON_DIR / "app.ico"
    if ico_path.exists():
        user32.LoadImageW.restype = wintypes.HANDLE
        user32.LoadImageW.argtypes = [wintypes.HINSTANCE, wintypes.LPCWSTR, wintypes.UINT, ctypes.c_int, ctypes.c_int, wintypes.UINT]
        user32.SendMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        small = user32.LoadImageW(None, str(ico_path), 1, 16, 16, 0x0010)
        big = user32.LoadImageW(None, str(ico_path), 1, 48, 48, 0x0010)
        if small:
            user32.SendMessageW(hwnd, 0x0080, 0, small)  # WM_SETICON ICON_SMALL
        if big:
            user32.SendMessageW(hwnd, 0x0080, 1, big)  # WM_SETICON ICON_BIG
    try:
        dwm = ctypes.windll.dwmapi
        dark = ctypes.c_int(1)
        dwm.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(dark), ctypes.sizeof(dark))  # DWMWA_USE_IMMERSIVE_DARK_MODE
        border = ctypes.c_int(0x00231914)  # subtle dark obsidian caption color (BGR)
        dwm.DwmSetWindowAttribute(hwnd, 35, ctypes.byref(border), ctypes.sizeof(border))  # DWMWA_CAPTION_COLOR
    except (OSError, AttributeError):
        pass


def open_map_window(host, port):
    """Opens or focuses the optional companion map window without tying the server's lifetime to it."""
    import hotkeys

    existing = find_window()
    if existing:
        brand_window(existing)
        ctypes.windll.user32.ShowWindow(existing, 9)  # SW_RESTORE
        ctypes.windll.user32.SetForegroundWindow(existing)
        return
    clear_page_cache()
    browser = hotkeys.find_browser()
    if browser:
        subprocess.Popen([
            browser, f"--app=http://{host}:{port}/", "--window-size=1500,950",
            f"--user-data-dir={ROOT / 'data' / 'app-profile'}", *hotkeys.BROWSER_FLAGS,
        ])
        def apply_brand():
            for _ in range(40):
                hwnd = find_window()
                if hwnd:
                    brand_window(hwnd)
                    time.sleep(0.4)
                    brand_window(hwnd)
                    return
                time.sleep(0.2)
        threading.Thread(target=apply_brand, daemon=True).start()
    else:
        webbrowser.open(f"http://{host}:{port}/")


def show_splash(done_event):
    """Lightweight status window shown on first launch while HoYoLAB pins & map mosaics download."""
    import tkinter

    root = tkinter.Tk()
    root.title(WINDOW_TITLE)
    root.overrideredirect(True)
    root.attributes("-topmost", True)
    root.configure(bg="#1c222d")
    w, h = 420, 126
    x = (root.winfo_screenwidth() - w) // 2
    y = (root.winfo_screenheight() - h) // 2
    root.geometry(f"{w}x{h}+{x}+{y}")
    frame = tkinter.Frame(root, bg="#1c222d", highlightbackground="#d3bc8e", highlightthickness=1)
    frame.pack(fill="both", expand=True)
    tkinter.Label(frame, text="Velshin", fg="#d3bc8e", bg="#1c222d", font=("Segoe UI", 16, "bold")).pack(pady=(16, 4))
    status = tkinter.Label(frame, text="İlk açılış: harita verileri indiriliyor…\nBu işlem bir kez yapılır (yaklaşık 1 dakika).",
                           fg="#ece5d8", bg="#1c222d", font=("Segoe UI", 10), justify="center")
    status.pack(pady=(2, 12))

    def poll():
        if done_event.is_set():
            root.destroy()
            return
        log = paths.DATA_DIR / "server.log"
        if log.exists():
            try:
                lines = [ln.strip() for ln in log.read_text(encoding="utf8", errors="ignore").splitlines() if ln.strip()]
                if lines:
                    status.configure(text=f"İlk açılış hazırlanıyor…\n{lines[-1][:58]}")
            except OSError:
                pass
        root.after(400, poll)

    root.after(200, poll)
    root.mainloop()


def main():
    if dispatch_helper():
        return
    if sys.stdout is None:
        sys.stdout = sys.stderr = open(os.devnull, "w", encoding="utf8")
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("VelduX.Velshin")
    except (OSError, AttributeError):
        pass

    import tray
    from server import HOST, PORT

    # Already running in system tray: just pop open the companion map window
    if tray.signal_existing_tray(tray.WM_OPEN_MAP):
        return

    if is_running(HOST, PORT):
        status = api_get(HOST, PORT, "/api/position")
        if not is_current(status):
            # If the running server is already elevated, self-restart it without triggering a new UAC prompt
            if status and status.get("admin"):
                old_started = status.get("started", 0)
                api_post(HOST, PORT, "/api/restart", timeout=3)
                wait_until = time.time() + 10
                restarted = False
                while time.time() < wait_until:
                    time.sleep(0.3)
                    cur = api_get(HOST, PORT, "/api/position", timeout=1.5)
                    if cur and cur.get("started", 0) > old_started:
                        restarted = True
                        break
                if not restarted and is_running(HOST, PORT):
                    stop_server(HOST, PORT)
            else:
                stop_server(HOST, PORT)
    first_run = not (ROOT / "data" / "mosaic_2.png").exists()
    splash_done = threading.Event()
    if first_run:
        threading.Thread(target=show_splash, args=(splash_done,), daemon=True).start()
    if not is_running(HOST, PORT):
        start_server()
    deadline = time.time() + (FIRST_RUN_TIMEOUT if first_run else START_TIMEOUT)
    while not is_running(HOST, PORT):
        if time.time() > deadline:
            splash_done.set()
            ctypes.windll.user32.MessageBoxW(None, "Program başlatılamadı. data/server.log dosyasına bak.", WINDOW_TITLE, 0x10)
            return
        time.sleep(0.2)
    splash_done.set()

    settings = api_get(HOST, PORT, "/api/settings") or {}
    if first_run or "--map" in sys.argv or settings.get("openMapOnStart", False):
        open_map_window(HOST, PORT)

    app_tray = None

    def handle_update():
        info = api_post(HOST, PORT, "/api/update/check", timeout=15) or {}
        if not info.get("available"):
            if app_tray:
                app_tray.notify("Velshin Güncel", f"Zaten en son sürüm (v{info.get('current', '?')}) yüklü.")
            return
        if paths.FROZEN:
            if app_tray:
                app_tray.notify("Güncelleme İndiriliyor", f"v{info.get('latest')} indiriliyor, bitince Velshin yeniden açılacak…")
            res = api_post(HOST, PORT, "/api/update/install", timeout=180)
            if res and res.get("ok"):
                if app_tray:
                    app_tray.quit()
            elif app_tray:
                app_tray.notify("Güncelleme Hatası", (res or {}).get("error", "İndirme başarısız oldu."))
        else:
            webbrowser.open(info.get("pageUrl") or "https://github.com/VelduX/Velshin/releases")

    def handle_exit():
        stop_server(HOST, PORT)

    app_tray = tray.TrayApp(
        on_open_map=lambda: open_map_window(HOST, PORT),
        on_toggle_overlay=lambda: api_post(HOST, PORT, "/api/overlay/toggle"),
        on_toggle_menu=lambda: api_post(HOST, PORT, "/api/overlay/menu"),
        on_update=handle_update,
        on_restart=lambda: api_post(HOST, PORT, "/api/restart"),
        on_exit=handle_exit,
        get_state=lambda: api_get(HOST, PORT, "/api/position", timeout=1.5),
    )

    # Watch if server shuts down externally (e.g., auto-update install started from web UI)
    def watch_server():
        misses = 0
        while True:
            time.sleep(2.0)
            if is_running(HOST, PORT):
                misses = 0
            else:
                misses += 1
                if misses >= 3:
                    app_tray.quit()
                    return

    threading.Thread(target=watch_server, daemon=True).start()
    app_tray.run(show_startup_balloon=not first_run)


if __name__ == "__main__":
    main()
