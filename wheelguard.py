"""Keeps the mouse wheel over an open overlay panel away from the game, which reads the mouse directly and would zoom its map.

Only a low-level mouse hook can do that. Windows drops such a hook without a word when it answers too slowly, and in the
overlay the drawing loop holds Python long enough for that, so the hook lives in this small process of its own.
It never touches the game. The overlay writes "left top right bottom" or "-" to its input; caught notches come back
on its output, one number per line, away from the player positive. It ends with its input."""
import ctypes
import sys
import threading
from ctypes import wintypes

WH_MOUSE_LL, WM_MOUSEWHEEL, WM_QUIT = 14, 0x20A, 0x12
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
kernel32.GetModuleHandleW.restype = wintypes.HMODULE

area = None
caught_steps = []
ready = threading.Event()
wake = threading.Event()


def caught(code, message, info):
    if code == 0 and message == WM_MOUSEWHEEL and area:
        event = MSLLHOOKSTRUCT.from_address(info)
        if area[0] <= event.pt.x < area[2] and area[1] <= event.pt.y < area[3]:
            caught_steps.append(ctypes.c_short(event.mouseData >> 16).value / 120)
            wake.set()
            return 1  # kept from the game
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
            hook = user32.SetWindowsHookExW(WH_MOUSE_LL, procedure, kernel32.GetModuleHandleW(None), 0)
        elif message.message == WM_UNHOOK and hook:
            user32.UnhookWindowsHookEx(hook)
            hook = None
    if hook:
        user32.UnhookWindowsHookEx(hook)


def report():
    """Sends the caught notches on, away from the hook, which must answer at once."""
    while True:
        wake.wait()
        wake.clear()
        while caught_steps:
            sys.stdout.write(f"{caught_steps.pop(0)}\n")
        sys.stdout.flush()


def main():
    global area
    threading.Thread(target=pump, daemon=True).start()
    threading.Thread(target=report, daemon=True).start()
    ready.wait()
    for line in sys.stdin:
        parts = line.split()
        if len(parts) == 4:
            area = tuple(int(part) for part in parts)
            user32.PostThreadMessageW(hook_thread["id"], WM_HOOK, 0, 0)
        else:
            area = None
            user32.PostThreadMessageW(hook_thread["id"], WM_UNHOOK, 0, 0)
    user32.PostThreadMessageW(hook_thread["id"], WM_QUIT, 0, 0)


if __name__ == "__main__":
    main()
