"""Native Windows System Tray icon & menu for Velshin (pure Win32 ctypes, zero extra dependencies)."""
import ctypes
import threading
import time
from ctypes import wintypes

import paths
import version

WM_DESTROY = 0x0002
WM_COMMAND = 0x0111
WM_APP = 0x8000
WM_TRAY = WM_APP + 1
WM_OPEN_MAP = WM_APP + 2
WM_QUIT_APP = WM_APP + 3
WM_LBUTTONUP = 0x0202
WM_LBUTTONDBLCLK = 0x0203
WM_RBUTTONUP = 0x0205

NIM_ADD, NIM_MODIFY, NIM_DELETE = 0x0, 0x1, 0x2
NIF_MESSAGE, NIF_ICON, NIF_TIP, NIF_INFO = 0x1, 0x2, 0x4, 0x10
NIIF_INFO = 0x1

IMAGE_ICON = 1
LR_LOADFROMFILE, LR_DEFAULTSIZE = 0x0010, 0x0040
MF_STRING, MF_SEPARATOR = 0x0000, 0x0800
TPM_RIGHTALIGN, TPM_BOTTOMALIGN, TPM_RIGHTBUTTON = 0x0008, 0x0020, 0x0002

ID_OPEN_MAP = 1001
ID_TOGGLE_OVERLAY = 1002
ID_TOGGLE_MENU = 1003
ID_UPDATE = 1004
ID_RESTART = 1005
ID_EXIT = 1006

TRAY_CLASS = "VelshinTrayClass"
TRAY_TITLE = "VelshinTrayWindow"


class GUID(ctypes.Structure):
    _fields_ = [("Data1", wintypes.DWORD), ("Data2", wintypes.WORD), ("Data3", wintypes.WORD), ("Data4", ctypes.c_ubyte * 8)]


class NOTIFYICONDATAW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("hWnd", wintypes.HWND),
        ("uID", wintypes.UINT),
        ("uFlags", wintypes.UINT),
        ("uCallbackMessage", wintypes.UINT),
        ("hIcon", wintypes.HICON),
        ("szTip", wintypes.WCHAR * 128),
        ("dwState", wintypes.DWORD),
        ("dwStateMask", wintypes.DWORD),
        ("szInfo", wintypes.WCHAR * 256),
        ("uVersion", wintypes.UINT),
        ("szInfoTitle", wintypes.WCHAR * 64),
        ("dwInfoFlags", wintypes.DWORD),
        ("guidItem", GUID),
        ("hBalloonIcon", wintypes.HICON),
    ]


WNDPROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)


class WNDCLASSW(ctypes.Structure):
    _fields_ = [
        ("style", wintypes.UINT),
        ("lpfnWndProc", WNDPROC),
        ("cbClsExtra", ctypes.c_int),
        ("cbWndExtra", ctypes.c_int),
        ("hInstance", wintypes.HINSTANCE),
        ("hIcon", wintypes.HICON),
        ("hCursor", wintypes.HANDLE),
        ("hbrBackground", wintypes.HBRUSH),
        ("lpszMenuName", wintypes.LPCWSTR),
        ("lpszClassName", wintypes.LPCWSTR),
    ]


def find_existing_tray():
    user32 = ctypes.windll.user32
    user32.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
    user32.FindWindowW.restype = wintypes.HWND
    return user32.FindWindowW(TRAY_CLASS, TRAY_TITLE)


def signal_existing_tray(message=WM_OPEN_MAP):
    hwnd = find_existing_tray()
    if hwnd:
        ctypes.windll.user32.PostMessageW(hwnd, message, 0, 0)
        return True
    return False


class TrayApp:
    """Runs the native Windows taskbar notification icon and handles user actions without blocking."""

    def __init__(self, on_open_map, on_toggle_overlay, on_toggle_menu, on_update, on_restart, on_exit, get_state):
        self.on_open_map = on_open_map
        self.on_toggle_overlay = on_toggle_overlay
        self.on_toggle_menu = on_toggle_menu
        self.on_update = on_update
        self.on_restart = on_restart
        self.on_exit = on_exit
        self.get_state = get_state
        self.hwnd = None
        self.icon = None
        self.proc = WNDPROC(self._wndproc)

    def _setup_api(self):
        user32, shell32, kernel32 = ctypes.windll.user32, ctypes.windll.shell32, ctypes.windll.kernel32
        kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
        kernel32.GetModuleHandleW.restype = wintypes.HMODULE
        user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        user32.DefWindowProcW.restype = ctypes.c_ssize_t
        user32.RegisterClassW.argtypes = [ctypes.POINTER(WNDCLASSW)]
        user32.RegisterClassW.restype = wintypes.ATOM
        user32.CreateWindowExW.restype = wintypes.HWND
        user32.CreateWindowExW.argtypes = [wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD, ctypes.c_int, ctypes.c_int,
                                           ctypes.c_int, ctypes.c_int, wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID]
        user32.LoadImageW.restype = wintypes.HANDLE
        user32.LoadImageW.argtypes = [wintypes.HINSTANCE, wintypes.LPCWSTR, wintypes.UINT, ctypes.c_int, ctypes.c_int, wintypes.UINT]
        user32.LoadIconW.restype = wintypes.HICON
        user32.LoadIconW.argtypes = [wintypes.HINSTANCE, ctypes.c_void_p]
        user32.CreatePopupMenu.restype = wintypes.HMENU
        user32.AppendMenuW.argtypes = [wintypes.HMENU, wintypes.UINT, ctypes.c_size_t, wintypes.LPCWSTR]
        user32.SetMenuDefaultItem.argtypes = [wintypes.HMENU, wintypes.UINT, wintypes.UINT]
        user32.TrackPopupMenu.argtypes = [wintypes.HMENU, wintypes.UINT, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.HWND, ctypes.c_void_p]
        user32.DestroyMenu.argtypes = [wintypes.HMENU]
        user32.DestroyWindow.argtypes = [wintypes.HWND]
        user32.SetForegroundWindow.argtypes = [wintypes.HWND]
        user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        user32.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
        user32.TranslateMessage.argtypes = [ctypes.POINTER(wintypes.MSG)]
        user32.DispatchMessageW.argtypes = [ctypes.POINTER(wintypes.MSG)]
        shell32.Shell_NotifyIconW.argtypes = [wintypes.DWORD, ctypes.POINTER(NOTIFYICONDATAW)]
        shell32.Shell_NotifyIconW.restype = wintypes.BOOL

    def _nid(self, flags, tip="", info_title="", info_text=""):
        data = NOTIFYICONDATAW()
        data.cbSize = ctypes.sizeof(NOTIFYICONDATAW)
        data.hWnd = self.hwnd
        data.uID = 1
        data.uFlags = flags
        data.uCallbackMessage = WM_TRAY
        data.hIcon = self.icon
        if tip:
            data.szTip = tip[:127]
        if info_text:
            data.szInfoTitle = info_title[:63]
            data.szInfo = info_text[:255]
            data.dwInfoFlags = NIIF_INFO
        return data

    def notify(self, title, text):
        if not self.hwnd:
            return
        data = self._nid(NIF_INFO, info_title=title, info_text=text)
        ctypes.windll.shell32.Shell_NotifyIconW(NIM_MODIFY, ctypes.byref(data))

    def _run_async(self, fn):
        threading.Thread(target=fn, daemon=True).start()

    def _show_menu(self):
        user32 = ctypes.windll.user32
        state = self.get_state() or {}
        tr_lang = state.get("language", "en") == "tr"
        menu = user32.CreatePopupMenu()
        user32.AppendMenuW(menu, MF_STRING, ID_OPEN_MAP, "Haritayı Aç" if tr_lang else "Open Map")
        user32.SetMenuDefaultItem(menu, ID_OPEN_MAP, 0)
        if tr_lang:
            ov_label = "Oyun İçi Katman: Açık (Kapat)" if state.get("overlay", True) else "Oyun İçi Katman: Kapalı (Aç)"
        else:
            ov_label = "In-Game Overlay: On (Turn Off)" if state.get("overlay", True) else "In-Game Overlay: Off (Turn On)"
        user32.AppendMenuW(menu, MF_STRING, ID_TOGGLE_OVERLAY, ov_label)
        user32.AppendMenuW(menu, MF_STRING, ID_TOGGLE_MENU, "Oyun İçi Ayarlar (9)" if tr_lang else "In-Game Settings (9)")
        user32.AppendMenuW(menu, MF_SEPARATOR, 0, None)
        rel = state.get("release") or {}
        if rel.get("available"):
            upd_label = f"Güncelle (v{rel.get('latest')})" if tr_lang else f"Update Now (v{rel.get('latest')})"
        else:
            upd_label = f"Güncellemeleri Denetle (v{version.VERSION})" if tr_lang else f"Check for Updates (v{version.VERSION})"
        user32.AppendMenuW(menu, MF_STRING, ID_UPDATE, upd_label)
        user32.AppendMenuW(menu, MF_STRING, ID_RESTART, "Yeniden Başlat" if tr_lang else "Restart")
        user32.AppendMenuW(menu, MF_SEPARATOR, 0, None)
        user32.AppendMenuW(menu, MF_STRING, ID_EXIT, "Çıkış" if tr_lang else "Exit")
        pt = wintypes.POINT()
        user32.GetCursorPos(ctypes.byref(pt))
        user32.SetForegroundWindow(self.hwnd)
        user32.TrackPopupMenu(menu, TPM_RIGHTALIGN | TPM_BOTTOMALIGN | TPM_RIGHTBUTTON, pt.x, pt.y, 0, self.hwnd, None)
        user32.PostMessageW(self.hwnd, 0, 0, 0)
        user32.DestroyMenu(menu)

    def _wndproc(self, hwnd, msg, wparam, lparam):
        if msg == WM_TRAY:
            event = lparam & 0xFFFF
            if event in (WM_LBUTTONUP, WM_LBUTTONDBLCLK):
                self._run_async(self.on_open_map)
            elif event == WM_RBUTTONUP:
                self._show_menu()
            return 0
        if msg == WM_OPEN_MAP:
            self._run_async(self.on_open_map)
            return 0
        if msg == WM_QUIT_APP:
            ctypes.windll.user32.DestroyWindow(hwnd)
            return 0
        if msg == WM_COMMAND:
            cmd = wparam & 0xFFFF
            if cmd == ID_OPEN_MAP:
                self._run_async(self.on_open_map)
            elif cmd == ID_TOGGLE_OVERLAY:
                self._run_async(self.on_toggle_overlay)
            elif cmd == ID_TOGGLE_MENU:
                self._run_async(self.on_toggle_menu)
            elif cmd == ID_UPDATE:
                self._run_async(self.on_update)
            elif cmd == ID_RESTART:
                self._run_async(self.on_restart)
            elif cmd == ID_EXIT:
                ctypes.windll.user32.DestroyWindow(hwnd)
            return 0
        if msg == WM_DESTROY:
            data = self._nid(0)
            ctypes.windll.shell32.Shell_NotifyIconW(NIM_DELETE, ctypes.byref(data))
            ctypes.windll.user32.PostQuitMessage(0)
            return 0
        return ctypes.windll.user32.DefWindowProcW(hwnd, msg, wparam, lparam)

    def quit(self):
        if self.hwnd:
            ctypes.windll.user32.PostMessageW(self.hwnd, WM_QUIT_APP, 0, 0)

    def run(self, show_startup_balloon=True):
        self._setup_api()
        user32, kernel32 = ctypes.windll.user32, ctypes.windll.kernel32
        hinst = kernel32.GetModuleHandleW(None)
        wc = WNDCLASSW(0, self.proc, 0, 0, hinst, None, None, None, None, TRAY_CLASS)
        user32.RegisterClassW(ctypes.byref(wc))
        self.hwnd = user32.CreateWindowExW(0, TRAY_CLASS, TRAY_TITLE, 0, 0, 0, 0, 0, None, None, hinst, None)
        if not self.hwnd:
            return
        ico_path = paths.ICON_DIR / "app.ico"
        if ico_path.exists():
            self.icon = user32.LoadImageW(None, str(ico_path), IMAGE_ICON, 0, 0, LR_LOADFROMFILE | LR_DEFAULTSIZE)
        if not self.icon:
            self.icon = user32.LoadIconW(None, ctypes.c_void_p(32512))
        data = self._nid(NIF_MESSAGE | NIF_ICON | NIF_TIP, tip=f"Velshin v{version.VERSION}")
        ctypes.windll.shell32.Shell_NotifyIconW(NIM_ADD, ctypes.byref(data))
        if show_startup_balloon:
            state = self.get_state() or {}
            if state.get("language", "en") == "tr":
                body = "Arka planda çalışıyor. Oyun içi ayarlar: 9 · Harita: tepsi ikonuna tıkla."
            else:
                body = "Running in the tray. In-game settings: 9 · Map: click the tray icon."
            self.notify(f"Velshin v{version.VERSION}", body)
        msg = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))
        self.on_exit()
