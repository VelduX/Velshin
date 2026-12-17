"""Keeps mouse wheel AND clicks over open overlay filter panels away from the game, which reads the mouse directly
and would otherwise zoom, drag, or click map waypoints underneath our overlay.

Only a low-level mouse hook (WH_MOUSE_LL) can intercept input before the game sees it. Running the hook in its
own tiny process guarantees instant responses so Windows never drops it.
Input lines on stdin: "x0 y0 x1 y1;x0 y0 x1 y1" (screen rects) or "-" to pause.
Output lines on stdout: "W <steps>" for wheel, "L <x> <y>" / "R <x> <y>" for clicks.
"""
import collections
import ctypes
import sys
import threading
from ctypes import wintypes

WH_MOUSE_LL = 14
WM_LBUTTONDOWN, WM_LBUTTONUP = 0x0201, 0x0202
WM_RBUTTONDOWN, WM_RBUTTONUP = 0x0204, 0x0205
WM_MBUTTONDOWN, WM_MBUTTONUP = 0x0207, 0x0208
WM_MOUSEWHEEL, WM_MOUSEHWHEEL, WM_QUIT = 0x020A, 0x020E, 0x0012
HANDLED = frozenset((WM_LBUTTONDOWN, WM_LBUTTONUP, WM_RBUTTONDOWN, WM_RBUTTONUP, WM_MBUTTONDOWN, WM_MBUTTONUP, WM_MOUSEWHEEL, WM_MOUSEHWHEEL))
WM_HOOK, WM_UNHOOK = 0x8001, 0x8002  # sent to the hook's thread: a hook must be set and removed on the thread that pumps it


class MSLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [("pt", wintypes.POINT), ("mouseData", wintypes.DWORD), ("flags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]


HOOKPROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)
user32, kernel32 = ctypes.windll.user32, ctypes.windll.kernel32
user32.SetWindowsHookExW.argtypes = [ctypes.c_int, HOOKPROC, wintypes.HINSTANCE, wintypes.DWORD]
user32.SetWindowsHookExW.restype = ctypes.c_void_p
user32.CallNextHookEx.argtypes = [ctypes.c_void_p, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM]
user32.CallNextHookEx.restype = ctypes.c_ssize_t
user32.UnhookWindowsHookEx.argtypes = [ctypes.c_void_p]
user32.PostThreadMessageW.argtypes = [wintypes.DWORD, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]

areas = ()
events = collections.deque()
swallowed_l = False
swallowed_r = False
swallowed_m = False
ready = threading.Event()
wake = threading.Event()


def point_in_areas(x, y):
    for left, top, right, bottom in areas:
        if left <= x < right and top <= y < bottom:
            return True
    return False


def caught(code, message, info):
    global swallowed_l, swallowed_r, swallowed_m
    if code == 0 and message in HANDLED:
        if message == WM_LBUTTONUP:
            if swallowed_l:
                swallowed_l = False
                return 1
        elif message == WM_RBUTTONUP:
            if swallowed_r:
                swallowed_r = False
                return 1
        elif message == WM_MBUTTONUP:
            if swallowed_m:
                swallowed_m = False
                return 1
        elif areas:
            event = MSLLHOOKSTRUCT.from_address(info)
            if point_in_areas(event.pt.x, event.pt.y):
                if message == WM_MOUSEWHEEL:
                    steps = ctypes.c_short(event.mouseData >> 16).value / 120.0
                    events.append(f"W {steps}\n")
                    wake.set()
                    return 1
                if message == WM_MOUSEHWHEEL:
                    return 1
                if message == WM_LBUTTONDOWN:
                    swallowed_l = True
                    events.append(f"L {event.pt.x} {event.pt.y}\n")
                    wake.set()
                    return 1
                if message == WM_RBUTTONDOWN:
                    swallowed_r = True
                    events.append(f"R {event.pt.x} {event.pt.y}\n")
                    wake.set()
                    return 1
                if message == WM_MBUTTONDOWN:
                    swallowed_m = True
                    return 1
    return user32.CallNextHookEx(None, code, message, info)


procedure = HOOKPROC(caught)
hook_thread = {}


def pump():
    hook_thread["id"] = kernel32.GetCurrentThreadId()
    message = wintypes.MSG()
    user32.PeekMessageW(ctypes.byref(message), None, 0, 0, 0)  # gives the thread its message queue
    ready.set()
    hook = None
    while user32.GetMessageW(ctypes.byref(message), None, 0, 0) > 0:
        if message.message == WM_HOOK and not hook:
            hook = user32.SetWindowsHookExW(WH_MOUSE_LL, procedure, None, 0)
        elif message.message == WM_UNHOOK and hook:
            user32.UnhookWindowsHookEx(hook)
            hook = None
    if hook:
        user32.UnhookWindowsHookEx(hook)


def report():
    """Sends caught wheel/click events on, away from the hook, which must answer at once."""
    while True:
        wake.wait()
        wake.clear()
        while events:
            sys.stdout.write(events.popleft())
        sys.stdout.flush()


def main():
    global areas, swallowed_l, swallowed_r, swallowed_m
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except (AttributeError, OSError):
        pass
    threading.Thread(target=pump, daemon=True).start()
    threading.Thread(target=report, daemon=True).start()
    ready.wait()
    for line in sys.stdin:
        text = line.strip()
        if not text or text == "-":
            areas = ()
            swallowed_l = swallowed_r = swallowed_m = False
            user32.PostThreadMessageW(hook_thread["id"], WM_UNHOOK, 0, 0)
            continue
        parsed = []
        for chunk in text.split(";"):
            parts = chunk.split()
            if len(parts) == 4:
                parsed.append(tuple(int(part) for part in parts))
        areas = tuple(parsed)
        if areas:
            user32.PostThreadMessageW(hook_thread["id"], WM_HOOK, 0, 0)
        else:
            swallowed_l = swallowed_r = swallowed_m = False
            user32.PostThreadMessageW(hook_thread["id"], WM_UNHOOK, 0, 0)
    user32.PostThreadMessageW(hook_thread["id"], WM_QUIT, 0, 0)


if __name__ == "__main__":
    main()
