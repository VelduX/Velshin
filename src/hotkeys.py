"""Global keys and the always-on-top mini window. Neither reads from or sends anything to the game."""
import ctypes
import shutil
import subprocess
import threading
import time
from ctypes import wintypes
from pathlib import Path

WATCH_SECONDS = 0.015

HWND_TOPMOST = -1
SWP_NOSIZE = 0x0001
SWP_FRAMECHANGED = 0x0020
GWL_STYLE, GWL_EXSTYLE = -16, -20
WS_CAPTION, WS_THICKFRAME, WS_SYSMENU, WS_MINIMIZEBOX, WS_MAXIMIZEBOX = 0x00C00000, 0x00040000, 0x00080000, 0x00020000, 0x00010000
WS_EX_TOOLWINDOW, WS_EX_TOPMOST, WS_EX_NOACTIVATE, WS_EX_APPWINDOW = 0x80, 0x8, 0x08000000, 0x40000
WM_CLOSE = 0x0010
MINI_TITLE = "Velshin Mini"
# Edge otherwise downloads its wallet, shopping and AI parts into every profile, hundreds of MB the app never uses
BROWSER_FLAGS = ("--no-first-run", "--disable-component-update", "--disk-cache-size=52428800")
MINI_WIDTH, MINI_HEIGHT = 340, 380
PLACE_ATTEMPTS = 10
EDGE_PATHS = [
    Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"),
    Path(r"C:\Program Files\Microsoft\Edge\Application\msedge.exe"),
]


def watch_keys(bindings, is_active, on_action):
    """Calls on_action for keys pressed in the game. The keys stay free for every other program."""
    def run():
        held = set()
        while True:
            current = bindings()
            down = {key for key in current if ctypes.windll.user32.GetAsyncKeyState(key) & 0x8000}
            if is_active():
                for key in down - held:
                    on_action(current[key])
            held = down
            time.sleep(WATCH_SECONDS)

    threading.Thread(target=run, daemon=True).start()


def is_admin():
    return bool(ctypes.windll.shell32.IsUserAnAdmin())


def find_browser():
    found = shutil.which("msedge") or shutil.which("chrome")
    if found:
        return found
    return next((str(path) for path in EDGE_PATHS if path.exists()), None)


def keep_on_top(title, position):
    user32 = ctypes.windll.user32
    user32.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
    user32.FindWindowW.restype = wintypes.HWND
    user32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND] + [ctypes.c_int] * 4 + [wintypes.UINT]
    placed = 0
    for _ in range(50):
        window = user32.FindWindowW(None, title)
        if window:
            user32.SetWindowPos(window, wintypes.HWND(HWND_TOPMOST), *position, 0, 0, SWP_NOSIZE)
            placed += 1
            if placed == PLACE_ATTEMPTS:  # the browser may restore its old spot right after opening
                return True
        time.sleep(0.2)
    return False


def user32_window_calls():
    user32 = ctypes.windll.user32
    user32.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
    user32.FindWindowW.restype = wintypes.HWND
    user32.GetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.GetWindowLongPtrW.restype = ctypes.c_ssize_t
    user32.SetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t]
    user32.SetWindowLongPtrW.restype = ctypes.c_ssize_t
    user32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND] + [ctypes.c_int] * 4 + [wintypes.UINT]
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.c_void_p]
    user32.GetWindowThreadProcessId.restype = wintypes.DWORD
    user32.GetForegroundWindow.restype = wintypes.HWND
    user32.SetForegroundWindow.argtypes = [wintypes.HWND]
    user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    user32.IsWindow.argtypes = [wintypes.HWND]
    return user32


def float_window(title, rect, back_to=None):
    """Turns a browser window into a bare panel over the game: no frame, no taskbar button, always on top, never
    taking the keyboard; then hands the keyboard back to back_to. Returns the window, or None when it never showed."""
    user32 = user32_window_calls()
    window = None
    for _ in range(50):
        window = user32.FindWindowW(None, title)
        if window:
            break
        time.sleep(0.1)
    if not window:
        return None
    style = user32.GetWindowLongPtrW(window, GWL_STYLE) & ~(WS_CAPTION | WS_THICKFRAME | WS_SYSMENU | WS_MINIMIZEBOX | WS_MAXIMIZEBOX)
    user32.SetWindowLongPtrW(window, GWL_STYLE, style)
    extended = (user32.GetWindowLongPtrW(window, GWL_EXSTYLE) & ~WS_EX_APPWINDOW) | WS_EX_TOOLWINDOW | WS_EX_TOPMOST | WS_EX_NOACTIVATE
    user32.SetWindowLongPtrW(window, GWL_EXSTYLE, extended)
    for attempt in range(PLACE_ATTEMPTS):  # the browser may restore its old spot right after opening
        user32.SetWindowPos(window, wintypes.HWND(HWND_TOPMOST), *rect, SWP_FRAMECHANGED)
        clip_window(window, rect[2], rect[3])
        if attempt == 0 and back_to:
            give_focus(back_to)
        time.sleep(0.1)
    return window


def clip_window(window, width, height):
    """Shows only the top left width x height of a window: a browser keeps its windows wider than about 480 px,
    more than a card's photo."""
    ctypes.windll.gdi32.CreateRectRgn.restype = wintypes.HRGN
    ctypes.windll.user32.SetWindowRgn.argtypes = [wintypes.HWND, wintypes.HRGN, wintypes.BOOL]
    ctypes.windll.user32.SetWindowRgn(window, ctypes.windll.gdi32.CreateRectRgn(0, 0, width, height), True)  # the system owns it now


def give_focus(window):
    """Brings a window back to the front after a browser window took it; Windows lets a program choose the front
    window only while it shares the input of the one in front."""
    user32 = user32_window_calls()
    front = user32.GetForegroundWindow()
    if not front or front == window:
        return
    ours, theirs = ctypes.windll.kernel32.GetCurrentThreadId(), user32.GetWindowThreadProcessId(front, None)
    user32.AttachThreadInput(ours, theirs, True)
    user32.SetForegroundWindow(window)
    user32.AttachThreadInput(ours, theirs, False)


def close_window(window):
    user32 = user32_window_calls()
    if window and user32.IsWindow(window):
        user32.PostMessageW(window, WM_CLOSE, 0, 0)


def open_mini(url, profile_dir, position):
    browser = find_browser()
    if not browser:
        return False
    subprocess.Popen([
        browser, f"--app={url}", f"--window-size={MINI_WIDTH},{MINI_HEIGHT}", f"--window-position={position[0]},{position[1]}",
        f"--user-data-dir={profile_dir}", *BROWSER_FLAGS,
    ])
    threading.Thread(target=keep_on_top, args=(MINI_TITLE, position), daemon=True).start()
    return True
