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
import urllib.error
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
import paths
from i18n import say, tr
from tracker import BIGMAP_PANELS  # the game's own panels over the opened map, where no icon goes

POLL_SECONDS = 0.02
RENDER_MS = 16
MAX_FAILURES = 100
JUMP_UNITS = 40  # a bigger gap is a teleport, so the icons snap instead of gliding
# by minimap zoom: city zoom enlarges every error threefold, while quicker gains trail the minimap less
GAINS = {1: (0.42, 0.08), 3: (0.55, 0.12)}  # damped gains for ~55 Hz hybrid tracker: silky glide with zero bounce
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
PANEL_LEFT, PANEL_TOP, PANEL_HEIGHT = 0.21, 0.095, 0.76  # clean top-left-center zone, away from Genshin's zoom bar & underground stack
FILTER_BUTTON = (0.21, 0.036)  # top-left of the filter pill, right of the region name and clear of every Genshin map button
CARD_GAP_1080P = 22
HIT_SLACK_1080P = 4
MENU_FILL, MENU_LINE, MENU_TEXT, MENU_GOLD, MENU_SOFT = "#141925", "#2c3444", "#f4f1e9", "#e8c67c", "#c4cbd8"
PHOTO_DIR = paths.DATA_DIR / "photos"
PHOTO_MAX = 720  # pixels; twice the card width at 1080p, enough for a 4K screen
PHOTO_LIMIT = 200  # photos kept on disk, about 15 MB; the least recently shown go first
CARD_SPOT_1080P = (20, 340)
MAX_SPEED = 90  # map units per second
MAX_PREDICTION = 0.030  # seconds; short lookahead for ~55 Hz tracker eliminates stop-overshoot & bounce-back
STILL_UNITS = 1.2  # measurement noise; smaller changes while stopped are ignored
MIN_REDRAW_PIXELS = 0.25
BADGE_DIR = paths.DATA_DIR / "badges"
LABEL_FILE = paths.DATA_DIR / "map_2.json"
EXTRA_LABEL_FILE = paths.DATA_DIR / "extra_2.json"
KEY_COLOR = "#ff00fe"  # drawn pixels of this color are see-through
GWL_EXSTYLE = -20
WS_EX_LAYERED, WS_EX_TRANSPARENT = 0x00080000, 0x00000020
VK_MENU = 0x12
WS_EX_TOOLWINDOW, WS_EX_NOACTIVATE = 0x00000080, 0x08000000
WS_EX_TOPMOST, WS_POPUP = 0x00000008, 0x80000000
WM_SETCURSOR, WM_MOUSEACTIVATE, WM_LBUTTONDOWN, WM_RBUTTONDOWN = 0x20, 0x21, 0x201, 0x204
MA_ACTIVATE, MA_NOACTIVATE, IDC_HAND = 1, 3, 32649
WM_KEYDOWN, WM_MOUSEWHEEL, IDC_ARROW = 0x0100, 0x20A, 32512
VK_M = 0x4D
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


def is_cursor_warped(x, y, last_xy, client):
    """Detects Genshin snapping the cursor to the exact screen center when Alt is released or camera re-locks."""
    if not client or not last_xy:
        return False
    cx, cy = client[0] + client[2] / 2.0, client[1] + client[3] / 2.0
    near_center = abs(x - cx) <= 18 and abs(y - cy) <= 18
    big_jump = math.hypot(x - last_xy[0], y - last_xy[1]) > 80
    return near_center and big_jump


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
        t = min(max((zoom - 1.0) / 2.0, 0.0), 1.0)
        position_gain = GAINS[1][0] + (GAINS[3][0] - GAINS[1][0]) * t
        velocity_gain = GAINS[1][1] + (GAINS[3][1] - GAINS[1][1]) * t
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

    def __init__(self, send, api_base, root=None):
        self.send = send
        self.api_base = api_base
        self.root = root
        self.window = PanelWindow(self.act, focusable=False)
        self.window.layer.on_key = self.on_key
        self.window.layer.wants_focus = lambda: self.uid_editing
        self.settings = None
        self.page = "main"
        self.capturing = None  # the key setting waiting for a key press
        self.held = set()
        self.warning = ""
        self.face_page = 0
        self.faces = {}
        self.drawn = None
        # In-game Builds & Akasha state
        self.akasha_data = None
        self.akasha_char = 0
        self.uid_text = ""
        self.uid_editing = False
        self.akasha_status = ""
        self.akasha_busy = False
        self.akasha_rev = 0
        self.fast_scan = False
        self.opt_results = {}
        self.opt_busy = False

    def _restore_game_focus(self):
        user32 = ctypes.windll.user32
        user32.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
        user32.FindWindowW.restype = wintypes.HWND
        for title in ("Genshin Impact", "原神"):
            game = user32.FindWindowW(None, title)
            if game:
                focus_window(game)
                return

    def _read_clipboard(self):
        if not self.root:
            return ""
        try:
            return str(self.root.clipboard_get() or "")
        except Exception:
            return ""

    def fetch_akasha(self, uid, force=False):
        clean = "".join(ch for ch in str(uid or "") if ch.isdigit())
        if len(clean) < 9 or len(clean) > 10:
            self.akasha_status = tr("9-10 haneli geçerli bir Genshin UID gir.")
            self.akasha_rev += 1
            return
        if self.akasha_busy:
            return
        self.uid_text = clean
        self.akasha_busy = True
        self.akasha_status = tr("Enka & Akasha'dan çekiliyor…")
        self.akasha_rev += 1

        def work():
            try:
                url = f"{self.api_base}akasha?uid={clean}&force={1 if force else 0}"
                with urllib.request.urlopen(url, timeout=18) as resp:
                    body = json.load(resp)
                self.akasha_data = body
                self.akasha_char = 0
                if body.get("showcaseHidden"):
                    self.akasha_status = tr("Vitrin kapalı (oyunda Detayları Göster aç).")
                else:
                    self.akasha_status = ""
            except urllib.error.HTTPError as err:
                try:
                    msg = json.loads(err.read().decode("utf8", errors="ignore")).get("error") or str(err)
                except Exception:
                    msg = str(err)
                self.akasha_status = msg
            except OSError as err:
                self.akasha_status = str(err)
            finally:
                self.akasha_busy = False
                self.akasha_rev += 1

        threading.Thread(target=work, daemon=True).start()

    def run_optimize(self):
        chars = (self.akasha_data or {}).get("characters") or []
        if not chars or self.opt_busy:
            return
        ch = chars[max(0, min(self.akasha_char, len(chars) - 1))]
        cid = ch.get("id")
        uid = (self.akasha_data.get("player") or {}).get("uid") or self.uid_text
        self.opt_busy = True
        self.akasha_rev += 1

        def work():
            try:
                payload = json.dumps({"uid": uid, "characterId": cid, "setMode": "any", "minEr": 100, "allowEquipped": True, "buffs": []}).encode("utf8")
                req = urllib.request.Request(f"{self.api_base}optimize", data=payload, method="POST", headers={"Content-Type": "application/json"})
                with urllib.request.urlopen(req, timeout=20) as resp:
                    self.opt_results[cid] = json.load(resp)
            except Exception as err:
                self.opt_results[cid] = {"error": str(err)}
            finally:
                self.opt_busy = False
                self.akasha_rev += 1

        threading.Thread(target=work, daemon=True).start()

    def _set_uid_focus(self, editing):
        self.uid_editing = bool(editing)
        user32 = ctypes.windll.user32
        user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
        user32.SetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_long]
        hwnd = self.window.layer.handle
        style = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
        if self.uid_editing:
            user32.SetWindowLongW(hwnd, GWL_EXSTYLE, style & ~WS_EX_NOACTIVATE)
            focus_window(hwnd)
        else:
            user32.SetWindowLongW(hwnd, GWL_EXSTYLE, style | WS_EX_NOACTIVATE)
            self._restore_game_focus()

    def on_key(self, vk):
        if not self.uid_editing:
            return
        if vk == VK_ESCAPE:
            self._set_uid_focus(False)
        elif vk == 0x0D:  # Enter
            self._set_uid_focus(False)
            self.fetch_akasha(self.uid_text, force=False)
        elif vk == 0x08:  # Backspace
            self.uid_text = self.uid_text[:-1]
        elif vk == 0x56 and (ctypes.windll.user32.GetAsyncKeyState(0x11) & 0x8000):  # Ctrl+V
            digits = "".join(ch for ch in self._read_clipboard() if ch.isdigit())[:10]
            if digits:
                self.uid_text = digits
        elif 0x30 <= vk <= 0x39 and len(self.uid_text) < 10:
            self.uid_text += chr(vk)
        elif 0x60 <= vk <= 0x69 and len(self.uid_text) < 10:
            self.uid_text += chr(vk - 0x30)
        self.akasha_rev += 1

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
        if not self.uid_text and not self.uid_editing and self.settings.get("akashaUid"):
            self.uid_text = str(self.settings["akashaUid"])
        chars = (self.akasha_data or {}).get("characters") or []
        cur_cid = chars[max(0, min(self.akasha_char, len(chars) - 1))].get("id") if chars else None
        opt_res = self.opt_results.get(cur_cid)
        state = (json.dumps(self.settings, sort_keys=True, default=str), self.page, self.capturing, self.warning, self.face_page, scale,
                 bubble.faces_ready[0], self.uid_text, self.uid_editing, self.akasha_char, self.akasha_status, self.akasha_rev, self.fast_scan, self.opt_busy)
        if state != self.drawn:
            self.drawn = state
            if self.page == "keys":
                image, hits = panels.render_keys(self.settings, KEY_ROWS, self.capturing, self.warning, scale)
            elif self.page == "faces":
                (image, hits), self.face_page = panels.render_faces(self.settings, self.face_page, self.face, scale)
            elif self.page == "builds":
                image, hits = panels.render_builds(self.settings, self.akasha_data, self.akasha_char, self.uid_text,
                                                   self.uid_editing, self.akasha_status, scale,
                                                   fast_scan=self.fast_scan, opt_result=opt_res, opt_busy=self.opt_busy)
            else:
                image, hits = panels.render_menu(self.settings, scale, self.face)
            self.window.set(image, hits)
        width, height = self.window.size
        self.window.show(client[0] + (client[2] - width) // 2, client[1] + (client[3] - height) // 2)

    def hide(self):
        if self.uid_editing:
            self._set_uid_focus(False)
        self.window.hide()
        self.page, self.capturing, self.warning = "main", None, ""

    def act(self, action, button):
        """Left click does what the spot says; right click steps a choice back or cancels a key."""
        kind = action[0]
        if button == "right":
            if self.capturing:
                self.capturing = None
            elif self.uid_editing:
                self._set_uid_focus(False)
            elif kind == "pick":
                self.send("POST", "route/pick", {"field": action[1], "step": -action[2]})
            return
        self.warning = ""
        if self.uid_editing and kind != "uid_edit":
            self._set_uid_focus(False)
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
        elif kind == "builds":
            self.page = "builds"
            self.drawn = None
            saved_uid = self.uid_text or str(self.settings.get("akashaUid") or "")
            if saved_uid and not self.akasha_data:
                self.fetch_akasha(saved_uid, force=False)
        elif kind == "uid_edit":
            self._set_uid_focus(True)
            self.akasha_rev += 1
        elif kind == "uid_paste":
            digits = "".join(ch for ch in self._read_clipboard() if ch.isdigit())[:10]
            if digits:
                self.uid_text = digits
                self.fetch_akasha(digits, force=False)
            else:
                self.akasha_status = tr("Panoda geçerli UID bulunamadı.")
                self.akasha_rev += 1
        elif kind == "uid_fetch":
            self.fetch_akasha(self.uid_text, force=False)
        elif kind == "uid_refresh":
            self.fetch_akasha(self.uid_text, force=True)
        elif kind == "fast_scan":
            self.fast_scan = not self.fast_scan
            self.send("POST", "inventory/fastscan", {"active": self.fast_scan})
            if self.fast_scan:
                # Immediately close the center menu so the Bag (B) is 100% unobstructed; top-center pill handles Stop!
                self.send("POST", "overlay/menu", {"open": False})
                self.hide()
            else:
                self.akasha_status = tr("Çanta kaydı durduruldu.")
                self.akasha_rev += 1
        elif kind == "run_opt":
            self.run_optimize()
        elif kind == "char_pick":
            self.akasha_char = int(action[1])
        elif kind == "char_step":
            total = len((self.akasha_data or {}).get("characters") or [])
            if total:
                self.akasha_char = max(0, min(self.akasha_char + int(action[1]), total - 1))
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
        self.grab = (event.x_root, event.y_root, self.window.winfo_x(), self.window.winfo_y(), False, event.x_root, event.y_root)

    def drag(self, event):
        if not self.grab:
            return
        if not (ctypes.windll.user32.GetAsyncKeyState(VK_MENU) & 0x8000):
            return self.release(event)  # Alt released before mouse up: finish at last valid spot before game warps cursor
        start_x, start_y, left, top, moved, last_x, last_y = self.grab
        if is_cursor_warped(event.x_root, event.y_root, (last_x, last_y), self.client):
            return
        dx, dy = event.x_root - start_x, event.y_root - start_y
        if moved or math.hypot(dx, dy) > GEAR_CLICK_SLOP:
            nx, ny = left + dx, top + dy
            if self.client:
                size = self.window.winfo_width()
                nx = min(max(nx, self.client[0]), self.client[0] + self.client[2] - size)
                ny = min(max(ny, self.client[1]), self.client[1] + self.client[3] - size)
            self.grab = (start_x, start_y, left, top, True, event.x_root, event.y_root)
            self.window.geometry(f"+{int(nx)}+{int(ny)}")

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
            try:
                return owner.handle_message(window, message, wparam, lparam)
            except Exception:
                import traceback
                try:
                    (paths.DATA_DIR / "overlay_error.log").write_text(traceback.format_exc(), encoding="utf8")
                except OSError:
                    pass
        return ctypes.windll.user32.DefWindowProcW(window, message, wparam, lparam)

    def __init__(self, click_through=False, focusable=False):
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
        self.focusable = focusable
        self.wants_focus = lambda: self.focusable
        self.on_click = None  # (x, y, "left" or "right") in window pixels
        self.on_wheel = None  # (steps): positive away from the player
        self.on_key = None  # (vk_code) when focusable=True
        self.wants_hand = lambda: True  # whether the cursor is on something clickable
        user32.LoadCursorW.restype = wintypes.HANDLE
        user32.LoadCursorW.argtypes = [wintypes.HINSTANCE, ctypes.c_void_p]
        user32.SetCursor.argtypes = [wintypes.HANDLE]
        self.hand = user32.LoadCursorW(None, ctypes.c_void_p(IDC_HAND))
        self.arrow = user32.LoadCursorW(None, ctypes.c_void_p(IDC_ARROW))
        user32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND] + [ctypes.c_int] * 4 + [wintypes.UINT]
        kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
        kernel32.GetModuleHandleW.restype = wintypes.HMODULE
        user32.RegisterClassW.argtypes = [ctypes.POINTER(WNDCLASS)]
        user32.RegisterClassW.restype = wintypes.ATOM
        instance = kernel32.GetModuleHandleW(None)
        if LayeredWindow.procedure is None:
            LayeredWindow.procedure = WNDPROC(LayeredWindow.dispatch)
            user32.RegisterClassW(ctypes.byref(WNDCLASS(0, LayeredWindow.procedure, 0, 0, instance, None, None, None, None, "VelshinLayer")))
        # not WS_EX_TRANSPARENT by default: clicks pass through every see-through pixel and stop only on the icons
        style = WS_EX_LAYERED | WS_EX_TOOLWINDOW | WS_EX_TOPMOST
        if not focusable:
            style |= WS_EX_NOACTIVATE
        if click_through:
            style |= WS_EX_TRANSPARENT
        self.handle = user32.CreateWindowExW(style, "VelshinLayer", "Velshin", WS_POPUP, 0, 0, 1, 1, None, None, instance, None)
        LayeredWindow.windows[self.handle] = self
        user32.SetWindowDisplayAffinity(self.handle, WDA_EXCLUDEFROMCAPTURE)
        self.screen = user32.GetDC(None)
        self.memory = ctypes.windll.gdi32.CreateCompatibleDC(self.screen)
        self.bitmap = None
        self.frame = None
        self.shown = False

    def handle_message(self, window, message, wparam, lparam):
        if message == WM_MOUSEACTIVATE:
            return MA_ACTIVATE if self.wants_focus() else MA_NOACTIVATE
        if message == WM_SETCURSOR:
            ctypes.windll.user32.SetCursor(self.hand if self.wants_hand() else self.arrow)
            return 1
        if message == WM_KEYDOWN and self.on_key:
            self.on_key(int(wparam))
            return 0
        if message == WM_MOUSEWHEEL and self.on_wheel:
            self.on_wheel(ctypes.c_short((wparam >> 16) & 0xFFFF).value / 120.0)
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
    """Keeps mouse wheel AND clicks over open overlay filter panels away from the game; the hook itself runs in
    wheelguard.py, a process of its own, since Windows drops a hook that answers late."""

    def __init__(self):
        self.areas = None  # tuple of (left, top, right, bottom) screen rectangles
        self.events = []  # ("W", steps) or ("L"/"R", sx, sy) caught while over watched rects
        self.process = None

    def start(self):
        import subprocess
        self.process = subprocess.Popen(paths.spawn_command("wheelguard"), stdin=subprocess.PIPE,
                                        stdout=subprocess.PIPE, text=True, bufsize=1, creationflags=subprocess.CREATE_NO_WINDOW)
        threading.Thread(target=self.listen, args=(self.process,), daemon=True).start()

    def listen(self, process):
        for line in process.stdout:
            parts = line.split()
            if not parts:
                continue
            try:
                if parts[0] == "W" and len(parts) == 2:
                    self.events.append(("W", float(parts[1])))
                elif parts[0] in ("L", "R") and len(parts) == 3:
                    self.events.append((parts[0], int(parts[1]), int(parts[2])))
            except ValueError:
                pass

    def watch(self, areas):
        """areas: list of (left, top, right, bottom) on screen, or None/empty to stop intercepting."""
        key = tuple(tuple(int(v) for v in rect) for rect in areas) if areas else None
        if key == self.areas:
            return
        self.areas = key
        if not key:
            self.events.clear()
        if key and (not self.process or self.process.poll() is not None):
            self.start()
        if self.process and self.process.poll() is None:
            try:
                payload = ";".join(" ".join(str(v) for v in rect) for rect in key) + "\n" if key else "-\n"
                self.process.stdin.write(payload)
                self.process.stdin.flush()
            except OSError:
                self.process = None

    def take_events(self):
        out, self.events = self.events, []
        return out


def raise_window(handle):
    """Back to the top of the always-on-top windows, without taking the focus."""
    ctypes.windll.user32.SetWindowPos(handle, HWND_TOPMOST, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE)


def focus_window(handle):
    """Moves foreground focus cleanly between the open FilterPanel and Genshin so Raw Input wheel never zooms the map."""
    if not handle:
        return False
    user32, kernel32 = ctypes.windll.user32, ctypes.windll.kernel32
    user32.GetForegroundWindow.restype = wintypes.HWND
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    user32.GetWindowThreadProcessId.restype = wintypes.DWORD
    user32.AttachThreadInput.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.BOOL]
    user32.SetForegroundWindow.argtypes = [wintypes.HWND]
    user32.IsWindow.argtypes = [wintypes.HWND]
    if not user32.IsWindow(handle):
        return False
    fg = user32.GetForegroundWindow()
    if fg == handle:
        return True
    fg_tid = user32.GetWindowThreadProcessId(fg, None) if fg else 0
    my_tid = kernel32.GetCurrentThreadId()
    attached = bool(fg_tid and fg_tid != my_tid and user32.AttachThreadInput(fg_tid, my_tid, True))
    try:
        user32.SetForegroundWindow(handle)
    finally:
        if attached:
            user32.AttachThreadInput(fg_tid, my_tid, False)
    return user32.GetForegroundWindow() == handle


def find_game_hwnd():
    user32 = ctypes.windll.user32
    user32.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
    user32.FindWindowW.restype = wintypes.HWND
    for title in ("Genshin Impact", "原神"):
        hwnd = user32.FindWindowW(None, title)
        if hwnd:
            return hwnd
    return None


class PanelWindow:
    """Shows a picture from panels.py and turns clicks on it into its actions; optionally focusable for Raw Input isolation."""

    def __init__(self, on_action, focusable=False):
        self.on_action = on_action  # (action, "left" or "right")
        self.on_wheel = None
        self.layer = LayeredWindow(focusable=focusable)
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
        self.raised = 0.0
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
            if now - self.raised > RAISE_SECONDS:
                self.layer.raise_()
                self.raised = now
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
        badge_size = int(view["badge"] * scale) | 1
        dot_size = int(BIG_DOT_1080P * 2 * scale) | 1
        pad = badge_size // 2 + 4
        for panel_left, panel_top, panel_right, panel_bottom in self.covered:
            seen &= ~((across >= panel_left - pad) & (across < panel_right + pad) & (down >= panel_top - pad) & (down < panel_bottom + pad))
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
        if now - self.raised > RAISE_SECONDS:
            self.layer.raise_()
            self.raised = now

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
        self.tab = PanelWindow(self.act, focusable=True)
        self.panel = PanelWindow(self.act, focusable=True)
        self.panel.on_wheel = self.on_wheel
        self.tab.layer.on_key = self.on_key
        self.panel.layer.on_key = self.on_key
        self.guard = WheelGuard()
        self.game_hwnd = None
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
        self.wheel_acc = 0.0
        self.filters = None
        self.drawn = None
        self.changed = 0

    def on_wheel(self, steps):
        if not self.open:
            return
        self.wheel_acc += steps * 3.0
        delta = int(self.wheel_acc)
        if delta:
            self.wheel_acc -= delta
            self.scroll = max(self.scroll - delta, 0)

    def on_key(self, vk):
        if vk in (VK_ESCAPE, VK_M):
            self.open = False
            self.restore_game_focus()

    def restore_game_focus(self):
        user32 = ctypes.windll.user32
        user32.GetForegroundWindow.restype = wintypes.HWND
        fg = user32.GetForegroundWindow()
        if fg in (self.tab.layer.handle, self.panel.layer.handle):
            target = self.game_hwnd or find_game_hwnd()
            if target:
                focus_window(target)

    def areas(self, client, scale):
        """Window pixels of the top filter pill and the open panel, kept free of map icons and Genshin clicks."""
        _, _, width, height = client
        tab_left, tab_top = width * FILTER_BUTTON[0], height * FILTER_BUTTON[1]
        tab = (tab_left, tab_top, tab_left + panels.TAB_SIZE[0] * scale, tab_top + panels.TAB_SIZE[1] * scale)
        panel_top = max(height * PANEL_TOP, tab[3] + 8 * scale)
        panel = (tab_left, panel_top, tab_left + panels.FILTER_WIDTH * scale, min(panel_top + height * PANEL_HEIGHT, height * 0.92))
        return [tab, panel] if self.open else [tab]

    def show(self, filters, client, scale):
        if self.filters is None or time.time() - self.changed > 1.0:  # a change sent a moment ago is not back from the server yet
            self.filters = dict(filters)
        self.game_hwnd = find_game_hwnd() or self.game_hwnd
        areas = self.areas(client, scale)
        margin = int(round(panels.MARGIN * scale * panels.SUPERSAMPLE)) // panels.SUPERSAMPLE
        screen_rects = [(client[0] + int(a[0]), client[1] + int(a[1]), client[0] + int(a[2]), client[1] + int(a[3])) for a in areas]
        # Hover-focus isolation: while the filter dropdown is open and the cursor is over it, our panel takes
        # foreground focus so Genshin stops receiving Raw Input mouse wheel (zero map zoom!) and gets focus back
        # the instant the cursor leaves the panel or the panel closes.
        pt = wintypes.POINT()
        ctypes.windll.user32.GetCursorPos(ctypes.byref(pt))
        panel_focused = False
        if self.open and len(screen_rects) > 1:
            t, p = screen_rects[0], screen_rects[1]
            over_tab = t[0] <= pt.x < t[2] and t[1] <= pt.y < t[3]
            over_bridge = t[0] <= pt.x < max(t[2], p[2]) and t[3] <= pt.y < p[1]
            over_panel = p[0] <= pt.x < p[2] and p[1] <= pt.y < p[3]
            if over_tab or over_bridge or over_panel:
                if self.panel.layer.shown:
                    panel_focused = focus_window(self.panel.layer.handle)
            else:
                self.restore_game_focus()
        else:
            self.restore_game_focus()
        # Only run low-level wheelguard fallback if open panel failed to claim foreground focus
        self.guard.watch(screen_rects if (self.open and not panel_focused) else None)
        changed_open = False
        for ev in self.guard.take_events():
            if ev[0] == "W" and self.open:
                self.on_wheel(ev[1])
            elif ev[0] in ("L", "R"):
                button = "left" if ev[0] == "L" else "right"
                sx, sy = ev[1], ev[2]
                was_open = self.open
                tab_x, tab_y = client[0] + int(areas[0][0]) - margin, client[1] + int(areas[0][1]) - margin
                if screen_rects[0][0] <= sx < screen_rects[0][2] and screen_rects[0][1] <= sy < screen_rects[0][3]:
                    self.tab.click(sx - tab_x, sy - tab_y, button)
                elif self.open and len(screen_rects) > 1 and screen_rects[1][0] <= sx < screen_rects[1][2] and screen_rects[1][1] <= sy < screen_rects[1][3]:
                    pan_x, pan_y = client[0] + int(areas[1][0]) - margin, client[1] + int(areas[1][1]) - margin
                    self.panel.click(sx - pan_x, sy - pan_y, button)
                if self.open != was_open:
                    changed_open = True
                    areas = self.areas(client, scale)
                    screen_rects = [(client[0] + int(a[0]), client[1] + int(a[1]), client[0] + int(a[2]), client[1] + int(a[3])) for a in areas]
        if changed_open:
            self.guard.watch(screen_rects if (self.open and not panel_focused) else None)
        state = (json.dumps(self.filters, sort_keys=True), self.open, tuple(sorted(self.unfolded)), self.scroll, tuple(client), scale, self.badges.ready,
                 i18n.language())
        if state != self.drawn:
            self.drawn = state
            self.tab.set(*panels.render_tab(self.open, scale))
            if self.open:
                height = (areas[1][3] - areas[1][1]) / scale
                image, hits, self.scroll = panels.render_filters(
                    self.lines(), height, self.scroll, scale, self.icon, bool(self.filters.get("overlayExtra")))
                self.panel.set(image, hits)
        self.tab.show(client[0] + int(areas[0][0]) - margin, client[1] + int(areas[0][1]) - margin)
        if self.open:
            self.panel.show(client[0] + int(areas[1][0]) - margin, client[1] + int(areas[1][1]) - margin)
            if not panel_focused:
                t, p = screen_rects[0], screen_rects[1]
                if (t[0] <= pt.x < t[2] and t[1] <= pt.y < t[3]) or (p[0] <= pt.x < p[2] and p[1] <= pt.y < p[3]):
                    focus_window(self.panel.layer.handle)
        else:
            self.panel.hide()
            self.restore_game_focus()
        return areas

    def hide(self):
        self.open = False
        self.wheel_acc = 0.0
        self.restore_game_focus()
        self.tab.hide()
        self.panel.hide()
        self.guard.watch(None)

    def raise_above(self):
        """Keeps the filter pill and open dropdown strictly above BigLayer's map icons."""
        now = time.time()
        if self.tab.layer.shown:
            self.tab.layer.raise_()
            self.tab.raised = now
        if self.open and self.panel.layer.shown:
            self.panel.layer.raise_()
            self.panel.raised = now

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
        elif kind == "scroll_to":
            self.scroll = max(int(action[1]), 0)
        elif kind == "fold":
            self.unfolded ^= {action[1]}
        elif kind == "kind" and action[1] in TRACKED_SETTINGS:
            key = TRACKED_SETTINGS[action[1]]
            self.filters[key] = not self.filters[key]
            self.send("PUT", "settings", {key: self.filters[key]})
            self.changed = time.time()
        elif kind == "clear_extra":
            self.filters["overlayExtra"] = []
            self.send("PUT", "settings", {"overlayExtra": []})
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
        self.language = "en"
        i18n.language = lambda: self.language
        self.root = tkinter.Tk()
        self.root.overrideredirect(True)
        self.root.geometry("1x1+-100+-100")
        self.root.withdraw()
        self.minimap = LayeredWindow(click_through=True)
        self.clip_masks = {}  # (size, rim): float32 (size, size, 1) circular feather mask
        self.minimap_raised = 0
        self.badges = BadgeLoader()
        self.bubble = bubble.Bubble(self.root)
        self.card = bubble.Bubble(self.root, bubble.render_card)
        self.menu = Menu(self.send, self.api, self.root)
        self.gear = Gear(self.root, self.send)
        self.big = BigLayer(self.badges, self.pin_clicked)
        self.filter_panel = FilterPanel(self.badges, self.send)
        self.artifact_layer = LayeredWindow(click_through=True)
        self.artifact_drawn = None
        self.fast_pill = PanelWindow(self.fast_pill_act, focusable=False)
        self.fast_pill_drawn = None
        self.photo_index = {}  # card id: which of its photos is shown
        self.card_shown = None  # (card id, photo count, scale, video id or None) of the card on screen
        self.big_card_rect = None  # window-relative (x0, y0, x1, y1) of open big-map card so pins never overlap it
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

    def clip_mask(self, size, rim):
        """Circular feather mask: pins fade out cleanly before reaching the minimap's glowing/translucent rim."""
        key = (size, round(rim, 1))
        if key not in self.clip_masks:
            yy, xx = np.ogrid[:size, :size]
            center = size / 2.0
            dist = np.hypot(xx - center, yy - center)
            inner, outer = rim * 0.84, rim * 0.96
            alpha = np.clip((outer - dist) / max(outer - inner, 1.0), 0.0, 1.0).astype(np.float32)
            self.clip_masks[key] = alpha[:, :, None]
        return self.clip_masks[key]

    def draw_arrow(self, frame, center, angle, rim, size):
        """Draws a crisp gold edge pointer outside the circular clip so off-minimap targets stay visible."""
        tip = (int(round(center + math.cos(angle) * rim)), int(round(center + math.sin(angle) * rim)))
        left = (int(round(tip[0] - math.cos(angle - 0.5) * size)), int(round(tip[1] - math.sin(angle - 0.5) * size)))
        right = (int(round(tip[0] - math.cos(angle + 0.5) * size)), int(round(tip[1] - math.sin(angle + 0.5) * size)))
        poly = np.array([tip, left, right], np.int32)
        cv2.fillPoly(frame, [poly], (*hex_to_bgr(TARGET_COLOR), 255), cv2.LINE_AA)
        cv2.polylines(frame, [poly], True, (*hex_to_bgr("#101318"), 255), max(int(round(size / 8)), 1), cv2.LINE_AA)

    def apply_alpha(self, alpha):
        self.alpha = alpha

    def fast_pill_act(self, action, button):
        if action and action[0] == "fast_stop":
            self.menu.fast_scan = False
            self.send("POST", "inventory/fastscan", {"active": False})
            self.fast_pill.hide()
            self.fast_pill_drawn = None

    def apply_share(self, shared):
        if shared != self.shared:
            self.shared = shared
            self.minimap.set_shared(shared)
            self.menu.window.layer.set_shared(shared)
            self.bubble.set_shared(shared)
            ctypes.windll.user32.SetWindowDisplayAffinity(self.gear.handle, WDA_NONE if shared else WDA_EXCLUDEFROMCAPTURE)
            self.card.set_shared(shared)
            self.filter_panel.tab.layer.set_shared(shared)
            self.filter_panel.panel.layer.set_shared(shared)
            self.artifact_layer.set_shared(shared)
            self.fast_pill.layer.set_shared(shared)

    def draw(self, view, here):
        region = view["region"]
        size = region["width"]
        scale = view["scale"]
        frame = self.minimap.canvas(size, region["height"])
        center = size / 2.0
        rim = VISIBLE_RADIUS_1080P * scale
        pixels = scale * view["zoom"] / UNITS_PER_PIXEL_1080P
        badge_size = int(view["badge"] * scale) | 1
        dot_size = max(int(DOT_1080P * 2 * scale) | 1, 5)
        trail_size = max(int(3.5 * scale) | 1, 3)
        origin_x, origin_y = round(here[0] * pixels), round(here[1] * pixels)
        visible = []
        for pin in view["pins"]:
            # rounding once per pin and once for the player moves all icons as one block
            dx, dy = round(pin["x"] * pixels) - origin_x, round(pin["y"] * pixels) - origin_y
            dist = math.hypot(dx, dy)
            if dist <= rim * 1.04:  # slightly past rim so badges fade smoothly into the circular clip
                visible.append((dist, dx, dy, pin["label"], pin.get("under", False)))
        under_icon = under_sprite(self.big.sprites, badge_size)
        under_offset = badge_size * 0.42
        for _, dx, dy, label, below in sorted(visible, reverse=True):  # nearest on top
            sprite = self.big.badge(label, badge_size)
            if sprite is None:
                color = COLORS.get(label, EXTRA_COLOR if str(label) in self.badges.extra else PUZZLE_COLOR)
                sprite = self.big.dot(color, dot_size)
            blit(frame, sprite, center + dx, center + dy)
            if below:
                blit(frame, under_icon, center + dx - under_offset, center + dy + under_offset)
        trail = view.get("trail")
        if trail:
            dx, dy = round(trail["x"] * pixels) - origin_x, round(trail["y"] * pixels) - origin_y
            length = math.hypot(dx, dy)
            reach = min(length - TRAIL_GAP_1080P * scale, rim * 0.9 - TRAIL_GAP_1080P * scale)
            step = TRAIL_STEP_1080P * scale
            trail_dot = self.big.dot(TARGET_COLOR, trail_size)
            for index in range(1, int(reach / step) + 1 if reach > 0 else 0):
                blit(frame, trail_dot, center + dx * index * step / length, center + dy * index * step / length)
        target = view.get("target")
        off_rim_angle = None
        if target:
            dx, dy = round(target["x"] * pixels) - origin_x, round(target["y"] * pixels) - origin_y
            if math.hypot(dx, dy) <= rim * 0.94:
                blit(frame, self.big.ring(int(DOT_1080P * 6 * scale) | 1, max(int(2.5 * scale), 2)), center + dx, center + dy)
            else:
                off_rim_angle = math.atan2(dy, dx)
        # Apply smooth circular feather clip to all premultiplied BGRA channels
        mask = self.clip_mask(size, rim)
        if frame.shape[0] == mask.shape[0] and frame.shape[1] == mask.shape[1]:
            frame[:] = (frame.astype(np.float32) * mask).astype(np.uint8)
        if off_rim_angle is not None:
            self.draw_arrow(frame, center, off_rim_angle, rim * 0.95, 12 * scale)
        self.minimap.present(region["left"], region["top"], view["alpha"])
        if time.time() - self.minimap_raised > RAISE_SECONDS:
            self.minimap.raise_()
            self.minimap_raised = time.time()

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
            self.big_card_rect = None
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
        filters_end = max([area[2] for area in self.big.covered if area != self.big_card_rect], default=0)
        if spot_x < filters_end:  # not under the open filters
            spot_x = x + gap
        spot_y = min(max(y - card_height / 2, 0), height - card_height)
        margin = bubble.MARGIN * scale
        self.big_card_rect = (spot_x + margin - 6, spot_y + margin - 6, spot_x + card_width - margin + 6, spot_y + card_height - margin + 6)
        self.card.set_clickable(True)  # the opened map has a cursor
        result = self.card.show(content, (left + int(spot_x), top + int(spot_y)), scale)
        if self.big.raised >= self.card.raised:
            raise_window(self.card.handle)  # always stay strictly above BigLayer's map icons
            self.card.raised = time.time()
        return result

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
        self.dragging = (event.x_root - self.bubble.position[0], event.y_root - self.bubble.position[1], event.x_root, event.y_root)

    def drag(self, event):
        if not self.dragging:
            return
        if not (ctypes.windll.user32.GetAsyncKeyState(VK_MENU) & 0x8000):
            return self.end_drag(event)  # Alt released before mouse up: save last valid spot instead of center warp
        ox, oy, last_x, last_y = self.dragging
        view = self.latest or {}
        client = view.get("client")
        if is_cursor_warped(event.x_root, event.y_root, (last_x, last_y), client):
            return
        nx, ny = event.x_root - ox, event.y_root - oy
        if client:
            bw, bh = self.bubble.size
            nx = min(max(nx, client[0]), client[0] + client[2] - bw)
            ny = min(max(ny, client[1]), client[1] + client[3] - bh)
        self.dragging = (ox, oy, event.x_root, event.y_root)
        self.bubble.position = (int(nx), int(ny))
        self.bubble.present()

    def end_drag(self, event):
        view = self.latest
        dragged, self.dragging = self.dragging, None
        if not dragged or not view or not (view.get("show") or view.get("inPlay")):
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
        # If the UI loop failed to tear down within 1s, exit cleanly so no stale overlay window lingers.
        time.sleep(1.0)
        os._exit(0)

    def tick(self):
        if self.closing:
            self.filter_panel.hide()
            self.artifact_layer.hide()
            self.big.hide()
            self.minimap.hide()
            self.root.destroy()
            return
        try:
            view = self.latest
            big = view and view.get("bigmap")
            self.language = (big or view or {}).get("language") or self.language
            if big:
                self.apply_share(big.get("share", False))
                if view is not self.seen_big:
                    self.seen_big = view
                    self.big.update(big)
                self.big.cover = big.get("cover")
                if big.get("cover"):  # a game panel is open on the right: the filters would lie over it
                    self.filter_panel.hide()
                    covered = []
                else:
                    covered = self.filter_panel.show(big["filters"], big["client"], big["scale"])
                if self.big_card_rect and big.get("card"):
                    covered = [*covered, self.big_card_rect]
                self.big.covered = covered
                self.big.show(time.time())
                if not big.get("cover") and self.big.raised >= self.filter_panel.tab.raised:
                    self.filter_panel.raise_above()
            else:
                self.big.hide()
                self.filter_panel.hide()
                self.big_card_rect = None
            in_play = bool(view and (view.get("show") or view.get("inPlay")))
            if view and view.get("show"):
                self.apply_share(view.get("share", False))
                self.apply_alpha(view.get("alpha", 100))
                if view["captured"] != self.seen_capture:
                    self.seen_capture = view["captured"]
                    self.smoother.update(view["x"], view["y"], view["captured"], view["zoom"])
                here = self.smoother.at(time.time())
                pixels = view["scale"] * view["zoom"] / UNITS_PER_PIXEL_1080P
                state = (round(here[0] * pixels / MIN_REDRAW_PIXELS), round(here[1] * pixels / MIN_REDRAW_PIXELS), round(view["zoom"], 2),
                         len(view["pins"]), view.get("target"), view.get("trail"), view["badge"], view.get("alpha", 100), self.badges.ready)
                if state != self.drawn:
                    self.draw(view, here)
                    self.drawn = state
                elif time.time() - self.minimap_raised > RAISE_SECONDS:
                    self.minimap.raise_()
                    self.minimap_raised = time.time()
            else:
                self.minimap.hide()
                self.drawn = None
                self.seen_capture = None
                self.smoother = Smoother()
            if in_play:
                self.apply_share(view.get("share", False))
                self.apply_alpha(view.get("alpha", 100))
                self.show_bubble(view)
                self.show_card(view)
                self.gear.show(view.get("gear", (-1, -1)), view["client"], view["scale"])
            else:
                self.gear.hide()
                self.bubble.hide()
                self.show_big_card(big)
            if view and view.get("menu") and view.get("client"):
                self.apply_share(view.get("share", False))
                self.menu.show({**view["settings"], "share": view.get("share", False), "route": view.get("route", False), "pick": view.get("pick"),
                                "keyNames": view.get("keyNames"), "faces": view.get("faces")}, view["client"], view["scale"])
                self.menu.poll_key()
            else:
                self.menu.hide()
            fs = view.get("fastScan") if view else None
            self.menu.fast_scan = bool(fs and fs.get("active"))
            if fs and fs.get("active") and view.get("client"):
                self.apply_share(view.get("share", False))
                scale = view.get("scale", 1.0)
                fkey = (fs.get("saved"), fs.get("dupes"), fs.get("queued"), round(scale, 3), self.language)
                if fkey != self.fast_pill_drawn:
                    self.fast_pill_drawn = fkey
                    img, hits = panels.render_fast_pill(fs, scale)
                    self.fast_pill.set(img, hits)
                cl = view["client"]
                pw, _ = self.fast_pill.size
                self.fast_pill.show(cl[0] + (cl[2] - pw) // 2, cl[1] + int(10 * scale))
            else:
                self.fast_pill.hide()
                self.fast_pill_drawn = None

            art = view.get("artifact") if (view and not big) else None
            if art and not art.get("fastScan") and view.get("client"):
                self.apply_share(view.get("share", False))
                scale = view.get("scale", 1.0)
                cmp_d = art.get("compare") or {}
                bf_d = art.get("bestFor") or {}
                key = (art.get("cv"), art.get("rvUseful"), art.get("level"), art.get("tierId"),
                       cmp_d.get("deltaRv"), cmp_d.get("deltaCv"), (art.get("best") or {}).get("rv"),
                       bf_d.get("character"), bf_d.get("deltaRv"),
                       tuple(art.get("rect") or ()), round(scale, 3))
                if key != self.artifact_drawn:
                    self.artifact_drawn = key
                    img = panels.render_artifact_card(art, scale)
                    if img is not None:
                        pixels = np.asarray(img, dtype=np.uint16)
                        pixels[:, :, :3] = pixels[:, :, :3] * pixels[:, :, 3:] // 255
                        bgra = pixels[:, :, [2, 1, 0, 3]].astype(np.uint8)
                        rect = art["rect"]
                        cl = view["client"]
                        ax = max(cl[0] + 12, rect[0] - bgra.shape[1] - int(12 * scale))
                        ay = max(cl[1] + 12, min(rect[1], cl[1] + cl[3] - bgra.shape[0] - 12))
                        frame = self.artifact_layer.canvas(bgra.shape[1], bgra.shape[0])
                        frame[:] = bgra
                        self.artifact_layer.present(ax, ay, 100)
                        self.artifact_layer.raise_()
            else:
                self.artifact_layer.hide()
                self.artifact_drawn = None
            self.place_video((view or {}).get("video"))
        except Exception:
            import traceback
            try:
                (paths.DATA_DIR / "overlay_error.log").write_text(traceback.format_exc(), encoding="utf8")
            except OSError:
                pass
        finally:
            if not self.closing:
                self.root.after(RENDER_MS, self.tick)

    def run(self):
        self.root.mainloop()


if __name__ == "__main__":
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
    Overlay(sys.argv[1]).run()
