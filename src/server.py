"""Local server for the tracker: serves web/ and data/, keeps progress in progress.json."""
import asyncio
import ctypes
import json
import math
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
from functools import partial
from math import dist
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import akasha
import hotkeys
import optimizer
import paths
import route
import updater
import sounds
import version

try:
    import tracker
except ImportError:
    tracker = None

import i18n
from i18n import say, tr

try:
    import appsample
except ImportError:
    appsample = None

HOST = "127.0.0.1"
PORT = 8765
ROOT = paths.USER_DIR
ASSETS = paths.ASSET_DIR
PROGRESS_FILE = ROOT / "progress.json"
LIKELY_BACKUP = ROOT / "data" / "likely-backup.json"
BACKUP_DIR = ROOT / "data" / "backups"
BACKUP_DAYS = 7
BACKUP_MIRROR_SECONDS = 60
BACKUP_PUSH_SECONDS = 600  # to GitHub at most this often, while the marks keep changing
UPDATE_FIRST_SECONDS, UPDATE_EVERY_SECONDS = 20, 6 * 3600
backup_state = {"folders": [], "time": 0}  # where the marks were last copied off this disk
HOYOLAB_FILE = ROOT / "hoyolab.json"
DATA_FILE = re.compile(r"^/data/(meta|map_\d+|extra_\d+)\.json$")
POINT_PATH = re.compile(r"^/api/point/(\d+)/(\d+)$")
POINT_INFO_URL = (
    "https://sg-public-api-static.hoyolab.com/common/map_user/ys_obc/v1/map/point/info"
    "?map_id={}&point_id={}&app_sn=ys_obc&lang=en-us"
)
OFFICIAL_MARKS_URL = (
    "https://sg-public-api.hoyolab.com/common/map_user/ys_obc/v1/map/point/mark_map_point_list"
    "?map_id={}&app_sn=ys_obc&lang=en-us"
)
POINT_HEADERS = {"Referer": "https://act.hoyolab.com/", "User-Agent": "Mozilla/5.0"}
NEAR_RADIUS = 45  # map units; how close the mark key looks for a pin when no route is running
NAME_RADIUS = 30  # map units; how close a pin must be for the overlay to name it
OVERLAY_RADIUS = 320  # map units; a little beyond what the minimap shows
EXTRA_CELL = 512  # map units; Teyvat has 80 000 extra pins, so they are looked up by grid cell
BIGMAP_PIN_LIMIT = 6000  # pins sent for the opened map, the nearest to its middle; crowds are grouped when drawn
BIGMAP_PIN_STEP = 0.25  # share of the view the pin box snaps to, so a drag rarely changes the list
FRESH_POSITION_SECONDS = 10
TEYVAT_MAP_ID = 2
FACES_URL = "https://gi.yatta.moe/api/v2/en/avatar"
FACE_LIST_FILE = ROOT / "data" / "faces.json"
FACE_LIST_DAYS = 30
PAIMON_FACE = "UI_AvatarIcon_Paimon"
TRAVELER_NAMES = {"UI_AvatarIcon_PlayerBoy": "Aether", "UI_AvatarIcon_PlayerGirl": "Lumine"}
ALLOWED_HOSTS = {f"{HOST}:{PORT}", f"localhost:{PORT}"}

OCULUS_FIELDS = {
    5: "anemoculi", 6: "geoculi", 194: "electroculi", 403: "dendroculi",
    508: "hydroculi", 626: "pyroculi", 694: "lunoculi", 833: "cryoculi",
}
CHEST_FIELDS = ["common_chests", "exquisite_chests", "precious_chests", "luxurious_chests", "remarkable_chests"]

lock = threading.Lock()
STARTED = time.time()
point_cache = {}
position_tracker = None
restarting = False
overlay_shared = False  # shown to screen capture, so Discord viewers can see it; off at every start
DEFAULT_SETTINGS = {
    "overlayOn": True, "overlayBig": True, "overlayChest": True, "overlayOculus": True, "overlayPuzzle": True, "overlayBadge": 18,
    "hideCollected": False, "follow": True, "followZoom": -1, "pinSize": 12, "clusterZoom": -2, "panelOpen": True,
    "overlayBubble": True, "overlayGuide": True, "overlayHint": True, "overlayRoam": True, "roamRadius": 120,
    "bubbleX": -1, "bubbleY": -1, "gearX": -1, "gearY": -1, "overlayTrail": True, "overlayMini": True, "overlayAlpha": 100,
    "autoChest": "ask", "autoOculus": "auto", "autoSound": True, "soundVolume": 35,
    "overlayBigStill": True,  # icons on the opened map only once it stops moving
    "openMapOnStart": False,  # opens the companion map window automatically on launch (otherwise stays in system tray)
    "cardSource": "appsample",  # whose photos and words lead on the pin card: "appsample" or "hoyolab"
    "bubbleFace": "UI_AvatarIcon_Paimon",  # who talks in the bubble: a character's icon name
    "language": "en",  # of the menus, the bubble and the page: "en" or "tr"
    "overlayExtra": [],  # label ids switched on in the page filters beyond chests, oculi and puzzles
    "akashaUid": "",  # public Genshin UID for Enka.Network + Akasha.cv build & weapon analysis (zero login)
    "overlayArtifact": True,  # 100% passive in-game Artifact CV / Akasha RV% / +20 potential overlay
    "keyDone": 0x48, "keySkip": 0x4E, "keyBack": 0x4B, "keyOverlay": 0x38, "keyInteract": 0x46,  # H, N, K, 8, F
    "keyCard": 0x36, "keyMenu": 0x39, "keyFollow": 0x37,  # 6, 9, 7: fits 60%/65% keyboards; free in Teyvat
}
OLD_DEFAULT_KEYS = (0x77, 0x78, 0x76)  # F8, F9, F7; F7 opens the furnishing screen in the game
KEY_SETTINGS = {"keyDone": "done", "keySkip": "skip", "keyBack": "back", "keyOverlay": "overlay", "keyInteract": "interact",
                "keyCard": "card", "keyMenu": "menu", "keyFollow": "follow"}
CARD_RADIUS = 200  # map units; the card shows the closest pin within this
RESTART_TRIES, RESTART_WAIT = 40, 0.25
KEY_NAMES = {0x13: "Pause", 0x14: "Caps", 0x2D: "Insert", 0x2E: "Delete", 0x90: "Num Lock", 0x91: "Scroll Lock",
             0xBA: ";", 0xBB: "=", 0xBC: ",", 0xBD: "-", 0xBE: ".", 0xBF: "/", 0xC0: "`", 0xDB: "[", 0xDC: "\\", 0xDD: "]", 0xDE: "'"}
OEM_KEYS = (0xBA, 0xBB, 0xBC, 0xBD, 0xBE, 0xBF, 0xC0, 0xDB, 0xDC, 0xDD, 0xDE)
MAPVK_VK_TO_CHAR = 2
TEYVAT_KINDS = ("chest", "oculus", "puzzle")
TELEPORT_HINT_DISTANCE = 300  # map units; farther than this the route says to teleport first
ROAM_SECONDS = 5  # each newly found pin is announced this long, so Paimon does not stay on screen
DIRECTIONS = ("Doğuda", "Güneydoğuda", "Güneyde", "Güneybatıda", "Batıda", "Kuzeybatıda", "Kuzeyde", "Kuzeydoğuda")
KIND_WORDS = {"chest": "sandık", "oculus": "oculus", "puzzle": "bulmaca"}
MINI_MARGIN = 40
MAP_REFRESH_DAYS = 7
AREA_NAMES = {1: "Mondstadt", 2: "Liyue", 3: "Inazuma", 4: "Sumeru", 8: "Fontaine", 11: "Natlan", 13: "Nod-Krai", 16: "Snezhnaya"}
CHEST_RADIUS = 12  # map units; how close the interact key must be pressed to a chest pin
OCULUS_AUTO_RADIUS = 28  # map units; max distance to auto-mark an oculus when its pickup toast appears on the left
AUTO_POSITION_SECONDS = 1.5
PROMPT_SECONDS = 0.6  # the chest prompt disappears as soon as the chest opens
# Map units (about metres). Of 63 chests marked at the open prompt, 50 were within 7.5 and the farthest few,
# 28-35 away, were other chests (2026-11-10): near ones are marked, a little farther the bubble asks
PROMPT_RADIUS = 10
PROMPT_ASK_RADIUS = 20
RECENT_PUZZLE_SECONDS = 240  # a puzzle can pay out a while after its pin, and far from it
RECENT_PUZZLE_RADIUS = 120  # map units; beyond this the pin is off the minimap
ASK_SECONDS = 15
ASK_SNOOZE_SECONDS = 120
RECENT_POSITION_SECONDS = 20
PRESS_RECORD_RADIUS = 40
PRESS_RECORD_LIMIT = 200  # pictures
PRESS_RECORD_GAP = 1.5  # seconds; spamming the key must not use up the recording
PRESS_RECORD_DELAY = 0.8
AUTO_COOLDOWN = 1.0  # one key press must not count twice
NOTICE_SECONDS = 2.5
TEYVAT_GRACE = 90  # seconds without a lock before the mark keys stop listening
UNDO_LIMIT = 20
OVERLAY_KIND_SETTINGS = {"chest": "overlayChest", "oculus": "overlayOculus", "puzzle": "overlayPuzzle"}
teyvat_points = []
teyvat_labels = {}
teyvat_anchors = []
extra_cells = {}  # map id: {(cell x, cell y): extra pins in it}
bigmap_marked = {}  # pin id: pin, marked with a right click on the opened map this run; still drawn, faded
bigmap_pins = {"key": None, "pins": [], "serial": 0}  # the last box asked for; the overlay gets the pins only when they change
where = {"map": 2, "floor": None}  # the map and underground floor of the last lock; floor None is the surface
other_points = {}  # map id: pins of the separate maps such as the Chasm's mines
floor_points = {}  # floor id: ids of the pins on it
auto_marks = []  # newest last, so the back key can undo a wrong automatic mark
notice = {"text": "", "name": "", "until": 0}
last_auto = 0
last_record = 0
roam = {"id": None, "until": 0}
route_pick = {"area": None, "sub": None}  # sub None is the whole region
teyvat_seen = {"time": 0}  # last minimap lock; Miliastra Wonderland binds N, I, H and K to its own actions
panel = {"menu": False, "card": None}
i18n.language = lambda: store["settings"].get("language", "en")
faces = {"list": [{"icon": PAIMON_FACE, "name": "Paimon"}]}  # who can sit in the bubble
site_links = {"links": None}  # official point id: AppSample marker, for its summary and players' photos
site_stories = {}
card_lock = threading.Lock()  # the two halves of a card arrive on their own threads
followed = {"id": None}
recent_puzzle = {"point": None, "time": 0}
question = {"point": None, "title": "", "until": 0}
asked_recently = {}
release_state = {"current": version.VERSION, "latest": version.VERSION, "available": False, "assetUrl": "", "pageUrl": f"https://github.com/{version.GITHUB_REPO}/releases", "notes": "", "frozen": paths.FROZEN, "installing": False}


def load_progress():
    progress = {"collected": [], "account": {"oculi": {}, "chests": {}, "exploration": []}, "route": None, "settings": {}}
    if PROGRESS_FILE.exists():
        progress.update(json.loads(PROGRESS_FILE.read_text(encoding="utf8")))
    guessed = progress.pop("likely", None)  # guesses from exploration percent hid real chests
    if guessed:
        LIKELY_BACKUP.write_text(json.dumps(guessed), encoding="utf8")
    progress["rev"] = progress.get("rev", 0)
    saved = progress["settings"]
    if saved.get("bubblePlace", "custom") != "custom":  # the place presets are gone; a dragged bubble keeps its spot
        saved.update(bubbleX=-1, bubbleY=-1)
    if saved.get("overlayBadge") == 22:  # "Büyük" grew so the three sizes differ enough to see
        saved["overlayBadge"] = 24
    if saved.get("autoChest") == "direct":  # F also loots, so marking without asking was wrong too often
        saved["autoChest"] = "ask"
    progress["settings"] = {**DEFAULT_SETTINGS, **{key: value for key, value in saved.items() if key in DEFAULT_SETTINGS}}
    saved = progress["settings"]
    if (saved["keyDone"], saved["keySkip"], saved["keyBack"]) == OLD_DEFAULT_KEYS:
        saved.update(keyDone=DEFAULT_SETTINGS["keyDone"], keySkip=DEFAULT_SETTINGS["keySkip"], keyBack=DEFAULT_SETTINGS["keyBack"])
    if saved.get("keyMenu") == 0xC0:  # 60%/65% keyboards have no separate key left of 1
        saved["keyMenu"] = DEFAULT_SETTINGS["keyMenu"]
    return progress


store = load_progress()


def backup_progress(reason=None):
    """One copy per day, made before that day's first change; a restore also keeps what it replaced."""
    if not PROGRESS_FILE.exists():
        return
    BACKUP_DIR.mkdir(exist_ok=True)
    name = f"progress-{time.strftime('%Y-%m-%d')}.json" if not reason else f"progress-{time.strftime('%Y-%m-%d-%H%M%S')}-{reason}.json"
    target = BACKUP_DIR / name
    if not target.exists():
        shutil.copyfile(PROGRESS_FILE, target)
    daily = sorted(BACKUP_DIR.glob("progress-????-??-??.json"))
    for old in daily[:-BACKUP_DAYS]:
        old.unlink(missing_ok=True)


def list_backups():
    found = []
    for path in sorted(BACKUP_DIR.glob("progress-*.json"), reverse=True):
        try:
            count = len(json.loads(path.read_text(encoding="utf8")).get("collected", []))
        except (OSError, ValueError):
            continue
        found.append({"name": path.name, "time": path.stat().st_mtime, "collected": count})
    return found


def restore_backup(name):
    """Brings back the marks and the route; settings stay as they are now."""
    path = BACKUP_DIR / name
    if path.parent != BACKUP_DIR or not path.exists():
        return None
    saved = json.loads(path.read_text(encoding="utf8"))
    with lock:
        backup_progress("geri-yuklemeden-once")
        store["collected"] = sorted(set(saved.get("collected", [])))
        store["route"] = saved.get("route")
        save_progress()
        return store["rev"]


def save_progress():
    """Call with lock held."""
    backup_progress()
    store["rev"] += 1
    temp = PROGRESS_FILE.with_suffix(".tmp")
    temp.write_text(json.dumps(store, ensure_ascii=False), encoding="utf8")
    os.replace(temp, PROGRESS_FILE)


def apply_marks(add, remove):
    with lock:
        collected = set(store["collected"])
        collected |= set(add)
        collected -= set(remove)
        store["collected"] = sorted(collected)
        save_progress()
        return store["rev"]


def set_account(account):
    with lock:
        store["account"] = account
        save_progress()
        return store["rev"]


def current_position():
    if not tracker:
        return {"status": "no-packages"}
    position = position_tracker.snapshot()
    if position.get("status") == "tracking":
        teyvat_seen["time"] = position["time"]
        where.update(map=position.get("map", TEYVAT_MAP_ID), floor=position.get("floor"))
    return position


def fresh_position():
    position = current_position()
    if position.get("status") == "tracking" and time.time() - position["time"] < FRESH_POSITION_SECONDS:
        return position["x"], position["y"]
    return None


def fetch_point(map_id, point_id):
    key = (map_id, point_id)
    if key not in point_cache:
        request = urllib.request.Request(POINT_INFO_URL.format(map_id, point_id), headers=POINT_HEADERS)
        with urllib.request.urlopen(request, timeout=15) as response:
            info = json.load(response)["data"]["info"]
        point_cache[key] = {"content": info["content"], "img": info["img"]}
    return point_cache[key]


def fetch_official_marks():
    """Reads the point ids marked on the official map, across every map."""
    config = json.loads(HOYOLAB_FILE.read_text(encoding="utf-8-sig"))
    cookie = "; ".join(f"{key}={config[key]}" for key in ("ltuid_v2", "ltmid_v2", "ltoken_v2"))
    meta = json.loads((ROOT / "data" / "meta.json").read_text(encoding="utf8"))
    ids = []
    for entry in meta["maps"]:
        request = urllib.request.Request(OFFICIAL_MARKS_URL.format(entry["id"]), headers={**POINT_HEADERS, "Cookie": cookie})
        with urllib.request.urlopen(request, timeout=20) as response:
            body = json.load(response)
        if body["retcode"] != 0:
            raise RuntimeError(body["message"])
        ids += [item["point_id"] if isinstance(item, dict) else item for item in body["data"]["list"]]
    return ids


def load_teyvat_points():
    if not teyvat_points:
        data = json.loads((ROOT / "data" / f"map_{TEYVAT_MAP_ID}.json").read_text(encoding="utf8"))
        teyvat_points.extend(data["points"])
        teyvat_labels.update(data["labels"])
        teyvat_anchors.extend(data["anchors"])
    return teyvat_points


def load_points(map_id):
    if map_id == TEYVAT_MAP_ID:
        return load_teyvat_points()
    if map_id not in other_points:
        data = json.loads((ROOT / "data" / f"map_{map_id}.json").read_text(encoding="utf8"))
        teyvat_labels.update(data["labels"])  # label ids are shared by every map
        other_points[map_id] = data["points"]
    return other_points[map_id]


def load_floor_points():
    if not floor_points:
        floors = json.loads((ROOT / "data" / f"floors_{TEYVAT_MAP_ID}.json").read_text(encoding="utf8"))
        floor_points.update({floor["id"]: set(floor["points"]) for floor in floors})
        floor_points["all"] = set().union(*floor_points.values())
    return floor_points


def underground(point_id, map_id=TEYVAT_MAP_ID):
    """A pin on an underground floor of Teyvat, which the surface map shows without saying so."""
    try:
        return map_id == TEYVAT_MAP_ID and point_id in load_floor_points()["all"]
    except (OSError, ValueError):
        return False


def here_points():
    """Pins of the map the player is on; underground only the floor's own, the surface above is out of sight."""
    points = load_points(where["map"])
    if where["floor"] is None:
        return points
    ids = load_floor_points().get(where["floor"], set())
    return [p for p in points if p[0] in ids]


def refresh_map_data():
    """Game updates add pins; a week-old copy is fetched again in the background. Missing underground layers are built too."""
    try:
        import sync_map
        if time.time() - (ROOT / "data" / "meta.json").stat().st_mtime >= MAP_REFRESH_DAYS * 86400:
            sync_map.main()
            data = json.loads((ROOT / "data" / f"map_{TEYVAT_MAP_ID}.json").read_text(encoding="utf8"))
            teyvat_labels.update(data["labels"])
            teyvat_anchors[:] = data["anchors"]
            teyvat_points[:] = data["points"]
            extra_cells.clear()
            other_points.clear()
            floor_points.clear()
        elif not (ROOT / "data" / f"floors_{TEYVAT_MAP_ID}.json").exists():
            sync_map.sync_floors(TEYVAT_MAP_ID, sync_map.get("v1/map/info", TEYVAT_MAP_ID)["info"]["detail_v2"]["origin"])
        if tracker:
            import build_mosaic
            build_mosaic.main()  # the tracker picks up new mosaics and layers by itself
    except (OSError, RuntimeError, KeyError, ValueError) as error:
        print(f"Harita verisi güncellenemedi: {error}")


def overlay_pins():
    """Map positions the tracker must ignore while the overlay is visible to screen capture."""
    position = current_position()
    if not store["settings"]["overlayOn"] or not overlay_shared or position.get("x") is None:
        return []
    return [(p[2], p[3]) for p in points_near((position["x"], position["y"]), extras=True)]


def load_extra_cells(map_id=TEYVAT_MAP_ID):
    """The page filters' pins of one map (enemies, materials, viewpoints...), by grid cell; every map has its own file."""
    if map_id not in extra_cells:
        load_points(map_id)
        cells = extra_cells[map_id] = {}
        path = ROOT / "data" / f"extra_{map_id}.json"
        if path.exists():
            data = json.loads(path.read_text(encoding="utf8"))
            teyvat_labels.update(data["labels"])
            for p in data["points"]:
                cells.setdefault((int(p[2] // EXTRA_CELL), int(p[3] // EXTRA_CELL)), []).append(p)
    return extra_cells[map_id]


def extras_near(here, labels, closed, map_id):
    cells = load_extra_cells(map_id)
    reach = range(-1, 2)
    cx, cy = int(here[0] // EXTRA_CELL), int(here[1] // EXTRA_CELL)
    return [
        p for dx in reach for dy in reach for p in cells.get((cx + dx, cy + dy), ())
        if p[1] in labels and abs(p[2] - here[0]) < OVERLAY_RADIUS and abs(p[3] - here[1]) < OVERLAY_RADIUS and p[0] not in closed
    ]


def points_near(here, extras=False):
    """Open pins around a spot, limited to the categories chosen for the overlay.

    extras adds the pins switched on in the page filters; Paimon and the route leave those alone.
    """
    with lock:
        closed = set(store["collected"])
        settings = store["settings"]
    points = here_points()
    found = [
        p for p in points
        if abs(p[2] - here[0]) < OVERLAY_RADIUS and abs(p[3] - here[1]) < OVERLAY_RADIUS and p[0] not in closed
        and settings[OVERLAY_KIND_SETTINGS[teyvat_labels[str(p[1])]["kind"]]]
    ]
    if extras and settings["overlayExtra"] and where["floor"] is None:
        found += extras_near(here, set(settings["overlayExtra"]), closed, where["map"])
    return found


def points_in(map_id, box, extras):
    """Open pins inside a box of map units, of the categories chosen for the overlay, on every floor."""
    with lock:
        closed = set(store["collected"])
        settings = store["settings"]
    left, top, right, bottom = box
    found = [
        p for p in load_points(map_id)
        if left <= p[2] < right and top <= p[3] < bottom and p[0] not in closed
        and settings[OVERLAY_KIND_SETTINGS[teyvat_labels[str(p[1])]["kind"]]]
    ]
    if extras and settings["overlayExtra"]:
        labels, cells = set(settings["overlayExtra"]), load_extra_cells(map_id)
        for cx in range(int(left // EXTRA_CELL), int(right // EXTRA_CELL) + 1):
            for cy in range(int(top // EXTRA_CELL), int(bottom // EXTRA_CELL) + 1):
                found += [p for p in cells.get((cx, cy), ())
                          if p[1] in labels and p[0] not in closed and left <= p[2] < right and top <= p[3] < bottom]
    return found


def bigmap_view(position, settings, known):
    """Pins for the opened map (M); the tracker reads where it looks and how far it is zoomed from the screen.
    known: the pin list the overlay already has, which is then left out."""
    view = position["bigmap"]
    _, _, width, height = position["client"]
    step = width * 2 ** math.ceil(math.log2(view["s"])) * BIGMAP_PIN_STEP  # whole zoom steps: zooming rarely changes the box
    box = (math.floor((view["x"] - width * view["s"] / 2) / step - 1) * step, math.floor((view["y"] - height * view["s"] / 2) / step - 1) * step,
           math.ceil((view["x"] + width * view["s"] / 2) / step + 1) * step, math.ceil((view["y"] + height * view["s"] / 2) / step + 1) * step)
    with lock:
        key = (view["map"], box, store["rev"], json.dumps(store["settings"], sort_keys=True), len(bigmap_marked))
        closed = set(store["collected"])
    if key != bigmap_pins["key"]:
        found = points_in(view["map"], box, extras=True)
        if len(found) > BIGMAP_PIN_LIMIT:
            found = sorted(found, key=lambda p: dist((p[2], p[3]), (view["x"], view["y"])))[:BIGMAP_PIN_LIMIT]
        pins = [{"id": p[0], "x": p[2], "y": p[3], "label": p[1], "under": underground(p[0], view["map"])} for p in found]
        pins += [{**pin, "done": True} for pin in bigmap_marked.values()
                 if pin["map"] == view["map"] and pin["id"] in closed and box[0] <= pin["x"] < box[2] and box[1] <= pin["y"] < box[3]]
        bigmap_pins.update(key=key, pins=pins, serial=bigmap_pins["serial"] + 1)
    with lock:
        running = store["route"]
    target = None
    if running and running["mapId"] == view["map"] and running["index"] < len(running["stops"]):
        stop = running["stops"][running["index"]]
        target = {"x": stop["x"], "y": stop["y"]}
    follow = followed_point()
    if follow and where["map"] == view["map"]:
        target = {"x": follow[2], "y": follow[3]}
    card = open_card()
    answer = {"map": view["map"], "x": view["x"], "y": view["y"], "s": view["s"], "captured": view["captured"], "client": position["client"],
              "scale": position["scale"], "badge": settings["overlayBadge"], "alpha": settings["overlayAlpha"], "share": overlay_shared,
              "target": target, "pinsKey": str(bigmap_pins["serial"]), "card": card_view(card) if card and card.get("map") == view["map"] else None,
              "cover": view.get("cover"), "language": settings["language"], "still": settings["overlayBigStill"],
              "filters": {key: settings[key] for key in ("overlayChest", "overlayOculus", "overlayPuzzle", "overlayExtra")}}
    if known != answer["pinsKey"]:
        answer["pins"] = bigmap_pins["pins"]
    return answer


def overlay_view(known_pins=None):
    """What the overlay draws, and the video player window it keeps on the card's photo."""
    fs = position_tracker.fast_scan_status() if position_tracker else None
    active_fs = fs if (fs and fs.get("active")) else None
    return {**overlay_answer(known_pins, fast_scan=active_fs), "fastScan": active_fs, "video": video["window"] if video_open() else None}


def menu_payload(settings):
    """Extra fields sent only while the in-game settings menu is open."""
    if not panel["menu"]:
        return {"menu": False, "settings": None, "keyNames": None, "pick": None, "faces": None}
    return {"menu": True, "settings": dict(settings), "keyNames": key_names(), "pick": pick_view(), "faces": faces["list"]}


def overlay_answer(known_pins, fast_scan=None):
    position = current_position()
    if not position.get("focused"):  # Alt-Tabbed to another app/monitor: hide all TOPMOST in-game UI at once
        return {"show": False, "server": os.getpid()}
    settings = store["settings"]
    status = position.get("status")
    with lock:
        running = store["route"]
    route_active = bool(running and running["index"] < len(running["stops"]))
    if settings["overlayOn"] and settings["overlayBig"] and status == "menu" and position.get("bigmap"):
        return {"show": False, "server": os.getpid(), "share": overlay_shared, "route": route_active,
                "language": settings["language"], "client": position.get("client"), "scale": position.get("scale", 1.0),
                **menu_payload(settings), "bigmap": bigmap_view(position, settings, known_pins)}
    if status == "menu" and (settings.get("overlayArtifact", True) or (position.get("artifact") or {}).get("fastScan")) and position.get("artifact") and position.get("client"):
        return {"show": False, "server": os.getpid(), "share": overlay_shared, "route": route_active,
                "language": settings["language"], "client": position.get("client"), "scale": position.get("scale", 1.0),
                "artifact": position.get("artifact"), **menu_payload(settings)}
    if status == "searching" and position.get("client") and (settings["overlayOn"] or panel["menu"]):
        searching_bubble = None
        if settings["overlayBubble"]:
            if current_notice():
                keys = [[key_name(settings["keyBack"]), tr("Geri al")]] if notice["name"] else []
                searching_bubble = {"title": say("{0} not aldı!", face_name()) if notice["name"] else tr("Tamamdır!"),
                                    "text": notice["name"] or notice["text"], "keys": keys}
            elif settings["overlayOn"]:
                searching_bubble = {"title": tr("Konum aranıyor…"),
                                    "text": tr("Harita eşleştiriliyor"),
                                    "keys": [[key_name(settings["keyMenu"]), tr("Ayarlar")]]}
        return {"show": False, "inPlay": True, "searching": True, "server": os.getpid(), "share": overlay_shared,
                "alpha": settings["overlayAlpha"], "route": route_active, "gear": [settings["gearX"], settings["gearY"]],
                "bubbleX": settings["bubbleX"], "bubbleY": settings["bubbleY"], "face": settings["bubbleFace"],
                "language": settings["language"], "client": position["client"], "region": position["region"],
                "scale": position["scale"], "bubble": searching_bubble, **menu_payload(settings)}
    if (panel["menu"] or fast_scan) and status == "menu" and position.get("client"):
        return {"show": False, "inPlay": False, "server": os.getpid(), "share": overlay_shared, "route": route_active,
                "language": settings["language"], "client": position["client"], "scale": position["scale"],
                **menu_payload(settings)}
    if (not settings["overlayOn"] and not panel["menu"]) or status != "tracking":
        if fast_scan and position.get("client"):
            return {"show": False, "server": os.getpid(), "share": overlay_shared, "language": settings["language"],
                    "client": position["client"], "scale": position.get("scale", 1.0), **menu_payload(settings)}
        return {"show": False, "server": os.getpid()}
    here = (position["x"], position["y"])
    target = None
    if running and running["mapId"] == where["map"] and running["index"] < len(running["stops"]):
        stop = running["stops"][running["index"]]
        target = {"x": stop["x"], "y": stop["y"]}
    follow = followed_point()
    if follow:
        target = {"x": follow[2], "y": follow[3]}
    trail = target if target and settings["overlayTrail"] and settings["overlayOn"] else None  # route and follow alike
    asked = asked_point()
    if asked:  # the minimap ring shows which pin the question is about
        target = {"x": asked[2], "y": asked[3]}
    card = open_card()
    if card:
        target = {"x": card["x"], "y": card["y"]}
    on_surface = where["floor"] is None  # below ground every pin around is on the player's own floor
    pins = [{"x": p[2], "y": p[3], "label": p[1], "under": on_surface and underground(p[0], where["map"])} for p in points_near(here, extras=True)]
    if not settings["overlayOn"]:
        pins, target = [], None
    return {"show": True, "inPlay": True, "server": os.getpid(), "share": overlay_shared, "badge": settings["overlayBadge"],
            "alpha": settings["overlayAlpha"], "route": route_active, "gear": [settings["gearX"], settings["gearY"]],
            "card": card_view(card), "trail": trail, "bubbleX": settings["bubbleX"], "bubbleY": settings["bubbleY"],
            "face": settings["bubbleFace"], "language": settings["language"], "client": position["client"],
            "bubble": bubble_view(here, settings), "captured": position.get("captured", 0), "x": here[0], "y": here[1],
            "pins": pins, "target": target, "region": position["region"], "scale": position["scale"],
            "zoom": position.get("zoom", 1), **menu_payload(settings)}


def layout_char(code):
    """What the key prints on the active keyboard layout: on Turkish Q, 0xC0 is the " key left of 1, not `."""
    char = chr(ctypes.windll.user32.MapVirtualKeyW(code, MAPVK_VK_TO_CHAR) & 0xFFFF)
    return {"i": "İ"}.get(char, char.upper()) if char.isprintable() and char.strip() else None


def key_name(code):
    if code in OEM_KEYS:
        return layout_char(code) or KEY_NAMES[code]
    if code in KEY_NAMES:
        return KEY_NAMES[code]
    if 0x70 <= code <= 0x87:
        return f"F{code - 0x6F}"
    if 0x60 <= code <= 0x69:
        return f"Num {code - 0x60}"
    return chr(code)


def direction_of(here, point):
    angle = math.degrees(math.atan2(point[3] - here[1], point[2] - here[0]))
    return tr(DIRECTIONS[round(angle / 45) % 8])


def pin_bubble(here, point):
    label = teyvat_labels[str(point[1])]
    distance = round(dist((point[2], point[3]), here))
    word = tr(KIND_WORDS[label["kind"]]) if "culus" in label["name"] or label["kind"] != "oculus" else label["name"]  # Crimson Agate is no oculus
    below = where["floor"] is None and underground(point[0], where["map"])
    return {"title": say("{0} {1} var!", direction_of(here, point), word),
            "text": f"{label['name']} · {distance} m" + (f" · {tr('yeraltında')}" if below else "")}


def roam_view(here):
    """Announces the closest open pin for a few seconds each time a new one comes into range."""
    settings = store["settings"]
    points = points_near(here)
    point = min(points, key=lambda p: dist((p[2], p[3]), here), default=None)
    radius = settings["roamRadius"]
    if not point or dist((point[2], point[3]), here) > radius:
        return None
    if point[0] != roam["id"] or panel["card"]:  # reading the card must not use up the announcement
        roam.update(id=point[0], until=time.time() + ROAM_SECONDS)
    if time.time() > roam["until"]:
        return None
    return dict(pin_bubble(here, point), keys=[[key_name(settings["keyFollow"]), tr("Takip et")]], corner=key_name(settings["keyCard"]))


def bubble_view(here, settings):
    """What Paimon says right now: a fresh mark, a pin beside you, then the route or what is nearby."""
    if not settings["overlayBubble"]:
        return None
    done_key, skip_key, back_key, card_key, follow_key = (
        key_name(settings[key]) for key in ("keyDone", "keySkip", "keyBack", "keyCard", "keyFollow"))
    if current_notice():
        keys = [[back_key, tr("Geri al")]] if notice["name"] else []
        return {"title": say("{0} not aldı!", face_name()) if notice["name"] else tr("Tamamdır!"), "text": notice["name"] or notice["text"], "keys": keys}
    asked = asked_point()
    if asked:
        name = teyvat_labels[str(asked[1])]["name"]
        distance = round(dist((asked[2], asked[3]), here))
        return {"title": say("{0}: {1}", direction_of(here, asked), tr(question["title"])), "text": f"{name} · {distance} m",
                "keys": [[done_key, tr("Evet")]], "corner": card_key}
    follow = followed_point()
    if follow:
        return dict(pin_bubble(here, follow), keys=[[done_key, tr("Aldım")], [follow_key, tr("Bırak")]], corner=card_key)
    with lock:
        running = store["route"]
    if running and running["index"] < len(running["stops"]):  # the mark key belongs to the route here
        return route_bubble(here, running, done_key, skip_key, back_key, card_key) if settings["overlayGuide"] else None
    if settings["overlayHint"]:
        point = nearest_open(here, TEYVAT_KINDS, NAME_RADIUS)
        if point:
            name = teyvat_labels[str(point[1])]["name"]
            text = f"{name} · {round(dist((point[2], point[3]), here))} m"
            keys = [[done_key, tr("İşaretle")], [follow_key, tr("Takip et")]]  # nothing to undo yet; a fresh mark offers it
            return {"title": tr("Burada bir şey var!"), "text": text, "keys": keys, "corner": card_key}
    return roam_view(here) if settings["overlayRoam"] else None


def route_bubble(here, running, done_key, skip_key, back_key, card_key):
    stop = running["stops"][running["index"]]
    distance = round(dist((stop["x"], stop["y"]), here))
    index, total = running["index"], len(running["stops"])
    teleport = stop["teleport"] and distance > TELEPORT_HINT_DISTANCE
    return {"title": tr("Önce ışınlan") if teleport else tr("Sıradaki hedef"), "text": f"{stop['name']} · {distance} m",
            "keys": [[done_key, tr("Aldım")], [skip_key, tr("Atla")], [back_key, tr("Geri al")]], "corner": card_key,
            "progress": index / total, "count": f"{index + 1}/{total}"}


def mark_nearest():
    """Marks the closest open pin around the player. Returns False when there is none."""
    position = fresh_position()
    if not position:
        return False
    point = nearest_open(position, TEYVAT_KINDS, NEAR_RADIUS) or puzzle_to_confirm(position)
    if point:
        collect_automatically(point)
    return bool(point)


def start_route(map_id, ids):
    data = json.loads((ROOT / "data" / f"map_{map_id}.json").read_text(encoding="utf8"))
    wanted = set(ids)
    points = [
        {"id": p[0], "x": p[2], "y": p[3], "name": data["labels"][str(p[1])]["name"], "group": p[5]}
        for p in data["points"] if p[0] in wanted
    ]
    start = fresh_position() if map_id == where["map"] else None
    stops = route.plan(points, data["waypoints"], start)
    with lock:
        store["route"] = {"mapId": map_id, "stops": stops, "index": 0}
        save_progress()
        return route_view()


def open_groups():
    """Open pins of the kinds shown on the minimap on the current map: {region id: {sub-area index: [ids]}}."""
    with lock:
        collected = set(store["collected"])
        settings = dict(store["settings"])
    map_id = where["map"]
    groups = {}
    for p in load_points(map_id):
        if p[0] not in collected and settings[OVERLAY_KIND_SETTINGS[teyvat_labels[str(p[1])]["kind"]]]:
            area = p[4] if (map_id == TEYVAT_MAP_ID and p[4] in AREA_NAMES) else (0 if map_id != TEYVAT_MAP_ID else None)
            if area is not None:
                groups.setdefault(area, {}).setdefault(p[5], []).append(p[0])
    return groups


def map_title(map_id):
    try:
        meta = json.loads((ROOT / "data" / "meta.json").read_text(encoding="utf8"))
        return next((m["name"] for m in meta["maps"] if m["id"] == map_id), str(map_id))
    except (OSError, ValueError):
        return str(map_id)


def sub_name(index):
    if where["map"] == TEYVAT_MAP_ID and 0 <= index < len(teyvat_anchors):
        return teyvat_anchors[index]["name"]
    return tr("Diğer")


def pick_here():
    """The menu opens on the region and sub-area the player stands in."""
    here = fresh_position()
    if not here:
        return
    if where["map"] != TEYVAT_MAP_ID:
        route_pick.update(area=0, sub=None)
        return
    nearest = min(load_teyvat_points(), key=lambda p: dist((p[2], p[3]), here))
    route_pick.update(area=nearest[4], sub=nearest[5])


def pick_view():
    groups = open_groups()
    if where["map"] != TEYVAT_MAP_ID:
        subs = groups.get(0) or {}
        count = sum(len(ids) for ids in subs.values())
        return {"area": map_title(where["map"]), "sub": tr("Tümü"), "count": count}
    areas = [area for area in AREA_NAMES if area in groups]
    if not areas:
        return {"area": tr("Açık nokta yok"), "sub": "–", "count": 0}
    area = route_pick["area"] if route_pick["area"] in groups else areas[0]
    subs = groups[area]
    sub = route_pick["sub"] if route_pick["sub"] in subs else None
    count = len(subs[sub]) if sub is not None else sum(len(ids) for ids in subs.values())
    return {"area": AREA_NAMES[area], "sub": sub_name(sub) if sub is not None else tr("Tümü"), "count": count}


def step_pick(field, step):
    if where["map"] != TEYVAT_MAP_ID:
        return
    groups = open_groups()
    areas = [area for area in AREA_NAMES if area in groups]
    if not areas:
        return
    area = route_pick["area"] if route_pick["area"] in groups else areas[0]
    if field == "area":
        route_pick.update(area=areas[(areas.index(area) + step) % len(areas)], sub=None)
        return
    subs = [None, *sorted(groups[area], key=sub_name)]  # None is the whole region
    current = route_pick["sub"] if route_pick["sub"] in subs else None
    route_pick.update(area=area, sub=subs[(subs.index(current) + step) % len(subs)])


def start_picked_route():
    groups = open_groups()
    map_id = where["map"]
    if map_id != TEYVAT_MAP_ID:
        subs = groups.get(0) or {}
        ids = [i for group in subs.values() for i in group]
        if not ids:
            return show_notice(tr("Burada açık nokta kalmadı"))
        show_notice(say("Rota hazırlanıyor: {0} nokta", len(ids)))
        start_route(map_id, ids)
        show_notice(say("{0}: {1} nokta", map_title(map_id), len(ids)))
        return
    area = route_pick["area"]
    if area not in groups:
        return show_notice(tr("Burada açık nokta kalmadı"))
    sub = route_pick["sub"]
    ids = groups[area][sub] if sub in groups[area] else [i for group in groups[area].values() for i in group]
    show_notice(say("Rota hazırlanıyor: {0} nokta", len(ids)))  # a whole region takes a few seconds
    start_route(TEYVAT_MAP_ID, ids)
    name = sub_name(sub) if sub in groups[area] else AREA_NAMES[area]
    show_notice(say("{0}: {1} nokta", name, len(ids)))


def stop_route():
    with lock:
        store["route"] = None
        save_progress()


def route_view():
    """Call with lock held. The part of the route the mini window needs."""
    current = store["route"]
    if not current:
        return {"active": False, "rev": store["rev"]}
    index = current["index"]
    settings = store["settings"]
    return {
        "active": True,
        "keys": say("{0} aldım · {1} atla · {2} geri", key_name(settings["keyDone"]), key_name(settings["keySkip"]), key_name(settings["keyBack"])),
        "rev": store["rev"],
        "mapId": current["mapId"],
        "index": index,
        "total": len(current["stops"]),
        "stops": current["stops"][index:index + 4],
    }


def step_route(action):
    with lock:
        current = store["route"]
        if not current:
            return False
        index = current["index"]
        total = len(current["stops"])
        if action == "back":
            if index == 0:
                return False
            current["index"] = index - 1
            stop_id = current["stops"][index - 1]["id"]
            store["collected"] = [i for i in store["collected"] if i != stop_id]
        else:
            if index >= total:
                return False
            if action == "done":
                stop_id = current["stops"][index]["id"]
                store["collected"] = sorted(set(store["collected"]) | {stop_id})
            current["index"] = index + 1
        save_progress()
        return True


def update_settings(changes):
    with lock:
        known = {key: value for key, value in changes.items()
                 if key in DEFAULT_SETTINGS and type(value) is type(DEFAULT_SETTINGS[key])}
        store["settings"].update(known)
        save_progress()
        result = dict(store["settings"])
    return result


def key_names():
    with lock:
        return {str(store["settings"][key]): key_name(store["settings"][key]) for key in KEY_SETTINGS}


def key_bindings():
    with lock:
        return {store["settings"][key]: action for key, action in KEY_SETTINGS.items()}


def show_notice(text, name=""):
    notice.update(text=text, name=name, until=time.time() + NOTICE_SECONDS)


def current_notice():
    return notice["text"] if time.time() < notice["until"] else ""


def play(kind):
    """kind is "ok" for a mark that worked, "no" for a press that did nothing."""
    sounds.play(kind, store["settings"]["soundVolume"])


def live_position():
    """Where the player is right now, or None when the last reading is too old to act on."""
    position = current_position()
    fresh = time.time() - position.get("captured", 0) < AUTO_POSITION_SECONDS
    return (position["x"], position["y"]) if position.get("status") == "tracking" and fresh else None


def nearest_open(here, kinds, radius):
    with lock:
        collected = set(store["collected"])
    points = [p for p in here_points()
              if abs(p[2] - here[0]) <= radius and abs(p[3] - here[1]) <= radius
              and p[0] not in collected and teyvat_labels[str(p[1])]["kind"] in kinds]
    found = min(points, key=lambda p: dist((p[2], p[3]), here), default=None)
    return found if found and dist((found[2], found[3]), here) <= radius else None


def collect_automatically(point):
    global last_auto
    last_auto = time.time()
    apply_marks([point[0]], [])
    auto_marks.append(point[0])
    del auto_marks[:-UNDO_LIMIT]
    with lock:
        running = store["route"]
    if running and running["index"] < len(running["stops"]) and running["stops"][running["index"]]["id"] == point[0]:
        step_route("skip")
    name = teyvat_labels[str(point[1])]["name"]
    show_notice(say("Toplandı: {0}", name), say("{0} işaretlendi", name))
    if store["settings"]["autoSound"]:
        play("ok")


def record_press(here):
    """Debug only (--debug): keeps what the screen shows at an interact press, to tell chests from pickups."""
    if not paths.DEBUG:
        return
    global last_record
    point = nearest_open(here, ("chest", "puzzle"), PRESS_RECORD_RADIUS)
    client = current_position().get("client")
    folder = ROOT / "data" / "presses"
    folder.mkdir(exist_ok=True)
    if not point or not client or len(list(folder.glob("*.jpg"))) >= PRESS_RECORD_LIMIT:
        return
    if time.time() - last_record < PRESS_RECORD_GAP:
        return
    last_record = time.time()
    left, top, width, height = client
    area = {"left": left, "top": top + height * 15 // 100, "width": width, "height": height * 70 // 100}
    name = re.sub(r"\W+", "_", teyvat_labels[str(point[1])]["name"])
    distance = round(dist((point[2], point[3]), here))
    stamp = int(time.time())

    def run():
        import cv2
        import mss
        import numpy as np

        with mss.mss() as screen:
            for suffix, delay in (("a", 0), ("b", PRESS_RECORD_DELAY)):
                time.sleep(delay)
                shot = np.array(screen.grab(area))[:, :, :3]
                small = cv2.resize(shot, None, fx=0.6, fy=0.6, interpolation=cv2.INTER_AREA)
                cv2.imwrite(str(folder / f"{stamp}_{name}_{distance}m_{suffix}.jpg"), small, [cv2.IMWRITE_JPEG_QUALITY, 85])

    threading.Thread(target=run, daemon=True).start()


def recent_position():
    """The last good reading. A puzzle's camera or a menu can hide the minimap for a moment."""
    position = current_position()
    fresh = time.time() - position.get("captured", 0) < RECENT_POSITION_SECONDS
    return (position["x"], position["y"]) if fresh and position.get("x") is not None else None


def puzzle_to_confirm(here):
    """The last puzzle the player stood at, while it could still be the one just finished."""
    point = recent_puzzle["point"]
    if not point or time.time() - recent_puzzle["time"] > RECENT_PUZZLE_SECONDS:
        return None
    with lock:
        collected = point[0] in store["collected"]
    return None if collected or dist((point[2], point[3]), here) > RECENT_PUZZLE_RADIUS else point


def ask_about(point, title):
    """Asks once: repeated presses keep a question as it is, an ignored one rests for a while."""
    now = time.time()
    if question["point"] == point and now < question["until"]:
        return True
    if now < asked_recently.get(point[0], 0):
        return False
    asked_recently[point[0]] = now + ASK_SNOOZE_SECONDS
    question.update(point=point, title=title, until=now + ASK_SECONDS)
    return True


def asked_point():
    if time.time() > question["until"]:
        return None
    with lock:
        return None if question["point"][0] in store["collected"] else question["point"]


def log_press(here, decision):
    """Debug only (--debug): explains each interact press while chest detection is being tuned."""
    if not paths.DEBUG:
        return
    position = current_position()
    line = f"{time.strftime('%H:%M:%S')} {position.get('status')} {here} {decision}\n"
    with open(ROOT / "data" / "presses.log", "a", encoding="utf8") as log:
        log.write(line)


def near_chest():
    here = live_position()
    if not here or not tracker.game_has_focus():
        return False
    return nearest_open(here, ("chest",), PROMPT_ASK_RADIUS) is not None or puzzle_to_confirm(here) is not None


def near_oculus():
    """Returns the label id of an open oculus near the player, or None."""
    if store["settings"].get("autoOculus", "auto") == "off":
        return None
    here = live_position()
    if not here or not tracker.game_has_focus():
        return None
    point = nearest_open(here, ("oculus",), OCULUS_AUTO_RADIUS)
    return point[1] if point else None


def open_oculi():
    """Open oculus pins within Genshin's minimap star radar range (~55m), for star-disappearance pickup detection."""
    if store["settings"].get("autoOculus", "auto") == "off":
        return []
    here = live_position()
    if not here:
        return []
    with lock:
        collected = set(store["collected"])
    return [(p[0], p[1], p[2], p[3]) for p in here_points()
            if p[0] not in collected and teyvat_labels[str(p[1])]["kind"] == "oculus"
            and abs(p[2] - here[0]) <= 55 and abs(p[3] - here[1]) <= 55]


def on_oculus_seen(label_id, point_id=None):
    """Called when either the left-side pickup toast shows this oculus icon OR its minimap white star vanishes."""
    mode = store["settings"].get("autoOculus", "auto")
    if mode == "off" or time.time() - last_auto < AUTO_COOLDOWN:
        return
    here = recent_position()
    if not here:
        return
    with lock:
        collected = set(store["collected"])
    if point_id is not None:
        point = next((p for p in here_points() if p[0] == point_id and p[0] not in collected), None)
    else:
        candidates = [p for p in here_points() if p[1] == label_id and p[0] not in collected
                      and dist((p[2], p[3]), here) <= OCULUS_AUTO_RADIUS]
        point = min(candidates, key=lambda p: dist((p[2], p[3]), here), default=None)
    if not point:
        return
    if mode == "ask":
        ask_about(point, "Bu oculusu aldın mı?")
    else:
        collect_automatically(point)


def on_interact():
    """The interact key beside a chest may be a chest or a pickup, so by default Paimon asks."""
    mode = store["settings"]["autoChest"]
    here = recent_position()
    if not here:
        return log_press(here, "konum yok")
    record_press(here)
    if mode == "off" or time.time() - last_auto < AUTO_COOLDOWN:
        return log_press(here, f"atlandi mod={mode}")
    prompt_seen = position_tracker and time.time() - position_tracker.prompt_time < PROMPT_SECONDS
    if prompt_seen:
        point = nearest_open(here, ("chest",), PROMPT_RADIUS)
        if point:
            collect_automatically(point)
            return log_press(here, f"sandik yazisi, isaretlendi {point[0]}")
        point = nearest_open(here, ("chest",), PROMPT_ASK_RADIUS)
        if point:  # a chest was opened, but this pin may be another one nearby
            shown = ask_about(point, "Bu sandığı açtın mı?")
            return log_press(here, f"sandik yazisi, uzak sandik {point[0]} soruldu={shown}")
        puzzle = puzzle_to_confirm(here)  # a chest with no pin here: most likely this puzzle's reward
        if puzzle:
            shown = ask_about(puzzle, "Bunu mu bitirdin?")
            return log_press(here, f"sandik yazisi, bulmaca {puzzle[0]} soruldu={shown}")
        return log_press(here, "sandik yazisi var, yakinda nokta yok")
    point = nearest_open(here, ("chest",), CHEST_RADIUS)
    if point:
        shown = ask_about(point, "Bu sandığı açtın mı?")
        return log_press(here, f"sandik {point[0]} soruldu={shown}")
    return log_press(here, "nokta yok")


def watch_position():
    while True:
        here = live_position()
        puzzle = nearest_open(here, ("puzzle",), NAME_RADIUS) if here else None
        if puzzle:
            recent_puzzle.update(point=puzzle, time=time.time())
        time.sleep(0.2)


def undo_auto_mark():
    if not auto_marks:
        return False
    point_id = auto_marks.pop()
    with lock:
        running = store["route"]
    if running and running["index"] > 0 and running["stops"][running["index"] - 1]["id"] == point_id:
        step_route("back")  # also returns the route to that stop
    else:
        apply_marks([], [point_id])
    show_notice(tr("Son işaret geri alındı"))
    return True


def mini_position():
    """A second screen when there is one, otherwise a corner the game leaves mostly empty."""
    import mss

    with mss.mss() as screen:
        monitors = screen.monitors[1:]
    others = [m for m in monitors if m["left"] != 0 or m["top"] != 0]
    if others:
        other = others[0]
        return other["left"] + other["width"] - hotkeys.MINI_WIDTH - MINI_MARGIN, other["top"] + MINI_MARGIN
    main_screen = monitors[0]
    return MINI_MARGIN, main_screen["height"] - hotkeys.MINI_HEIGHT - 2 * MINI_MARGIN


def check_release_now():
    """Checks GitHub Releases (packaged EXE) or git remote (source clone) and refreshes release_state."""
    if paths.FROZEN:
        info = updater.check_release()
        release_state.update(info)
        if info.get("available"):
            show_notice(say("Yeni sürüm hazır: v{0}", info["latest"]), tr("Tepsiden veya Ayarlar'dan güncelle"))
        return dict(release_state)
    if updater.update(ROOT):
        show_notice(tr("Yeni sürüm indirildi"), tr("Yeniden başlatınca geçerli olur"))
    return dict(release_state)


def keep_updated():
    """Checks for updates 20s after startup and every 6 hours."""
    time.sleep(UPDATE_FIRST_SECONDS)
    while True:
        check_release_now()
        time.sleep(UPDATE_EVERY_SECONDS)


def code_changed():
    """True when the files on disk are newer than this running copy."""
    if paths.FROZEN:
        return False
    return any(path.stat().st_mtime > STARTED for path in paths.SRC_DIR.glob("*.py"))


def closest_pin(here):
    """The pin Paimon is talking about: the closest one shown on the overlay, or any open one."""
    point = min(points_near(here), key=lambda p: dist((p[2], p[3]), here), default=None)
    if point and dist((point[2], point[3]), here) <= CARD_RADIUS:
        return point
    return nearest_open(here, TEYVAT_KINDS, CARD_RADIUS)


def is_collected(point_id):
    with lock:
        return point_id in store["collected"]


def open_card():
    """The card on screen. Opening its chest closes it."""
    if panel["card"] and is_collected(panel["card"]["id"]):
        panel["card"] = None
    return panel["card"]


def followed_point():
    """The pin being followed. Collecting it, by any means, ends the following."""
    if followed["id"] is None:
        return None
    if is_collected(followed["id"]):
        followed["id"] = None
        return None
    return next((p for p in load_points(where["map"]) if p[0] == followed["id"]), None)


def toggle_follow():
    """Keeps a pin on Paimon's bubble and the minimap ring until it is collected or dropped."""
    if followed_point():
        followed["id"] = None
        return show_notice(tr("Takip bırakıldı"))
    here = recent_position()
    card = open_card()
    if card or asked_point():
        followed["id"] = card["id"] if card else asked_point()[0]
    else:
        point = closest_pin(here) if here else None
        if not point:
            return show_notice(tr("Yakında takip edilecek nokta yok"))
        followed["id"] = point[0]
    question["until"] = 0
    play("ok")
    return None


def toggle_card():
    """Shows the photo of the pin in question, the route target or the closest pin."""
    if open_card():
        panel["card"] = None
        return
    here = recent_position()
    point = asked_point() or followed_point()
    with lock:
        running = store["route"]
    if not point and not (running and running["mapId"] == where["map"] and running["index"] < len(running["stops"])) and here:
        point = closest_pin(here)
    if point:
        point_id, name, x, y = point[0], teyvat_labels[str(point[1])]["name"], point[2], point[3]
    elif running and running["mapId"] == where["map"] and running["index"] < len(running["stops"]):
        stop = running["stops"][running["index"]]
        point_id, name, x, y = stop["id"], stop["name"], stop["x"], stop["y"]
    else:
        return show_notice(tr("Yakında gösterilecek nokta yok"))
    show_card(where["map"], point_id, name, x, y)


def show_card(map_id, point_id, name, x, y):
    """Opens the photo card of a pin; photos and words from HoYoLAB and AppSample arrive in the background."""
    panel["card"] = {"id": point_id, "title": name, "text": "", "img": "", "summary": "", "photos": [], "waiting": 2, "x": x, "y": y, "map": map_id}

    def arrived(**changes):
        with card_lock:
            card = panel["card"]
            if card and card["id"] == point_id:
                panel["card"] = {**card, **changes, "waiting": card["waiting"] - 1}

    def load_official():
        try:
            info = fetch_point(map_id, point_id)
        except OSError:
            return arrived()
        arrived(text=info["content"], img=info["img"])

    def load_site():
        link = (site_links["links"] or {}).get(str(point_id))
        if link and point_id not in site_stories:
            try:
                site_stories[point_id] = appsample.point_story(link)
            except (OSError, ValueError, KeyError):
                pass
        story = site_stories.get(point_id, {})
        arrived(summary=story.get("summary", ""), photos=story.get("photos", []))

    threading.Thread(target=load_official, daemon=True).start()
    threading.Thread(target=load_site, daemon=True).start()


VIDEO_ID = re.compile(r"^[\w-]{11}$")
VIDEO_TITLE = "Velshin Video"  # the player page's title, how its window is found
VIDEO_WIDTH = 0.5  # of the game window's width
VIDEO_BAR_1080P = 34  # the player's own top bar with its close button
video = {"window": None, "serial": 0}


def video_rect():
    """Where the player sits: over the middle of the game window, or of the main screen without a game.
    Returns ((left, top, width, height), the game window or None)."""
    found = tracker.find_game_window() if tracker else None
    user32 = ctypes.windll.user32
    left, top, width, height = found[1] if found else (0, 0, user32.GetSystemMetrics(0), user32.GetSystemMetrics(1))
    video_width = int(width * VIDEO_WIDTH)
    video_height = int(video_width * 9 / 16 + VIDEO_BAR_1080P * height / 1080)
    return (left + (width - video_width) // 2, top + (height - video_height) // 2, video_width, video_height), found[0] if found else None


def open_video(video_id, rect=None):
    """Plays a player's video in a bare window laid over the card's photo, so it plays inside the card; the game
    keeps the keyboard. The game's own picture can not hold it: that would mean writing into the game.
    rect: the photo on screen (left, top, width, height); the overlay keeps the window on it while the card moves."""
    browser = hotkeys.find_browser()
    if not browser:
        return False
    close_video()
    middle, game = video_rect()
    rect = rect or middle
    video["serial"] += 1
    serial = video["serial"]
    subprocess.Popen([browser, f"--app=http://{HOST}:{PORT}/video.html?id={video_id}&lang={store['settings']['language']}&bare={int(rect is not middle)}&w={rect[2]}&h={rect[3]}",
                      f"--window-size={rect[2]},{rect[3]}", f"--window-position={rect[0]},{rect[1]}",
                      f"--user-data-dir={ROOT / 'data' / 'mini-profile'}", "--autoplay-policy=no-user-gesture-required", *hotkeys.BROWSER_FLAGS])

    def settle():
        window = hotkeys.float_window(VIDEO_TITLE, rect, game)
        if serial == video["serial"]:
            video["window"] = window
        else:  # another video was asked for meanwhile
            hotkeys.close_window(window)
    threading.Thread(target=settle, daemon=True).start()
    return True


def close_video():
    hotkeys.close_window(video["window"])
    video["window"] = None


def video_open():
    """While the player covers the middle of the opened map, the map's motion can not be read."""
    return bool(video["window"]) and bool(ctypes.windll.user32.IsWindow(video["window"]))


def card_view(card):
    """The card as drawn: the chosen source's photos and words first, the other's after them."""
    if not card:
        return None
    official = [{"url": card["img"], "note": ""}] if card["img"] else []
    site_first = store["settings"]["cardSource"] == "appsample"
    photos = card["photos"] + official if site_first else official + card["photos"]
    words = (card["summary"], card["text"]) if site_first else (card["text"], card["summary"])
    return {"id": card["id"], "title": card["title"], "text": words[0] or words[1], "photos": photos, "loading": card["waiting"] > 0,
            "x": card["x"], "y": card["y"], "map": card["map"]}


def load_faces():
    """Paimon and every playable character, from a public game data site; the list is kept for a month."""
    fresh = FACE_LIST_FILE.exists() and time.time() - FACE_LIST_FILE.stat().st_mtime < FACE_LIST_DAYS * 86400
    if not fresh:
        try:
            request = urllib.request.Request(FACES_URL, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(request, timeout=20) as response:
                items = json.load(response)["data"]["items"].values()
            names = {}
            for item in items:
                names.setdefault(item["icon"], TRAVELER_NAMES.get(item["icon"], item["name"]))
            listing = [{"icon": PAIMON_FACE, "name": "Paimon"}]
            listing += sorted(({"icon": icon, "name": name} for icon, name in names.items() if icon != PAIMON_FACE), key=lambda face: face["name"])
            FACE_LIST_FILE.write_text(json.dumps(listing, ensure_ascii=False), encoding="utf8")
        except (OSError, ValueError, KeyError, AttributeError):
            pass
    if FACE_LIST_FILE.exists():
        faces["list"] = json.loads(FACE_LIST_FILE.read_text(encoding="utf8"))


def face_name():
    icon = store["settings"]["bubbleFace"]
    return next((face["name"] for face in faces["list"] if face["icon"] == icon), "Paimon")


def load_site_links():
    """AppSample markers matched to ours; matching takes a minute, so a separate quiet process does it once a week."""
    if not appsample:
        return
    if appsample.links_stale():
        try:
            subprocess.run(paths.spawn_command("appsample"), timeout=900,
                           creationflags=subprocess.CREATE_NO_WINDOW | subprocess.BELOW_NORMAL_PRIORITY_CLASS)
        except (OSError, subprocess.SubprocessError):
            pass
    site_links["links"] = appsample.saved_links()


def click_pin(body):
    """A click on a pin of the opened map: left opens its card, right marks it found or takes the mark back."""
    point_id, map_id = int(body["id"]), int(body["map"])
    if body.get("button") == "right":
        if is_collected(point_id):
            apply_marks([], [point_id])
            bigmap_marked.pop(point_id, None)
            play("no")
        else:
            apply_marks([point_id], [])
            bigmap_marked[point_id] = {"id": point_id, "x": float(body["x"]), "y": float(body["y"]), "label": int(body["label"]), "map": map_id}
            play("ok")
        return
    card = open_card()
    if card and card["id"] == point_id:
        panel["card"] = None
        return
    load_points(map_id)  # merges its labels
    if str(body["label"]) not in teyvat_labels:
        load_extra_cells(map_id)  # an enemy or material from the page filters
    label = teyvat_labels.get(str(body["label"]), {})
    show_card(map_id, point_id, label.get("name", ""), float(body["x"]), float(body["y"]))


def toggle_share():
    global overlay_shared
    overlay_shared = not overlay_shared
    return overlay_shared


def toggle_menu(force=None):
    panel["menu"] = (not panel["menu"]) if force is None else bool(force)
    if panel["menu"]:
        pick_here()


def on_hotkey(action):
    if action == "interact":
        return on_interact()
    if action == "menu":
        return toggle_menu()
    if action == "overlay":
        update_settings({"overlayOn": not store["settings"]["overlayOn"]})
        return None
    status = current_position().get("status")
    if time.time() - teyvat_seen["time"] > TEYVAT_GRACE:  # not in Teyvat, so the press is meant for the game
        return None
    if status in ("menu", "hidden"):  # chat, a menu or the map is open: the letters are being typed or belong to the game
        return None
    if action == "card":
        return toggle_card()
    if action == "follow":
        return toggle_follow()
    if action == "back" and undo_auto_mark():
        play("no")
        return None
    asked = asked_point() if action == "done" else None
    if asked:
        question["until"] = 0
        collect_automatically(asked)
        return None
    follow = followed_point() if action == "done" else None
    if follow:
        collect_automatically(follow)
        return None
    with lock:
        running = store["route"]
        stop = running["stops"][running["index"]] if running and running["index"] < len(running["stops"]) else None
    if running:
        changed = step_route(action)
        if changed and action == "done" and stop:
            auto_marks.append(stop["id"])
            show_notice(say("Toplandı: {0}", stop["name"]), say("{0} işaretlendi", stop["name"]))
    else:
        changed = action == "done" and mark_nearest()
    if changed:  # a press that did nothing stays silent
        play("ok" if action == "done" else "no")
    return None


async def fetch_account():
    import genshin

    config = json.loads(HOYOLAB_FILE.read_text(encoding="utf-8-sig"))
    cookies = {key: config[key] for key in ("ltuid_v2", "ltmid_v2", "ltoken_v2")}
    client = genshin.Client(cookies, game=genshin.Game.GENSHIN)
    user = await client.get_partial_genshin_user(int(config["uid"]))
    return {
        "oculi": {str(label): getattr(user.stats, field) for label, field in OCULUS_FIELDS.items()},
        "chests": {field: getattr(user.stats, field) for field in CHEST_FIELDS},
        "exploration": [
            {
                "name": e.name,
                "explored": e.explored,
                "icon": e.icon,
                "cover": e.cover,
                "background": e.background_image,
                "areas": [{"name": a.name, "explored": a.explored} for a in e.area_exploration_list],
            }
            for e in user.explorations if e.parent_id == 0
        ],
    }


class Server(ThreadingHTTPServer):
    allow_reuse_address = False  # on Windows it would let two copies share the port silently


class Handler(SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def is_local_request(self):
        origin = self.headers.get("Origin")
        if self.headers.get("Host") not in ALLOWED_HOSTS:
            return False
        return origin is None or origin.split("://")[-1] in ALLOWED_HOSTS

    def read_json(self):
        length = int(self.headers.get("Content-Length", 0))
        return json.loads(self.rfile.read(length)) if length else {}

    def send_json(self, status, body):
        payload = json.dumps(body, ensure_ascii=False).encode("utf8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(payload)

    def end_headers(self):
        if not self.path.startswith("/api/"):  # an update must show on the next launch
            self.send_header("Cache-Control", "no-cache")
        super().end_headers()

    def do_GET(self):
        if self.path == "/api/keynames":
            return self.send_json(200, {code: key_name(code) for code in OEM_KEYS})
        if self.path == "/api/backups":
            return self.send_json(200, list_backups())
        if self.path == "/api/progress":
            with lock:
                return self.send_json(200, {k: store[k] for k in ("collected", "account", "rev")})
        if self.path == "/api/route":
            with lock:
                return self.send_json(200, route_view())
        if self.path == "/api/position":
            return self.send_json(200, {**current_position(), "overlay": store["settings"]["overlayOn"],
                                        "language": store["settings"].get("language", "en"), "share": overlay_shared,
                                        "admin": hotkeys.is_admin(), "started": STARTED, "stale": code_changed(), "notice": current_notice(),
                                        "version": version.VERSION, "release": dict(release_state)})
        if self.path == "/api/update":
            return self.send_json(200, dict(release_state))
        if self.path == "/api/settings":
            with lock:
                return self.send_json(200, store["settings"])
        if self.path == "/api/faces":
            return self.send_json(200, faces["list"])
        if self.path == "/api/inventory":
            fs = position_tracker.fast_scan_status() if position_tracker else {"active": False}
            buffs = [{"id": k, "label": v["label"]} for k, v in optimizer.TEAM_BUFFS.items()]
            return self.send_json(200, {**optimizer.inventory_summary(), "fastScan": fs, "buffs": buffs})
        if self.path.startswith("/api/akasha"):
            from urllib.parse import parse_qs, urlparse
            qs = parse_qs(urlparse(self.path).query)
            uid = (qs.get("uid") or [store["settings"].get("akashaUid", "")])[0]
            force = (qs.get("force") or ["0"])[0] in ("1", "true")
            if not uid:
                return self.send_json(200, {"empty": True, "uid": ""})
            try:
                data = akasha.fetch_uid(uid, force=force)
                optimizer.import_from_enka(data)
                clean_uid = data["player"]["uid"]
                if store["settings"].get("akashaUid") != clean_uid:
                    update_settings({"akashaUid": clean_uid})
                return self.send_json(200, data)
            except ValueError as error:
                return self.send_json(400, {"error": str(error)})
            except Exception as error:
                return self.send_json(502, {"error": str(error)})
        if self.path.startswith("/api/overlay?pins="):  # the big map's pins the overlay already has
            return self.send_json(200, overlay_view(self.path.split("=", 1)[1]))
        if self.path == "/api/overlay":
            return self.send_json(200, overlay_view())
        point = POINT_PATH.match(self.path)
        if point:
            try:
                return self.send_json(200, fetch_point(int(point[1]), int(point[2])))
            except OSError as error:
                return self.send_json(502, {"error": str(error)})
        if self.path == "/app.ico":
            ico = paths.ICON_DIR / "app.ico"
            if ico.exists():
                payload = ico.read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "image/x-icon")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                return self.wfile.write(payload)
        if DATA_FILE.match(self.path):
            payload = (ROOT / self.path.lstrip("/")).read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            return self.wfile.write(payload)
        return super().do_GET()

    def do_PUT(self):
        if not self.is_local_request():
            return self.send_json(403, {"error": "forbidden"})
        if self.path == "/api/settings":
            return self.send_json(200, update_settings(self.read_json()))
        if self.path == "/api/account":
            return self.send_json(200, {"rev": set_account(self.read_json())})
        return self.send_json(404, {"error": "not found"})

    def do_POST(self):
        if not self.is_local_request():
            return self.send_json(403, {"error": "forbidden"})
        if self.path == "/api/marks":
            body = self.read_json()
            return self.send_json(200, {"rev": apply_marks(body.get("add", []), body.get("remove", []))})
        if self.path == "/api/route":
            body = self.read_json()
            return self.send_json(200, start_route(int(body["mapId"]), body["ids"]))
        if self.path == "/api/overlay/toggle":
            on_hotkey("overlay")
            return self.send_json(200, {"overlay": store["settings"]["overlayOn"]})
        if self.path == "/api/update/check":
            return self.send_json(200, check_release_now())
        if self.path == "/api/update/install":
            if not paths.FROZEN:
                return self.send_json(400, {"error": tr("Otomatik kurulum sadece EXE sürümünde çalışır.")})
            if release_state.get("installing"):
                return self.send_json(200, {"ok": True, "installing": True})
            url = release_state.get("assetUrl")
            if not url:
                info = check_release_now()
                url = info.get("assetUrl")
            if not url:
                return self.send_json(404, {"error": tr("İndirilebilir güncelleme paketi bulunamadı.")})
            release_state["installing"] = True
            try:
                updater.install_release(url, ROOT)
            except (OSError, RuntimeError, ValueError) as error:
                release_state["installing"] = False
                return self.send_json(502, {"error": str(error)})
            self.send_json(200, {"ok": True, "installing": True})
            threading.Thread(target=self.server.shutdown, daemon=True).start()
            return None
        if self.path in ("/api/shutdown", "/api/restart"):
            global restarting
            restarting = self.path == "/api/restart"
            self.send_json(200, {"ok": True})
            threading.Thread(target=self.server.shutdown, daemon=True).start()
            return None
        if self.path == "/api/overlay/menu":
            body = self.read_json()
            toggle_menu(body["open"] if isinstance(body, dict) and "open" in body else None)
            return self.send_json(200, panel)
        if self.path == "/api/backups/restore":
            rev = restore_backup(self.read_json().get("name", ""))
            return self.send_json(200 if rev else 404, {"rev": rev})
        if self.path == "/api/route/pick":
            body = self.read_json()
            step_pick(body.get("field", "area"), 1 if body.get("step", 1) > 0 else -1)
            return self.send_json(200, pick_view())
        if self.path == "/api/route/start":
            start_picked_route()
            return self.send_json(200, {"ok": True})
        if self.path == "/api/overlay/card/close":
            panel["card"] = None
            close_video()
            return self.send_json(200, {"ok": True})
        if self.path == "/api/overlay/video/close":
            close_video()
            return self.send_json(200, {"ok": True})
        if self.path == "/api/overlay/video":
            body = self.read_json()
            video_id, rect = str(body.get("id", "")), body.get("rect")
            if not VIDEO_ID.match(video_id):
                return self.send_json(400, {"error": "bad id"})
            if rect is not None and not (isinstance(rect, list) and len(rect) == 4 and all(isinstance(v, int) for v in rect)
                                         and rect[2] > 0 and rect[3] > 0):
                return self.send_json(400, {"error": "bad rect"})
            return self.send_json(200, {"opened": open_video(video_id, rect and tuple(rect))})
        if self.path == "/api/overlay/pin":
            click_pin(self.read_json())
            return self.send_json(200, {"ok": True})
        if self.path == "/api/overlay/share":
            return self.send_json(200, {"share": toggle_share()})
        if self.path == "/api/route/stop":
            stop_route()
            return self.send_json(200, {"ok": True})
        if self.path == "/api/route/step":
            return self.send_json(200, {"changed": step_route(self.read_json()["action"])})
        if self.path == "/api/mini":
            opened = hotkeys.open_mini(f"http://{HOST}:{PORT}/mini.html", ROOT / "data" / "mini-profile", mini_position())
            return self.send_json(200 if opened else 500, {"opened": opened})
        if self.path == "/api/hoyolab":
            return self.refresh_account()
        if self.path == "/api/official/import":
            return self.import_official()
        if self.path == "/api/appsample/import":
            return self.import_appsample()
        if self.path == "/api/inventory/hoyolab":
            if not HOYOLAB_FILE.exists():
                return self.send_json(400, {"error": tr("hoyolab.json bulunamadı. README'deki adımlara bak.")})
            try:
                return self.send_json(200, asyncio.run(optimizer.import_from_hoyolab_async(HOYOLAB_FILE)))
            except Exception as error:
                return self.send_json(502, {"error": str(error)})
        if self.path == "/api/inventory/good":
            try:
                return self.send_json(200, optimizer.import_from_good(self.read_json()))
            except (ValueError, KeyError, TypeError) as error:
                return self.send_json(400, {"error": str(error)})
        if self.path == "/api/inventory/fastscan":
            if not position_tracker:
                return self.send_json(500, {"error": "Tracker unavailable"})
            body = self.read_json()
            want = body.get("active")
            if want is None:
                want = not position_tracker.fast_scan_status().get("active")
            st = position_tracker.start_fast_scan() if want else position_tracker.stop_fast_scan()
            return self.send_json(200, {"fastScan": st, "summary": optimizer.inventory_summary()})
        if self.path == "/api/inventory/clear":
            src = (self.read_json() or {}).get("source")
            return self.send_json(200, optimizer.clear_inventory(src))
        if self.path == "/api/optimize":
            body = self.read_json()
            uid = body.get("uid") or store["settings"].get("akashaUid", "")
            char_id = int(body.get("characterId", 0))
            if not uid or not char_id:
                return self.send_json(400, {"error": "Missing UID or characterId"})
            try:
                data = akasha.fetch_uid(uid, force=False)
                ch = next((c for c in data.get("characters") or [] if int(c["id"]) == char_id), None)
                if not ch:
                    return self.send_json(404, {"error": "Character not found in showcase."})
                res = optimizer.optimize_character(
                    ch,
                    set_mode=body.get("setMode", "any"),
                    min_er=float(body.get("minEr", 100.0)),
                    allow_equipped=bool(body.get("allowEquipped", True)),
                    buffs=body.get("buffs") or [],
                )
                return self.send_json(200, res)
            except Exception as error:
                return self.send_json(500, {"error": str(error)})
        return self.send_json(404, {"error": "not found"})

    def import_appsample(self):
        if not appsample:
            return self.send_json(500, {"error": tr("Paket eksik: python -m pip install -r requirements.txt")})
        ids = self.read_json().get("ids", [])
        try:
            found, unmatched = appsample.to_official(ids)
        except OSError as error:
            return self.send_json(502, {"error": say("Site verisi indirilemedi: {0}", error)})
        if found:
            apply_marks(found, [])
        return self.send_json(200, {"count": len(found), "unmatched": unmatched})

    def import_official(self):
        if not HOYOLAB_FILE.exists():
            return self.send_json(400, {"error": tr("hoyolab.json bulunamadı.")})
        try:
            ids = fetch_official_marks()
        except (OSError, RuntimeError, KeyError) as error:
            return self.send_json(502, {"error": say("Resmi site hatası: {0}", error)})
        if ids:
            apply_marks(ids, [])
        return self.send_json(200, {"count": len(ids)})

    def refresh_account(self):
        if not HOYOLAB_FILE.exists():
            return self.send_json(400, {"error": tr("hoyolab.json bulunamadı. README'deki adımlara bak.")})
        try:
            account = asyncio.run(fetch_account())
        except Exception as error:
            return self.send_json(502, {"error": say("HoYoLAB hatası: {0}", error)})
        set_account(account)
        return self.send_json(200, account)


def open_server(handler):
    """A restarted copy waits for the old one to let go of the port."""
    tries = RESTART_TRIES if "--restarted" in sys.argv else 1
    for attempt in range(tries):
        try:
            return Server((HOST, PORT), handler)
        except OSError:
            if attempt == tries - 1:
                raise
            time.sleep(RESTART_WAIT)


def restart():
    """Runs with the same rights, so no Windows prompt appears; the window stays and reloads."""
    extra = [a for a in sys.argv[1:] if a not in ("--restarted", "--server")]
    subprocess.Popen([*paths.spawn_command("server"), *extra, "--restarted"], cwd=ROOT, creationflags=subprocess.CREATE_NO_WINDOW)


def ensure_initial_data():
    """First-run bootstrap for clean installs / portable EXE: downloads map pins and mosaics automatically."""
    (ROOT / "data").mkdir(parents=True, exist_ok=True)
    if not (ROOT / "data" / "meta.json").exists():
        import sync_map
        print("İlk açılış: harita verisi indiriliyor...")
        sync_map.main()
    if tracker and (not (ROOT / "data" / "mosaic_2.png").exists() or not (ROOT / "data" / "mosaic_fine_2.png").exists()):
        import build_mosaic
        print("İlk açılış: harita mozaiği hazırlanıyor...")
        build_mosaic.main(include_layers=False)


def on_uid_detected(uid):
    """Stores an auto-detected bottom-right Genshin UID once and prefetches Enka/Akasha builds in the background."""
    clean = "".join(ch for ch in str(uid or "") if ch.isdigit())
    if len(clean) < 9 or len(clean) > 10:
        return
    with lock:
        if str(store["settings"].get("akashaUid") or "").strip():
            return
        store["settings"]["akashaUid"] = clean
    save_progress()

    def prefetch():
        try:
            data = akasha.fetch_builds(clean, force=False)
            optimizer.import_from_enka(data)
        except Exception:
            pass

    threading.Thread(target=prefetch, daemon=True).start()


def main():
    global position_tracker
    ensure_initial_data()
    handler = partial(Handler, directory=str(ASSETS / "web"))
    try:
        server = open_server(handler)
    except OSError:
        sys.exit("Program zaten çalışıyor. Eski pencereyi kapatıp tekrar dene.")
    url = f"http://{HOST}:{PORT}/"
    print(f"Çalışıyor: {url}  (kapatmak için Ctrl+C)")
    load_teyvat_points()
    try:
        optimizer.cleanup_inventory()
    except Exception:
        pass
    threading.Thread(target=refresh_map_data, daemon=True).start()
    threading.Thread(target=load_site_links, daemon=True).start()
    threading.Thread(target=load_faces, daemon=True).start()
    threading.Thread(target=keep_updated, daemon=True).start()
    if tracker:
        position_tracker = tracker.Tracker(ROOT / "data" / "mosaic_2.png", ROOT / "data" / "last_minimap.png",
                                           overlay_pins, near_chest, video_open, near_oculus, on_oculus_seen, open_oculi,
                                           artifact_on=lambda: bool(store["settings"].get("overlayArtifact", True)),
                                           on_fast_capture=lambda: play("ok"),
                                           uid_needed=lambda: not str(store["settings"].get("akashaUid") or "").strip(),
                                           on_uid_detected=on_uid_detected)
        position_tracker.start()
        subprocess.Popen(paths.spawn_command("overlay", f"{url}api/overlay"))
        hotkeys.watch_keys(key_bindings, tracker.game_has_focus, on_hotkey)
        threading.Thread(target=watch_position, daemon=True).start()
    if "--no-browser" not in sys.argv:
        webbrowser.open(url)
    server.serve_forever()
    server.server_close()
    if restarting:
        restart()


if __name__ == "__main__":
    if "--log" in sys.argv:
        (ROOT / "data").mkdir(parents=True, exist_ok=True)
        sys.stdout = sys.stderr = open(ROOT / "data" / "server.log", "w", encoding="utf8", buffering=1)
    else:
        sys.stdout.reconfigure(encoding="utf8")
    main()
