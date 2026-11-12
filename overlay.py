"""Draws open pins over the game's minimap from a separate click-through window.

Nothing is injected: this is an ordinary transparent window placed above the game, and it is
excluded from screen capture so the tracker never reads its own drawings.
"""
import ctypes
import hashlib
import io
import json
import math
import os
import queue
import sys
import threading
import time
import tkinter
import urllib.request
from ctypes import wintypes
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

import bubble
import hotkeys
import i18n
import panels
from i18n import say, tr
from tracker import BIGMAP_PANELS  # the game's own panels over the opened map, where no icon goes

POLL_SECONDS = 0.03
RENDER_MS = 16
MAX_FAILURES = 100
JUMP_UNITS = 40  # a bigger gap is a teleport, so the icons snap instead of gliding
# by minimap zoom and the smoothing setting (0 quick, 1 balanced, 2 smooth):
# city zoom enlarges every error threefold, while quicker gains trail the minimap less
GAINS = {1: (0.45, 0.12), 3: (0.6, 0.2)}  # position, velocity; cities zoom in, so they follow tighter
KEY_ROWS = (  # title, setting: the in-game key page
    ("Etkileşim (oyundaki F)", "keyInteract"), ("İşaretle, Aldım", "keyDone"), ("Atla", "keySkip"), ("Geri al", "keyBack"),
    ("Katmanı aç, kapat", "keyOverlay"), ("Nokta kartı", "keyCard"), ("Oyun içi ayarlar", "keyMenu"), ("Noktayı takip et", "keyFollow"),
)
VK_ESCAPE = 0x1B
KEY_IGNORED = {0x01, 0x02, 0x04, 0x05, 0x06, 0x10, 0x11, 0x12, 0xA0, 0xA1, 0xA2, 0xA3, 0xA4, 0xA5, 0x5B, 0x5C}  # mouse, Shift, Ctrl, Alt, Windows
KIND_TITLES = {  # as on the page
    "chest": "Sandıklar", "oculus": "Oculi", "puzzle": "Bulmaca sandıkları", "enemy": "Moblar", "specialty": "Yöresel ürünler",
    "material": "Toplanabilir eşyalar", "ore": "Madenler", "wood": "Odunlar", "fishing": "Balıkçılık", "animal": "Hayvanlar",
    "experience": "Deneyim ve Mora", "special": "Özel eşyalar", "landmark": "Önemli yerler", "investigation": "Araştırma", "guide": "Rehber",
}
TRACKED_SETTINGS = {"chest": "overlayChest", "oculus": "overlayOculus", "puzzle": "overlayPuzzle"}
TRACKED_ICONS = {"chest": 46, "oculus": 5, "puzzle": 18}  # a label whose icon stands for the whole kind
PANEL_RIGHT = 0.935  # share of the window width: left of the game's map buttons
PANEL_LEFT, PANEL_TOP, PANEL_HEIGHT = 0.04, 0.13, 0.74  # the filter list: right of the game's zoom bar
FILTER_BUTTON = (0.025, 0.69)  # middle of the filter button: under the game's zoom bar, in line with it
CARD_GAP_1080P = 22
HIT_SLACK_1080P = 4
MENU_FILL, MENU_LINE, MENU_TEXT, MENU_GOLD, MENU_SOFT = "#141925", "#2c3444", "#f4f1e9", "#e8c67c", "#c4cbd8"
PHOTO_DIR = Path(__file__).parent / "data" / "photos"
PHOTO_MAX = 720  # pixels; twice the card width at 1080p, enough for a 4K screen
PHOTO_LIMIT = 200  # photos kept on disk, about 15 MB; the least recently shown go first
CARD_SPOT_1080P = (20, 340)
MAX_SPEED = 90  # map units per second
MAX_PREDICTION = 0.2  # seconds; stops the icons drifting when tracking pauses
STILL_UNITS = 1.6  # measurement noise; smaller changes while stopped are ignored
MIN_REDRAW_PIXELS = 0.25
BADGE_DIR = Path(__file__).parent / "data" / "badges"
LABEL_FILE = Path(__file__).parent / "data" / "map_2.json"
EXTRA_LABEL_FILE = Path(__file__).parent / "data" / "extra_2.json"
KEY_COLOR = "#ff00fe"  # drawn pixels of this color are see-through
GWL_EXSTYLE = -20
WS_EX_LAYERED, WS_EX_TRANSPARENT = 0x00080000, 0x00000020
VK_MENU = 0x12
WS_EX_TOOLWINDOW, WS_EX_NOACTIVATE = 0x00000080, 0x08000000
WS_EX_TOPMOST, WS_POPUP = 0x00000008, 0x80000000
WM_SETCURSOR, WM_MOUSEACTIVATE, WM_LBUTTONDOWN, WM_RBUTTONDOWN, MA_NOACTIVATE, IDC_HAND = 0x20, 0x21, 0x201, 0x204, 3, 32649
WM_MOUSEWHEEL, IDC_ARROW = 0x20A, 32512
HOVER_LIGHT = 14  # added to the color of what the cursor is on
ULW_ALPHA, SW_HIDE, SW_SHOWNOACTIVATE = 0x2, 0, 4
WDA_NONE, WDA_EXCLUDEFROMCAPTURE = 0x00, 0x11
VISIBLE_RADIUS_1080P = 90
GEAR_1080P = 30
GEAR_SPOT_1080P = (282, 24)  # just right of the minimap, where the game draws nothing
GEAR_CLICK_SLOP = 4  # pixels; a press that moves less than this is a click
RAISE_SECONDS = 1
HWND_TOPMOST, SWP_NOSIZE, SWP_NOMOVE, SWP_NOACTIVATE = -1, 0x1, 0x2, 0x10
UNITS_PER_PIXEL_1080P = 1.667
DOT_1080P = 4
BUBBLE_SPOT_1080P = (16, 340)  # under the minimap, until the player drags it somewhere else
COLORS = {
    17: "#d8d8d8", 44: "#5aa7ff", 45: "#b67cff", 46: "#ffc83d", 269: "#ff6fae",
    5: "#5fe0c0", 6: "#e6b34a", 194: "#b98cff", 403: "#7ed957",
    508: "#4fb6ff", 626: "#ff6b4a", 694: "#d7dcff", 833: "#9fefff", 141: "#e5484d", 357: "#8ff0ff",
}
PUZZLE_COLOR = "#f39a3d"
FOUND_COLOR = "#4a505c"  # marked found on the opened map, until it closes
EXTRA_COLOR = "#8a94a6"  # enemies, materials and the rest from the page filters: quieter than what is tracked
TARGET_COLOR = "#ffd24a"
TRAIL_STEP_1080P, TRAIL_GAP_1080P = 12, 14  # the dots toward a followed pin
BIG_GROUP_ABOVE = 250  # with more pins than this in view, crowded ones share one icon with a count
BIG_GROUP_CELL = 1.8  # of the icon size: pins in one cell this big become one group, leaving room between icons
BIG_DOT_1080P = 3
UNDER_COLOR = "#e8c67c"  # the small mark on a pin that lies on an underground floor
BIG_LEAD_SECONDS = 0.016  # one screen frame from drawing to showing
BIG_PREDICT_SECONDS = 0.12  # longest guess past the last capture, so a stop never overshoots far
BIG_VELOCITY_GAP = 0.3  # seconds; captures further apart say nothing about speed
BIG_VELOCITY_WEIGHT = 0.8  # of the newest speed; optical flow is steady enough to follow it closely
BIG_STILL_PIXELS = 0.25
BIG_REST_PIXELS = 0.6  # while the map rests, smaller changes are measuring noise and the icons stay put
BIG_STOP_PIXELS = 0.5  # a capture that moved less than this ends the motion at once, so a stop never overshoots
BIG_SETTLE_SECONDS = 0.15  # with icons hidden while the map moves: still this long before they come back
BIG_POLL_SECONDS = 0.008  # while the map is open: every capture should reach the screen at once


def hex_to_bgr(color):
    return tuple(int(color[i:i + 2], 16) for i in (5, 3, 1))


def make_badge(raw, size, ring):
    """Puts an official icon on a dark disc. Corners stay the key color, so edges stay crisp."""
    icon = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_UNCHANGED)
    if icon.ndim == 2:
        icon = cv2.cvtColor(icon, cv2.COLOR_GRAY2BGRA)
    elif icon.shape[2] == 3:
        icon = cv2.cvtColor(icon, cv2.COLOR_BGR2BGRA)
    badge = np.full((size, size, 3), hex_to_bgr(KEY_COLOR), np.uint8)
    center = size // 2
    cv2.circle(badge, (center, center), center - 1, hex_to_bgr("#101318"), -1)
    inner = int(size * 0.8) | 1
    icon = cv2.resize(icon, (inner, inner), interpolation=cv2.INTER_AREA)
    start = (size - inner) // 2
    area = badge[start:start + inner, start:start + inner]
    alpha = icon[:, :, 3:] / 255
    badge[start:start + inner, start:start + inner] = (icon[:, :, :3] * alpha + area * (1 - alpha)).astype(np.uint8)
    cv2.circle(badge, (center, center), center - 1, hex_to_bgr(ring), max(size // 14, 1))
    return badge


class BadgeLoader:
    """Downloads icons on a worker thread, because the window must never wait for the network."""

    def __init__(self):
        BADGE_DIR.mkdir(exist_ok=True)
        self.labels = json.loads(LABEL_FILE.read_text(encoding="utf8"))["labels"]
        self.extra = set(json.loads(EXTRA_LABEL_FILE.read_text(encoding="utf8"))["labels"]) - set(self.labels)
        self.labels.update(json.loads(EXTRA_LABEL_FILE.read_text(encoding="utf8"))["labels"])
        self.images = {}
        self.requested = set()
        self.ready = 0  # counts finished icons, so the minimap redraws when one arrives
        self.jobs = queue.Queue()
        threading.Thread(target=self.work, daemon=True).start()

    def path(self, label, size):
        return BADGE_DIR / f"{label}_{size}.png"

    def work(self):
        while True:
            label, size = self.jobs.get()
            info = self.labels.get(str(label))
            if not info:
                continue
            try:
                request = urllib.request.Request(info["icon"], headers={"User-Agent": "Mozilla/5.0"})
                with urllib.request.urlopen(request, timeout=15) as response:
                    raw = response.read()
                badge = make_badge(raw, size, COLORS.get(label, EXTRA_COLOR if str(label) in self.extra else PUZZLE_COLOR))
                temp = self.path(label, size).with_suffix(".tmp.png")
                cv2.imwrite(str(temp), badge)
                temp.replace(self.path(label, size))
                self.ready += 1
            except (OSError, cv2.error, AttributeError):
                pass

    def get(self, label, size):
        """Returns a Tk image, or None until it is ready."""
        key = (label, size)
        if key in self.images:
            return self.images[key]
        path = self.path(label, size)
        if path.exists():
            self.images[key] = tkinter.PhotoImage(file=str(path))
            return self.images[key]
        if key not in self.requested:
            self.requested.add(key)
            self.jobs.put(key)
        return None


def meets(a, b):
    return a[0] < b[0] + b[2] and b[0] < a[0] + a[2] and a[1] < b[1] + b[3] and b[1] < a[1] + a[3]


def card_spot(size, box, client, region, scale):
    """Puts the card against the box on the first side that hides nothing that matters."""
    left, top, width, height = client
    keep_clear = (
        (region["left"], region["top"], region["width"], region["height"]),
        (left + width * 0.32, top + height * 0.2, width * 0.36, height * 0.6),  # the character
        (left + width - 340 * scale, top + 180 * scale, 340 * scale, 520 * scale),  # the party list
    )
    x, y, box_width, box_height = box
    spots = ((x, y + box_height), (x + box_width, y), (x, y - size[1]), (x - size[0], y))
    inside = [s for s in spots if s[0] >= left and s[1] >= top and s[0] + size[0] <= left + width and s[1] + size[1] <= top + height]
    clear = [s for s in inside if not any(meets((*s, *size), area) for area in keep_clear)]
    return (clear or inside or spots)[0]


def no_focus(window):
    """A clickable window that never takes the focus away from the game."""
    user32 = ctypes.windll.user32
    user32.GetParent.restype = wintypes.HWND
    user32.GetParent.argtypes = [wintypes.HWND]
    user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.SetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_long]
    user32.SetWindowDisplayAffinity.argtypes = [wintypes.HWND, wintypes.DWORD]
    handle = user32.GetParent(window.winfo_id())
    style = user32.GetWindowLongW(handle, GWL_EXSTYLE)
    user32.SetWindowLongW(handle, GWL_EXSTYLE, style | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE)
    user32.SetWindowDisplayAffinity(handle, WDA_EXCLUDEFROMCAPTURE)
    return handle


def make_click_through(window):
    user32 = ctypes.windll.user32
    user32.GetParent.restype = wintypes.HWND
    user32.GetParent.argtypes = [wintypes.HWND]
    user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.SetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_long]
    user32.SetWindowDisplayAffinity.argtypes = [wintypes.HWND, wintypes.DWORD]
    handle = user32.GetParent(window.winfo_id())
    style = user32.GetWindowLongW(handle, GWL_EXSTYLE)
    user32.SetWindowLongW(handle, GWL_EXSTYLE, style | WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE)
    user32.SetWindowDisplayAffinity(handle, WDA_EXCLUDEFROMCAPTURE)
    return handle


class Smoother:
    """Turns noisy position samples into smooth motion that can be read at any moment."""

    def __init__(self):
        self.position = None
        self.velocity = (0.0, 0.0)
        self.time = 0.0

    def update(self, x, y, when, zoom=1):
        if self.position is None or math.dist(self.position, (x, y)) > JUMP_UNITS + MAX_SPEED * (when - self.time):
            self.position, self.velocity, self.time = (x, y), (0.0, 0.0), when
            return
        elapsed = when - self.time
        if elapsed <= 0:
            return
        predicted = self.at(when)
        error = (x - predicted[0], y - predicted[1])
        if math.hypot(*error) < STILL_UNITS and math.hypot(*self.velocity) < STILL_UNITS:
            self.velocity = (0.0, 0.0)
            self.time = when
            return
        position_gain, velocity_gain = GAINS.get(zoom, GAINS[1])
        self.position = (predicted[0] + position_gain * error[0], predicted[1] + position_gain * error[1])
        vx = self.velocity[0] + velocity_gain * error[0] / elapsed
        vy = self.velocity[1] + velocity_gain * error[1] / elapsed
        speed = math.hypot(vx, vy)
        limit = min(MAX_SPEED / speed, 1) if speed else 1
        self.velocity = (vx * limit, vy * limit)
        self.time = when

    def at(self, when):
        ahead = min(max(when - self.time, 0), MAX_PREDICTION)
        return self.position[0] + self.velocity[0] * ahead, self.position[1] + self.velocity[1] * ahead


class Menu:
    """The in-game settings. Hold Alt in the game to get a cursor; the game keeps its focus."""

    def __init__(self, send):
        self.send = send
        self.window = PanelWindow(self.act)
        self.settings = None
        self.page = "main"
        self.capturing = None  # the key setting waiting for a key press
        self.held = set()
        self.warning = ""
        self.face_page = 0
        self.faces = {}
        self.drawn = None

    def face(self, icon, size):
        """A round character picture for the menu, or None while it downloads."""
        if (icon, size) not in self.faces:
            picture = bubble.round_face(size, icon)
            if picture is None:
                return None
            self.faces[(icon, size)] = picture
        return self.faces[(icon, size)]

    def show(self, settings, client, scale):
        self.settings = dict(settings)
        state = (json.dumps(self.settings, sort_keys=True, default=str), self.page, self.capturing, self.warning, self.face_page, scale,
                 bubble.faces_ready[0])
        if state != self.drawn:
            self.drawn = state
            if self.page == "keys":
                image, hits = panels.render_keys(self.settings, KEY_ROWS, self.capturing, self.warning, scale)
            elif self.page == "faces":
                (image, hits), self.face_page = panels.render_faces(self.settings, self.face_page, self.face, scale)
            else:
                image, hits = panels.render_menu(self.settings, scale, self.face)
            self.window.set(image, hits)
        width, height = self.window.size
        self.window.show(client[0] + (client[2] - width) // 2, client[1] + (client[3] - height) // 2)

    def hide(self):
        self.window.hide()
        self.page, self.capturing, self.warning = "main", None, ""

    def act(self, action, button):
        """Left click does what the spot says; right click steps a choice back or cancels a key."""
        kind = action[0]
        if button == "right":
            if self.capturing:
                self.capturing = None
            elif kind == "pick":
                self.send("POST", "route/pick", {"field": action[1], "step": -action[2]})
            return
        self.warning = ""
        if kind == "toggle":
            key = action[1]
            value = ("off" if self.settings.get(key) == "ask" else "ask") if key == "autoChest" else not self.settings.get(key)
            self.send("PUT", "settings", {key: value})
        elif kind == "share":  # not a saved setting: sharing is off at every start
            self.send("POST", "overlay/share")
        elif kind == "set":
            self.send("PUT", "settings", {action[1]: action[2]})
        elif kind == "pick":
            self.send("POST", "route/pick", {"field": action[1], "step": action[2]})
        elif kind == "route":
            self.send("POST", "route/stop" if self.settings.get("route") else "route/start")
        elif kind == "keys":
            self.page = "keys"
        elif kind == "faces":
            icons = [face["icon"] for face in self.settings.get("faces") or []]
            chosen = self.settings.get("bubbleFace")
            self.face_page = icons.index(chosen) // (panels.FACE_COLUMNS * panels.FACE_ROWS) if chosen in icons else 0
            self.page = "faces"
        elif kind == "facepage":
            self.face_page += action[1]
        elif kind == "face":
            self.send("PUT", "settings", {"bubbleFace": action[1]})
        elif kind == "back":
            if self.capturing:
                self.capturing = None
            else:
                self.page = "main"
        elif kind == "capture":
            self.capturing = action[1]
            self.held = self.pressed()  # keys already down, such as the mouse or Alt, are not the answer
        elif kind == "restart":
            self.send("POST", "restart")
        elif kind == "close":
            self.send("POST", "overlay/menu")

    def pressed(self):
        state = ctypes.windll.user32.GetAsyncKeyState
        return {code for code in range(0x08, 0xFF) if code not in KEY_IGNORED and state(code) & 0x8000}

    def poll_key(self):
        """While a key row waits, the first new key press becomes its key; the game sees the press too."""
        if not self.capturing or not self.window.layer.shown:
            return
        down = self.pressed()
        new = down - self.held
        self.held = down
        if not new:
            return
        code = min(new)
        key, self.capturing = self.capturing, None
        taken = next((title for title, other in KEY_ROWS if other != key and self.settings.get(other) == code), None)
        if code == VK_ESCAPE:
            self.warning = ""
        elif taken:
            self.warning = say("Bu tuş zaten: {0}", tr(taken))
        else:
            self.warning = ""
            self.send("PUT", "settings", {key: code})


class Gear:
    """A settings button the player can place: Alt gives a cursor, a click opens the menu, a drag moves it."""

    def __init__(self, parent, send):
        self.send = send
        self.window = tkinter.Toplevel(parent)
        self.window.overrideredirect(True)
        self.window.attributes("-topmost", True)
        self.window.attributes("-transparentcolor", KEY_COLOR)
        self.canvas = tkinter.Canvas(self.window, bg=KEY_COLOR, highlightthickness=0, bd=0, cursor="hand2")
        self.canvas.pack(fill="both", expand=True)
        self.window.update_idletasks()
        self.handle = no_focus(self.window)
        ctypes.windll.user32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND] + [ctypes.c_int] * 4 + [wintypes.UINT]
        self.canvas.bind("<ButtonPress-1>", self.press)
        self.canvas.bind("<B1-Motion>", self.drag)
        self.canvas.bind("<ButtonRelease-1>", self.release)
        self.canvas.bind("<Enter>", lambda event: self.canvas.itemconfigure("ring", outline=MENU_TEXT))
        self.canvas.bind("<Leave>", lambda event: self.canvas.itemconfigure("ring", outline=MENU_GOLD))
        self.window.withdraw()
        self.drawn = None
        self.client = None
        self.grab = None
        self.raised = 0
        self.placed = None  # where it was dropped, until the server sends that spot back

    def show(self, saved, client, scale):
        self.client = client
        if self.grab:
            return
        if self.placed and list(saved) != list(self.placed):
            saved = self.placed
        else:
            self.placed = None
        size = int(GEAR_1080P * scale)
        x, y = saved if saved[0] >= 0 else (int(GEAR_SPOT_1080P[0] * scale), int(GEAR_SPOT_1080P[1] * scale))
        x, y = min(max(x, 0), client[2] - size), min(max(y, 0), client[3] - size)  # a smaller window must not lose it
        state = (client[0] + x, client[1] + y, size)
        if state != self.drawn:
            self.window.geometry(f"{size}x{size}+{state[0]}+{state[1]}")
            if not self.drawn or self.drawn[2] != size:
                self.draw(size, scale)
            self.window.deiconify()
            self.drawn = state
        if time.time() - self.raised > RAISE_SECONDS:  # the game coming to the front can bury it, unlike the redrawn bubble
            ctypes.windll.user32.SetWindowPos(self.handle, HWND_TOPMOST, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE)
            self.raised = time.time()

    def hide(self):
        if self.drawn:
            self.window.withdraw()
            self.drawn = None

    def draw(self, size, scale):
        canvas = self.canvas
        canvas.delete("all")
        ring = max(int(2 * scale), 2)
        canvas.create_oval(ring, ring, size - ring, size - ring, fill=MENU_FILL, outline=MENU_GOLD, width=ring, tags="ring")
        canvas.create_text(size / 2, size / 2, text="⚙", fill=MENU_GOLD, font=("Segoe UI Symbol", -int(size * 0.62)))

    def press(self, event):
        self.grab = (event.x_root, event.y_root, self.window.winfo_x(), self.window.winfo_y(), False)

    def drag(self, event):
        if not self.grab:
            return
        start_x, start_y, left, top, moved = self.grab
        dx, dy = event.x_root - start_x, event.y_root - start_y
        if moved or math.hypot(dx, dy) > GEAR_CLICK_SLOP:
            self.grab = (start_x, start_y, left, top, True)
            self.window.geometry(f"+{left + dx}+{top + dy}")

    def release(self, event):
        grab, self.grab = self.grab, None
        if not grab:
            return
        if not grab[4]:
            self.send("POST", "overlay/menu")
        elif self.client:
            self.placed = (self.window.winfo_x() - self.client[0], self.window.winfo_y() - self.client[1])
            self.drawn = None
            self.send("PUT", "settings", {"gearX": self.placed[0], "gearY": self.placed[1]})


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [("biSize", wintypes.DWORD), ("biWidth", ctypes.c_long), ("biHeight", ctypes.c_long), ("biPlanes", wintypes.WORD),
                ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD), ("biSizeImage", wintypes.DWORD),
                ("biXPelsPerMeter", ctypes.c_long), ("biYPelsPerMeter", ctypes.c_long), ("biClrUsed", wintypes.DWORD), ("biClrImportant", wintypes.DWORD)]


class BLENDFUNCTION(ctypes.Structure):
    _fields_ = [("BlendOp", ctypes.c_ubyte), ("BlendFlags", ctypes.c_ubyte), ("SourceConstantAlpha", ctypes.c_ubyte), ("AlphaFormat", ctypes.c_ubyte)]


WNDPROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)


class WNDCLASS(ctypes.Structure):
    _fields_ = [("style", wintypes.UINT), ("lpfnWndProc", WNDPROC), ("cbClsExtra", ctypes.c_int), ("cbWndExtra", ctypes.c_int),
                ("hInstance", wintypes.HINSTANCE), ("hIcon", wintypes.HICON), ("hCursor", wintypes.HANDLE), ("hbrBackground", wintypes.HBRUSH),
                ("lpszMenuName", wintypes.LPCWSTR), ("lpszClassName", wintypes.LPCWSTR)]


class LayeredWindow:
    """A click-through window shown from a numpy picture with its own alpha, in one call per frame.

    Tk moves items one by one, about 45 us each, too slow for a thousand icons at screen rate;
    here a frame costs 2 ms plus drawing. Tk's event loop also delivers this window's messages.
    """

    windows = {}  # handle: window; the one window class sends every message to its own window
    procedure = None

    @staticmethod
    def dispatch(window, message, wparam, lparam):
        owner = LayeredWindow.windows.get(window)
        if owner:
            return owner.handle_message(window, message, wparam, lparam)
        return ctypes.windll.user32.DefWindowProcW(window, message, wparam, lparam)

    def __init__(self):
        user32, kernel32 = ctypes.windll.user32, ctypes.windll.kernel32
        user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        user32.DefWindowProcW.restype = ctypes.c_ssize_t
        user32.CreateWindowExW.restype = wintypes.HWND
        user32.CreateWindowExW.argtypes = [wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD, ctypes.c_int, ctypes.c_int,
                                           ctypes.c_int, ctypes.c_int, wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID]
        user32.UpdateLayeredWindow.argtypes = [wintypes.HWND, wintypes.HDC, ctypes.c_void_p, ctypes.c_void_p, wintypes.HDC, ctypes.c_void_p,
                                               wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD]
        user32.GetDC.restype = wintypes.HDC
        user32.GetDC.argtypes = [wintypes.HWND]
        user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
        user32.SetWindowDisplayAffinity.argtypes = [wintypes.HWND, wintypes.DWORD]
        ctypes.windll.gdi32.CreateCompatibleDC.restype = wintypes.HDC
        ctypes.windll.gdi32.CreateCompatibleDC.argtypes = [wintypes.HDC]
        ctypes.windll.gdi32.CreateDIBSection.restype = ctypes.c_void_p
        ctypes.windll.gdi32.CreateDIBSection.argtypes = [wintypes.HDC, ctypes.c_void_p, wintypes.UINT, ctypes.c_void_p, wintypes.HANDLE, wintypes.DWORD]
        ctypes.windll.gdi32.SelectObject.argtypes = [wintypes.HDC, ctypes.c_void_p]
        ctypes.windll.gdi32.DeleteObject.argtypes = [ctypes.c_void_p]
        self.on_click = None  # (x, y, "left" or "right") in window pixels
        self.on_wheel = None  # (steps): positive away from the player
        self.wants_hand = lambda: True  # whether the cursor is on something clickable
        user32.LoadCursorW.restype = wintypes.HANDLE
        user32.LoadCursorW.argtypes = [wintypes.HINSTANCE, ctypes.c_void_p]
        user32.SetCursor.argtypes = [wintypes.HANDLE]
        self.hand = user32.LoadCursorW(None, ctypes.c_void_p(IDC_HAND))
        self.arrow = user32.LoadCursorW(None, ctypes.c_void_p(IDC_ARROW))
        user32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND] + [ctypes.c_int] * 4 + [wintypes.UINT]
        instance = kernel32.GetModuleHandleW(None)
        if LayeredWindow.procedure is None:
            LayeredWindow.procedure = WNDPROC(LayeredWindow.dispatch)
            user32.RegisterClassW(ctypes.byref(WNDCLASS(0, LayeredWindow.procedure, 0, 0, instance, None, None, None, None, "VelShinLayer")))
        # not WS_EX_TRANSPARENT: clicks pass through every see-through pixel and stop only on the icons
        style = WS_EX_LAYERED | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE | WS_EX_TOPMOST
        self.handle = user32.CreateWindowExW(style, "VelShinLayer", "VelShin", WS_POPUP, 0, 0, 1, 1, None, None, instance, None)
        LayeredWindow.windows[self.handle] = self
        user32.SetWindowDisplayAffinity(self.handle, WDA_EXCLUDEFROMCAPTURE)
        self.screen = user32.GetDC(None)
        self.memory = ctypes.windll.gdi32.CreateCompatibleDC(self.screen)
        self.bitmap = None
        self.frame = None
        self.shown = False

    def handle_message(self, window, message, wparam, lparam):
        if message == WM_MOUSEACTIVATE:
            return MA_NOACTIVATE  # the game keeps the focus
        if message == WM_SETCURSOR:
            ctypes.windll.user32.SetCursor(self.hand if self.wants_hand() else self.arrow)
            return 1
        if message == WM_MOUSEWHEEL and self.on_wheel:
            self.on_wheel(ctypes.c_short((wparam >> 16) & 0xFFFF).value / 120)
            return 0
        if message in (WM_LBUTTONDOWN, WM_RBUTTONDOWN) and self.on_click:
            x, y = ctypes.c_short(lparam & 0xFFFF).value, ctypes.c_short((lparam >> 16) & 0xFFFF).value
            self.on_click(x, y, "left" if message == WM_LBUTTONDOWN else "right")
            return 0
        return ctypes.windll.user32.DefWindowProcW(window, message, wparam, lparam)

    def canvas(self, width, height):
        """The picture to draw into, BGRA with alpha already multiplied in; cleared."""
        if self.frame is None or self.frame.shape[:2] != (height, width):
            header = BITMAPINFOHEADER(ctypes.sizeof(BITMAPINFOHEADER), width, -height, 1, 32, 0, 0, 0, 0, 0, 0)
            bits = ctypes.c_void_p()
            bitmap = ctypes.windll.gdi32.CreateDIBSection(self.memory, ctypes.byref(header), 0, ctypes.byref(bits), None, 0)
            ctypes.windll.gdi32.SelectObject(self.memory, bitmap)
            if self.bitmap:
                ctypes.windll.gdi32.DeleteObject(self.bitmap)
            self.bitmap = bitmap
            self.frame = np.ctypeslib.as_array(ctypes.cast(bits, ctypes.POINTER(ctypes.c_uint8)), (height, width, 4))
        self.frame[:] = 0
        return self.frame

    def present(self, left, top, alpha):
        height, width = self.frame.shape[:2]
        spot, size, origin = wintypes.POINT(left, top), wintypes.SIZE(width, height), wintypes.POINT(0, 0)
        blend = BLENDFUNCTION(0, 0, round(alpha * 255 / 100), 1)
        ctypes.windll.user32.UpdateLayeredWindow(self.handle, self.screen, ctypes.byref(spot), ctypes.byref(size), self.memory,
                                                 ctypes.byref(origin), 0, ctypes.byref(blend), ULW_ALPHA)
        if not self.shown:
            ctypes.windll.user32.ShowWindow(self.handle, SW_SHOWNOACTIVATE)
            self.shown = True

    def hide(self):
        if self.shown:
            ctypes.windll.user32.ShowWindow(self.handle, SW_HIDE)
            self.shown = False

    def raise_(self):
        raise_window(self.handle)

    def set_shared(self, shared):
        ctypes.windll.user32.SetWindowDisplayAffinity(self.handle, WDA_NONE if shared else WDA_EXCLUDEFROMCAPTURE)


class WheelGuard:
    """Keeps the wheel over an open panel away from the game; the hook itself runs in wheelguard.py, a process of its
    own, since Windows drops a hook that answers late and the drawing here holds Python for long stretches."""

    def __init__(self):
        self.area = None  # screen rectangle where the wheel is kept
        self.steps = 0.0  # wheel notches caught, away from the player positive; the drawing loop takes them
        self.process = None

    def start(self):
        import subprocess
        self.process = subprocess.Popen([sys.executable, str(Path(__file__).with_name("wheelguard.py"))], stdin=subprocess.PIPE,
                                        stdout=subprocess.PIPE, text=True, bufsize=1, creationflags=subprocess.CREATE_NO_WINDOW)
        threading.Thread(target=self.listen, args=(self.process,), daemon=True).start()

    def listen(self, process):
        for line in process.stdout:
            try:
                self.steps += float(line)
            except ValueError:
                pass

    def watch(self, area):
        """area: (left, top, right, bottom) on screen while a panel is open, None to let the wheel go again."""
        if area == self.area:
            return
        self.area = area
        if not area:
            self.steps = 0.0
        if area and (not self.process or self.process.poll() is not None):
            self.start()
        if self.process and self.process.poll() is None:
            try:
                self.process.stdin.write(" ".join(str(int(v)) for v in area) + "\n" if area else "-\n")
                self.process.stdin.flush()
            except OSError:
                self.process = None

    def take(self):
        steps, self.steps = self.steps, 0.0
        return steps


def raise_window(handle):
    """Back to the top of the always-on-top windows, without taking the focus."""
    ctypes.windll.user32.SetWindowPos(handle, HWND_TOPMOST, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE)


class PanelWindow:
    """Shows a picture from panels.py and turns clicks on it into its actions; the game keeps the focus.

    What the cursor is on is lit by brightening the finished picture, so moving the mouse never redraws it."""

    def __init__(self, on_action):
        self.on_action = on_action  # (action, "left" or "right")
        self.on_wheel = None
        self.layer = LayeredWindow()
        self.layer.on_click = self.click
        self.layer.on_wheel = lambda steps: self.on_wheel and self.on_wheel(steps)
        self.layer.wants_hand = lambda: self.hovered is not None
        self.picture = None  # premultiplied BGRA
        self.hits = []
        self.size = (0, 0)
        self.spot = None
        self.hovered = None
        self.shown_state = None
        self.raised = 0

    def set(self, image, hits):
        pixels = np.asarray(image, dtype=np.uint16)
        pixels[:, :, :3] = pixels[:, :, :3] * pixels[:, :, 3:] // 255
        self.picture = pixels[:, :, [2, 1, 0, 3]].astype(np.uint8)
        self.hits = hits
        self.size = image.size
        self.shown_state = None

    def hit_at(self, x, y):
        """The last drawn area wins, as it lies on top."""
        return next((hit for hit in reversed(self.hits) if hit[0] <= x < hit[2] and hit[1] <= y < hit[3]), None)

    def show(self, left, top):
        if self.picture is None:
            return
        self.spot = (left, top)
        point = wintypes.POINT()
        ctypes.windll.user32.GetCursorPos(ctypes.byref(point))
        self.hovered = self.hit_at(point.x - left, point.y - top)
        state = (left, top, self.hovered)
        if state == self.shown_state:
            return
        first = not self.layer.shown
        self.shown_state = state
        frame = self.layer.canvas(*self.size)
        frame[:] = self.picture
        if self.hovered and self.hovered[4][0] not in ("scroll", "set"):
            x0, y0, x1, y1 = self.hovered[:4]
            area = frame[y0:y1, x0:x1]
            lit = area[:, :, :3].astype(np.int16) + (area[:, :, 3:] > 0) * HOVER_LIGHT
            area[:, :, :3] = np.minimum(lit, area[:, :, 3:]).astype(np.uint8)  # premultiplied: color never above alpha
        self.layer.present(left, top, 100)
        if first or time.time() - self.raised > RAISE_SECONDS:
            self.layer.raise_()
            self.raised = time.time()

    def click(self, x, y, button):
        hit = self.hit_at(x, y)
        if hit:
            self.on_action(hit[4], button)
            self.shown_state = None

    def hide(self):
        self.layer.hide()
        self.hovered = None
        self.shown_state = None


def sprite_from(picture):
    """A badge or dot drawn on the key color, as BGRA with the key color see-through."""
    alpha = np.where(np.all(picture == hex_to_bgr(KEY_COLOR), axis=2), 0, 255).astype(np.uint8)
    return np.dstack([picture * (alpha[:, :, None] // 255), alpha])


def blit(frame, sprite, x, y):
    """Lays a sprite centred on (x, y) over the frame, cut at its edges."""
    height, width = frame.shape[:2]
    size_y, size_x = sprite.shape[:2]
    left, top = int(round(x)) - size_x // 2, int(round(y)) - size_y // 2
    cut_left, cut_top = max(-left, 0), max(-top, 0)
    cut_right, cut_bottom = max(left + size_x - width, 0), max(top + size_y - height, 0)
    if cut_left >= size_x or cut_top >= size_y or cut_right >= size_x or cut_bottom >= size_y:
        return
    piece = sprite[cut_top:size_y - cut_bottom, cut_left:size_x - cut_right]
    area = frame[top + cut_top:top + size_y - cut_bottom, left + cut_left:left + size_x - cut_right]
    np.copyto(area, piece, where=piece[:, :, 3:] > 0)


def stamp_many(frame, jobs):
    """Lays many sprites at once: jobs are (pixels from sprite_pixels, across, down). Later jobs land on top.
    Each pixel is written as one 32-bit number at a flat index, several times faster than four bytes at two."""
    height, width = frame.shape[:2]
    spots, colors = [], []
    for (sprite_rows, sprite_cols, sprite_colors), across, down in jobs:
        if not len(across):
            continue
        rows = np.round(down).astype(np.int64)[:, None] + sprite_rows
        cols = np.round(across).astype(np.int64)[:, None] + sprite_cols
        inside = (rows >= 0) & (rows < height) & (cols >= 0) & (cols < width)
        spots.append((rows * width + cols)[inside])
        colors.append(np.broadcast_to(sprite_colors, rows.shape)[inside])
    if spots:
        flat = frame.reshape(-1, 4).view(np.uint32).reshape(-1)
        flat[np.concatenate(spots)] = np.concatenate(colors)


def sprite_pixels(sprite):
    """The drawn pixels of a sprite around its middle: rows, cols, colors as 32-bit numbers."""
    rows, cols = np.nonzero(sprite[:, :, 3])
    return rows - sprite.shape[0] // 2, cols - sprite.shape[1] // 2, np.ascontiguousarray(sprite[rows, cols]).view(np.uint32).reshape(-1)


def under_sprite(cache, size):
    """A small dark disc with a gold down arrow: the pin lies underground, below the map the game shows."""
    key = ("under", size)
    if key not in cache:
        from PIL import ImageDraw
        side, big = max(int(size * 0.6), 11) | 1, 8  # drawn eight times larger, then shrunk smooth
        full = side * big
        picture = Image.new("RGBA", (full, full), (0, 0, 0, 0))
        draw = ImageDraw.Draw(picture)
        draw.ellipse((0, 0, full - 1, full - 1), fill=(232, 198, 124, 255))
        rim = full * 0.11
        draw.ellipse((rim, rim, full - 1 - rim, full - 1 - rim), fill=(20, 25, 37, 255))
        middle, line = full / 2, int(full * 0.11)
        draw.line((middle, full * 0.24, middle, full * 0.72), fill=(232, 198, 124, 255), width=line)
        draw.line((full * 0.3, full * 0.5, middle, full * 0.74, full * 0.7, full * 0.5), fill=(232, 198, 124, 255), width=line, joint="curve")
        pixels = np.asarray(picture.resize((side, side), Image.LANCZOS)).copy()
        pixels[:, :, 3] = np.where(pixels[:, :, 3] > 128, 255, 0)  # whole pixels only: copied straight onto the frame
        pixels[:, :, :3] = pixels[:, :, :3] * (pixels[:, :, 3:] // 255)
        cache[key] = pixels[:, :, [2, 1, 0, 3]].copy()
    return cache[key]


def stamp(frame, sprite, across, down):
    """Many copies of one small sprite at once, for the dots of a zoomed-out map."""
    height, width = frame.shape[:2]
    rows, cols = np.nonzero(sprite[:, :, 3])
    colors = sprite[rows, cols]
    rows = np.round(down).astype(int)[:, None] - sprite.shape[0] // 2 + rows
    cols = np.round(across).astype(int)[:, None] - sprite.shape[1] // 2 + cols
    inside = (rows >= 0) & (rows < height) & (cols >= 0) & (cols < width)
    frame[rows[inside], cols[inside]] = np.broadcast_to(colors, rows.shape + (4,))[inside]


class BigLayer:
    """Icons over the opened map (M), drawn again every screen frame at the predicted map spot.

    The map spot is predicted from how fast it moved, which hides the time from capture to screen.
    """

    def __init__(self, badges, on_pin):
        self.badges = badges
        self.on_pin = on_pin  # (pin, "left" or "right")
        self.layer = LayeredWindow()
        self.layer.on_click = self.click
        self.hits = None  # (across, down, pin index) of what was drawn
        self.covered = []  # (left, top, right, bottom) in window pixels: the filter panel
        self.cover = None  # share of the window width where a game panel starts
        self.sprites = {}
        self.view = None
        self.pins = None
        self.arrays = None  # the pins as arrays: x, y, label
        self.velocity = (0.0, 0.0, 0.0)  # map units per second across and down, zoom (log) per second
        self.drawn = None  # (x, y, s, what else the frame depends on)
        self.moved_at = 0.0  # capture time of the last capture that moved
        self.shared = False

    def update(self, view):
        """A new answer from the server: pins when they changed, and a new capture of the map."""
        if view["pins"] is not self.pins:
            self.pins = view["pins"]
            self.arrays = (np.array([p["x"] for p in self.pins], np.float64), np.array([p["y"] for p in self.pins], np.float64),
                           [p["label"] for p in self.pins], [p.get("done", False) for p in self.pins])
            self.under = np.array([bool(p.get("under")) for p in self.pins], bool)
            # which pin of a group shows: what is tracked first, the page filters' extras next, pins just marked found last
            self.rank = np.array([2 if p.get("done") else 1 if str(p["label"]) in self.badges.extra else 0 for p in self.pins], np.int64)
        old = self.view
        if old and view["captured"] != old["captured"]:
            elapsed = view["captured"] - old["captured"]
            if 0 < elapsed < BIG_VELOCITY_GAP and view["map"] == old["map"]:
                fresh = ((view["x"] - old["x"]) / elapsed, (view["y"] - old["y"]) / elapsed, math.log(view["s"] / old["s"]) / elapsed)
                stopped = math.hypot(fresh[0], fresh[1]) * elapsed / view["s"] < BIG_STOP_PIXELS and abs(fresh[2] * elapsed) < 0.002
                if stopped:
                    self.velocity = (0.0, 0.0, 0.0)
                else:
                    self.velocity = tuple(a * (1 - BIG_VELOCITY_WEIGHT) + b * BIG_VELOCITY_WEIGHT for a, b in zip(self.velocity, fresh))
                    self.moved_at = view["captured"]
            else:
                self.velocity = (0.0, 0.0, 0.0)
        self.view = view
        if view["share"] != self.shared:
            self.shared = view["share"]
            self.layer.set_shared(self.shared)

    def predicted(self, now):
        view = self.view
        ahead = min(max(now - view["captured"], 0) + BIG_LEAD_SECONDS, BIG_PREDICT_SECONDS)
        vx, vy, vz = self.velocity
        return view["x"] + vx * ahead, view["y"] + vy * ahead, view["s"] * math.exp(vz * ahead)

    def sprite(self, key, make):
        if key not in self.sprites:
            self.sprites[key] = make()
        return self.sprites[key]

    def group(self, indexes, across, down, size):
        """When the view is crowded, one pin per icon-sized cell, the most wanted; returns the pins and how many each stands for."""
        if len(indexes) <= BIG_GROUP_ABOVE:
            return indexes, np.ones(len(indexes), np.int64)
        cell = size * BIG_GROUP_CELL
        keys = (across[indexes] // cell).astype(np.int64) * 100000 + (down[indexes] // cell).astype(np.int64)
        order = np.lexsort((self.rank[indexes], keys))
        keys = keys[order]
        starts = np.flatnonzero(np.r_[True, keys[1:] != keys[:-1]])
        return indexes[order[starts]], np.diff(np.r_[starts, len(order)])

    def count(self, number, size):
        """A small chip with how many pins a grouped icon stands for."""
        text = str(number) if number < 10 else "9+"

        def make():
            from PIL import ImageDraw, ImageFont
            height = max(int(size * 0.55), 9)
            font = ImageFont.truetype(bubble.FONT_BOLD, int(height * 0.8))
            width = max(int(ImageDraw.Draw(Image.new("RGBA", (4, 4))).textlength(text, font=font)) + height // 2, height)
            chip = Image.new("RGBA", (width, height), (0, 0, 0, 0))
            draw = ImageDraw.Draw(chip)
            draw.rounded_rectangle((0, 0, width - 1, height - 1), height // 2, fill=(20, 25, 37, 255), outline=(232, 198, 124, 255))
            draw.text((width / 2, height / 2), text, font=font, fill=(244, 241, 233, 255), anchor="mm")
            pixels = np.asarray(chip).copy()
            pixels[:, :, 3] = np.where(pixels[:, :, 3] > 128, 255, 0)  # whole pixels only: copied straight onto the frame
            pixels[:, :, :3] = pixels[:, :, :3] * (pixels[:, :, 3:] // 255)
            return pixels[:, :, [2, 1, 0, 3]].copy()
        return self.sprite(("count", text, size), make)

    def pixels(self, sprite):
        key = ("pixels", id(sprite))
        if key not in self.sprites:
            self.sprites[key] = sprite_pixels(sprite)
        return self.sprites[key]

    def faded(self, sprite):
        """A pin marked found on this map: still there, so a second right click can take the mark back."""
        key = ("faded", id(sprite))
        if key not in self.sprites:
            self.sprites[key] = (sprite.astype(np.uint16) * 2 // 5).astype(np.uint8)
        return self.sprites[key]

    def click(self, x, y, button):
        if self.hits is None or not len(self.hits[2]):
            return
        across, down, indexes = self.hits
        nearest = int(np.argmin((across - x) ** 2 + (down - y) ** 2))
        reach = int(self.view["badge"] * self.view["scale"]) / 2 + HIT_SLACK_1080P * self.view["scale"]
        if math.hypot(across[nearest] - x, down[nearest] - y) <= reach:
            self.on_pin({**self.pins[indexes[nearest]], "map": self.view["map"]}, button)

    def badge(self, label, size):
        if (label, size) not in self.sprites:
            if not self.badges.get(label, size):  # asks for the download
                return None
            self.sprites[(label, size)] = sprite_from(cv2.imread(str(self.badges.path(label, size))))
        return self.sprites[(label, size)]

    def dot(self, color, size):
        def make():
            picture = np.full((size, size, 3), hex_to_bgr(KEY_COLOR), np.uint8)
            cv2.circle(picture, (size // 2, size // 2), size // 2, hex_to_bgr("#101318"), -1)
            cv2.circle(picture, (size // 2, size // 2), max(size // 2 - 1, 1), hex_to_bgr(color), -1)
            return sprite_from(picture)
        return self.sprite(("dot", color, size), make)

    def ring(self, size, width):
        def make():
            picture = np.full((size, size, 3), hex_to_bgr(KEY_COLOR), np.uint8)
            cv2.circle(picture, (size // 2, size // 2), size // 2 - width, hex_to_bgr(TARGET_COLOR), width)
            return sprite_from(picture)
        return self.sprite(("ring", size, width), make)

    def show(self, now):
        view = self.view
        if view.get("still", True) and now - self.moved_at < BIG_SETTLE_SECONDS:  # moving: no icons to lag behind the map
            self.layer.hide()
            self.hits = self.drawn = None
            return
        x, y, s = self.predicted(now)
        rest = (id(self.pins), view["badge"], view["alpha"], tuple(view["client"]), str(view["target"]), self.badges.ready, tuple(self.covered), self.cover)
        enough = BIG_STILL_PIXELS if any(self.velocity) else BIG_REST_PIXELS
        if self.drawn and self.drawn[3] == rest and max(abs(x - self.drawn[0]), abs(y - self.drawn[1])) / s < enough \
                and abs(s / self.drawn[2] - 1) < 0.0005:
            return
        self.drawn = (x, y, s, rest)
        left, top, width, height = view["client"]
        frame = self.layer.canvas(width, height)
        scale = view["scale"]
        pin_x, pin_y, labels, done = self.arrays
        across, down = width / 2 + (pin_x - x) / s, height / 2 + (pin_y - y) / s
        seen = (across >= 0) & (across < width) & (down >= 0) & (down < height)
        for panel_left, panel_top, panel_right, panel_bottom in BIGMAP_PANELS:  # the game's own buttons stay clear
            seen &= ~((across >= panel_left * width) & (across < panel_right * width) & (down >= panel_top * height) & (down < panel_bottom * height))
        if self.cover:
            seen &= across < self.cover * width
        for panel_left, panel_top, panel_right, panel_bottom in self.covered:
            seen &= ~((across >= panel_left) & (across < panel_right) & (down >= panel_top) & (down < panel_bottom))
        badge_size = int(view["badge"] * scale) | 1
        dot_size = int(BIG_DOT_1080P * 2 * scale) | 1
        shown, counts = self.group(np.flatnonzero(seen), across, down, badge_size)
        kinds = {}
        for index in shown[::-1]:  # the most wanted last, so on top
            kinds.setdefault((labels[index], done[index]), []).append(index)
        jobs = []
        for (label, faded), indexes in kinds.items():  # laid all at once: a full map stays fast
            sprite = self.badge(label, badge_size)
            if sprite is None:
                color = FOUND_COLOR if faded else COLORS.get(label, EXTRA_COLOR if str(label) in self.badges.extra else PUZZLE_COLOR)
                sprite = self.dot(color, dot_size)
            elif faded:
                sprite = self.faded(sprite)
            jobs.append((self.pixels(sprite), across[indexes], down[indexes]))
        offset = badge_size * 0.42
        below = shown[self.under[shown]]
        if len(below):  # underground: a down arrow in the lower left corner
            jobs.append((self.pixels(under_sprite(self.sprites, badge_size)), across[below] - offset, down[below] + offset))
        capped = np.minimum(counts, 10)  # 10 reads "9+"
        for number in np.unique(capped[capped > 1]):
            grouped = shown[capped == number]
            jobs.append((self.pixels(self.count(int(number), badge_size)), across[grouped] + offset, down[grouped] + offset))
        stamp_many(frame, jobs)
        self.hits = (across[shown], down[shown], shown)
        target = view["target"]
        if target:
            blit(frame, self.ring(int(DOT_1080P * 6 * scale) | 1, max(int(3 * scale), 2)),
                 width / 2 + (target["x"] - x) / s, height / 2 + (target["y"] - y) / s)
        self.layer.present(left, top, view["alpha"])

    def spot(self, x, y):
        """Window pixels of a map spot, as last drawn."""
        at_x, at_y, s, _ = self.drawn
        left, top, width, height = self.view["client"]
        return width / 2 + (x - at_x) / s, height / 2 + (y - at_y) / s

    def hide(self):
        self.layer.hide()
        self.hits = None
        self.drawn = self.view = None
        self.velocity = (0.0, 0.0, 0.0)


class FilterPanel:
    """A tab on the left of the opened map, beside the game's zoom bar; it unfolds the categories drawn over the map.

    A click on a category turns it on or off, its arrow unfolds the kinds inside; the wheel scrolls."""

    def __init__(self, badges, send):
        self.badges = badges
        self.send = send
        self.tab = PanelWindow(self.act)
        self.panel = PanelWindow(self.act)
        self.panel.on_wheel = lambda steps: self.act(("scroll", -3 if steps > 0 else 3), "left")
        self.guard = WheelGuard()
        self.groups = {}  # kind: label ids of the page filters (enemies, materials and the rest)
        for label, info in badges.labels.items():
            if label in badges.extra and info["kind"] in KIND_TITLES:
                self.groups.setdefault(info["kind"], []).append(int(label))
        for ids in self.groups.values():
            ids.sort(key=lambda label: badges.labels[str(label)]["name"])
        self.icons = {}
        self.open = False
        self.unfolded = set()
        self.scroll = 0
        self.filters = None
        self.drawn = None
        self.changed = 0

    def areas(self, client, scale):
        """Window pixels of the tab and the open panel, kept free of map icons."""
        _, _, width, height = client
        across, down = width * FILTER_BUTTON[0], height * FILTER_BUTTON[1]
        half_width, half_height = panels.TAB_SIZE[0] * scale / 2, panels.TAB_SIZE[1] * scale / 2
        tab = (across - half_width, down - half_height, across + half_width, down + half_height)
        left = max(width * PANEL_LEFT, tab[2]) + 8 * scale
        panel = (left, height * PANEL_TOP, left + panels.FILTER_WIDTH * scale, height * (PANEL_TOP + PANEL_HEIGHT))
        return [tab, panel] if self.open else [tab]

    def show(self, filters, client, scale):
        if self.filters is None or time.time() - self.changed > 1.0:  # a change sent a moment ago is not back from the server yet
            self.filters = dict(filters)
        areas = self.areas(client, scale)
        if self.open:
            panel = areas[1]
            self.guard.watch((client[0] + int(panel[0]), client[1] + int(panel[1]), client[0] + int(panel[2]), client[1] + int(panel[3])))
            steps = self.guard.take()
            if steps:
                self.scroll = max(self.scroll - round(steps * 3), 0)
        else:
            self.guard.watch(None)
        state = (json.dumps(self.filters, sort_keys=True), self.open, tuple(sorted(self.unfolded)), self.scroll, tuple(client), scale, self.badges.ready,
                 i18n.language())
        if state != self.drawn:
            self.drawn = state
            self.tab.set(*panels.render_tab(self.open, scale))
            if self.open:
                height = (areas[1][3] - areas[1][1]) / scale
                image, hits, self.scroll = panels.render_filters(self.lines(), height, self.scroll, scale, self.icon)
                self.panel.set(image, hits)
        margin = int(panels.MARGIN * scale)
        self.tab.show(client[0] + int(areas[0][0]) - margin, client[1] + int(areas[0][1]) - margin)
        if self.open:
            self.panel.show(client[0] + int(areas[1][0]) - margin, client[1] + int(areas[1][1]) - margin)
        else:
            self.panel.hide()
        return areas

    def hide(self):
        self.tab.hide()
        self.panel.hide()
        self.guard.watch(None)

    def icon(self, label, size):
        """The map badge of a label as a picture, or None until it is downloaded."""
        key = (label, size)
        if key not in self.icons:
            if not self.badges.get(label, size):  # asks for the download
                return None
            sprite = sprite_from(cv2.imread(str(self.badges.path(label, size))))
            self.icons[key] = Image.fromarray(sprite[:, :, [2, 1, 0, 3]].copy(), "RGBA")
        return self.icons[key]

    def kind_on(self, kind):
        if kind in TRACKED_SETTINGS:
            return self.filters[TRACKED_SETTINGS[kind]]
        return bool(set(self.groups[kind]) & set(self.filters["overlayExtra"]))

    def lines(self):
        """Rows for panels.render_filters: every kind, and the labels of the unfolded ones."""
        on = set(self.filters["overlayExtra"])
        rows = []
        for kind, title in KIND_TITLES.items():
            if kind not in TRACKED_SETTINGS and kind not in self.groups:
                continue
            ids = self.groups.get(kind, [])
            count = f"{len(on & set(ids))}/{len(ids)}" if ids else ""
            label = TRACKED_ICONS.get(kind, ids[0] if ids else None)
            fold = ("fold", kind) if ids else None
            rows.append((0, tr(title), self.kind_on(kind), kind in self.unfolded if ids else None, count, label, ("kind", kind), fold))
            if kind in self.unfolded:
                rows += [(1, self.badges.labels[str(id_)]["name"], id_ in on, None, "", id_, ("label", id_), None) for id_ in ids]
        return rows

    def act(self, action, button):
        kind = action[0]
        if kind == "tab":
            self.open = not self.open
        elif kind == "scroll":
            self.scroll = max(self.scroll + action[1], 0)
        elif kind == "fold":
            self.unfolded ^= {action[1]}
        elif kind == "kind" and action[1] in TRACKED_SETTINGS:
            key = TRACKED_SETTINGS[action[1]]
            self.filters[key] = not self.filters[key]
            self.send("PUT", "settings", {key: self.filters[key]})
            self.changed = time.time()
        elif kind in ("kind", "label"):
            extra = set(self.filters["overlayExtra"])
            ids = {action[1]} if kind == "label" else set(self.groups[action[1]])
            lit = action[1] in extra if kind == "label" else self.kind_on(action[1])
            self.filters["overlayExtra"] = sorted(extra - ids if lit else extra | ids)
            self.send("PUT", "settings", {"overlayExtra": self.filters["overlayExtra"]})
            self.changed = time.time()


class Overlay:
    def __init__(self, url):
        self.url = url
        self.api = url.rsplit("/api/", 1)[0] + "/api/"
        self.dragging = None
        self.requested_photos = set()
        self.failures = 0
        self.server = None
        self.latest = None
        self.closing = False
        self.smoother = Smoother()
        self.seen_capture = None
        self.drawn = None
        self.shared = False
        self.alpha = 100
        self.language = "tr"
        i18n.language = lambda: self.language
        self.root = tkinter.Tk()
        self.root.overrideredirect(True)
        self.root.attributes("-topmost", True)
        self.root.attributes("-transparentcolor", KEY_COLOR)
        self.root.geometry("1x1+-100+-100")
        self.canvas = tkinter.Canvas(self.root, bg=KEY_COLOR, highlightthickness=0, bd=0)
        self.canvas.pack(fill="both", expand=True)
        self.root.update_idletasks()
        self.handle = make_click_through(self.root)
        self.badges = BadgeLoader()
        self.bubble = bubble.Bubble(self.root)
        self.card = bubble.Bubble(self.root, bubble.render_card)
        self.menu = Menu(self.send)
        self.gear = Gear(self.root, self.send)
        self.big = BigLayer(self.badges, self.pin_clicked)
        self.filter_panel = FilterPanel(self.badges, self.send)
        self.photo_index = {}  # card id: which of its photos is shown
        self.card_shown = None  # (card id, photo count, scale, video id or None) of the card on screen
        self.video_placed = None  # (window, rect) the video player was last laid on
        self.card.window.bind("<ButtonPress-1>", self.card_clicked)
        self.card.window.bind("<ButtonPress-3>", lambda event: self.card_clicked(event, -1))
        self.seen_big = None
        self.big_pins = None  # (key, pins) of the opened map, kept by the fetch thread
        self.bubble.window.bind("<ButtonPress-1>", self.start_drag)
        self.bubble.window.bind("<B1-Motion>", self.drag)
        self.bubble.window.bind("<ButtonRelease-1>", self.end_drag)
        threading.Thread(target=self.fetch, daemon=True).start()
        self.root.after(RENDER_MS, self.tick)

    def dot(self, x, y, radius, color):
        self.canvas.create_oval(x - radius - 1, y - radius - 1, x + radius + 1, y + radius + 1, fill="#101318", outline="")
        self.canvas.create_oval(x - radius, y - radius, x + radius, y + radius, fill=color, outline="")

    def arrow(self, center, angle, rim, size):
        tip = (center + math.cos(angle) * rim, center + math.sin(angle) * rim)
        left = (tip[0] - math.cos(angle - 0.5) * size, tip[1] - math.sin(angle - 0.5) * size)
        right = (tip[0] - math.cos(angle + 0.5) * size, tip[1] - math.sin(angle + 0.5) * size)
        self.canvas.create_polygon(*tip, *left, *right, fill=TARGET_COLOR, outline="#101318")

    def under_mark(self, x, y, radius):
        """The underground mark of the opened map, drawn on the minimap canvas."""
        canvas, width = self.canvas, max(radius / 3.5, 1)
        canvas.create_oval(x - radius, y - radius, x + radius, y + radius, fill="#141925", outline=UNDER_COLOR, width=max(radius / 5, 1))
        arm = radius * 0.45
        canvas.create_line(x, y - arm * 1.2, x, y + arm * 1.1, fill=UNDER_COLOR, width=width)
        canvas.create_line(x - arm, y - arm * 0.4 + arm * 0.1, x, y + arm * 1.1, x + arm, y - arm * 0.4 + arm * 0.1, fill=UNDER_COLOR, width=width)

    def apply_alpha(self, alpha):
        if alpha != self.alpha:
            self.alpha = alpha
            self.root.attributes("-alpha", alpha / 100)

    def apply_share(self, shared):
        if shared != self.shared:
            self.shared = shared
            ctypes.windll.user32.SetWindowDisplayAffinity(self.handle, WDA_NONE if shared else WDA_EXCLUDEFROMCAPTURE)
            self.bubble.set_shared(shared)
            ctypes.windll.user32.SetWindowDisplayAffinity(self.gear.handle, WDA_NONE if shared else WDA_EXCLUDEFROMCAPTURE)
            self.card.set_shared(shared)

    def draw(self, view, here):
        region = view["region"]
        size = region["width"]
        scale = view["scale"]
        geometry = f"{size}x{region['height']}+{region['left']}+{region['top']}"
        if self.root.geometry() != geometry:
            self.root.geometry(geometry)
        self.canvas.delete("all")
        center = size / 2
        rim = VISIBLE_RADIUS_1080P * scale
        pixels = scale * view["zoom"] / UNITS_PER_PIXEL_1080P
        badge_size = int(view["badge"] * scale) | 1
        origin_x, origin_y = round(here[0] * pixels), round(here[1] * pixels)
        visible = []
        for pin in view["pins"]:
            # rounding once per pin and once for the player moves all icons as one block
            dx, dy = round(pin["x"] * pixels) - origin_x, round(pin["y"] * pixels) - origin_y
            if math.hypot(dx, dy) <= rim:
                visible.append((math.hypot(dx, dy), dx, dy, pin["label"], pin.get("under", False)))
        for _, dx, dy, label, below in sorted(visible, reverse=True):  # nearest on top
            image = self.badges.get(label, badge_size)
            if image:
                self.canvas.create_image(center + dx, center + dy, image=image)
            else:
                self.dot(center + dx, center + dy, DOT_1080P * scale, COLORS.get(label, PUZZLE_COLOR))
            if below:
                self.under_mark(center + dx - badge_size * 0.42, center + dy + badge_size * 0.42, max(badge_size * 0.28, 4.5))
        trail = view.get("trail")
        if trail:
            dx, dy = round(trail["x"] * pixels) - origin_x, round(trail["y"] * pixels) - origin_y
            length = math.hypot(dx, dy)
            reach = min(length - TRAIL_GAP_1080P * scale, rim - TRAIL_GAP_1080P * scale)
            step = TRAIL_STEP_1080P * scale
            for index in range(1, int(reach / step) + 1 if reach > 0 else 0):
                self.dot(center + dx * index * step / length, center + dy * index * step / length, 1.5 * scale, TARGET_COLOR)
        target = view.get("target")
        if target:
            dx, dy = round(target["x"] * pixels) - origin_x, round(target["y"] * pixels) - origin_y
            if math.hypot(dx, dy) <= rim:
                radius = DOT_1080P * 2 * scale
                self.canvas.create_oval(center + dx - radius, center + dy - radius, center + dx + radius,
                                        center + dy + radius, outline=TARGET_COLOR, width=max(int(2 * scale), 2))
            else:
                self.arrow(center, math.atan2(dy, dx), rim, 12 * scale)
        self.root.deiconify()

    def pin_clicked(self, pin, button):
        self.send("POST", "overlay/pin", {"id": pin["id"], "map": pin["map"], "x": pin["x"], "y": pin["y"], "label": pin["label"], "button": button})

    def card_content(self, card, scale):
        """What the card shows: one of the pin's photos, its words, and which photo of how many."""
        photos = card["photos"]
        index = self.photo_index.get(card["id"], 0) % len(photos) if photos else 0
        self.card_shown = (card["id"], len(photos), scale, photos[index].get("video") if photos else None)
        content = {"title": card["title"], "text": card["text"], "photo": None, "index": index, "count": len(photos)}
        if photos:
            content["photo"] = self.photo_path(photos[index]["url"])
            content["caption"] = photos[index]["note"]
            content["source"] = "YouTube" if photos[index].get("video") else "AppSample" if "appsample.com" in photos[index]["url"] else "HoYoLAB"
            content["video"] = bool(photos[index].get("video"))
            if len(photos) > 1:
                self.photo_path(photos[(index + 1) % len(photos)]["url"])  # the next one is ready before it is asked for
        content["note"] = tr("Fotoğraf yükleniyor…") if photos or card["loading"] else tr("Bu noktanın fotoğrafı yok")
        return content

    def card_clicked(self, event, step=1):
        """On the photo: its left third goes back, its right third forward, its middle plays a video (or goes forward);
        the cross or the words below close the card. A right click goes back."""
        if not self.card_shown:
            return
        card_id, count, scale, video = self.card_shown
        margin = bubble.MARGIN * scale
        across = (event.x - margin) / (bubble.CARD_WIDTH * scale)
        down = event.y - margin
        on_cross = event.x - margin > (bubble.CARD_WIDTH - bubble.CARD_CLOSE) * scale and down < bubble.CARD_CLOSE * scale
        if step == 1 and (down > bubble.CARD_PHOTO_HEIGHT * scale or on_cross):
            self.card_shown = None
            self.send("POST", "overlay/card/close")
            return self.card.hide()
        if step == 1 and video and 0.3 <= across <= 0.7:  # plays inside the card, over its photo
            return self.send("POST", "overlay/video", {"id": video, "rect": list(self.photo_rect(scale))})
        if count < 2:
            return
        if step == 1 and across < 0.3:
            step = -1
        self.photo_index[card_id] = (self.photo_index.get(card_id, 0) + step) % count

    def photo_rect(self, scale):
        """The card's photo on screen: (left, top, width, height)."""
        margin = round(bubble.MARGIN * scale)
        return (self.card.position[0] + margin, self.card.position[1] + margin,
                round(bubble.CARD_WIDTH * scale), round(bubble.CARD_PHOTO_HEIGHT * scale))

    def place_video(self, window):
        """Keeps the video player on the card's photo, above the card; it closes with the card."""
        if not window:
            self.video_placed = None
            return
        if not self.card.target or not self.card_shown:
            if self.video_placed != (window, None):  # asked once; the window leaves the answers a moment later
                self.video_placed = (window, None)
                self.send("POST", "overlay/video/close")
            return
        rect = self.photo_rect(self.card_shown[2])
        if (window, rect) != self.video_placed:
            self.video_placed = (window, rect)
            ctypes.windll.user32.SetWindowPos(wintypes.HWND(window), wintypes.HWND(HWND_TOPMOST), *rect, SWP_NOACTIVATE)
            hotkeys.clip_window(window, rect[2], rect[3])

    def show_big_card(self, big):
        """The card of a pin clicked on the opened map, beside that pin; its photos change with a click."""
        card = big and big.get("card")
        if not card or not self.big.drawn:
            self.card.set_clickable(False)
            return self.card.hide()
        scale = big["scale"]
        left, top, width, height = big["client"]
        content = self.card_content(card, scale)
        self.card.prepare(content, scale)
        x, y = self.big.spot(card["x"], card["y"])
        gap = CARD_GAP_1080P * scale
        card_width, card_height = self.card.size
        limit = min(width * PANEL_RIGHT, width * big["cover"] if big.get("cover") else width)
        spot_x = x + gap if x + gap + card_width <= limit else x - gap - card_width
        filters_end = max([area[2] for area in self.big.covered], default=0)
        if spot_x < filters_end:  # not under the open filters
            spot_x = x + gap
        spot_y = min(max(y - card_height / 2, 0), height - card_height)
        if not self.card.target:
            raise_window(self.card.handle)  # the map layer, shown later, would hide it
        self.card.set_clickable(True)  # the opened map has a cursor
        return self.card.show(content, (left + int(spot_x), top + int(spot_y)), scale)

    def send(self, method, path, body=None):
        data = json.dumps(body).encode("utf8") if body is not None else b""
        request = urllib.request.Request(self.api + path, data=data, method=method)
        threading.Thread(target=self.deliver, args=(request,), daemon=True).start()

    def deliver(self, request):
        try:
            urllib.request.urlopen(request, timeout=3).read()
        except OSError:
            pass

    def start_drag(self, event):
        self.dragging = (event.x_root - self.bubble.position[0], event.y_root - self.bubble.position[1])

    def drag(self, event):
        if self.dragging:
            self.bubble.position = (event.x_root - self.dragging[0], event.y_root - self.dragging[1])
            self.bubble.present()

    def end_drag(self, event):
        view = self.latest
        dragged, self.dragging = self.dragging, None
        if not dragged or not view or not view.get("show"):
            return
        left, top, _, _ = view["client"]
        x, y = self.bubble.position
        self.send("PUT", "settings", {"bubbleX": x - left, "bubbleY": y - top})

    def photo_path(self, url):
        """Downloads a photo once, away from the drawing loop."""
        name = PHOTO_DIR / (hashlib.md5(url.encode()).hexdigest() + ".jpg")
        if name.exists():
            if name not in self.requested_photos:  # once per run: marks it as recently shown
                self.requested_photos.add(name)
                os.utime(name)
            return str(name)
        if url not in self.requested_photos:
            self.requested_photos.add(url)
            threading.Thread(target=self.fetch_photo, args=(url, name), daemon=True).start()
        return None

    def fetch_photo(self, url, name):
        """Keeps a small JPEG: the originals are full screenshots or animations of several megabytes."""
        from PIL import Image

        PHOTO_DIR.mkdir(exist_ok=True)
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=20) as response:
                picture = Image.open(io.BytesIO(response.read()))
                picture.seek(0)  # an animation shows its first frame
                picture = picture.convert("RGB")
            picture.thumbnail((PHOTO_MAX, PHOTO_MAX), Image.LANCZOS)
            picture.save(name, "JPEG", quality=85, optimize=True)
        except (OSError, ValueError):
            return
        photos = sorted(PHOTO_DIR.glob("*.jpg"), key=lambda path: path.stat().st_mtime)
        for old in photos[:-PHOTO_LIMIT]:
            old.unlink(missing_ok=True)

    def show_card(self, view):
        card = view.get("card")
        alt = ctypes.windll.user32.GetAsyncKeyState(VK_MENU) & 0x8000  # with Alt's cursor its photos can be changed
        self.card.set_clickable(bool(card and alt))
        if not card:
            return self.card.hide()
        scale = view["scale"]
        left, top, _, _ = view["client"]
        content = self.card_content(card, scale)
        self.card.prepare(content, scale)
        box = (left + int(CARD_SPOT_1080P[0] * scale), top + int(CARD_SPOT_1080P[1] * scale), 0, 0)
        if self.bubble.target:
            box = (*self.bubble.position, *self.bubble.size)
        return self.card.show(content, card_spot(self.card.size, box, view["client"], view["region"], scale), scale)

    def show_bubble(self, view):
        alt = ctypes.windll.user32.GetAsyncKeyState(VK_MENU) & 0x8000  # Alt gives a cursor in the game, so the bubble can be dragged then
        self.bubble.set_clickable(bool(alt or self.dragging))
        if self.dragging:
            return None
        if not view.get("bubble"):
            return self.bubble.hide()
        scale = view["scale"]
        left, top, width, height = view["client"]
        if view["bubbleX"] >= 0:
            spot = (left + view["bubbleX"], top + view["bubbleY"])
        else:
            spot = (left + int(BUBBLE_SPOT_1080P[0] * scale), top + int(BUBBLE_SPOT_1080P[1] * scale))
        face = view.get("face") or bubble.PAIMON
        return self.bubble.show({**view["bubble"], "face": face, "faceReady": bubble.face_ready(face)}, spot, scale)

    def fetch(self):
        """Runs apart from drawing, so a slow request never delays a frame."""
        while not self.closing:
            url = f"{self.url}?pins={self.big_pins[0]}" if self.big_pins else self.url
            try:
                with urllib.request.urlopen(url, timeout=2) as response:
                    view = json.load(response)
                big = view.get("bigmap")
                if big and "pins" in big:
                    self.big_pins = (big["pinsKey"], big["pins"])
                elif big:  # unchanged: the same list, so nothing is drawn again
                    big["pins"] = self.big_pins[1]
                self.failures = 0
                self.server = self.server or view["server"]
                self.closing = view["server"] != self.server  # a restarted server opens its own overlay
                self.latest = view
            except OSError:
                self.failures += 1
                self.closing = self.failures >= MAX_FAILURES
                self.latest = {"show": False}
            time.sleep(BIG_POLL_SECONDS if self.latest.get("bigmap") else POLL_SECONDS)

    def tick(self):
        if self.closing:
            self.root.destroy()
            return
        view = self.latest
        big = view and view.get("bigmap")
        self.language = (big or view or {}).get("language") or self.language
        if big:
            if view is not self.seen_big:
                self.seen_big = view
                self.big.update(big)
            self.big.cover = big.get("cover")
            if big.get("cover"):  # a game panel is open on the right: the filters would lie over it
                self.filter_panel.hide()
                self.big.covered = []
            else:
                self.big.covered = self.filter_panel.show(big["filters"], big["client"], big["scale"])
            self.big.show(time.time())
        else:
            self.big.hide()
            self.filter_panel.hide()
        if view and view["show"]:
            self.apply_share(view.get("share", False))
            self.apply_alpha(view.get("alpha", 100))
            if view["captured"] != self.seen_capture:
                self.seen_capture = view["captured"]
                self.smoother.update(view["x"], view["y"], view["captured"], view["zoom"])
            here = self.smoother.at(time.time())
            pixels = view["scale"] * view["zoom"] / UNITS_PER_PIXEL_1080P
            state = (round(here[0] * pixels / MIN_REDRAW_PIXELS), round(here[1] * pixels / MIN_REDRAW_PIXELS), len(view["pins"]),
                     view.get("target"), view.get("trail"), view["badge"], self.badges.ready)
            if state != self.drawn:
                self.draw(view, here)
                self.drawn = state
            self.show_bubble(view)
            self.show_card(view)
            if view.get("menu"):
                self.menu.show({**view["settings"], "share": view.get("share", False), "route": view.get("route", False), "pick": view.get("pick"),
                                "keyNames": view.get("keyNames"), "faces": view.get("faces")}, view["client"], view["scale"])
                self.menu.poll_key()
            else:
                self.menu.hide()
            self.gear.show(view.get("gear", (-1, -1)), view["client"], view["scale"])
        else:
            self.gear.hide()
            self.bubble.hide()
            self.show_big_card(big)
            self.menu.hide()
            self.drawn = None
            self.seen_capture = None
            self.smoother = Smoother()
            self.root.withdraw()
        self.place_video((view or {}).get("video"))
        self.root.after(RENDER_MS, self.tick)

    def run(self):
        self.root.mainloop()


if __name__ == "__main__":
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
    Overlay(sys.argv[1]).run()
