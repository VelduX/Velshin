"""Finds the player on the map by matching the on-screen minimap against the official map.

Only reads the screen area of the minimap while the game window is visible. It never touches
the game process or its memory and never sends input.
"""
import ctypes
import json
import threading
import time
import urllib.request
import zlib
from ctypes import wintypes
from pathlib import Path

import cv2
import numpy as np

import paths

MINIMAP_SIZE_1080P = 212
MINIMAP_LEFT_1080P, MINIMAP_TOP_1080P = 62, 19
VISIBLE_SIZE_1080P = 176
UNITS_PER_MINIMAP_PIXEL = 1.667  # measured on real captures
CITY_ZOOM = 3  # the game enlarges the minimap this much inside cities
TRANSITION_ZOOMS = (1.5, 2.0, 2.5)  # smooth zoom ramp while walking in or out of a city
INNER_MASK_RATIO = 0.88  # drops the translucent outer rim where red combat glow and bright terrain bleed in
EDGE_MIN_PIXELS = 32
EDGE_LEAD_MIN = 0.16  # edge matches have much sharper peaks than grayscale, so a strong lead is reliable
COAST_MAX_SECONDS = 1.8  # brief phase-correlation coasting through combat red flashes, flat desert sand & zoom ramps
COAST_MIN_RESPONSE = 0.28
COARSE_SCALE, FINE_SCALE = 4, 2  # map units per mosaic pixel
LAYER_SCALE = 2  # map units per pixel of the underground floors and the separate maps
LAYER_ZOOMS = (1, 2, 3)  # underwater (1x), standard caves (2x), tight underground facilities/ruins (3x)
LAYER_TRANSITION_ZOOMS = (1.5, 2.5)  # smooth zoom ramp at cave entrances
LAYER_PAD = 80  # pixels of black around a floor, so the minimap still fits at its edge
LAYER_MARGIN = 180  # map units around a floor where it is still tried
LAYER_SWITCH_LEAD = 0.05  # another layer must beat the current one by this much
LAYER_SURE_SCORE, LAYER_MIN_LEAD = 0.75, 0.1  # real floors scored 0.65-0.92 and led other floors by 0.17 or more
# Far ahead of every other spot also counts when twice in a row: on the Frost Moon the game tints a zone orange and
# the real spot scored 0.575 while leading by 0.197 (2026-11-14), so the score alone lost the player there for minutes
LAYER_LEAD_SCORE, LAYER_STRONG_LEAD = 0.5, 0.15
SURFACE_MAP = 2  # Teyvat; floors lie inside it, the separate maps have their own coordinates
LAYER_SCAN_SECONDS = 0.15  # per tick; a whole scan at half detail takes about 2 s, so it is spread over ticks
LAYER_CANDIDATES = 5  # layers whose best spot is checked again at full detail
LAYER_REFINE_REACH = 300  # map units; the player moves while the scan runs

MIN_LEAD = 0.05  # the best spot must beat the runner-up by this much, or it may be chance
GLOBAL_MIN_SCORE = 0.62
SURE_SCORE = 0.7  # a global match this good needs no second frame to confirm it
# The lead decides: real city locks lead by 0.36 or more, wrong ones by 0.03 even at a score of 0.97.
CITY_MIN_SCORE, CITY_MIN_LEAD = 0.65, 0.2
CITY_SWITCH_LEAD = 0.1  # entering city zoom needs a clear best spot; staying in it does not
DOUBT_SCORE = 0.72  # a real lock scores above 0.8 on clean frames (0.65-0.71 in low-contrast desert with clear lead)
CITY_DOUBT_SCORE = 0.85  # some real cities score under this, so city rechecks stay rare
CITY_RECHECK_PAUSE = 30
RECHECK_PAUSE = 6.0  # seconds between global rechecks while still tracking so low-contrast desert never stutters
DOUBT_TICKS = 20  # weak AND ambiguous matches in a row before the whole map is searched again
SURE_LEAD = 0.1
JUMP_UNITS = 150
JUMP_CHECK_UNITS = 120  # farther than a player moves between frames
JUMP_SURE_SCORE = 0.75  # real teleports scored 0.75-0.94 on arrival
JUMP_AGREE_UNITS = 60
JUMP_CONFIRM_SECONDS = 0.8
JUMP_RECORD_LIMIT = 30
LOST_RECORD_LIMIT = 30  # minimaps kept from the moments tracking was lost in play, newest kept
CITY_CANDIDATES = 6
# The whole surface is scanned at half detail first and only the best spots at full: the full scan took 7.8 s once
# Teyvat grew to 9216x8192 coarse pixels (2026-11-10), and the tracker stands still while it runs
SURFACE_CANDIDATES, SURFACE_REFINE_UNITS = 8, 48
LOCAL_MIN_SCORE = 0.6  # below this a near match may be a wrong lock, so it does not count
LOCAL_REACH = 180  # map units the player can move between frames
TIGHT_REACH = 48  # tight frame-to-frame search while locked: stops sliding along straight borders & flat desert sand
NEAR_DEADZONE = 28.0  # zero distance bias for normal 1-frame movement (0..28u); penalty only stops 30-180u border slides
NEAR_DIST_PENALTY = 0.0012  # per-unit tiebreaker beyond NEAR_DEADZONE
UNDER_CHECK_PAUSE = 0.45  # seconds between speculative underground-floor checks while still locked on surface
# A weak match still holds when it is near and far ahead of any other spot: measured 2026-11-04, bright grass seen
# through the minimap's edge dropped real locks to 0.48-0.59 while they led by 0.21+; of 3960 searches in wrong
# places, 0.03% passed this, against 5% that pass LOCAL_MIN_SCORE alone
LOCAL_KEEP_SCORE, LOCAL_KEEP_LEAD, LOCAL_KEEP_UNITS = 0.42, 0.15, 40
# Once lost, the map the player was on is searched widely around the last spot first, at full detail: walking into
# a tinted zone of the Frost Moon lost the player 430 units on, where the whole-world scan never ranked the spot
NEAR_LOST_SECONDS, NEAR_LOST_EVERY, NEAR_LOST_REACH, NEAR_LOST_AGREE = 60, 0.5, 900, 80  # at 1500 the real spot no longer led by 0.15
NEAR_ONLY_SECONDS = 3  # only the wide search at first: a whole-world search in between held the tracker for 7 s
MIN_DETAIL = 7  # flat minimaps (open sea) match everywhere
ICON_SATURATION, ICON_BRIGHTNESS, ICON_SHADOW = 22, 225, 35
ARROW_HUE = (88, 105)
OVERLAY_BADGE_1080P = 12  # radius ignored around each pin the overlay drew on the minimap
LOST_AFTER_MISSES = 8  # tolerates brief combat red flashes or skill overlays without dropping the lock
RESUME_GRACE = 2.0  # seconds after a menu closes; the minimap fades back in and matches poorly
RESUME_WAYPOINT_EVERY = 0.75
HUD_MIN_SCORE = 0.6  # Paimon's icon scores above 0.88 in play and below 0.11 in menus
HUD_REFERENCE_FRAME = 283  # size of the minimap capture paimon.png was taken from
HUD_BRIGHT = 200
WAYPOINT_MIN_SCORE, WAYPOINT_MIN_LEAD = 0.72, 0.08
WAYPOINT_SLACK = 64  # map units a teleport can land away from its waypoint
GLOBAL_PAUSE = 1.8  # seconds of rest between whole-map searches (now ~0.5s with FFT)
TICK_SECONDS = 0.018  # ~55 Hz smooth live tracking (hybrid phaseCorrelate + periodic template anchor)
ANCHOR_INTERVAL = 0.085  # seconds between full template anchor corrections while phaseCorrelate holds smoothly
HYBRID_MIN_RESPONSE = 0.34  # minimum keyframe phaseCorrelate confidence to skip template matching on fast ticks
HYBRID_MAX_STEP = 32.0  # max predicted map-unit shift from keyframe before forcing an immediate anchor check
HYBRID_KEYFRAME_PX = 6.0  # minimap pixels moved before promoting a fresh phaseCorrelate keyframe
HYBRID_FUSE_MAX_DIST = 14.0  # blend phaseCorrelate + template smoothly when they agree within this many units
HYBRID_STILL_PX = 0.32  # phaseCorrelate shift below this = stationary (hold rock-solid zero jitter)
HYBRID_STILL_ANCHOR = 2.4  # anchor wobble inside this while stationary is ignored to prevent jitter
ROOTSIFT_CACHE_NAME = "teyvat_rootsift_v1.npz"
ROOTSIFT_BIN_UNITS = 240.0
ROOTSIFT_NMS_UNITS = 420.0
ROOTSIFT_RATIO = 0.78
GAME_TITLES = ("Genshin Impact", "原神")
MAP_CHECK_SECONDS, MAP_SETTLE_SECONDS = 5, 3
GA_ROOT = 2

BIGMAP_WIDTH = 1280  # the opened map is matched at this width, whatever the screen
BIGMAP_TILE = 512  # mosaic pixels per tile of map features
BIGMAP_TILE_LIMIT = 300  # tiles kept per map image, about 30 MB for the sharp mosaic
BIGMAP_BLACK = 6  # darker mosaic pixels lie outside the map
BIGMAP_FEATURES = 2500
BIGMAP_RATIO = 0.8
BIGMAP_RANSAC_UNITS = 3
BIGMAP_MIN_INLIERS, BIGMAP_SURE_INLIERS, BIGMAP_GLOBAL_INLIERS = 12, 40, 25  # real matches: 40-800, wrong ones under 22
BIGMAP_SCALES = (0.25, 6)  # map units per work pixel; the game zooms between about 0.64 and 3.85
BIGMAP_START_SCALE = 2
BIGMAP_FINE_BELOW = 1.5  # zoomed in further than this, the sharp mosaic matches better
BIGMAP_REACH = 0.75  # screen widths searched around the last view, half of it a margin for a drag
BIGMAP_PANELS = ((0, 0, 0.2, 0.3), (0.5, 0, 1, 0.08), (0.94, 0, 1, 1), (0, 0, 0.04, 1), (0.78, 0.88, 1, 1), (0, 0.88, 0.06, 1))
BIGMAP_RETRY = 0.65  # seconds before a full match is tried again on a non-map menu (inventory, character, etc.)
BIGMAP_OPEN_RETRY = 0.14  # quick retries right after entering menu mode so map fade-in never stalls for 1s
BIGMAP_OPEN_WINDOW = 1.2  # seconds of fast polling right after minimap disappears
BIGMAP_FLOW_AREA = (0.2, 0.2, 0.8, 0.8)  # share of the window followed every frame: 13 ms to capture at 1440p, the whole 43 ms
BIGMAP_LK = {"winSize": (15, 15), "maxLevel": 3, "criteria": (cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 30, 0.01)}
BIGMAP_FLOW_POINTS, BIGMAP_REFILL_BELOW, BIGMAP_FLOW_MIN = 200, 150, 30
BIGMAP_POINT_GAP = 12  # flow pixels between points
BIGMAP_BACK_ERROR = 1  # flow pixels a point may miss its start by when followed back
BIGMAP_FLOW_SLACK = 2  # window pixels a point may sit off the fitted zoom and offset
BIGMAP_CHECK_SECONDS = 0.5  # full match against drift while the map moves
BIGMAP_DRIFT_PIXELS = 1  # window pixels of drift worth correcting
# A weak full match may only nudge a map the flow already follows: on the Frost Moon's art, a grid of equal squares,
# weak matches land a square off and the icons jumped back and forth with every check (2026-11-05)
BIGMAP_WEAK_DRIFT_PIXELS = 6
BIGMAP_STILL_PIXELS = 0.5
BIGMAP_HISTORY = 120  # frames of fits kept for a late full match
BIGMAP_TICK_SECONDS = 0.02  # while the opened map is followed: measured 2026-11-04, 20 updates a second drew the icons
# in 50 px steps on a fast drag and let the flow lose the map on a fling
BIGMAP_LOST_HINT_SECONDS = 5  # a map lost this recently is searched for where it was, not around the player
# the game's side panels (a waypoint, the region list) slide over the right of the map with a straight
# left edge from top to bottom; nothing in the map art is that straight
COVER_SECONDS = 0.1
COVER_ROW_STEP = 6
COVER_JUMP = 45  # summed color change across 4 pixels
COVER_SHARE = 0.85  # of the rows that must show the edge in the same column

PROMPT_COLUMN = (0.585, 0.66)  # share of the width where the interaction icon always sits
PROMPT_ROWS = (0.15, 0.85)
PROMPT_WORK_SCALE = 0.6  # at 1440p
PROMPT_ICON_HEIGHT = 1440  # screen height the icon picture was taken at
PROMPT_MIN_SCORE = 0.72  # the icon scores 0.99, every other prompt recorded so far below 0.59
PROMPT_NEAR_SECONDS = 0.015  # spamming the key opens a chest the moment its prompt appears
PROMPT_IDLE_SECONDS = 0.2
OCULUS_TOAST_X = (0.02, 0.15)  # left-side "Obtained / Elde Edildi" pickup strip
OCULUS_TOAST_Y = (0.36, 0.72)
OCULUS_ICON_SCALES = (0.023, 0.027, 0.031, 0.035)  # share of screen height across icon shapes
OCULUS_MIN_SCORE = 0.76
OCULUS_CONFIRM_SCORE = 0.84  # single-frame immediate lock; slightly lower waits for 2 consecutive frames
OCULUS_NEAR_SECONDS = 0.08
OCULUS_IDLE_SECONDS = 0.25
STAR_MIN_DIST, STAR_MAX_DIST = 14, 48  # clear of player arrow yet inside Genshin's oculus radar range
STAR_SEEN_FRAMES, STAR_GONE_FRAMES = 6, 8
STAR_TOUCH_WINDOW = 25.0  # seconds after approaching within 14m where star disappearance confirms pickup
STAR_LOCK_SCORE = 0.68

cv2.setNumThreads(2)  # keeps searches from stealing frames from the game


def template_size(units_per_pixel, mosaic_scale):
    return int(round(VISIBLE_SIZE_1080P * units_per_pixel / mosaic_scale)) | 1


def grad_image(gray):
    """Edge magnitude via Scharr: ignores red combat glow, FOV glare, orange zone tints and dark banners."""
    gx = cv2.Scharr(gray, cv2.CV_32F, 1, 0)
    gy = cv2.Scharr(gray, cv2.CV_32F, 0, 1)
    return np.clip(cv2.magnitude(gx, gy) * 0.25, 0, 255).astype(np.uint8)


def build_mask(size):
    mask = np.zeros((size, size), np.uint8)
    center = size // 2
    radius = max(int(round(center * INNER_MASK_RATIO)), 4)
    cv2.circle(mask, (center, center), radius, 255, -1)
    cv2.circle(mask, (center, center), max(size // 8, 2), 0, -1)  # the player's arrow
    north_w = max(int(round(size * 0.14)), 2)
    north_h = max(int(round(size * 0.16)), 2)
    mask[:north_h, max(center - north_w // 2, 0):center + north_w // 2 + 1] = 0  # fixed "N" compass letter
    return mask


_POLAR_CACHE = {}


def _polar_lut(size):
    """Cached polar coordinates and vignette multipliers for fast per-frame cone/vignette de-blending."""
    lut = _POLAR_CACHE.get(size)
    if lut is not None:
        return lut
    cy = cx = (size - 1) * 0.5
    r_max = size * 0.5
    yy, xx = np.mgrid[:size, :size].astype(np.float32)
    dx, dy = xx - cx, yy - cy
    r_norm = np.hypot(dx, dy) / max(r_max, 1.0)
    px_deg = np.degrees(np.arctan2(dx, -dy)).astype(np.float32)
    in_ring = (r_norm >= 0.14) & (r_norm <= 0.88)
    a_rad = np.clip(0.44 - 0.55 * r_norm, 0.0, 0.40).astype(np.float32)
    vig_ring = in_ring & (r_norm > 0.74)
    t_vig = np.clip((r_norm - 0.74) / 0.16, 0.0, 1.0)
    vig_inv = np.where(vig_ring, 1.0 / np.maximum(1.0 - 0.27 * t_vig, 0.70), 1.0).astype(np.float32)
    # Polar sampling grid for 90-degree radial step-edge camera cone detection (180 angle bins x 24 radial bins)
    thetas = np.linspace(0.0, 2.0 * np.pi, 180, endpoint=False, dtype=np.float32)
    radii = np.linspace(0.16 * r_max, 0.52 * r_max, 24, dtype=np.float32)
    grid_x = (cx + np.outer(np.sin(thetas), radii)).astype(np.float32)
    grid_y = (cy - np.outer(np.cos(thetas), radii)).astype(np.float32)
    lut = (r_norm, px_deg, in_ring, a_rad, vig_inv, grid_x, grid_y)
    if len(_POLAR_CACHE) >= 8:
        _POLAR_CACHE.clear()
    _POLAR_CACHE[size] = lut
    return lut


def detect_cone_angle(gray_full, prev_deg=None):
    """Detects Genshin's 90-degree camera view cone via opposite radial step edges (immune to bright sand/snow)."""
    h, w = gray_full.shape[:2]
    if h != w or h < 32:
        return None
    _, _, _, _, _, grid_x, grid_y = _polar_lut(h)
    polar = cv2.remap(gray_full.astype(np.float32), grid_x, grid_y, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT)
    # Median across radii cancels local terrain cliffs/icons while preserving the cone's two straight radial borders
    ray_step = np.median(np.roll(polar, -2, axis=0) - np.roll(polar, 2, axis=0), axis=1)
    q = 22  # 44 degrees (half of 90-degree cone)
    cone_score = np.roll(ray_step, q) - np.roll(ray_step, -q)
    best = int(np.argmax(cone_score))
    if float(cone_score[best]) < 12.0:
        return None
    rad_med = np.median(polar, axis=1)
    inside = float(np.median(rad_med[(np.arange(-q, q + 1) + best) % 180]))
    outside = float(np.median(rad_med[(np.arange(q + 6, 180 - q - 6) + best) % 180]))
    if inside <= outside + 4.0:
        return None
    angle = best * 2.0
    if prev_deg is not None:
        delta = ((angle - prev_deg + 180.0) % 360.0) - 180.0
        if abs(delta) < 25.0:
            angle = (prev_deg + 0.65 * delta) % 360.0
    return angle


def deblend_minimap(gray_full, cone_deg):
    """Mathematically inverts Genshin's translucent 90-degree camera cone and outer radial rim vignette."""
    h, w = gray_full.shape[:2]
    if h != w or h < 32:
        return gray_full
    _, px_deg, in_ring, a_rad, vig_inv, _, _ = _polar_lut(h)
    v = gray_full.astype(np.float32)
    if cone_deg is not None:
        d_ang = np.abs(((px_deg - cone_deg + 180.0) % 360.0) - 180.0)
        in_cone = in_ring & (d_ang <= 45.0)
        taper = np.where(d_ang <= 38.0, 1.0, (45.0 - d_ang) * (1.0 / 7.0))
        a = np.clip(a_rad * taper, 0.0, 0.45)
        v = np.where(in_cone, np.clip((v - 255.0 * a) / (1.0 - a), 0.0, 255.0), v)
    v = np.clip(v * vig_inv, 0.0, 255.0)
    return np.rint(v).astype(np.uint8)


def icon_pixels(crop, cave=False, return_red=False):
    """Marks the white/black pins, player arrow, quest circles, co-op markers, red map-boundary fog,
    and (on underground floors) the glowing cyan/teal cave boundary outline."""
    hue, saturation, value = cv2.split(cv2.cvtColor(crop, cv2.COLOR_BGR2HSV))
    pale = (saturation < ICON_SATURATION) & (value > ICON_BRIGHTNESS)
    arrow = (hue > ARROW_HUE[0]) & (hue < ARROW_HUE[1]) & (saturation > 150) & (value > 200)
    quest_blue = (hue >= 95) & (hue <= 118) & (saturation > 165) & (value > 140)
    quest_yellow = (hue >= 18) & (hue <= 32) & (saturation > 170) & (value > 180)
    coop_green = (hue >= 42) & (hue <= 74) & (saturation > 175) & (value > 150)
    dark = (value < ICON_SHADOW).astype(np.uint8)
    # Keep small dark icons/outlines masked, but preserve huge contiguous dark map-border voids so world edges match cleanly
    huge_void = cv2.morphologyEx(dark, cv2.MORPH_OPEN, np.ones((21, 21), np.uint8))
    small_dark = (dark > 0) & (huge_void == 0)
    marked = (pale | small_dark | arrow | quest_blue | quest_yellow | coop_green).astype(np.uint8)
    if cave:
        # Mask Genshin's bright cyan/teal underground cave outline that does not exist in static floor layers
        cave_rim = (hue >= 84) & (hue <= 104) & (saturation >= 100) & (value >= 140)
        marked = np.maximum(marked, cave_rim.astype(np.uint8))
    out = cv2.dilate(marked, np.ones((5, 5), np.uint8)) * 255
    # Genshin's Paimon red world-boundary line/fog and intense combat aggro glow: vivid crimson core + soft halo
    b, g, r = cv2.split(crop)
    ri, gi, bi = r.astype(np.int16), g.astype(np.int16), b.astype(np.int16)
    red_core = ((hue <= 7) | (hue >= 166)) & (saturation > 112) & (ri - gi > 55) & (ri - bi > 44) & (r > 100)
    red_ratio = float(red_core.mean())
    if red_ratio >= 0.008:
        # Once a real crimson barrier/combat glow is present, also mask its softer semi-transparent red halo
        red_halo = ((hue <= 10) | (hue >= 161)) & (saturation > 76) & (ri - gi > 36) & (ri - bi > 28) & (r > 85)
        red_all = (red_core | red_halo).astype(np.uint8)
        red_ratio = float(red_all.mean())
        out = np.maximum(out, cv2.dilate(red_all, np.ones((11, 11), np.uint8)) * 255)
    return (out, red_ratio) if return_red else out


def to_rootsift_u8(descriptors):
    """L1-normalize + sqrt (RootSIFT), quantized to uint8 for 4x smaller index and higher matching accuracy."""
    if descriptors is None or len(descriptors) == 0:
        return np.zeros((0, 128), np.uint8)
    l1 = descriptors.sum(axis=1, keepdims=True) + 1e-7
    return np.clip(np.rint(np.sqrt(descriptors / l1) * 400.0), 0, 255).astype(np.uint8)


class GlobalRelocator:
    """Full-Teyvat RootSIFT + FLANN KD-Tree global relocator (~5-10 ms query, cached to disk)."""

    def __init__(self, coarse, data_dir):
        self.coarse = coarse
        self.cache_path = Path(data_dir) / ROOTSIFT_CACHE_NAME
        self.points = None
        self.flann = None
        self.ready = False
        self.q_sift = cv2.SIFT_create(nfeatures=300, contrastThreshold=0.012, edgeThreshold=14)
        self._lock = threading.Lock()
        threading.Thread(target=self._init_index, daemon=True).start()

    def _fingerprint(self):
        h, w = self.coarse.shape[:2]
        sample = self.coarse[::64, ::64].tobytes()
        return ((int(h) * 1000003 ^ int(w) * 9176) & 0x7FFFFFFF) ^ (zlib.crc32(sample) & 0xFFFFFFFF)

    def _init_index(self):
        try:
            fp = self._fingerprint()
            points = descriptors = None
            if self.cache_path.exists():
                try:
                    with np.load(str(self.cache_path)) as npz:
                        if int(npz["fp"]) == fp and int(npz["scale"]) == COARSE_SCALE:
                            points = npz["points"].astype(np.float32)
                            descriptors = npz["descriptors"].astype(np.uint8)
                except (OSError, ValueError, KeyError):
                    points = descriptors = None
            if points is None or descriptors is None or len(points) < 1000:
                points, descriptors = self._build_index()
                if len(points) >= 1000:
                    try:
                        tmp = self.cache_path.with_suffix(".tmp.npz")
                        np.savez(str(tmp), fp=np.int64(fp), scale=np.int32(COARSE_SCALE),
                                 points=points, descriptors=descriptors)
                        tmp.replace(self.cache_path)
                    except OSError:
                        pass
            if points is None or len(points) < 1000:
                return
            flann = cv2.FlannBasedMatcher({"algorithm": 1, "trees": 4}, {"checks": 64})
            flann.add([descriptors.astype(np.float32)])
            flann.train()
            with self._lock:
                self.points = points
                self.flann = flann
                self.ready = True
        except Exception:
            pass

    def _build_index(self):
        sift = cv2.SIFT_create(nfeatures=0, contrastThreshold=0.015, edgeThreshold=14)
        tile, edge = 512, 16
        h, w = self.coarse.shape[:2]
        pts_list, desc_list = [], []
        for ty in range((h - 1) // tile + 1):
            for tx in range((w - 1) // tile + 1):
                x, y = tx * tile, ty * tile
                left, top = max(x - edge, 0), max(y - edge, 0)
                part = self.coarse[top:y + tile + edge, left:x + tile + edge]
                if part.std() < 4.0:
                    continue
                kps, desc = sift.detectAndCompute(part, (part > BIGMAP_BLACK).astype(np.uint8) * 255)
                if desc is None or len(kps) == 0:
                    continue
                pts = np.float32([k.pt for k in kps]) + (left, top)
                inside = (pts[:, 0] >= x) & (pts[:, 0] < x + tile) & (pts[:, 1] >= y) & (pts[:, 1] < y + tile)
                if inside.any():
                    idx = np.nonzero(inside)[0]
                    if len(idx) > 700:
                        resp = np.float32([kps[i].response for i in idx])
                        idx = idx[np.argpartition(resp, -700)[-700:]]
                    pts_list.append(pts[idx] * COARSE_SCALE)
                    desc_list.append(to_rootsift_u8(desc[idx]))
        if not pts_list:
            return np.zeros((0, 2), np.float32), np.zeros((0, 128), np.uint8)
        return np.vstack(pts_list).astype(np.float32), np.vstack(desc_list).astype(np.uint8)

    def candidates(self, template, mask, top_k=5):
        """Returns up to top_k (x, y) map-unit relocation candidates in ~4-8 ms."""
        if not self.ready:
            return []
        with self._lock:
            points, flann = self.points, self.flann
        if points is None or flann is None:
            return []
        _, desc = self.q_sift.detectAndCompute(template, mask)
        if desc is None or len(desc) < 4:
            return []
        rdesc = to_rootsift_u8(desc).astype(np.float32)
        try:
            pairs = flann.knnMatch(rdesc, k=2)
        except cv2.error:
            return []
        bins = {}
        for pair in pairs:
            if len(pair) == 2 and pair[0].distance < ROOTSIFT_RATIO * pair[1].distance:
                pt = points[pair[0].trainIdx]
                w_vote = 1.0 - (pair[0].distance / max(pair[1].distance, 1e-6))
                bx, by = int(pt[0] // ROOTSIFT_BIN_UNITS), int(pt[1] // ROOTSIFT_BIN_UNITS)
                for ox in (-1, 0, 1):
                    for oy in (-1, 0, 1):
                        bins.setdefault((bx + ox, by + oy), []).append(
                            (float(pt[0]), float(pt[1]), w_vote if (ox == 0 and oy == 0) else w_vote * 0.5)
                        )
        if not bins:
            return []
        ranked = sorted(
            ((sum(v[2] for v in vs), sum(v[0] * v[2] for v in vs), sum(v[1] * v[2] for v in vs)) for vs in bins.values()),
            key=lambda r: r[0],
            reverse=True,
        )
        out = []
        for weight, wx, wy in ranked:
            if weight <= 0:
                continue
            mx, my = wx / weight, wy / weight
            if not any(np.hypot(mx - cx, my - cy) < ROOTSIFT_NMS_UNITS for cx, cy in out):
                out.append((mx, my))
                if len(out) >= top_k:
                    break
        return out


class HudCheck:
    """Paimon's icon is only on screen during play: not in menus, the map or loading screens."""

    def __init__(self, path):
        self.reference = cv2.imread(str(path), cv2.IMREAD_GRAYSCALE)
        bright = (self.reference > HUD_BRIGHT).astype(np.uint8)
        self.mask = cv2.dilate(bright, np.ones((3, 3), np.uint8)) * 255

    def visible(self, minimap_bgr):
        height, width = self.reference.shape
        ratio = minimap_bgr.shape[0] / HUD_REFERENCE_FRAME
        patch = minimap_bgr[0:round(height * ratio), 0:round(width * ratio)]
        gray = cv2.cvtColor(patch, cv2.COLOR_BGR2GRAY)
        gray = cv2.resize(gray, (width, height), interpolation=cv2.INTER_AREA)
        score = cv2.matchTemplate(gray, self.reference, cv2.TM_CCOEFF_NORMED, mask=self.mask)[0, 0]
        return bool(np.nan_to_num(score, nan=-1) >= HUD_MIN_SCORE)


def refine_peak(scores, peak):
    """Fits a curve through the neighbours of a peak, which removes the jitter of whole pixels."""
    x, y = peak
    offset = [0.0, 0.0]
    if 0 < x < scores.shape[1] - 1:
        left, middle, right = scores[y, x - 1], scores[y, x], scores[y, x + 1]
        if (bend := left - 2 * middle + right) < 0:
            offset[0] = float(np.clip((left - right) / (2 * bend), -0.5, 0.5))
    if 0 < y < scores.shape[0] - 1:
        above, middle, below = scores[y - 1, x], scores[y, x], scores[y + 1, x]
        if (bend := above - 2 * middle + below) < 0:
            offset[1] = float(np.clip((above - below) / (2 * bend), -0.5, 0.5))
    return x + offset[0], y + offset[1]


class ChestPrompt:
    """Sees the chest emblem of the game's interaction prompt, whatever the language."""

    def __init__(self, path):
        self.icon = cv2.imread(str(path), cv2.IMREAD_GRAYSCALE)
        self.height = None
        self.template = None

    def region(self, client):
        left, top, width, height = client
        return {
            "left": left + int(width * PROMPT_COLUMN[0]),
            "top": top + int(height * PROMPT_ROWS[0]),
            "width": int(width * (PROMPT_COLUMN[1] - PROMPT_COLUMN[0])),
            "height": int(height * (PROMPT_ROWS[1] - PROMPT_ROWS[0])),
        }

    def score(self, area_bgr, screen_height):
        work = PROMPT_WORK_SCALE * PROMPT_ICON_HEIGHT / screen_height
        if screen_height != self.height:
            self.height = screen_height
            size = PROMPT_WORK_SCALE
            self.template = cv2.resize(self.icon, None, fx=size, fy=size, interpolation=cv2.INTER_AREA)
        gray = cv2.cvtColor(area_bgr, cv2.COLOR_BGR2GRAY)
        small = cv2.resize(gray, None, fx=work, fy=work, interpolation=cv2.INTER_AREA)
        return float(cv2.minMaxLoc(cv2.matchTemplate(small, self.template, cv2.TM_CCOEFF_NORMED))[1])


class OculusPrompt:
    """Detects an oculus icon appearing in the left-side 'Obtained / Elde Edildi' pickup toast (language-independent)."""

    def __init__(self, data_dir):
        self.icon_dir = Path(data_dir) / "oculus_icons"
        self.labels = {}
        self.raw = {}
        self.scaled = {}
        self.failed = set()
        self.load_labels(Path(data_dir))

    def load_labels(self, data_dir):
        for path in data_dir.glob("map_*.json"):
            try:
                labels = json.loads(path.read_text(encoding="utf8")).get("labels", {})
            except (OSError, ValueError):
                continue
            for label_id, info in labels.items():
                if info.get("kind") == "oculus" and info.get("icon"):
                    self.labels[int(label_id)] = info["icon"]

    def region(self, client):
        left, top, width, height = client
        return {
            "left": left + int(width * OCULUS_TOAST_X[0]),
            "top": top + int(height * OCULUS_TOAST_Y[0]),
            "width": int(width * (OCULUS_TOAST_X[1] - OCULUS_TOAST_X[0])),
            "height": int(height * (OCULUS_TOAST_Y[1] - OCULUS_TOAST_Y[0])),
        }

    def load_icon(self, label_id):
        if label_id in self.raw:
            return self.raw[label_id]
        if label_id in self.failed:
            return None
        path = self.icon_dir / f"{label_id}.png"
        if not path.exists():
            url = self.labels.get(label_id)
            if not url:
                self.failed.add(label_id)
                return None
            try:
                self.icon_dir.mkdir(parents=True, exist_ok=True)
                request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
                with urllib.request.urlopen(request, timeout=15) as response:
                    data = response.read()
                temp = path.with_suffix(".tmp.png")
                temp.write_bytes(data)
                temp.replace(path)
            except OSError:
                return None
        image = cv2.imread(str(path), cv2.IMREAD_UNCHANGED)
        if image is None or image.ndim != 3 or image.shape[2] < 4:
            self.failed.add(label_id)
            return None
        alpha = image[:, :, 3]
        ys, xs = np.nonzero(alpha > 40)
        if not len(xs):
            self.failed.add(label_id)
            return None
        cropped = image[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
        self.raw[label_id] = cropped
        return cropped

    def templates(self, label_id, screen_height):
        key = (label_id, screen_height)
        if key not in self.scaled:
            icon = self.load_icon(label_id)
            if icon is None:
                return []
            h, w = icon.shape[:2]
            aspect = w / max(h, 1)
            built = []
            for frac in OCULUS_ICON_SCALES:
                th = max(int(round(screen_height * frac)), 14)
                tw = max(int(round(th * aspect)), 14)
                resized = cv2.resize(icon, (tw, th), interpolation=cv2.INTER_AREA)
                bgr = resized[:, :, :3].copy()
                mask = (resized[:, :, 3] > 160).astype(np.uint8) * 255
                if (mask > 0).sum() >= 24:
                    built.append((bgr, mask))
            self.scaled[key] = built
        return self.scaled[key]

    def score(self, area_bgr, label_id, screen_height):
        best = 0.0
        for bgr, mask in self.templates(label_id, screen_height):
            if area_bgr.shape[0] < bgr.shape[0] or area_bgr.shape[1] < bgr.shape[1]:
                continue
            scores = cv2.matchTemplate(area_bgr, bgr, cv2.TM_CCOEFF_NORMED, mask=mask)
            scores = np.nan_to_num(scores, nan=-1, posinf=-1, neginf=-1)
            scores[scores > 1.01] = -1
            val = float(cv2.minMaxLoc(scores)[1])
            if val > best:
                best = val
        return best


def score_map(area, template, mask):
    if (mask > 0).sum() < 20:
        return np.full((max(area.shape[0] - template.shape[0] + 1, 1), max(area.shape[1] - template.shape[1] + 1, 1)), -1.0, np.float32)
    scores = cv2.matchTemplate(area, template, cv2.TM_CCOEFF_NORMED, mask=mask)
    scores = np.nan_to_num(scores, nan=-1, posinf=-1, neginf=-1)
    scores[scores > 1.01] = -1  # flat black around a floor divides by almost nothing
    return scores


class Layer:
    """An underground floor inside Teyvat, or a separate map such as the Chasm's mines."""

    def __init__(self, entry, image, waypoints=None, surface_fine=None):
        self.map, self.floor = entry["map"], entry["floor"]
        self.zooms = tuple(entry["zooms"]) if entry.get("zooms") else None  # how much closer its minimap is, when known
        self.waypoints = waypoints or []
        padded = cv2.copyMakeBorder(image, LAYER_PAD, LAYER_PAD, LAYER_PAD, LAYER_PAD, cv2.BORDER_CONSTANT, value=0)
        self.left = entry["left"] - LAYER_PAD * LAYER_SCALE
        self.top = entry["top"] - LAYER_PAD * LAYER_SCALE
        self.right = self.left + padded.shape[1] * LAYER_SCALE
        self.bottom = self.top + padded.shape[0] * LAYER_SCALE
        self.raw = padded  # keeps alpha/valid footprint (>8) distinct from dimmed surface
        if self.floor is not None and surface_fine is not None:
            # Genshin renders underground floors over the dimmed Teyvat surface, not pure black
            h, w = padded.shape
            x0, y0 = int(round(self.left / FINE_SCALE)), int(round(self.top / FINE_SCALE))
            bg = np.zeros_like(padded)
            sx0, sy0 = max(x0, 0), max(y0, 0)
            sx1, sy1 = min(x0 + w, surface_fine.shape[1]), min(y0 + h, surface_fine.shape[0])
            if sx1 > sx0 and sy1 > sy0:
                bg[sy0 - y0:sy1 - y0, sx0 - x0:sx1 - x0] = (surface_fine[sy0:sy1, sx0:sx1] * 0.45).astype(np.uint8)
            self.image = np.where(padded > 8, padded, bg)
        else:
            self.image = padded
        self.small = cv2.resize(self.image, None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA)  # for the scan
        self.grad = grad_image(self.image) if self.floor is not None else None

    def covers(self, spot, margin=LAYER_MARGIN):
        return (self.left - margin < spot[0] < self.right + margin
                and self.top - margin < spot[1] < self.bottom + margin)

    def has_floor_at(self, spot):
        x, y = int(round((spot[0] - self.left) / LAYER_SCALE)), int(round((spot[1] - self.top) / LAYER_SCALE))
        if not (0 <= x < self.raw.shape[1] and 0 <= y < self.raw.shape[0]):
            return False
        patch = self.raw[max(y - 12, 0):y + 13, max(x - 12, 0):x + 13]
        return bool((patch > 8).any())


def load_layers(folder, surface_fine=None, teyvat_waypoints=None):
    """Built in the background by build_mosaic.py; until then only the surface is tracked."""
    manifest = folder / "layers.json"
    if not manifest.exists():
        return []
    data_dir = folder.parent
    map_waypoints = {}
    layers = []
    for entry in json.loads(manifest.read_text(encoding="utf8")):
        image = cv2.imread(str(folder / f"{entry['key']}.png"), cv2.IMREAD_GRAYSCALE)
        if image is not None:
            wps = []
            if entry["floor"] is None and entry["map"] != SURFACE_MAP:
                mid = entry["map"]
                if mid not in map_waypoints:
                    mfile = data_dir / f"map_{mid}.json"
                    try:
                        map_waypoints[mid] = json.loads(mfile.read_text(encoding="utf8")).get("waypoints", []) if mfile.exists() else []
                    except (OSError, ValueError):
                        map_waypoints[mid] = []
                wps = map_waypoints[mid]
            layer = Layer(entry, image, wps, surface_fine)
            if layer.floor is not None and teyvat_waypoints:
                layer.waypoints = [wp for wp in teyvat_waypoints if layer.has_floor_at(wp)]
            layers.append(layer)
    return layers


class FeatureSource:
    """SIFT features of one map image in map units, found tile by tile when first needed."""

    def __init__(self, image, scale, left=0, top=0, map_id=SURFACE_MAP, floor=None):
        self.image, self.scale, self.left, self.top = image, scale, left, top
        self.map, self.floor = map_id, floor
        self.tiles = {}
        self.everything = None  # (points, descriptors, matcher) once the whole image is indexed

    def right(self):
        return self.left + self.image.shape[1] * self.scale

    def bottom(self):
        return self.top + self.image.shape[0] * self.scale

    def tile(self, sift, tx, ty):
        if (tx, ty) not in self.tiles:
            x, y, edge = tx * BIGMAP_TILE, ty * BIGMAP_TILE, 16  # the edge keeps features at tile borders whole
            left, top = max(x - edge, 0), max(y - edge, 0)
            part = self.image[top:y + BIGMAP_TILE + edge, left:x + BIGMAP_TILE + edge]
            keypoints, descriptors = sift.detectAndCompute(part, (part > BIGMAP_BLACK).astype(np.uint8) * 255)
            points = np.float32([k.pt for k in keypoints]).reshape(-1, 2) + (left, top)
            inside = ((points[:, 0] >= x) & (points[:, 0] < x + BIGMAP_TILE) & (points[:, 1] >= y) & (points[:, 1] < y + BIGMAP_TILE))
            descriptors = descriptors if descriptors is not None else np.zeros((0, 128), np.float32)
            if len(self.tiles) >= BIGMAP_TILE_LIMIT:
                self.tiles.pop(next(iter(self.tiles)))
            # SIFT values are whole numbers up to 255, so a byte keeps them exactly at a quarter of the memory
            self.tiles[(tx, ty)] = (points[inside] * self.scale + (self.left, self.top), descriptors[inside].astype(np.uint8))
        return self.tiles[(tx, ty)]

    def features(self, sift, box):
        """Returns (points, descriptors) inside a box of map units."""
        height, width = self.image.shape
        x0, y0 = max(int((box[0] - self.left) / self.scale), 0), max(int((box[1] - self.top) / self.scale), 0)
        x1, y1 = min(int((box[2] - self.left) / self.scale), width), min(int((box[3] - self.top) / self.scale), height)
        if x1 <= x0 or y1 <= y0:
            return None
        if self.everything:
            points, descriptors, _ = self.everything
            inside = (points[:, 0] >= box[0]) & (points[:, 0] < box[2]) & (points[:, 1] >= box[1]) & (points[:, 1] < box[3])
            return points[inside], descriptors[inside]
        parts = [self.tile(sift, tx, ty) for ty in range(y0 // BIGMAP_TILE, (y1 - 1) // BIGMAP_TILE + 1)
                 for tx in range(x0 // BIGMAP_TILE, (x1 - 1) // BIGMAP_TILE + 1)]
        return np.vstack([p for p, _ in parts]), np.vstack([d for _, d in parts])

    def index(self, sift):
        """Indexes the whole image for a search without a hint; a few seconds for Teyvat, so on a worker thread."""
        height, width = self.image.shape
        parts = [self.tile(sift, tx, ty) for ty in range((height - 1) // BIGMAP_TILE + 1) for tx in range((width - 1) // BIGMAP_TILE + 1)]
        points, descriptors = np.vstack([p for p, _ in parts]), np.vstack([d for _, d in parts])
        matcher = cv2.FlannBasedMatcher({"algorithm": 1, "trees": 4}, {"checks": 64})
        matcher.add([descriptors.astype(np.float32)])
        matcher.train()
        self.everything = (points, descriptors, matcher)


def screen_mask(height, width):
    """Leaves out the game's own panels around the big map: quests, top bar, buttons, zoom slider, region name."""
    mask = np.full((height, width), 255, np.uint8)
    for left, top, right, bottom in BIGMAP_PANELS:
        mask[int(top * height):int(bottom * height), int(left * width):int(right * width)] = 0
    return mask


def cover_edge(middle):
    """Column of a side panel's straight left edge in the middle picture, or None."""
    rows = middle[::COVER_ROW_STEP, :, :3].astype(np.int16)
    shares = (np.abs(rows[:, 4:] - rows[:, :-4]).sum(2) > COVER_JUMP).mean(0)
    best = int(shares.argmax())
    return best + 2 if shares[best] >= COVER_SHARE else None


def flow_box(client):
    """The middle of the game window, in window pixels: followed every frame, away from the game's panels."""
    _, _, width, height = client
    left, top, right, bottom = BIGMAP_FLOW_AREA
    return int(width * left), int(height * top), int(width * right), int(height * bottom)


def fit_of(affine):
    """(units per window pixel, offset x, offset y) of a similarity from window pixels to map units."""
    return float(np.hypot(affine[0, 0], affine[1, 0])), float(affine[0, 2]), float(affine[1, 2])


class BigMap:
    """Finds where the opened map (M) is looking and how far it is zoomed, from screenshots of the game.

    Optical flow follows points of the map picture every frame, zoom included, from a capture of the middle of
    the window only, which is quick. A full match on a worker thread anchors those points to the map when it
    opens and then corrects any drift twice a second while it moves.
    """

    def __init__(self, locator):
        self.locator = locator
        self.surface = (FeatureSource(locator.coarse, COARSE_SCALE), FeatureSource(locator.fine, FINE_SCALE))
        self.layer_sources = {}
        self.sift = cv2.SIFT_create(nfeatures=BIGMAP_FEATURES)
        self.clahe = cv2.createCLAHE(clipLimit=3.0, tileGridSize=(8, 8))  # the game dims the surface under an underground view
        self.matcher = cv2.BFMatcher()
        self.mask = None
        self.scale = BIGMAP_START_SCALE  # map units per work pixel; the map opens at the zoom it was left at
        self.indexed = True  # the whole map is indexed once at the start, a few seconds on a worker thread
        threading.Thread(target=self.build_index, daemon=True).start()
        self.frame = 0
        self.job = None  # a picture waiting for the full match
        self.result = None  # (frame, fit or None, map, window, session, inliers) from the worker
        self.waiting = False  # a full match is running or queued
        self.wanted = threading.Event()
        self.session = 0
        self.client = None
        self.retired = False
        threading.Thread(target=self.work, daemon=True).start()
        self.close()

    def retire(self):
        """Ends the worker of a follower replaced by one with new map data."""
        self.retired = True
        self.wanted.set()

    def close(self):
        """The map was closed: it opens on the player next time."""
        if self.client is None and self.session:
            return
        self.session += 1  # a full match still running belongs to the old picture
        self.result = None
        self.client = None
        self.previous = None  # flow picture of the last frame
        self.points = None  # tracked points in flow pixels, (n, 1, 2)
        self.units = None  # map units of each point
        self.fit = None
        self.map = None  # None until a full match places the followed points
        self.history = {}  # frame: fit, to set a late full match against the flow of its own frame
        self.checked = 0
        self.checked_fit = None
        self.next_try = 0
        self.opened_at = 0.0
        self.moving = False
        self.lost = None  # (map, x, y, units per work px, when) of a map the flow just lost
        self.cover = None  # share of the window width where a game panel starts
        self.cover_checked = 0

    def layer_source(self, layer):
        if id(layer) not in self.layer_sources:
            self.layer_sources[id(layer)] = FeatureSource(layer.image, LAYER_SCALE, layer.left, layer.top, layer.map, layer.floor)
        return self.layer_sources[id(layer)]

    def step(self, screen, client, now):
        """Returns {"map", "x", "y", "s", "captured"}: the map spot under the middle of the game window and map
        units per window pixel, or None when no map is found."""
        if client != self.client:
            self.close()
            self.client = client
            self.opened_at = now
        left, top, width, height = client
        x0, y0, x1, y1 = flow_box(client)
        size = (round((x1 - x0) * BIGMAP_WIDTH / width), round((y1 - y0) * BIGMAP_WIDTH / width))
        self.frame += 1
        self.take_result()
        check = not self.waiting and (now >= self.next_try if self.map is None else self.moving and now - self.checked >= BIGMAP_CHECK_SECONDS)
        if not check and self.points is None:
            return None
        captured = time.time()
        if check:  # the whole window, for the full match; the middle is cut from the same picture so both agree
            shot = np.asarray(screen.grab({"left": left, "top": top, "width": width, "height": height}))
            middle = shot[y0:y1, x0:x1]
        else:
            middle = np.asarray(screen.grab({"left": left + x0, "top": top + y0, "width": x1 - x0, "height": y1 - y0}))
        picture = cv2.resize(cv2.cvtColor(middle, cv2.COLOR_BGRA2GRAY), size, interpolation=cv2.INTER_AREA)
        if now - self.cover_checked >= COVER_SECONDS:
            self.cover_checked = now
            edge = cover_edge(middle)
            self.cover = (x0 + edge) / width if edge is not None and x0 + edge > width / 2 else None
        if self.points is not None:
            self.follow(picture)
        if check:
            if self.points is None:  # followed in window pixels until the match says which map units they are
                self.map, self.fit = None, (1.0, 0.0, 0.0)
                self.points, self.units = np.zeros((0, 1, 2), np.float32), np.zeros((0, 2), np.float32)
                self.refill(picture)
            whole = cv2.resize(cv2.cvtColor(shot, cv2.COLOR_BGRA2GRAY), (BIGMAP_WIDTH, round(height * BIGMAP_WIDTH / width)), interpolation=cv2.INTER_AREA)
            self.ask(whole, now)
        self.previous = picture if self.points is not None else None
        if self.fit is None:
            return None
        self.history[self.frame] = self.fit
        self.history.pop(self.frame - BIGMAP_HISTORY, None)
        if self.map is None:
            return None
        units, offset_x, offset_y = self.fit
        return {"map": self.map, "x": units * width / 2 + offset_x, "y": units * height / 2 + offset_y, "s": units, "captured": captured,
                "cover": self.cover}

    def window_points(self, points):
        """Flow pixels to window pixels."""
        x0, y0, x1, y1 = flow_box(self.client)
        across = self.previous_size[0] / (x1 - x0)
        down = self.previous_size[1] / (y1 - y0)
        return points.reshape(-1, 2) / (across, down) + (x0, y0)

    def follow(self, picture):
        """Moves the points into the new frame and fits zoom and offset to where they went."""
        if len(self.points):
            self.previous_size = picture.shape[::-1]
            ahead, found, _ = cv2.calcOpticalFlowPyrLK(self.previous, picture, self.points, None, **BIGMAP_LK)
            back, returned, _ = cv2.calcOpticalFlowPyrLK(picture, self.previous, ahead, None, **BIGMAP_LK)
            good = (found[:, 0] == 1) & (returned[:, 0] == 1) & (np.linalg.norm((back - self.points)[:, 0], axis=1) < BIGMAP_BACK_ERROR)
            if good.sum() >= BIGMAP_FLOW_MIN:
                spots = self.window_points(ahead[good])
                affine, inliers = cv2.estimateAffinePartial2D(spots, self.units[good], method=cv2.RANSAC,
                                                              ransacReprojThreshold=BIGMAP_FLOW_SLACK * self.fit[0], maxIters=300)
                if affine is not None and inliers.sum() >= max(BIGMAP_FLOW_MIN, good.sum() // 2) and abs(affine[1, 0]) < 0.02 * abs(affine[0, 0]):
                    keep = inliers[:, 0] == 1
                    self.points = ahead[good][keep]
                    self.units = self.units[good][keep]
                    fit = fit_of(affine)
                    if self.checked_fit and self.shift(fit, self.checked_fit) > BIGMAP_STILL_PIXELS:
                        self.moving = True
                    self.fit = fit
                    if len(self.points) < BIGMAP_REFILL_BELOW:
                        self.refill(picture)
                    return
        self.lose()

    def lose(self):
        """A new picture, such as another menu, or a map too plain to follow."""
        if self.map is not None and self.fit:  # a fling: the next search starts where the map was
            units, offset_x, offset_y = self.fit
            _, _, width, height = self.client
            self.lost = (self.map, units * width / 2 + offset_x, units * height / 2 + offset_y, units * width / BIGMAP_WIDTH, time.time())
        self.points = self.units = self.fit = self.map = None
        self.history.clear()
        self.next_try = 0

    def refill(self, picture):
        mask = np.full(picture.shape, 255, np.uint8)
        for x, y in self.points.reshape(-1, 2):
            cv2.circle(mask, (int(x), int(y)), BIGMAP_POINT_GAP, 0, -1)
        found = cv2.goodFeaturesToTrack(picture, BIGMAP_FLOW_POINTS - len(self.points), 0.01, BIGMAP_POINT_GAP, mask=mask)
        if found is None:
            return
        self.previous_size = picture.shape[::-1]
        units, offset_x, offset_y = self.fit
        self.points = np.vstack([self.points, found.astype(np.float32)])
        self.units = np.vstack([self.units, self.window_points(found) * units + (offset_x, offset_y)]).astype(np.float32)

    def shift(self, fit, other):
        """Largest gap in window pixels between two fits, over the corners of the window."""
        _, _, width, height = self.client
        corners = np.float32([(0, 0), (width, 0), (0, height), (width, height)])
        return float(np.abs((corners * fit[0] + fit[1:]) - (corners * other[0] + other[1:])).max() / fit[0])

    def ask(self, whole, now):
        hint = None
        if self.map is not None:
            units, offset_x, offset_y = self.fit
            _, _, width, height = self.client
            hint = (self.map, units * width / 2 + offset_x, units * height / 2 + offset_y, units * width / BIGMAP_WIDTH)
        elif self.lost and now - self.lost[4] < BIGMAP_LOST_HINT_SECONDS:
            hint = self.lost[:4]
        elif self.locator.position:
            hint = (self.locator.map, *self.locator.position, self.scale)
        self.checked, self.checked_fit, self.moving = now, self.fit, False
        self.waiting = True
        self.job = (whole, hint, self.frame, self.client, self.session)
        self.wanted.set()

    def take_result(self):
        """A finished full match places the followed points on the map, or corrects their drift.

        The flow went on while the match ran, so the match is set against the flow of its own frame
        and the difference is carried over to the current one."""
        result, self.result = self.result, None
        if not result:
            return
        frame, fit, map_id, client, session, inliers = result
        if session != self.session or client != self.client:
            return
        if fit is None:
            if self.map is None:
                self.lose()
                now = time.time()
                wait = BIGMAP_OPEN_RETRY if now - self.opened_at < BIGMAP_OPEN_WINDOW else BIGMAP_RETRY
                self.next_try = now + wait
            return
        self.scale = fit[0] * client[2] / BIGMAP_WIDTH
        then = self.history.get(frame)
        if self.fit is None or not then:
            return
        drift = self.shift(fit, then)
        if map_id == self.map and drift > BIGMAP_WEAK_DRIFT_PIXELS and inliers < BIGMAP_SURE_INLIERS:
            return  # more likely a wrong match than a drift the flow missed
        if self.map is None or map_id != self.map or drift > BIGMAP_DRIFT_PIXELS:
            ratio = fit[0] / then[0]  # map units the flow used then, to the true ones
            self.units = (self.units * ratio + (fit[1] - then[1] * ratio, fit[2] - then[2] * ratio)).astype(np.float32)
            self.fit = (self.fit[0] * ratio, self.fit[1] * ratio + fit[1] - then[1] * ratio, self.fit[2] * ratio + fit[2] - then[2] * ratio)
            self.history.clear()
            self.map = map_id

    def work(self):
        while not self.retired:
            self.wanted.wait()
            self.wanted.clear()
            job, self.job = self.job, None
            if not job:
                continue
            whole, hint, frame, client, session = job
            try:
                view = self.solve(whole, hint)
            except cv2.error:
                view = None
            fit = None
            if view:  # work pixels of the whole picture to window pixels
                units = view["s"] * BIGMAP_WIDTH / client[2]
                fit = (units, view["x"] - units * client[2] / 2, view["y"] - units * client[3] / 2)
            self.result = (frame, fit, view["map"] if view else None, client, session, view["inliers"] if view else 0)
            self.waiting = False

    def solve(self, gray, hint):
        """Full match of one picture near a hint (map, x, y, units per work pixel). The view is in work pixels here."""
        height, width = gray.shape
        if self.mask is None or self.mask.shape != gray.shape:
            self.mask = screen_mask(height, width)
        keypoints, descriptors = self.sift.detectAndCompute(self.clahe.apply(gray), self.mask)
        if descriptors is None or len(keypoints) < BIGMAP_MIN_INLIERS:
            return None
        spots = np.float32([k.pt for k in keypoints])
        best = None
        for sources, box, need in self.candidates(hint, width, height):
            found = self.match(spots, descriptors, sources, box, need)
            if found and (not best or found[1] > best[1]):
                best = found
            if best and best[1] >= BIGMAP_SURE_INLIERS:
                break
        if not best:
            return None
        affine, inliers, source = best
        x, y = affine @ np.array([width / 2, height / 2, 1])
        return {"map": source.map, "x": float(x), "y": float(y), "s": float(np.hypot(affine[0, 0], affine[1, 0])), "inliers": inliers}

    def candidates(self, hint, width, height):
        """(sources, box or None for everywhere, inliers needed): near the hint first, then the whole map.
        Floors share Teyvat's units, so an underground view, floors over a dimmed surface, is one match."""
        if hint:
            map_id, x, y, scale = hint
            for zoom in (scale, BIGMAP_SCALES[1] * 0.65):  # the zoom it was left at, then zoomed out
                reach = BIGMAP_REACH * zoom
                box = (x - width * reach, y - height * reach, x + width * reach, y + height * reach)
                if map_id == SURFACE_MAP:
                    surf = self.surface[1] if zoom < BIGMAP_FINE_BELOW else self.surface[0]
                    if self.locator.floor is None:  # surface match alone is 2-5x faster; only scan underground floors if needed
                        yield [surf], box, BIGMAP_MIN_INLIERS
                    floors = [self.layer_source(layer) for layer in self.locator.layers
                              if layer.floor is not None and layer.left < box[2] and layer.right > box[0] and layer.top < box[3] and layer.bottom > box[1]]
                    if floors or self.locator.floor is not None:
                        yield [surf, *floors], box, BIGMAP_MIN_INLIERS
                else:
                    yield [self.layer_source(layer) for layer in self.locator.layers if layer.floor is None and layer.map == map_id], box, BIGMAP_MIN_INLIERS
        if not self.indexed:
            self.indexed = True
            threading.Thread(target=self.build_index, daemon=True).start()
        for source in self.global_sources():
            if source.everything:
                yield [source], None, BIGMAP_GLOBAL_INLIERS

    def global_sources(self):
        return [self.surface[0]] + [self.layer_source(layer) for layer in self.locator.layers if layer.floor is None]

    def build_index(self):
        sift = cv2.SIFT_create()  # a detector is not shared between threads
        for source in self.global_sources():
            source.index(sift)

    def match(self, spots, descriptors, sources, box, need):
        """Returns (affine from work pixels to map units, inliers, source) or None."""
        source = sources[0]
        if box is None:
            known_points, _, matcher = source.everything
            pairs = matcher.knnMatch(descriptors, k=2)
        else:
            found = [f for f in (s.features(self.sift, box) for s in sources) if f]
            if not found or sum(len(p) for p, _ in found) < need:
                return None
            known_points = np.vstack([p for p, _ in found])
            pairs = self.matcher.knnMatch(descriptors, np.vstack([d for _, d in found]).astype(np.float32), k=2)
        good = [a for a, b in (p for p in pairs if len(p) == 2) if a.distance < BIGMAP_RATIO * b.distance]
        if len(good) < need:
            return None
        affine, inliers = cv2.estimateAffinePartial2D(spots[[g.queryIdx for g in good]], known_points[[g.trainIdx for g in good]],
                                                      method=cv2.RANSAC, ransacReprojThreshold=BIGMAP_RANSAC_UNITS * (2 if box is None else 1))
        if affine is None:
            return None
        count = int(inliers.sum())
        scale = np.hypot(affine[0, 0], affine[1, 0])
        turn = abs(np.degrees(np.arctan2(affine[1, 0], affine[0, 0])))  # the map never turns, so a turn is a wrong match
        if count < need or turn > 1 or not BIGMAP_SCALES[0] < scale < BIGMAP_SCALES[1]:
            return None
        return affine, count, source


class Locator:
    def __init__(self, mosaic_path):
        self.coarse = cv2.imread(str(mosaic_path), cv2.IMREAD_GRAYSCALE)
        self.fine = cv2.imread(str(Path(mosaic_path).with_name("mosaic_fine_2.png")), cv2.IMREAD_GRAYSCALE)
        self.normal_size = template_size(UNITS_PER_MINIMAP_PIXEL, COARSE_SCALE)
        self.fine_normal_size = template_size(UNITS_PER_MINIMAP_PIXEL, FINE_SCALE)
        self.city_size = template_size(UNITS_PER_MINIMAP_PIXEL / CITY_ZOOM, FINE_SCALE)
        self.scout_size = template_size(UNITS_PER_MINIMAP_PIXEL / CITY_ZOOM, COARSE_SCALE)
        self.half = cv2.resize(self.coarse, None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA)  # for the first look
        self.half_f = self.half.astype(np.float32)
        self.half_grad_f = grad_image(self.half).astype(np.float32)
        self.half_size = template_size(UNITS_PER_MINIMAP_PIXEL, COARSE_SCALE * 2)
        yy, xx = np.ogrid[:self.half_size, :self.half_size]
        hc = self.half_size / 2.0
        hd = np.hypot(xx - hc, yy - hc)
        self.half_taper = (np.clip((hc * 0.85 - hd) / (hc * 0.2), 0, 1) * np.clip((hd - self.half_size * 0.14) / 2.0, 0, 1)).astype(np.float32)
        self.circles = {size: build_mask(size) for size in (self.normal_size, self.city_size, self.scout_size)}
        data_dir = Path(mosaic_path).parent
        self.waypoints = list(json.loads((data_dir / "map_2.json").read_text(encoding="utf8"))["waypoints"])
        # Also include Teyvat Domains (label 154) so domain teleports lock instantly
        extra_file = data_dir / "extra_2.json"
        if extra_file.exists():
            try:
                seen_wp = {(round(x), round(y)) for x, y in self.waypoints}
                for p in json.loads(extra_file.read_text(encoding="utf8")).get("points", []):
                    if p[1] == 154 and (round(p[2]), round(p[3])) not in seen_wp:
                        self.waypoints.append([p[2], p[3]])
                        seen_wp.add((round(p[2]), round(p[3])))
            except (OSError, ValueError):
                pass
        self.layer_folder = data_dir / "layers"
        self.layers = load_layers(self.layer_folder, self.fine, self.waypoints)
        self.layers_built = self.layers_stamp()
        self.relocator = GlobalRelocator(self.coarse, data_dir)
        self.layer = None  # None on Teyvat's surface
        self.layer_candidate = None
        self.scan = None  # a scan of every layer in progress: {"next": index, "results": [...]}
        self.hud = HudCheck(paths.ICON_DIR / "paimon.png")
        self.in_play = True
        self.covered = []  # (x, y, radius) on the capture, where the overlay drew over the map
        self.position = None
        self.candidate = None
        self.jump = None  # (spot, first seen): a far, weak match waits here until later frames agree
        self.clock = 0
        self.misses = 0
        self.lead = 0
        self.zoom = 1
        self.zoom_pending = None  # (target_zoom, streak) for city/open-world hysteresis
        self.next_global = 0
        self.resume_until = 0
        self.next_waypoint = 0
        self.doubts = 0
        self.doubt_fails = 0  # consecutive failed rechecks on a weak lock -> drop lock so full search can recover
        self.bigmap_hint = None  # (map_id, x, y, timestamp) handed off from BigMap when M closes
        self.lost_near = None  # (layer, spot, when) the player was last sure of, searched widely for a while
        self.near_candidate = None
        self.next_near = 0
        self.prev_patch = None  # inner minimap grayscale for short-term phase-correlation coasting
        self.coast_until = 0
        self.next_under_check = 0.0
        self.hann = {}
        self.cone_deg = None
        self.red_ratio = 0.0
        self._frame_ref = None
        self._frame_cache = None  # (deblended_crop, marked_surf, marked_cave, frame, start)
        # Keyframe-anchored hybrid phaseCorrelate state (smooth ~55 Hz motion with zero drift)
        self.kf_patch = None
        self.kf_pos = None
        self.kf_zoom = 1
        self.kf_layer = None
        self.kf_frame = 0
        self.last_anchor = 0.0
        self.last_score = 0.0

    def _prepare_frame(self, minimap_bgr, cave=False):
        """De-blends camera view cone + vignette and computes icon mask ONCE per captured frame."""
        if self._frame_ref is minimap_bgr and self._frame_cache is not None:
            deb_crop, marked_surf, marked_cave, frame, start = self._frame_cache
            if cave and marked_cave is None:
                visible = deb_crop.shape[0]
                crop = minimap_bgr[start:start + visible, start:start + visible]
                marked_cave = icon_pixels(crop, cave=True)
                for x, y, radius in self.covered:
                    cv2.circle(marked_cave, (int(x - start), int(y - start)), radius, 255, -1)
                self._frame_cache = (deb_crop, marked_surf, marked_cave, frame, start)
            return deb_crop, (marked_cave if cave else marked_surf), frame
        frame = minimap_bgr.shape[0]
        visible = int(round(frame * VISIBLE_SIZE_1080P / MINIMAP_SIZE_1080P))
        start = (frame - visible) // 2
        gray_full = cv2.cvtColor(minimap_bgr, cv2.COLOR_BGR2GRAY)
        cone = detect_cone_angle(gray_full, self.cone_deg)
        if cone is not None:
            self.cone_deg = cone
        deb_full = deblend_minimap(gray_full, cone)
        deb_crop = deb_full[start:start + visible, start:start + visible]
        crop = minimap_bgr[start:start + visible, start:start + visible]
        marked_surf, self.red_ratio = icon_pixels(crop, cave=False, return_red=True)
        for x, y, radius in self.covered:
            cv2.circle(marked_surf, (int(x - start), int(y - start)), radius, 255, -1)
        marked_cave = None
        if cave:
            marked_cave = icon_pixels(crop, cave=True)
            for x, y, radius in self.covered:
                cv2.circle(marked_cave, (int(x - start), int(y - start)), radius, 255, -1)
        self._frame_ref = minimap_bgr
        self._frame_cache = (deb_crop, marked_surf, marked_cave, frame, start)
        return deb_crop, (marked_cave if cave else marked_surf), frame

    def template_from(self, minimap_bgr, size, cave=False):
        deb_crop, marked, _ = self._prepare_frame(minimap_bgr, cave=cave)
        icons = cv2.resize(marked, (size, size), interpolation=cv2.INTER_AREA)
        template = cv2.resize(deb_crop, (size, size), interpolation=cv2.INTER_AREA)
        if size not in self.circles:
            self.circles[size] = build_mask(size)
        return template, np.where(icons > 30, 0, self.circles[size]).astype(np.uint8)

    @property
    def map(self):
        return self.layer.map if self.layer else SURFACE_MAP

    @property
    def floor(self):
        return self.layer.floor if self.layer else None

    def layers_stamp(self):
        manifest = self.layer_folder / "layers.json"
        return manifest.stat().st_mtime if manifest.exists() else 0

    def search_layer(self, layer, minimap_bgr, around, reach=LOCAL_REACH, speculative=False):
        """Returns (position, score, lead, zoom) on one floor or separate map, near a spot."""
        best = (None, 0, 0, 1)
        local = (around[0] - layer.left, around[1] - layer.top)
        primary = layer.zooms or LAYER_ZOOMS
        is_cave = layer.floor is not None
        for zoom in primary:
            size = template_size(UNITS_PER_MINIMAP_PIXEL / zoom, LAYER_SCALE)
            template, mask = self.template_from(minimap_bgr, size, cave=is_cave)
            if speculative:
                found, score, lead = self.search(layer.image, LAYER_SCALE, template, mask, local, reach)
            else:
                found, score, lead = self.search_with_edge(layer.image, LAYER_SCALE, template, mask, local, reach, prefer_near=True)
            if not found or score <= best[1]:
                continue
            x, y = int(found[0] / LAYER_SCALE - size / 2), int(found[1] / LAYER_SCALE - size / 2)
            if layer.raw[max(y, 0):y + size, max(x, 0):x + size].std() < MIN_DETAIL:  # mostly outside floor: fake match
                continue
            best = ((found[0] + layer.left, found[1] + layer.top), score, lead, zoom)
        if best[1] >= LOCAL_MIN_SCORE or layer.zooms or speculative:
            return best
        # Cave entrances smoothly ramp zoom (1x -> 2x -> 3x): try intermediate scales + clean-half borders only on active floor
        for zoom in LAYER_TRANSITION_ZOOMS:
            size = template_size(UNITS_PER_MINIMAP_PIXEL / zoom, LAYER_SCALE)
            template, mask = self.template_from(minimap_bgr, size, cave=is_cave)
            found, score, lead = self.search_with_edge(layer.image, LAYER_SCALE, template, mask, local, reach, prefer_near=True)
            if not found or score <= best[1] or lead < CITY_SWITCH_LEAD:
                continue
            x, y = int(found[0] / LAYER_SCALE - size / 2), int(found[1] / LAYER_SCALE - size / 2)
            if layer.raw[max(y, 0):y + size, max(x, 0):x + size].std() < MIN_DETAIL:
                continue
            best = ((found[0] + layer.left, found[1] + layer.top), score, lead, zoom)
        if best[1] < LOCAL_MIN_SCORE:
            z = self.zoom if self.layer is layer else 1
            size = template_size(UNITS_PER_MINIMAP_PIXEL / z, LAYER_SCALE)
            template, mask = self.template_from(minimap_bgr, size, cave=is_cave)
            h_found, h_score, h_lead = self.search_clean_half(layer.image, LAYER_SCALE, template, mask, local)
            if h_found and h_score > best[1]:
                best = ((h_found[0] + layer.left, h_found[1] + layer.top), h_score, h_lead, z)
        return best

    def search_near_layers(self, minimap_bgr, around=None):
        """Returns (position, score, zoom, layer, lead). The layer the player is on comes first; the floors above
        and below are only tried when it matches poorly, throttled while still locked so Natlan stays smooth."""
        anchor = around or self.position
        if self.layer:
            found, score, lead, zoom = self.search_layer(self.layer, minimap_bgr, anchor)
        else:
            found, score, zoom, lead = self.search_near(minimap_bgr, anchor)
        best = (found, score, zoom, self.layer, lead)
        if score >= DOUBT_SCORE or self.map != SURFACE_MAP or (not self.layer and zoom == 1 and score >= 0.65 and lead >= 0.12):
            return best
        # While still locked on surface (0.60..0.72), throttle speculative floor scans so frame rate never stalls!
        if score >= LOCAL_MIN_SCORE and self.clock < self.next_under_check:
            return best
        self.next_under_check = self.clock + UNDER_CHECK_PAUSE
        check_reach = TIGHT_REACH if score >= LOCAL_MIN_SCORE else LOCAL_REACH
        for layer in self.layers:
            if layer is not self.layer and layer.floor is not None and layer.covers(anchor):
                found, score, lead, zoom = self.search_layer(layer, minimap_bgr, anchor, reach=check_reach, speculative=True)
                if found and score >= LOCAL_MIN_SCORE and score > best[1] + LAYER_SWITCH_LEAD:
                    best = (found, score, zoom, layer, lead)
        if self.layer:
            found, score, zoom, lead = self.search_near(minimap_bgr, anchor)
            if found and score >= LOCAL_MIN_SCORE and score > best[1] + LAYER_SWITCH_LEAD:
                best = (found, score, zoom, None, lead)
        return best

    def start_scan(self):
        if self.layers_stamp() != self.layers_built:
            self.layers, self.layers_built = load_layers(self.layer_folder, self.fine, self.waypoints), self.layers_stamp()
        self.scan = {"next": 0, "results": []} if self.layers else None

    def scan_layers(self, minimap_bgr, now):
        """Every floor and separate map at half detail, a slice per tick so the tracker never stalls;
        the best few are then checked at full detail. Only when the surface found nothing."""
        started = time.time()
        scan = self.scan
        scale = LAYER_SCALE * 2
        templates = {}
        while scan["next"] < len(self.layers) and time.time() - started < LAYER_SCAN_SECONDS:
            layer = self.layers[scan["next"]]
            scan["next"] += 1
            for zoom in layer.zooms or (LAYER_ZOOMS if layer.floor is not None else (1,)):  # the separate maps mostly show at the normal size
                if zoom not in templates:
                    templates[zoom] = self.template_from(minimap_bgr, template_size(UNITS_PER_MINIMAP_PIXEL / zoom, scale))
                found, score, _ = self.search(layer.small, scale, *templates[zoom])
                if found:
                    scan["results"].append((score, found, layer))
        if scan["next"] < len(self.layers):
            return None, 0
        self.scan = None
        self.next_global = now + GLOBAL_PAUSE
        picked, seen = [], set()
        for score, spot, layer in sorted(scan["results"], key=lambda r: r[0], reverse=True):
            if id(layer) not in seen and len(picked) < LAYER_CANDIDATES:
                seen.add(id(layer))
                picked.append((spot[0] + layer.left, spot[1] + layer.top, layer))
        results = []
        for x, y, layer in picked:
            found, score, lead, zoom = self.search_layer(layer, minimap_bgr, (x, y), LAYER_REFINE_REACH)
            if found:
                results.append((score, lead, found, zoom, layer))
        if not results:
            return None, 0
        results.sort(key=lambda r: r[0], reverse=True)
        score, lead, found, zoom, layer = results[0]
        rival = next((r[0] for r in results[1:]
                      if r[4].map != layer.map or np.hypot(r[2][0] - found[0], r[2][1] - found[1]) > 2 * LOCAL_REACH), 0)
        lead = min(lead, score - rival)
        plain = score >= GLOBAL_MIN_SCORE and lead >= LAYER_MIN_LEAD
        clear = score >= LAYER_LEAD_SCORE and lead >= LAYER_STRONG_LEAD
        if not plain and not clear:
            self.layer_candidate = None
            return None, score
        candidate = self.layer_candidate
        agrees = candidate and candidate[0] is layer and np.hypot(found[0] - candidate[1][0], found[1] - candidate[1][1]) < 400
        self.layer_candidate = (layer, found)
        if agrees or (plain and score >= LAYER_SURE_SCORE):
            return self.accept(found, score, zoom, layer)
        return None, score

    def pick_peak(self, scores, scale, left, top, size, around=None, prefer_near=False):
        """Finds the best match peak; when prefer_near=True, applies a dead-zone tiebreaker (0 penalty inside 28u
        so normal movement has zero lag, while preventing 30-180u sliding along flat deserts and straight borders)."""
        if prefer_near and around is not None:
            h, w = scores.shape
            yy, xx = np.ogrid[:h, :w]
            cx = around[0] / scale - left - size / 2.0
            cy = around[1] / scale - top - size / 2.0
            excess = np.maximum(np.hypot(xx - cx, yy - cy) * scale - NEAR_DEADZONE, 0.0)
            _, _, _, peak = cv2.minMaxLoc((scores - NEAR_DIST_PENALTY * excess).astype(np.float32))
            best = float(scores[peak[1], peak[0]])
        else:
            _, best, _, peak = cv2.minMaxLoc(scores)
            best = float(best)
        others = scores.copy()
        cv2.circle(others, peak, size // 2, -1, -1)
        x, y = refine_peak(scores, peak)
        position = ((x + left + size / 2) * scale, (y + top + size / 2) * scale)
        return position, best, best - float(cv2.minMaxLoc(others)[1])

    def search(self, mosaic, scale, template, mask, around=None, reach=LOCAL_REACH, prefer_near=False):
        """Returns (position, score, lead), looking near a position when one is given."""
        size = template.shape[0]
        left = top = 0
        area = mosaic
        if around:
            span = int(reach / scale) + size
            left = max(int(around[0] / scale) - span, 0)
            top = max(int(around[1] / scale) - span, 0)
            area = mosaic[top:top + 2 * span, left:left + 2 * span]
        if area.shape[0] < size or area.shape[1] < size:
            return None, 0, 0
        scores = score_map(area, template, mask)
        return self.pick_peak(scores, scale, left, top, size, around, prefer_near)

    def search_with_edge(self, mosaic, scale, template, mask, around, reach=LOCAL_REACH, prefer_near=False):
        """Fast grayscale first; if tinted, red-glowing or obscured, falls back to local Scharr edge matching (zero extra RAM)."""
        found, score, lead = self.search(mosaic, scale, template, mask, around, reach, prefer_near)
        if score >= DOUBT_SCORE or not around:
            return found, score, lead
        edge_mask = cv2.erode(mask, np.ones((3, 3), np.uint8))
        if (edge_mask > 0).sum() < EDGE_MIN_PIXELS:
            return found, score, lead
        size = template.shape[0]
        span = int(reach / scale) + size
        left = max(int(around[0] / scale) - span, 0)
        top = max(int(around[1] / scale) - span, 0)
        area = mosaic[top:top + 2 * span, left:left + 2 * span]
        if area.shape[0] < size or area.shape[1] < size:
            return found, score, lead
        scores = score_map(grad_image(area), grad_image(template), edge_mask)
        e_found, e_score, e_lead = self.pick_peak(scores, scale, left, top, size, around, prefer_near)
        if e_lead >= EDGE_LEAD_MIN and (e_score > score or (e_lead > lead + 0.12 and e_score >= LOCAL_KEEP_SCORE)):
            return e_found, e_score, e_lead
        return found, score, lead

    def search_clean_half(self, mosaic, scale, template, mask, around):
        """At map borders, up to half the minimap can be red Paimon fog or locked-region clouds;
        matching only the clean playable half (axis-aligned or diagonal) keeps the lock without sliding."""
        h, w = mask.shape
        cy, cx = h // 2, w // 2
        min_px = max(int(h * w * 0.08), 80)
        yy, xx = np.ogrid[:h, :w]
        halves = (
            yy < cy, yy >= cy, xx < cx, xx >= cx,
            (xx + yy) < h, (xx + yy) >= h, (xx - yy) < 0, (xx - yy) >= 0,
        )
        best = (None, 0.0, 0.0)
        for region in halves:
            half_mask = np.where(region, mask, 0).astype(np.uint8)
            if (half_mask > 0).sum() < min_px or template[half_mask > 0].std() < MIN_DETAIL:
                continue
            found, score, lead = self.search_with_edge(mosaic, scale, template, half_mask, around, reach=60, prefer_near=True)
            if found and score >= 0.66 and lead >= 0.14 and np.hypot(found[0] - around[0], found[1] - around[1]) <= 45:
                if score > best[1]:
                    best = (found, score, lead)
        return best

    def refine_fine(self, minimap_bgr, spot):
        """2x sharper sub-unit refinement on mosaic_fine_2 (2 u/px) in a tiny +-10u window (<0.5 ms)."""
        if self.fine is None or spot is None:
            return spot
        tpl, mk = self.template_from(minimap_bgr, self.fine_normal_size)
        if (mk > 0).sum() < 60:
            return spot
        ref, rsc, _ = self.search(self.fine, FINE_SCALE, tpl, mk, spot, reach=10, prefer_near=True)
        if ref and rsc >= 0.60 and np.hypot(ref[0] - spot[0], ref[1] - spot[1]) <= 8.0:
            return ref
        return spot

    def search_near(self, minimap_bgr, position):
        """Returns (position, score, zoom, lead). Uses a tight distance-regularized search while continuously
        locked so flat Sumeru deserts and straight map borders never slide sideways; widens only when needed."""
        normal, normal_mask = self.template_from(minimap_bgr, self.normal_size)
        steady = self.misses == 0 and self.clock >= self.resume_until
        reach = TIGHT_REACH if steady else LOCAL_REACH
        found, score, lead = self.search_with_edge(self.coarse, COARSE_SCALE, normal, normal_mask, position, reach=reach, prefer_near=steady)
        if steady and self.zoom == 1 and found and (score >= DOUBT_SCORE or (score >= 0.64 and lead >= 0.12)):
            return self.refine_fine(minimap_bgr, found), score, 1, lead
        # At world borders (red Paimon fog / locked edge): try 8-direction clean-half BEFORE widening or flipping zoom!
        if steady and self.zoom == 1 and (self.red_ratio >= 0.012 or score < LOCAL_MIN_SCORE):
            h_found, h_score, h_lead = self.search_clean_half(self.coarse, COARSE_SCALE, normal, normal_mask, position)
            if h_found and h_score >= max(score + 0.02, 0.66):
                return self.refine_fine(minimap_bgr, h_found), h_score, 1, h_lead
        best = (found, score, 1, lead)
        # Never flip into city/transition zoom while standing inside red world-border fog
        if self.red_ratio < 0.025:
            city, city_mask = self.template_from(minimap_bgr, self.city_size)
            city_found, city_score, city_lead = self.search_with_edge(self.fine, FINE_SCALE, city, city_mask, position, reach=reach, prefer_near=steady)
            clear = self.zoom >= 2.0 or city_lead >= max(CITY_SWITCH_LEAD, 0.16)
            if city_found and city_score > score and clear:
                best = (city_found, city_score, CITY_ZOOM, city_lead)
        if best[1] >= LOCAL_MIN_SCORE:
            if best[2] == 1:
                best = (self.refine_fine(minimap_bgr, best[0]), best[1], 1, best[3])
            return best
        if steady and self.red_ratio < 0.04:
            # Tight search missed (e.g. fast wind current or teleport): retry full LOCAL_REACH
            w_found, w_score, w_lead = self.search_with_edge(self.coarse, COARSE_SCALE, normal, normal_mask, position, reach=LOCAL_REACH, prefer_near=True)
            if w_found and w_score > best[1]:
                best = (w_found, w_score, 1, w_lead)
            if best[1] >= LOCAL_MIN_SCORE:
                return self.refine_fine(minimap_bgr, best[0]), best[1], 1, best[3]
        if self.red_ratio < 0.025:
            # Walking in/out of a city ramps the minimap smoothly between 1x and 3x: check intermediate scales locally
            for z in TRANSITION_ZOOMS:
                size = template_size(UNITS_PER_MINIMAP_PIXEL / z, FINE_SCALE)
                tpl, mk = self.template_from(minimap_bgr, size)
                t_found, t_score, t_lead = self.search_with_edge(self.fine, FINE_SCALE, tpl, mk, position, reach=reach, prefer_near=steady)
                if t_found and t_score > best[1] and t_lead >= max(CITY_SWITCH_LEAD, 0.16):
                    best = (t_found, t_score, z, t_lead)
            if best[1] >= LOCAL_MIN_SCORE:
                return best
        # Final fallback near world borders if not already tried
        if not (steady and self.zoom == 1):
            h_found, h_score, h_lead = self.search_clean_half(self.coarse, COARSE_SCALE, normal, normal_mask, position)
            if h_found and h_score > best[1]:
                best = (self.refine_fine(minimap_bgr, h_found), h_score, 1, h_lead)
        return best

    def search_city(self, minimap_bgr):
        """A cheap scan on the coarse map picks candidates, the sharp map (gray + Scharr edge) decides."""
        scout, scout_mask = self.template_from(minimap_bgr, self.scout_size)
        scores = score_map(self.coarse, scout, scout_mask)
        city, city_mask = self.template_from(minimap_bgr, self.city_size)
        half = self.scout_size / 2
        results = []
        for _ in range(CITY_CANDIDATES):
            _, _, _, peak = cv2.minMaxLoc(scores)
            cv2.circle(scores, peak, self.scout_size, -1, -1)
            around = ((peak[0] + half) * COARSE_SCALE, (peak[1] + half) * COARSE_SCALE)
            found, score, _ = self.search_with_edge(self.fine, FINE_SCALE, city, city_mask, around, reach=2 * COARSE_SCALE)
            if found:
                results.append((score, found))
        results.sort(key=lambda r: r[0], reverse=True)
        if len(results) < 2 or results[0][0] < CITY_MIN_SCORE or results[0][0] - results[1][0] < CITY_MIN_LEAD:
            return None, results[0][0] if results else 0
        return results[0][1], results[0][0]

    def best_waypoint(self, mosaic, scale, template, mask, edge=False):
        """Scores a small window around every waypoint. Returns (position, score, lead)."""
        size = template.shape[0]
        span = int(WAYPOINT_SLACK / scale) + size // 2 + 1
        query = grad_image(template) if edge else template
        results = []
        for x, y in self.waypoints:
            left, top = max(int(x / scale) - span, 0), max(int(y / scale) - span, 0)
            area = mosaic[top:top + 2 * span, left:left + 2 * span]
            if area.shape[0] < size or area.shape[1] < size or area.std() < MIN_DETAIL:
                continue
            _, best, _, peak = cv2.minMaxLoc(score_map(grad_image(area) if edge else area, query, mask))
            results.append((float(best), (peak[0] + left + size / 2) * scale, (peak[1] + top + size / 2) * scale))
        if not results:
            return None, 0, 0
        results.sort(reverse=True)
        best = results[0]
        rival = next((r[0] for r in results if np.hypot(r[1] - best[1], r[2] - best[2]) > 2 * LOCAL_REACH), 0)
        return (best[1], best[2]), best[0], best[0] - rival

    def search_waypoints(self, minimap_bgr, normal, normal_mask):
        """After a teleport the player stands at a waypoint or domain, so those spots are tried first."""
        found, score, lead = self.best_waypoint(self.coarse, COARSE_SCALE, normal, normal_mask)
        if found and score >= WAYPOINT_MIN_SCORE and lead >= WAYPOINT_MIN_LEAD:
            return found, score, 1, None
        edge_mask = cv2.erode(normal_mask, np.ones((3, 3), np.uint8))
        if (edge_mask > 0).sum() >= EDGE_MIN_PIXELS:
            e_found, e_score, e_lead = self.best_waypoint(self.coarse, COARSE_SCALE, normal, edge_mask, edge=True)
            if e_found and e_score >= 0.62 and e_lead >= EDGE_LEAD_MIN:
                return e_found, e_score, 1, None
        city, city_mask = self.template_from(minimap_bgr, self.city_size)
        found, score, lead = self.best_waypoint(self.fine, FINE_SCALE, city, city_mask)
        if found and score >= CITY_MIN_SCORE and lead >= CITY_MIN_LEAD:
            return found, score, CITY_ZOOM, None
        # Also try waypoints on separate maps AND underground floors (caves, Kuuvahki, Fontaine, Chasm, Enkanomiya...)
        # Precompute templates once per zoom (never inside the 318-layer loop!)
        layer_tpls = {}
        for z in (1, 2, 3):
            sz = template_size(UNITS_PER_MINIMAP_PIXEL / z, LAYER_SCALE)
            tpl, mk = self.template_from(minimap_bgr, sz)
            emk = cv2.erode(mk, np.ones((3, 3), np.uint8))
            etpl = np.where(emk > 0, grad_image(tpl), 0).astype(np.uint8)
            layer_tpls[z] = (sz, tpl, mk, etpl, emk)
        sep_hits = []
        floor_cands = []
        for layer in self.layers:
            if not layer.waypoints:
                continue
            if layer.floor is None:
                for zoom in layer.zooms or (1,):
                    if zoom in layer_tpls:
                        size, tpl, mk, _, _ = layer_tpls[zoom]
                    else:
                        size = template_size(UNITS_PER_MINIMAP_PIXEL / zoom, LAYER_SCALE)
                        tpl, mk = self.template_from(minimap_bgr, size)
                    span = int(WAYPOINT_SLACK / LAYER_SCALE) + size // 2 + 1
                    for wx, wy in layer.waypoints:
                        lx, ly = wx - layer.left, wy - layer.top
                        left, top = max(int(lx / LAYER_SCALE) - span, 0), max(int(ly / LAYER_SCALE) - span, 0)
                        area = layer.image[top:top + 2 * span, left:left + 2 * span]
                        if area.shape[0] < size or area.shape[1] < size or area.std() < MIN_DETAIL:
                            continue
                        _, sc, _, pk = cv2.minMaxLoc(score_map(area, tpl, mk))
                        pos = ((pk[0] + left + size / 2) * LAYER_SCALE + layer.left,
                               (pk[1] + top + size / 2) * LAYER_SCALE + layer.top)
                        sep_hits.append((float(sc), pos, zoom, layer))
            elif layer.grad is not None:
                # Pass 1: fast FFT unmasked edge scan across all underground floor waypoints (~0.4s total)
                for zoom in layer.zooms or LAYER_ZOOMS:
                    size, _, _, etpl, _ = layer_tpls[zoom]
                    span = int(WAYPOINT_SLACK / LAYER_SCALE) + size // 2 + 1
                    for wx, wy in layer.waypoints:
                        lx, ly = wx - layer.left, wy - layer.top
                        left, top = max(int(lx / LAYER_SCALE) - span, 0), max(int(ly / LAYER_SCALE) - span, 0)
                        area_g = layer.grad[top:top + 2 * span, left:left + 2 * span]
                        if area_g.shape[0] < size or area_g.shape[1] < size:
                            continue
                        _, sc, _, _ = cv2.minMaxLoc(cv2.matchTemplate(area_g, etpl, cv2.TM_CCOEFF_NORMED))
                        floor_cands.append((float(sc), layer, zoom, left, top, span))
        if sep_hits:
            sep_hits.sort(key=lambda r: r[0], reverse=True)
            best = sep_hits[0]
            rival = next((r[0] for r in sep_hits[1:]
                          if r[3].map != best[3].map or np.hypot(r[1][0] - best[1][0], r[1][1] - best[1][1]) > 2 * LOCAL_REACH), 0)
            if best[0] >= WAYPOINT_MIN_SCORE and best[0] - rival >= WAYPOINT_MIN_LEAD:
                return best[1], best[0], best[2], best[3]
        # Pass 2: exact masked edge + gray check on top 10 underground candidates (~10ms)
        if floor_cands:
            floor_cands.sort(key=lambda r: r[0], reverse=True)
            verified = []
            seen_floors = set()
            for _, layer, zoom, left, top, span in floor_cands:
                key = (layer.floor, zoom)
                if key in seen_floors:
                    continue
                seen_floors.add(key)
                size, tpl, mk, _, emk = layer_tpls[zoom]
                area = layer.image[top:top + 2 * span, left:left + 2 * span]
                area_g = layer.grad[top:top + 2 * span, left:left + 2 * span]
                raw_area = layer.raw[top:top + 2 * span, left:left + 2 * span]
                if area.shape[0] < size or area.shape[1] < size or raw_area.std() < MIN_DETAIL:
                    continue
                _, gsc, _, gpk = cv2.minMaxLoc(score_map(area, tpl, mk))
                esc = 0.0
                epk = gpk
                if (emk > 0).sum() >= EDGE_MIN_PIXELS:
                    _, esc, _, epk = cv2.minMaxLoc(score_map(area_g, grad_image(tpl), emk))
                pk = epk if esc >= gsc else gpk
                pos = ((pk[0] + left + size / 2) * LAYER_SCALE + layer.left,
                       (pk[1] + top + size / 2) * LAYER_SCALE + layer.top)
                combined = 0.4 * float(gsc) + 0.6 * float(esc)
                verified.append((combined, max(float(gsc), float(esc)), float(esc), pos, zoom, layer))
                if len(verified) >= 10:
                    break
            if verified:
                verified.sort(key=lambda r: r[0], reverse=True)
                top1 = verified[0]
                rival = next((r[0] for r in verified[1:] if r[5].floor != top1[5].floor), 0)
                if top1[1] >= 0.65 and top1[2] >= 0.55 and top1[0] - rival >= 0.12:
                    return top1[3], top1[1], top1[4], top1[5]
        return None, 0, 1, None

    def search_bigmap_hint(self, minimap_bgr, normal, normal_mask, now):
        """Uses the exact map/coords BigMap matched moments ago before M closed (instant Natlan/underground recovery)."""
        hint = self.bigmap_hint
        if not hint or now - hint[3] > 20.0:
            self.bigmap_hint = None
            return None
        map_id, hx, hy, _ = hint
        if map_id == SURFACE_MAP:
            found, score, lead = self.search_with_edge(self.coarse, COARSE_SCALE, normal, normal_mask, (hx, hy), reach=900)
            if found and score >= LOCAL_MIN_SCORE and lead >= 0.12:
                self.bigmap_hint = None
                return self.accept(found, score, 1, None)
            city, city_mask = self.template_from(minimap_bgr, self.city_size)
            cf, cs, cl = self.search_with_edge(self.fine, FINE_SCALE, city, city_mask, (hx, hy), reach=600)
            if cf and cs >= CITY_MIN_SCORE and cl >= 0.14:
                self.bigmap_hint = None
                return self.accept(cf, cs, CITY_ZOOM, None)
            best_layer = None
            for layer in self.layers:
                if layer.floor is not None and layer.covers((hx, hy), margin=600):
                    lf, ls, ll, lz = self.search_layer(layer, minimap_bgr, (hx, hy), 600)
                    if lf and ls >= LAYER_LEAD_SCORE and ll >= LAYER_STRONG_LEAD:
                        if not best_layer or ls > best_layer[1]:
                            best_layer = (lf, ls, lz, layer)
            if best_layer:
                self.bigmap_hint = None
                return self.accept(*best_layer)
        else:
            for layer in self.layers:
                if layer.floor is None and layer.map == map_id:
                    lf, ls, ll, lz = self.search_layer(layer, minimap_bgr, (hx, hy), 900)
                    if lf and ls >= LOCAL_MIN_SCORE and ll >= 0.12:
                        self.bigmap_hint = None
                        return self.accept(lf, ls, lz, layer)
        return None

    def recheck(self, minimap_bgr, normal, normal_mask, now, found, score, zoom, lead=0.0):
        """Weak & ambiguous matches in a row may mean a wrong lock: re-verify with fast FFT gray+edge."""
        self.doubts = 0
        started = time.time()
        better, better_score, better_lead = self.search_surface(minimap_bgr, normal, normal_mask)
        rest = CITY_RECHECK_PAUSE if zoom == CITY_ZOOM else RECHECK_PAUSE
        self.next_global = now + rest + time.time() - started
        if better and better_score >= GLOBAL_MIN_SCORE and better_lead >= SURE_LEAD and better_score > score + 0.04:
            self.doubt_fails = 0
            return self.accept(better, better_score, 1)
        if score < 0.65 and lead < 0.08:
            city_found, city_score = self.search_city(minimap_bgr)
            if city_found and city_score > score + 0.04:
                self.doubt_fails = 0
                return self.accept(city_found, city_score, CITY_ZOOM)
            self.doubt_fails += 1
            if self.doubt_fails >= 2:  # repeatedly weak & ambiguous lock (e.g. wrong Sumeru spot while in Natlan): drop it!
                self.doubt_fails = 0
                self.position = self.layer = self.prev_patch = None
                self.start_scan()
                return None, score
        else:
            self.doubt_fails = 0
        return self.accept(found, score, zoom, self.layer)

    def wait_for_minimap(self, minimap_bgr, normal, normal_mask, now, score):
        """Keeps the position through the fade-in, while still noticing a teleport right away."""
        if now >= self.next_waypoint:
            self.next_waypoint = now + RESUME_WAYPOINT_EVERY
            found, waypoint_score, zoom, layer = self.search_waypoints(minimap_bgr, normal, normal_mask)
            if found:
                return self.accept(found, waypoint_score, zoom, layer)
        return self.position, score

    def _reset_keyframe(self):
        self.kf_patch = self.kf_pos = self.kf_layer = None
        self.kf_frame = 0
        self.last_anchor = 0.0

    def _set_keyframe(self, patch, frame, pos, zoom, layer):
        self.kf_patch = patch
        self.kf_pos = pos
        self.kf_zoom = zoom
        self.kf_layer = layer
        self.kf_frame = frame

    def accept(self, position, score, zoom, layer=None):
        """A far jump with a weak score held for a moment: wrong locks scored 0.60-0.70 and fell back within seconds."""
        far = self.position and np.hypot(position[0] - self.position[0], position[1] - self.position[1]) > JUMP_CHECK_UNITS
        other_map = self.position and (layer.map if layer else SURFACE_MAP) != self.map
        if (far or other_map) and score < JUMP_SURE_SCORE:
            if not self.jump or self.jump[2] is not layer or np.hypot(position[0] - self.jump[0][0], position[1] - self.jump[0][1]) > JUMP_AGREE_UNITS:
                self.jump = (position, self.clock, layer)
            if self.clock - self.jump[1] < JUMP_CONFIRM_SECONDS:
                return self.position, score
        self.jump = None
        self.scan = None
        self.lost_near = None
        if other_map or far or layer is not self.layer or zoom != self.zoom:
            self._reset_keyframe()
        self.position, self.misses, self.zoom, self.layer, self.last_score = position, 0, zoom, layer, score
        return position, score

    def inner_patch(self, minimap_bgr, cave=False):
        """De-blended, icon-cleaned inner grayscale patch so static arrow/pins never drag phaseCorrelate to (0, 0)."""
        deb_crop, marked, frame = self._prepare_frame(minimap_bgr, cave=cave)
        vis = deb_crop.shape[0]
        side = int(round(vis * 0.68))
        start = (vis - side) // 2
        patch = deb_crop[start:start + side, start:start + side].astype(np.float32)
        mk = marked[start:start + side, start:start + side] > 0
        # Also mask center player-arrow disc so stationary arrow never biases optical shift toward zero
        c = (side - 1) * 0.5
        r_arrow = max(side * 0.16, 4.0)
        yy, xx = np.ogrid[:side, :side]
        mk = mk | (((xx - c) ** 2 + (yy - c) ** 2) <= r_arrow * r_arrow)
        clean = ~mk
        if clean.sum() >= 32:
            fill = float(np.median(patch[clean]))
            patch = np.where(mk, fill, patch)
        return patch, frame

    def _phase_shift(self, ref_patch, cur_patch):
        size = cur_patch.shape[0]
        if size not in self.hann:
            self.hann[size] = cv2.createHanningWindow((size, size), cv2.CV_32F)
        (dx, dy), response = cv2.phaseCorrelate(ref_patch, cur_patch, self.hann[size])
        return float(dx), float(dy), float(response)

    def coast(self, minimap_bgr, now):
        """Tracks minimap shift frame-to-frame for up to ~1.8s when combat glow or overlays momentarily hide the match."""
        if not self.position or now > self.coast_until:
            return None
        patch, frame = self.inner_patch(minimap_bgr, cave=bool(self.layer and self.layer.floor is not None))
        prev = self.prev_patch
        self.prev_patch = patch
        if prev is None or prev.shape != patch.shape:
            return None
        dx, dy, response = self._phase_shift(prev, patch)
        if response < COAST_MIN_RESPONSE:
            return None
        units_per_px = (MINIMAP_SIZE_1080P / frame) * UNITS_PER_MINIMAP_PIXEL / max(self.zoom, 1)
        step = np.hypot(dx, dy) * units_per_px
        if step > 45:
            return None
        # When the player moves right (+x), the minimap image shifts left (-dx)
        self.position = (self.position[0] - dx * units_per_px, self.position[1] - dy * units_per_px)
        return self.position

    def locate(self, minimap_bgr, now=None):
        """Returns (position or None, score). Menus and weak matches never move the position."""
        now = time.time() if now is None else now
        self.clock = now
        self._frame_ref = None
        self._frame_cache = None
        self.in_play = self.hud.visible(minimap_bgr)
        if not self.in_play:
            self.resume_until = now + RESUME_GRACE
            self.prev_patch = None
            self._reset_keyframe()
            return self.position, 0
        normal, normal_mask = self.template_from(minimap_bgr, self.normal_size)
        if (normal_mask > 0).sum() < 40 or normal[normal_mask > 0].std() < MIN_DETAIL:
            coasted = self.coast(minimap_bgr, now) if self.position else None
            return (coasted or self.position), 0
        score = 0
        if self.position:
            is_cave = bool(self.layer and self.layer.floor is not None)
            cur_patch, frame = self.inner_patch(minimap_bgr, cave=is_cave)
            pred_pos = None
            kf_resp = 0.0
            kf_shift_px = 0.0
            if (self.misses == 0 and now >= self.resume_until and self.kf_patch is not None
                    and self.kf_patch.shape == cur_patch.shape and self.kf_layer is self.layer and self.kf_zoom == self.zoom):
                dx, dy, kf_resp = self._phase_shift(self.kf_patch, cur_patch)
                kf_shift_px = float(np.hypot(dx, dy))
                u_per_px = (MINIMAP_SIZE_1080P / frame) * UNITS_PER_MINIMAP_PIXEL / max(self.zoom, 1)
                step_u = kf_shift_px * u_per_px
                if kf_resp >= HYBRID_MIN_RESPONSE and step_u <= HYBRID_MAX_STEP:
                    # Stationary micro-deadband: when camera turns or standing still, never emit sub-pixel noise
                    if kf_shift_px < HYBRID_STILL_PX:
                        pred_pos = self.kf_pos
                    else:
                        pred_pos = (self.kf_pos[0] - dx * u_per_px, self.kf_pos[1] - dy * u_per_px)
                    # Fast ~55 Hz tick: hold smooth sub-pixel keyframe phaseCorrelate between periodic template anchors
                    if (self.red_ratio < 0.04 and (now - self.last_anchor) < ANCHOR_INTERVAL
                            and kf_shift_px < HYBRID_KEYFRAME_PX and self.doubts == 0):
                        self.position = pred_pos
                        self.prev_patch = cur_patch
                        self.coast_until = now + COAST_MAX_SECONDS
                        return pred_pos, self.last_score
            found, score, zoom, layer, lead = self.search_near_layers(minimap_bgr, around=pred_pos or self.position)
            # Zoom hysteresis: require 2 anchor frames (or strong lead >= 0.22) before toggling between 1x and city zoom
            if found and layer is None and self.layer is None and zoom != self.zoom and lead < 0.22:
                prev_z, cnt = self.zoom_pending if self.zoom_pending else (None, 0)
                cnt = cnt + 1 if prev_z == zoom else 1
                self.zoom_pending = (zoom, cnt)
                if cnt < 2:
                    # Keep current zoom for one more anchor frame to stop city-border flip-flopping
                    zoom = self.zoom
            else:
                self.zoom_pending = None
            ref_pos = pred_pos or self.position
            jump_dist = np.hypot(found[0] - ref_pos[0], found[1] - ref_pos[1]) if found else 999
            # Anti-jump ("sapıtma") guard: while continuously in-play (no loading screen), reject weak far leaps
            wild_leap = found and now >= self.resume_until and jump_dist > 75 and not (score >= JUMP_SURE_SCORE and lead >= 0.15)
            kept = found and not wild_leap and score >= LOCAL_KEEP_SCORE and lead >= LOCAL_KEEP_LEAD and jump_dist <= LOCAL_KEEP_UNITS
            if found and not wild_leap and (score >= LOCAL_MIN_SCORE or kept):
                # Smoothly fuse template anchor with phaseCorrelate prediction when they agree closely (eliminates jitter)
                if pred_pos is not None and layer is self.layer and zoom == self.zoom:
                    agree_dist = float(np.hypot(found[0] - pred_pos[0], found[1] - pred_pos[1]))
                    if kf_shift_px < HYBRID_STILL_PX and agree_dist <= HYBRID_STILL_ANCHOR:
                        # Player is standing still and anchor agrees closely: lock dead-still (0.00u jitter!)
                        found = pred_pos
                    elif agree_dist <= HYBRID_FUSE_MAX_DIST:
                        found = (0.35 * found[0] + 0.65 * pred_pos[0], 0.35 * found[1] + 0.65 * pred_pos[1])
                limit = CITY_DOUBT_SCORE if zoom >= 2.0 else DOUBT_SCORE
                clear_desert = zoom == 1 and score >= 0.65 and lead >= 0.12
                self.doubts = self.doubts + 1 if score < limit and not layer and not clear_desert else 0
                self.prev_patch = cur_patch
                self.coast_until = now + COAST_MAX_SECONDS
                self.last_anchor = now
                if self.doubts >= DOUBT_TICKS and now >= self.next_global:
                    self._reset_keyframe()
                    return self.recheck(minimap_bgr, normal, normal_mask, now, found, score, zoom, lead)
                accepted, sc = self.accept(found, score, zoom, layer)
                if (self.kf_patch is None or kf_shift_px >= HYBRID_KEYFRAME_PX
                        or pred_pos is None or np.hypot(accepted[0] - pred_pos[0], accepted[1] - pred_pos[1]) > 4.0):
                    self._set_keyframe(cur_patch, frame, accepted, zoom, layer)
                elif self.kf_pos is not None:
                    # Keep keyframe world anchor strictly synchronized with fused position -> zero 12Hz sawtooth!
                    self.kf_pos = (self.kf_pos[0] + (accepted[0] - pred_pos[0]), self.kf_pos[1] + (accepted[1] - pred_pos[1]))
                return accepted, sc
            self._reset_keyframe()
            if now < self.resume_until:
                if self.bigmap_hint:
                    hinted = self.search_bigmap_hint(minimap_bgr, normal, normal_mask, now)
                    if hinted:
                        return hinted
                return self.wait_for_minimap(minimap_bgr, normal, normal_mask, now, score)
            coasted = self.coast(minimap_bgr, now)
            if coasted is not None:
                return coasted, score
            self.misses += 1
            if self.misses < LOST_AFTER_MISSES:
                return self.position, score
            self.lost_near = (self.layer, self.position, now)
            self.position, self.layer, self.prev_patch = None, None, None
            found, waypoint_score, zoom, wp_layer = self.search_waypoints(minimap_bgr, normal, normal_mask)
            if found:
                return self.accept(found, waypoint_score, zoom, wp_layer)
        if self.bigmap_hint:
            hinted = self.search_bigmap_hint(minimap_bgr, normal, normal_mask, now)
            if hinted:
                return hinted
        if self.lost_near and now - self.lost_near[2] < NEAR_LOST_SECONDS and now >= self.next_near:
            self.next_near = now + NEAR_LOST_EVERY
            found = self.search_lost_near(minimap_bgr, normal, normal_mask)
            if found:
                return found
        if self.lost_near and now - self.lost_near[2] < NEAR_ONLY_SECONDS:
            return None, score
        if self.scan:
            return self.scan_layers(minimap_bgr, now)
        if now < self.next_global:
            return None, score
        started = time.time()
        position, score = self.search_everywhere(minimap_bgr, normal, normal_mask)
        self.next_global = now + GLOBAL_PAUSE + time.time() - started
        return position, score

    def search_lost_near(self, minimap_bgr, normal, normal_mask):
        """Wide search on the map the player was lost on; a weak match far ahead of the rest counts when two agree."""
        layer, spot, _ = self.lost_near
        if layer:
            found, score, lead, zoom = self.search_layer(layer, minimap_bgr, spot, NEAR_LOST_REACH)
        else:
            (found, score, lead), zoom = self.search_with_edge(self.coarse, COARSE_SCALE, normal, normal_mask, spot, NEAR_LOST_REACH), 1
            if not found or score < LAYER_LEAD_SCORE:
                hf, hs, hl = self.search_clean_half(self.coarse, COARSE_SCALE, normal, normal_mask, spot)
                if hf and hs > score:
                    found, score, lead = hf, hs, hl
        if not found or score < LAYER_LEAD_SCORE or lead < LAYER_STRONG_LEAD:
            self.near_candidate = None
            return None
        candidate, self.near_candidate = self.near_candidate, found
        if score >= LAYER_SURE_SCORE or (candidate and np.hypot(found[0] - candidate[0], found[1] - candidate[1]) < NEAR_LOST_AGREE):
            self.lost_near = self.near_candidate = None
            return self.accept(found, score, zoom, layer)
        return None

    def search_rootsift(self, normal, normal_mask):
        """Instant (~5-10 ms) full-Teyvat RootSIFT KD-Tree lookup verified by masked local NCC+edge."""
        cands = self.relocator.candidates(normal, normal_mask, top_k=5)
        if not cands:
            return None, 0.0, 0.0
        results = []
        for around in cands:
            found, score, local_lead = self.search_with_edge(self.coarse, COARSE_SCALE, normal, normal_mask, around, reach=180)
            if found:
                results.append((score, local_lead, found))
        if not results:
            return None, 0.0, 0.0
        results.sort(key=lambda r: r[0], reverse=True)
        score, local_lead, found = results[0]
        rival = next((r[0] for r in results[1:] if np.hypot(r[2][0] - found[0], r[2][1] - found[1]) > 2 * LOCAL_REACH), 0.0)
        lead = min(local_lead, score - rival) if rival > 0 else local_lead
        if score >= SURE_SCORE and lead >= SURE_LEAD:
            return found, score, lead
        if score >= GLOBAL_MIN_SCORE and lead >= 0.18:
            return found, score, lead
        return None, score, lead

    def search_surface(self, minimap_bgr, normal, normal_mask):
        """Tries ~6 ms RootSIFT FLANN global relocator first; falls back to full-map zero-mean FFT (gray + Scharr edge)."""
        rs_found, rs_score, rs_lead = self.search_rootsift(normal, normal_mask)
        if rs_found is not None:
            return rs_found, rs_score, rs_lead
        small, small_mask = self.template_from(minimap_bgr, self.half_size)
        valid_g = small_mask > 0
        if valid_g.sum() < 20:
            return None, 0, 0
        tpl_g = np.where(valid_g, (small.astype(np.float32) - small[valid_g].mean()) * self.half_taper, 0.0).astype(np.float32)
        sc_g = cv2.matchTemplate(self.half_f, tpl_g, cv2.TM_CCOEFF_NORMED)
        emk = cv2.erode(small_mask, np.ones((3, 3), np.uint8))
        valid_e = emk > 0
        if valid_e.sum() >= 16:
            eg = grad_image(small).astype(np.float32)
            tpl_e = np.where(valid_e, (eg - eg[valid_e].mean()) * self.half_taper, 0.0).astype(np.float32)
            sc_e = cv2.matchTemplate(self.half_grad_f, tpl_e, cv2.TM_CCOEFF_NORMED)
            sc_comb = 0.5 * sc_g + 0.5 * sc_e
        else:
            sc_e = None
            sc_comb = sc_g
        half = self.half_size / 2
        candidates = []
        for smap, count in ((sc_comb.copy(), SURFACE_CANDIDATES), *(([(sc_e.copy(), 4)] if sc_e is not None else []))):
            for _ in range(count):
                _, _, _, peak = cv2.minMaxLoc(smap)
                cv2.circle(smap, peak, self.half_size, -1, -1)
                around = ((peak[0] + half) * COARSE_SCALE * 2, (peak[1] + half) * COARSE_SCALE * 2)
                if not any(np.hypot(around[0] - ox, around[1] - oy) < SURFACE_REFINE_UNITS for ox, oy in candidates):
                    candidates.append(around)
        results = []
        for around in candidates:
            found, score, _ = self.search_with_edge(self.coarse, COARSE_SCALE, normal, normal_mask, around, SURFACE_REFINE_UNITS)
            if found:
                results.append((score, found))
        if not results:
            return None, 0, 0
        results.sort(key=lambda r: r[0], reverse=True)
        score, found = results[0]
        rival = next((r[0] for r in results[1:] if np.hypot(r[1][0] - found[0], r[1][1] - found[1]) > 2 * LOCAL_REACH), 0)
        return found, score, score - rival

    def search_everywhere(self, minimap_bgr, normal, normal_mask):
        found, score, self.lead = self.search_surface(minimap_bgr, normal, normal_mask)
        if found and score >= GLOBAL_MIN_SCORE and self.lead >= MIN_LEAD:
            agrees = self.candidate and np.hypot(found[0] - self.candidate[0], found[1] - self.candidate[1]) < 400
            self.candidate = found
            if agrees or score >= SURE_SCORE:
                return self.accept(found, score, 1)
        else:
            self.candidate = None
        city_found, city_score = self.search_city(minimap_bgr)
        if city_found:
            return self.accept(city_found, city_score, CITY_ZOOM)
        self.start_scan()  # runs over the next ticks
        return None, max(score, city_score)


def find_game_window():
    """Returns (window, client rectangle), or None when the game is closed or minimized."""
    user32 = ctypes.windll.user32
    user32.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
    user32.FindWindowW.restype = wintypes.HWND
    for title in GAME_TITLES:
        window = user32.FindWindowW(None, title)
        if window and not user32.IsIconic(window):
            rect = wintypes.RECT()
            origin = wintypes.POINT(0, 0)
            user32.GetClientRect(window, ctypes.byref(rect))
            user32.ClientToScreen(window, ctypes.byref(origin))
            return window, (origin.x, origin.y, rect.right, rect.bottom)
    return None


def game_has_focus():
    for title in GAME_TITLES:
        user32 = ctypes.windll.user32
        user32.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
        user32.FindWindowW.restype = wintypes.HWND
        user32.GetForegroundWindow.restype = wintypes.HWND
        window = user32.FindWindowW(None, title)
        if window and user32.GetForegroundWindow() == window:
            return True
    return False


def game_or_overlay_focused(window):
    """True only when Genshin Impact itself or our own Velshin overlay panel is the foreground window.
    Prevents TOPMOST in-game overlays from floating over Discord, browsers, or desktop on Alt-Tab."""
    user32 = ctypes.windll.user32
    user32.GetForegroundWindow.restype = wintypes.HWND
    fg = user32.GetForegroundWindow()
    if not fg:
        return False
    if fg == window:
        return True
    cls = ctypes.create_unicode_buffer(64)
    user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.GetClassNameW(fg, cls, 64)
    if cls.value == "VelshinLayer":
        return True
    title = ctypes.create_unicode_buffer(64)
    user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.GetWindowTextW(fg, title, 64)
    return title.value == "Velshin Video"


def is_covered(window, region):
    """True when another opaque window sits on top of the minimap.
    When the game itself is the foreground window, never let transparent overlays (Discord/NVIDIA/Xbox) block tracking."""
    user32 = ctypes.windll.user32
    user32.GetForegroundWindow.restype = wintypes.HWND
    if user32.GetForegroundWindow() == window:
        return False
    user32.WindowFromPoint.argtypes = [wintypes.POINT]
    user32.WindowFromPoint.restype = wintypes.HWND
    user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
    user32.GetAncestor.restype = wintypes.HWND
    center = wintypes.POINT(region["left"] + region["width"] // 2, region["top"] + region["height"] // 2)
    return user32.GetAncestor(user32.WindowFromPoint(center), GA_ROOT) != window


def hud_scale(client):
    """Matches Unity/Genshin's HUD scale on 16:9, 16:10 laptops (1920x1200/2560x1600) and 21:9 ultrawides."""
    _, _, width, height = client
    return min(width / 1920, height / 1080)


def minimap_region(client):
    left, top, _, _ = client
    scale = hud_scale(client)
    return {
        "left": left + round(MINIMAP_LEFT_1080P * scale),
        "top": top + round(MINIMAP_TOP_1080P * scale),
        "width": round(MINIMAP_SIZE_1080P * scale),
        "height": round(MINIMAP_SIZE_1080P * scale),
    }


class Tracker:
    def __init__(self, mosaic_path, debug_path=None, drawn_pins=lambda: [], near_chest=lambda: False,
                 map_hidden=lambda: False, near_oculus=lambda: None, on_oculus_seen=lambda label_id, point_id=None: None,
                 open_oculi=lambda: [], artifact_on=lambda: False, on_fast_capture=None,
                 uid_needed=lambda: False, on_uid_detected=lambda uid: None):
        self.drawn_pins = drawn_pins  # map positions of what the overlay shows to screen capture
        self.map_hidden = map_hidden  # something of ours covers the opened map, such as the video player
        self.prompt = ChestPrompt(paths.ICON_DIR / "chest_icon.png")
        self.oculus_prompt = OculusPrompt(Path(mosaic_path).parent)
        self.prompt_time = 0
        self.near_chest = near_chest
        self.near_oculus = near_oculus
        self.on_oculus_seen = on_oculus_seen
        self.open_oculi = open_oculi
        self.artifact_on = artifact_on
        self.on_fast_capture = on_fast_capture
        self.uid_needed = uid_needed
        self.on_uid_detected = on_uid_detected
        self.last_uid_scan = 0.0
        self.artifact_scanner = None
        self.last_art_scan = 0.0
        self.last_artifact = None
        self.star_watch = {}  # point_id: {"seen": int, "gone": int, "touched": float}
        self.mosaic_path = Path(mosaic_path)
        self.debug_path = debug_path if paths.DEBUG else None
        self.state = {"status": "off", "x": None, "y": None, "score": 0, "time": 0}
        self.lock = threading.Lock()

    def _ensure_scanner(self):
        if self.artifact_scanner is None:
            try:
                import artifact_scan
                self.artifact_scanner = artifact_scan.ArtifactScanner(on_fast_capture=self.on_fast_capture)
            except Exception:
                self.artifact_scanner = False
        return self.artifact_scanner or None

    def start_fast_scan(self):
        sc = self._ensure_scanner()
        return sc.start_fast_scan() if sc else {"active": False, "error": "scanner unavailable"}

    def stop_fast_scan(self):
        sc = self.artifact_scanner if self.artifact_scanner else None
        return sc.stop_fast_scan() if sc else {"active": False, "queued": 0, "captured": 0, "saved": 0, "dupes": 0, "failed": 0, "lastName": ""}

    def fast_scan_status(self):
        sc = self.artifact_scanner if self.artifact_scanner else None
        return sc.fast_status() if sc else {"active": False, "queued": 0, "captured": 0, "saved": 0, "dupes": 0, "failed": 0, "lastName": ""}

    def snapshot(self):
        with self.lock:
            return dict(self.state)

    def update(self, **fields):
        with self.lock:
            self.state.update(fields, time=time.time())

    def start(self):
        threading.Thread(target=self.run, daemon=True).start()
        threading.Thread(target=self.watch_prompt, daemon=True).start()
        threading.Thread(target=self.watch_oculus, daemon=True).start()

    def watch_prompt(self):
        """Looks for the chest prompt quickly, but only while a chest is close."""
        import mss

        with mss.mss() as screen:
            while True:
                found = find_game_window() if self.near_chest() else None
                if not found:
                    time.sleep(PROMPT_IDLE_SECONDS)
                    continue
                client = found[1]
                seen = time.time()
                area = np.array(screen.grab(self.prompt.region(client)))[:, :, :3]
                if self.prompt.score(area, client[3]) >= PROMPT_MIN_SCORE:
                    self.prompt_time = seen
                time.sleep(PROMPT_NEAR_SECONDS)

    def watch_oculus(self):
        """Looks for an oculus pickup icon on the left side ('Obtained / Elde Edildi') while near an open oculus."""
        import mss

        streak = (None, 0)
        with mss.mss() as screen:
            while True:
                label_id = self.near_oculus()
                found = find_game_window() if label_id else None
                if not found:
                    streak = (None, 0)
                    time.sleep(OCULUS_IDLE_SECONDS)
                    continue
                client = found[1]
                area = np.array(screen.grab(self.oculus_prompt.region(client)))[:, :, :3]
                score = self.oculus_prompt.score(area, label_id, client[3])
                if score >= OCULUS_CONFIRM_SCORE:
                    self.on_oculus_seen(label_id)
                    streak = (None, 0)
                    time.sleep(1.0)
                elif score >= OCULUS_MIN_SCORE:
                    count = streak[1] + 1 if streak[0] == label_id else 1
                    streak = (label_id, count)
                    if count >= 2:
                        self.on_oculus_seen(label_id)
                        streak = (None, 0)
                        time.sleep(1.0)
                else:
                    streak = (None, 0)
                time.sleep(OCULUS_NEAR_SECONDS)

    def map_files(self):
        """When the map pictures were last written: the weekly refresh rebuilds them while the tracker runs."""
        files = (self.mosaic_path, self.mosaic_path.with_name("mosaic_fine_2.png"), self.mosaic_path.parent / "layers" / "layers.json")
        return tuple(path.stat().st_mtime if path.exists() else 0 for path in files)

    def run(self):
        if not self.mosaic_path.exists():
            return self.update(status="no-mosaic")
        import mss

        locator = Locator(self.mosaic_path)
        big_map = BigMap(locator)
        loaded, next_check = self.map_files(), time.time() + MAP_CHECK_SECONDS
        with mss.mss() as screen:
            while True:
                started = time.time()
                if started >= next_check:
                    next_check = started + MAP_CHECK_SECONDS
                    if self.map_files() != loaded:  # new map data: places are in new units, so start again
                        time.sleep(MAP_SETTLE_SECONDS)  # the refresh may still be writing
                        loaded = self.map_files()
                        big_map.retire()
                        locator = Locator(self.mosaic_path)
                        big_map = BigMap(locator)
                try:
                    self.tick(locator, big_map, screen)
                except Exception as error:
                    if paths.DEBUG:
                        print(f"Takip hatası: {error}")
                rest = BIGMAP_TICK_SECONDS if (big_map.points is not None or big_map.waiting) else TICK_SECONDS  # fast pickup while map opens or moves
                time.sleep(max(rest - (time.time() - started), 0.005))

    def covered_spots(self, locator, frame):
        if not locator.position:
            return []
        scale = frame / MINIMAP_SIZE_1080P
        pixels = scale * locator.zoom / UNITS_PER_MINIMAP_PIXEL
        center = frame / 2
        here_x, here_y = locator.position
        radius = int(OVERLAY_BADGE_1080P * scale)
        return [(center + (x - here_x) * pixels, center + (y - here_y) * pixels, radius) for x, y in self.drawn_pins()]

    def note_jump(self, position, score, zoom, shot):
        """Debug only (--debug): keeps the minimap at every big jump, to study wrong locks afterwards."""
        if not paths.DEBUG:
            return
        previous = self.state.get("x"), self.state.get("y")
        if previous[0] is None or np.hypot(position[0] - previous[0], position[1] - previous[1]) < JUMP_UNITS:
            return
        folder = self.mosaic_path.parent / "jumps"
        folder.mkdir(exist_ok=True)
        if len(list(folder.glob("*.png"))) >= JUMP_RECORD_LIMIT:
            return
        stamp = time.strftime("%H%M%S")
        cv2.imwrite(str(folder / f"{stamp}.png"), shot)
        with open(folder / "jumps.log", "a", encoding="utf8") as log:
            log.write(f"{stamp} {previous} -> ({position[0]:.0f}, {position[1]:.0f}) skor {score:.3f} zoom {zoom}\n")

    def note_lost(self, shot, locator):
        """Debug only (--debug): keeps the minimap each time tracking is lost in play."""
        if not paths.DEBUG:
            return
        folder = self.mosaic_path.parent / "lost"
        folder.mkdir(exist_ok=True)
        stamp = time.strftime("%Y%m%d_%H%M%S")
        cv2.imwrite(str(folder / f"{stamp}.png"), shot)
        state = self.state
        with open(folder / "lost.log", "a", encoding="utf8") as log:
            log.write(f"{stamp} son yer ({state.get('x')}, {state.get('y')}) harita {state.get('map')} kat {state.get('floor')} "
                      f"zoom {state.get('zoom')} skor {state.get('score')}\n")
        for old in sorted(folder.glob("*.png"))[:-LOST_RECORD_LIMIT]:
            old.unlink(missing_ok=True)

    def check_oculus_stars(self, locator, shot, score, now):
        """Second independent oculus pickup signal: detects when Genshin's white 4-point oculus star on the minimap
        was visible, the player walked onto it (<14m), and then the star vanished once clear of the player's arrow."""
        if not locator.in_play or not locator.position or score < STAR_LOCK_SCORE or locator.covered:
            return
        candidates = self.open_oculi()
        if not candidates:
            self.star_watch.clear()
            return
        frame = shot.shape[0]
        scale = frame / MINIMAP_SIZE_1080P
        pixels = scale * locator.zoom / UNITS_PER_MINIMAP_PIXEL
        center = frame / 2.0
        rim = (VISIBLE_SIZE_1080P / 2.0 - 10) * scale
        here_x, here_y = locator.position
        patch_r = max(int(round(7 * scale)), 5)
        min_white = max(int(round(12 * scale * scale)), 8)
        hsv = None
        active_ids = set()
        for pid, label_id, ox, oy in candidates:
            active_ids.add(pid)
            d = float(np.hypot(ox - here_x, oy - here_y))
            entry = self.star_watch.setdefault(pid, {"seen": 0, "gone": 0, "touched": 0.0})
            if d < STAR_MIN_DIST:
                if entry["seen"] >= STAR_SEEN_FRAMES:
                    entry["touched"] = now
                    entry["gone"] = 0
                continue
            if d > STAR_MAX_DIST:
                continue
            px, py = center + (ox - here_x) * pixels, center + (oy - here_y) * pixels
            if np.hypot(px - center, py - center) > rim:
                continue
            if hsv is None:
                hsv = cv2.cvtColor(shot, cv2.COLOR_BGR2HSV)
            x0, y0 = max(int(round(px)) - patch_r, 0), max(int(round(py)) - patch_r, 0)
            x1, y1 = min(int(round(px)) + patch_r + 1, frame), min(int(round(py)) + patch_r + 1, frame)
            patch = hsv[y0:y1, x0:x1]
            white = int(((patch[:, :, 1] < 32) & (patch[:, :, 2] > 235)).sum())
            if white >= min_white:
                entry["seen"] = min(entry["seen"] + 1, STAR_SEEN_FRAMES + 4)
                entry["gone"] = 0
            elif entry["seen"] >= STAR_SEEN_FRAMES and now - entry["touched"] <= STAR_TOUCH_WINDOW and white <= 2:
                entry["gone"] += 1
                if entry["gone"] >= STAR_GONE_FRAMES:
                    self.star_watch.pop(pid, None)
                    self.on_oculus_seen(label_id, pid)
        for stale in list(self.star_watch):
            if stale not in active_ids:
                self.star_watch.pop(stale, None)

    def tick(self, locator, big_map, screen):
        found = find_game_window()
        if not found:
            return self.update(status="waiting", focused=False)
        window, client = found
        region = minimap_region(client)
        focused = game_or_overlay_focused(window)
        self.update(region=region, scale=round(hud_scale(client), 4), client=client, focused=focused)
        if is_covered(window, region):
            return self.update(status="hidden", focused=False)
        captured = time.time()
        if focused and self.uid_needed() and (captured - self.last_uid_scan) >= 2.5:
            self.last_uid_scan = captured
            sc = self._ensure_scanner()
            if sc:
                try:
                    found_uid = sc.detect_uid_watermark(screen, client)
                    if found_uid:
                        self.on_uid_detected(found_uid)
                except Exception:
                    pass
        shot = np.array(screen.grab(region))[:, :, :3]
        locator.covered = self.covered_spots(locator, shot.shape[0])
        position, score = locator.locate(shot)
        if not locator.in_play:  # a menu, or the map: then where it looks, for icons drawn over it
            if self.map_hidden():  # the last view stays; the picture under our window is not the map
                return self.update(status="menu", artifact=None)
            now = time.time()
            bm = big_map.step(screen, client, now)
            if bm:
                locator.bigmap_hint = (bm["map"], bm["x"], bm["y"], now)
                if self.artifact_scanner is not None:
                    self.artifact_scanner.clear()
                self.last_artifact = None
                return self.update(status="menu", bigmap=bm, artifact=None)
            art = self.last_artifact
            fast_on = bool(self.artifact_scanner and getattr(self.artifact_scanner, "fast_active", False))
            scan_gap = 0.045 if fast_on else 0.09
            if focused and (self.artifact_on() or fast_on) and (now - self.last_art_scan) >= scan_gap:
                self.last_art_scan = now
                sc = self._ensure_scanner()
                if sc:
                    art = sc.scan(screen, client, now)
                    self.last_artifact = art
            elif not focused or not (self.artifact_on() or fast_on):
                if self.artifact_scanner:
                    self.artifact_scanner.clear()
                art = self.last_artifact = None
            return self.update(status="menu", bigmap=None, artifact=art)
        if self.artifact_scanner:
            self.artifact_scanner.clear()
        self.last_artifact = None
        big_map.close()
        if position:
            self.note_jump(position, score, locator.zoom, shot)
            self.check_oculus_stars(locator, shot, score, captured)
            self.update(status="tracking", x=round(position[0], 1), y=round(position[1], 1),
                        score=round(score, 3), zoom=locator.zoom, captured=captured, map=locator.map, floor=locator.floor, artifact=None)
            return
        if self.state.get("status") == "tracking":  # just lost: keep where it was and what the minimap showed
            self.note_lost(shot, locator)
        self.update(status="searching", score=round(score, 3))
        if self.debug_path:  # keeps the last unmatched minimap for diagnosing a failed match
            cv2.imwrite(str(self.debug_path), shot)
