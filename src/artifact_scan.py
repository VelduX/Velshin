"""100% passive live in-game Artifact CV, Akasha RV% and +20 Potential scanner.

Watches only the right-side artifact detail panel while the game is in a menu (Bag / Character),
detects Genshin's cream parchment artifact card in <1 ms, runs Windows' built-in WinRT OCR
(zero extra dependencies, zero mouse/keyboard automation), and returns live CV / RV% / +20 scores.
"""
import base64
import json
import queue
import re
import subprocess
import threading
import time

import cv2
import numpy as np

import akasha
import optimizer

CREATE_NO_WINDOW = 0x08000000

# Persistent Windows WinRT OCR worker (loaded once -> ~30-45 ms per card, 0 MB extra EXE bloat)
_PS_OCR_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
})[0]
function AwaitOp($op, $type) {
    $task = $asTaskGeneric.MakeGenericMethod($type).Invoke($null, @($op))
    $task.Wait() | Out-Null
    return $task.Result
}
$null = [Windows.Storage.Streams.InMemoryRandomAccessStream, Windows.Storage.Streams, ContentType=WindowsRuntime]
$null = [Windows.Storage.Streams.DataWriter, Windows.Storage.Streams, ContentType=WindowsRuntime]
$null = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics.Imaging, ContentType=WindowsRuntime]
$null = [Windows.Graphics.Imaging.SoftwareBitmap, Windows.Graphics.Imaging, ContentType=WindowsRuntime]
$null = [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType=WindowsRuntime]
$null = [Windows.Media.Ocr.OcrResult, Windows.Foundation, ContentType=WindowsRuntime]
$engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
if ($null -eq $engine) {
    $langs = [Windows.Media.Ocr.OcrEngine]::AvailableRecognizerLanguages
    if ($langs.Count -gt 0) { $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage($langs[0]) }
}
if ($null -eq $engine) { Write-Output 'OCR_UNAVAILABLE'; exit 1 }
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
Write-Output 'OCR_READY'
[Console]::Out.Flush()
while ($true) {
    $line = [Console]::In.ReadLine()
    if ($null -eq $line -or $line -eq 'QUIT') { break }
    try {
        $bytes = [Convert]::FromBase64String($line)
        $stream = New-Object Windows.Storage.Streams.InMemoryRandomAccessStream
        $writer = New-Object Windows.Storage.Streams.DataWriter($stream)
        $writer.WriteBytes($bytes)
        $storeTask = $writer.StoreAsync()
        while ($storeTask.Status -eq 'Started') { Start-Sleep -Milliseconds 1 }
        $writer.DetachStream() | Out-Null
        $stream.Seek(0)
        $decoder = AwaitOp ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
        $bmp = AwaitOp ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
        $res = AwaitOp ($engine.RecognizeAsync($bmp)) ([Windows.Media.Ocr.OcrResult])
        $lines = @()
        foreach ($l in $res.Lines) { $lines += $l.Text }
        $json = ConvertTo-Json -Compress -InputObject $lines
        Write-Output ("OK:" + $json)
        $bmp.Dispose()
        $stream.Dispose()
    } catch {
        Write-Output ("ERR:" + $_.Exception.Message)
    }
    [Console]::Out.Flush()
}
"""

# Legal 5* / 4* substat value ranges to reject OCR noise
SUBSTAT_BOUNDS = {
    "FIGHT_PROP_CRITICAL": (1.8, 26.5),
    "FIGHT_PROP_CRITICAL_HURT": (3.8, 52.0),
    "FIGHT_PROP_ATTACK_PERCENT": (2.5, 42.0),
    "FIGHT_PROP_HP_PERCENT": (2.5, 42.0),
    "FIGHT_PROP_DEFENSE_PERCENT": (3.5, 50.0),
    "FIGHT_PROP_CHARGE_EFFICIENCY": (3.0, 46.0),
    "FIGHT_PROP_ELEMENT_MASTERY": (10.0, 165.0),
    "FIGHT_PROP_ATTACK": (8.0, 140.0),
    "FIGHT_PROP_HP": (130.0, 2100.0),
    "FIGHT_PROP_DEFENSE": (10.0, 165.0),
}

# Multilingual (EN + TR) substat keyword patterns (matched after Turkish İ/ı -> I/i folding)
_STAT_PATTERNS = [
    ("FIGHT_PROP_CRITICAL", re.compile(r"(?:crit\s*rate|cr1t\s*rate|kritik\s*oran)", re.I)),
    ("FIGHT_PROP_CRITICAL_HURT", re.compile(r"(?:crit\s*dmg|cr1t\s*dmg|kritik\s*hasar)", re.I)),
    ("FIGHT_PROP_CHARGE_EFFICIENCY", re.compile(r"(?:energy\s*rech|enerji\s*y[uü]k)", re.I)),
    ("FIGHT_PROP_ELEMENT_MASTERY", re.compile(r"(?:elemental\s*mast|element\s*ustal)", re.I)),
    ("ATK_ANY", re.compile(r"(?:^|[^a-z])(?:atk|sald[i1l]r[i1l]?)(?![a-z])", re.I)),
    ("HP_ANY", re.compile(r"(?:^|[^a-z])(?:hp|can)(?![a-z])", re.I)),
    ("DEF_ANY", re.compile(r"(?:^|[^a-z])(?:def|savunma)(?![a-z])", re.I)),
]
# Matches both leading '%' (Turkish: +%9,3 / %46,6) and trailing '%' (English: +9.3% / 46.6%)
_NUM_RE = re.compile(r"[+]?\s*(%?)\s*(\d+(?:[.,]\d+)?)\s*(%?)")
_LVL_RE = re.compile(r"^\s*\+\s*(\d{1,2})\b")
_PCT_FIX_RE = re.compile(r"(?:[0oO°]\s*/\s*[0oO])")
_UID_LABEL_RE = re.compile(r"U\s*[I1l|]\s*D\s*[:;.\-]?\s*([0-9OoIl|SB]{9,10})", re.I)
_UID_BARE_RE = re.compile(r"\b([1256789]\d{8,9})\b")


def parse_uid_lines(lines):
    """Extracts a valid 9-10 digit Genshin Impact UID from bottom-right watermark OCR lines."""
    def _clean_digits(raw):
        d = (raw.replace("O", "0").replace("o", "0").replace("I", "1")
             .replace("l", "1").replace("|", "1").replace("S", "5").replace("B", "8"))
        d = re.sub(r"\D", "", d)
        if len(d) == 9 and d[0] in "1256789":
            return d
        if len(d) == 10 and (d.startswith("18") or d[0] in "12"):
            return d
        return None

    for raw in lines or []:
        t = _norm_ocr(raw)
        if not t:
            continue
        m = _UID_LABEL_RE.search(t)
        if m:
            uid = _clean_digits(m.group(1))
            if uid:
                return uid
    for raw in lines or []:
        t = _norm_ocr(raw)
        m = _UID_BARE_RE.search(t)
        if m:
            uid = _clean_digits(m.group(1))
            if uid:
                return uid
    return None

# Multilingual (EN + TR) slot & elemental main-stat patterns for full Fast Bag Scan capture
_SLOT_PATTERNS = [
    ("flower", re.compile(r"(?:flower\s*of\s*life|yasam\s*cice|cicek)", re.I)),
    ("plume", re.compile(r"(?:plume\s*of\s*death|olum\s*tuy|tuy)", re.I)),
    ("sands", re.compile(r"(?:sands\s*of\s*eon|cag\s*kum|kum\s*saat)", re.I)),
    ("goblet", re.compile(r"(?:goblet\s*of|kadeh)", re.I)),
    ("circlet", re.compile(r"(?:circlet\s*of|tac)", re.I)),
]
_MAIN_ELEM_PATTERNS = [
    ("FIGHT_PROP_FIRE_ADD_HURT", re.compile(r"(?:pyro\s*dmg|ates\s*hasar)", re.I)),
    ("FIGHT_PROP_WATER_ADD_HURT", re.compile(r"(?:hydro\s*dmg|su\s*hasar)", re.I)),
    ("FIGHT_PROP_ELEC_ADD_HURT", re.compile(r"(?:electro\s*dmg|elektrik\s*hasar)", re.I)),
    ("FIGHT_PROP_GRASS_ADD_HURT", re.compile(r"(?:dendro\s*dmg|doga\s*hasar)", re.I)),
    ("FIGHT_PROP_WIND_ADD_HURT", re.compile(r"(?:anemo\s*dmg|ruzgar\s*hasar)", re.I)),
    ("FIGHT_PROP_ROCK_ADD_HURT", re.compile(r"(?:geo\s*dmg|toprak\s*hasar)", re.I)),
    ("FIGHT_PROP_ICE_ADD_HURT", re.compile(r"(?:cryo\s*dmg|buz\s*hasar)", re.I)),
    ("FIGHT_PROP_PHYSICAL_ADD_HURT", re.compile(r"(?:physical\s*dmg|fiziksel\s*hasar)", re.I)),
    ("FIGHT_PROP_HEAL_ADD", re.compile(r"(?:healing\s*bonus|iyilestirme)", re.I)),
]
_KNOWN_SETS_LOWER = {k: k.title() for k in optimizer.SET_BONUSES}


def _norm_ocr(text):
    """Normalizes Turkish WinRT OCR quirks: İ/ı/ş/ğ/ç/ö/ü folding and '%' misread as '0/0'."""
    t = text.replace("\u0130", "I").replace("\u0131", "i").replace("\u0307", "")
    t = _PCT_FIX_RE.sub("%", t)
    return t.strip()


def _ascii_fold(text):
    return (
        _norm_ocr(text)
        .replace("ş", "s").replace("Ş", "S").replace("ğ", "g").replace("Ğ", "G")
        .replace("ç", "c").replace("Ç", "C").replace("ö", "o").replace("Ö", "O")
        .replace("ü", "u").replace("Ü", "U")
    )


def _parse_number(num_str, has_pct):
    """Parses both English ('4,780', '46.6%') and Turkish ('4.780', '%46,6') numbers cleanly."""
    s = num_str.strip()
    # Thousands separator: exactly 3 digits after '.' or ',' with no '%' (e.g. '4.780' or '4,780')
    if not has_pct and re.match(r"^\d{1,2}[.,]\d{3}$", s):
        return float(s.replace(".", "").replace(",", "")), False
    has_dec = ("." in s) or ("," in s)
    val = float(s.replace(",", "."))
    return val, (has_pct or has_dec)


def parse_header_and_set(header_lines, body_lines, rarity=5, level=20):
    """Extracts (slot, main_prop, main_val, set_name) from header + body OCR lines."""
    slot = None
    main_prop = None
    main_val = None
    for raw in header_lines:
        t = _ascii_fold(raw)
        if not t:
            continue
        if slot is None:
            for sid, pat in _SLOT_PATTERNS:
                if pat.search(t):
                    slot = sid
                    break
        if main_prop is None:
            for prop, pat in _MAIN_ELEM_PATTERNS:
                if pat.search(t):
                    main_prop = prop
                    break
            if main_prop is None:
                for prop_key, pat in _STAT_PATTERNS:
                    if pat.search(t):
                        main_prop = prop_key
                        break
        if main_val is None:
            nums = _NUM_RE.findall(t)
            if nums:
                pct_pre, num_s, pct_post = nums[-1]
                has_pct = bool(pct_pre or pct_post)
                try:
                    v, is_pct = _parse_number(num_s, has_pct)
                    # Fix dropped decimal comma/dot on percent main stats (e.g. 466 -> 46.6, 622 -> 62.2, 518 -> 51.8)
                    if has_pct and 100.0 <= v <= 700.0:
                        v = round(v / 10.0, 1)
                        is_pct = True
                    elif not has_pct and v in (466.0, 622.0, 583.0, 518.0, 311.0 if slot == "circlet" else -1.0):
                        v = round(v / 10.0, 1)
                        is_pct = True
                    if v >= 4.0:
                        main_val = (v, is_pct)
                except ValueError:
                    pass

    # Resolve ATK_ANY / HP_ANY / DEF_ANY main stat cleanly
    if main_prop in ("ATK_ANY", "HP_ANY", "DEF_ANY"):
        is_pct = bool(main_val and main_val[1])
        if main_prop == "HP_ANY":
            main_prop = "FIGHT_PROP_HP" if (slot == "flower" or (main_val and main_val[0] > 200 and not is_pct)) else "FIGHT_PROP_HP_PERCENT"
        elif main_prop == "ATK_ANY":
            main_prop = "FIGHT_PROP_ATTACK" if (slot == "plume" or (main_val and not is_pct and main_val[0] > 70)) else "FIGHT_PROP_ATTACK_PERCENT"
        else:
            main_prop = "FIGHT_PROP_DEFENSE_PERCENT"
    if slot == "flower" and not main_prop:
        main_prop = "FIGHT_PROP_HP"
    elif slot == "plume" and not main_prop:
        main_prop = "FIGHT_PROP_ATTACK"
    # Infer slot from main_prop if header slot text was missed
    if not slot and main_prop:
        if main_prop == "FIGHT_PROP_HP":
            slot = "flower"
        elif main_prop == "FIGHT_PROP_ATTACK":
            slot = "plume"
        elif main_prop in ("FIGHT_PROP_CRITICAL", "FIGHT_PROP_CRITICAL_HURT", "FIGHT_PROP_HEAL_ADD"):
            slot = "circlet"
        elif main_prop.endswith("_ADD_HURT"):
            slot = "goblet"
        elif main_prop == "FIGHT_PROP_CHARGE_EFFICIENCY":
            slot = "sands"
    val_num = main_val[0] if main_val else (optimizer.estimate_main_val(main_prop, rarity, level) if main_prop else 0.0)
    if main_prop:
        if main_prop == "FIGHT_PROP_HP" and val_num < 100:
            val_num = optimizer.estimate_main_val(main_prop, rarity, level)
        elif main_prop not in ("FIGHT_PROP_HP", "FIGHT_PROP_ATTACK", "FIGHT_PROP_ELEMENT_MASTERY") and val_num > 80:
            val_num = round(val_num / 10.0, 1) if 80 < val_num <= 700 else optimizer.estimate_main_val(main_prop, rarity, level)
        elif val_num <= 0 or val_num > 6000:
            val_num = optimizer.estimate_main_val(main_prop, rarity, level)

    # Extract set name from the line right after the substats and canonicalize TR -> EN
    set_name = ""
    for raw in body_lines:
        t = _norm_ocr(raw)
        if not t:
            continue
        cand = t[:-1].strip() if t.endswith(":") else t
        if re.search(r"(?:2[-\s]*piece|4[-\s]*piece|2\s*par|4\s*par)", cand, re.I):
            continue
        canon = optimizer.canonical_set_name(cand)
        if canon and (canon.lower() in optimizer.SET_BONUSES or canon != cand):
            set_name = canon
            break
        if t.endswith(":") and len(cand) >= 6:
            set_name = canon or cand
    return slot, main_prop, round(float(val_num), 1), set_name


class WinOcrWorker:
    """Keeps one hidden PowerShell WinRT OcrEngine process alive for fast (~35 ms) in-memory OCR."""

    def __init__(self):
        self.proc = None
        self.ready = False
        self.failed = False
        self.lock = threading.Lock()

    def _ensure(self):
        if self.failed:
            return False
        if self.proc is not None and self.proc.poll() is None and self.ready:
            return True
        try:
            self.proc = subprocess.Popen(
                ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", _PS_OCR_SCRIPT],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                text=True,
                encoding="utf8",
                errors="ignore",
                creationflags=CREATE_NO_WINDOW,
            )
            banner = self.proc.stdout.readline().strip()
            if banner == "OCR_READY":
                self.ready = True
                return True
        except OSError:
            pass
        self.failed = True
        self.close()
        return False

    def recognize(self, image_bgr):
        with self.lock:
            if not self._ensure():
                return []
            ok, buf = cv2.imencode(".png", image_bgr)
            if not ok:
                return []
            b64 = base64.b64encode(buf.tobytes()).decode("ascii")
            try:
                self.proc.stdin.write(b64 + "\n")
                self.proc.stdin.flush()
                reply = self.proc.stdout.readline().strip()
            except OSError:
                self.ready = False
                return []
            if reply.startswith("OK:"):
                try:
                    parsed = json.loads(reply[3:])
                    return [parsed] if isinstance(parsed, str) else list(parsed or [])
                except ValueError:
                    return []
            return []

    def close(self):
        if self.proc is not None:
            try:
                self.proc.stdin.write("QUIT\n")
                self.proc.stdin.flush()
            except OSError:
                pass
            try:
                self.proc.terminate()
            except OSError:
                pass
            self.proc = None
            self.ready = False


def find_artifact_cards(shot_bgr, win_w, win_h):
    """Detects 1 or 2 Genshin cream parchment artifact cards (#EDE5D8) across Bag (B), Character (C),
    Artifact Switch, Enhance, and side-by-side Compare screens (<1.5 ms).

    Returns list of (x, y, w, h, rarity) sorted left-to-right inside shot_bgr.
    """
    h, w = shot_bgr.shape[:2]
    if h < 120 or w < 120:
        return []
    b, g, r = cv2.split(shot_bgr)
    diff_rb = r.astype(np.int16) - b.astype(np.int16)
    cream = ((r >= 192) & (r <= 252) & (g >= 182) & (g <= 248) & (b >= 164) & (b <= 238)
             & (diff_rb >= 4) & (diff_rb <= 48)).astype(np.uint8)
    if cream.mean() < 0.016:
        return []
    kernel = np.ones((11, 11), np.uint8)
    closed = cv2.morphologyEx(cream, cv2.MORPH_CLOSE, kernel)
    num, _, stats, _ = cv2.connectedComponentsWithStats(closed, connectivity=4)
    if num <= 1:
        return []
    min_cw, max_cw = win_w * 0.115, win_w * 0.32
    min_ch, max_ch = win_h * 0.105, win_h * 0.68
    found = []
    for i in range(1, num):
        cx, cy, cw, ch, area = stats[i]
        if not (min_cw <= cw <= max_cw and min_ch <= ch <= max_ch):
            continue
        fill = area / max(cw * ch, 1)
        if fill < 0.62:
            continue
        # Detect rarity from the colored header strip right above the cream body
        rarity = 5
        band_y0 = max(0, cy - max(int(ch * 0.15), 16))
        band_y1 = max(band_y0 + 4, cy - 2)
        band = shot_bgr[band_y0:band_y1, cx + int(cw * 0.08):cx + int(cw * 0.55)]
        if band.size > 0:
            hsv = cv2.cvtColor(band, cv2.COLOR_BGR2HSV)
            hue, sat = hsv[:, :, 0], hsv[:, :, 1]
            vivid = sat > 55
            if vivid.sum() >= 10:
                med_h = float(np.median(hue[vivid]))
                if 125 <= med_h <= 165:
                    rarity = 4
                elif 95 <= med_h < 125:
                    rarity = 3
                elif 6 <= med_h <= 28:
                    rarity = 5
        found.append((int(cx), int(cy), int(cw), int(ch), rarity, int(area)))
    found.sort(key=lambda c: c[5], reverse=True)
    # Keep top 2 non-overlapping cards, sorted left-to-right (Compare: left=equipped, right=selected)
    kept = []
    for c in found:
        if any(abs(c[0] - k[0]) < min_cw * 0.5 for k in kept):
            continue
        kept.append(c[:5])
        if len(kept) >= 2:
            break
    kept.sort(key=lambda c: c[0])
    return kept


def find_artifact_card(right_bgr):
    """Backwards-compatible single-card helper."""
    h, w = right_bgr.shape[:2]
    cards = find_artifact_cards(right_bgr, int(w / 0.295), int(h / 0.64))
    return cards[-1] if cards else None


def parse_artifact_lines(lines):
    """Parses OCR lines from a Genshin artifact cream body into (level, substats[(prop, val)])."""
    level = None
    substats = []
    seen_props = set()
    for raw in lines:
        text = _norm_ocr(raw)
        if not text:
            continue
        if level is None:
            m_lvl = _LVL_RE.match(text)
            if m_lvl:
                val = int(m_lvl.group(1))
                if 0 <= val <= 20:
                    level = val
                    continue
        # Stop scanning once set bonus ("2-Piece Set:" / "2 Parçalı Set:") begins
        if re.search(r"(?:2[-\s]*piece|4[-\s]*piece|2\s*par[çc]a|4\s*par[çc]a|equipped\s*:|ku[şs]an)", text, re.I):
            break
        matched_key = None
        match_end = 0
        for prop_key, pat in _STAT_PATTERNS:
            m = pat.search(text)
            if m:
                matched_key = prop_key
                match_end = m.end()
                break
        if not matched_key:
            continue
        nums = _NUM_RE.findall(text[match_end:]) or _NUM_RE.findall(text)
        if not nums:
            continue
        pct_pre, num_str, pct_post = nums[0]
        has_pct = bool(pct_pre or pct_post)
        try:
            val, is_pct = _parse_number(num_str, has_pct)
        except ValueError:
            continue
        # Resolve flat vs percent for ATK / HP / DEF (handles Turkish leading '%', e.g. '+%9,3' or '+%93')
        if matched_key == "ATK_ANY":
            prop = "FIGHT_PROP_ATTACK_PERCENT" if is_pct else "FIGHT_PROP_ATTACK"
        elif matched_key == "HP_ANY":
            prop = "FIGHT_PROP_HP_PERCENT" if is_pct else "FIGHT_PROP_HP"
        elif matched_key == "DEF_ANY":
            prop = "FIGHT_PROP_DEFENSE_PERCENT" if is_pct else "FIGHT_PROP_DEFENSE"
        else:
            prop = matched_key
        lo, hi = SUBSTAT_BOUNDS.get(prop, (0, 0))
        # Fix dropped decimal separator on percent stats (e.g. +%93 -> 9.3, +%146 -> 14.6, +%202 -> 20.2)
        if (is_pct or prop in ("FIGHT_PROP_CRITICAL", "FIGHT_PROP_CRITICAL_HURT", "FIGHT_PROP_CHARGE_EFFICIENCY")) and val > hi:
            if lo <= round(val / 10.0, 1) <= hi:
                val = round(val / 10.0, 1)
        if not (lo <= val <= hi) or prop in seen_props:
            continue
        seen_props.add(prop)
        substats.append((prop, val))
        if len(substats) >= 4:
            break
    if len(substats) < 2:
        return None
    if level is None:
        # WinRT OCR often skips isolated 2-char "+0/+4/+8" pills: infer cleanly from exact roll count!
        if len(substats) <= 3:
            level = 0
        else:
            est_total = sum(max(1, int(round(v / (akasha.MAX_ROLL_5.get(p, 1.0) * 0.85)))) for p, v in substats)
            if est_total <= 4:
                level = 0
            elif est_total == 5:
                level = 4
            elif est_total == 6:
                level = 8
            elif est_total == 7:
                level = 12
            elif est_total == 8:
                level = 16
            else:
                level = 20
    return level, substats


class ArtifactScanner:
    """Stateful passive scanner supporting Bag (B), Character (C), Switch, Compare, and 15s Async Fast Bag Scan."""

    def __init__(self, on_fast_capture=None):
        self.ocr = WinOcrWorker()
        self.on_fast_capture = on_fast_capture
        self.last_digest = None
        self.last_result = None
        self.last_seen = 0.0
        self.session_best = None  # {"rv": int, "cv": float} best artifact seen in current menu session
        # 15-second Passive Fast Bag Scan state (async queue: ~2 ms capture per click, zero SendInput!)
        self.fast_active = False
        self.fast_queue = queue.Queue(maxsize=120)
        self.fast_stats = {"active": False, "queued": 0, "captured": 0, "saved": 0, "dupes": 0, "failed": 0, "lastName": ""}
        self._fast_worker = None
        self._fast_dirty = 0
        self._fast_prev_digest = None
        self._fast_seen_digests = []
        self._uid_candidate = None
        self._uid_hits = 0

    def detect_uid_watermark(self, screen, client):
        """100% passive OCR of Genshin's bottom-right 'UID: XXXXXXXXX' watermark (requires 2 matching hits)."""
        left, top, width, height = client
        if width < 640 or height < 360:
            return None
        reg = {
            "left": left + int(width * 0.79),
            "top": top + int(height * 0.93),
            "width": int(width * 0.205),
            "height": int(height * 0.068),
        }
        if reg["width"] < 80 or reg["height"] < 16:
            return None
        shot = np.array(screen.grab(reg))[:, :, :3]
        gray = cv2.cvtColor(shot, cv2.COLOR_BGR2GRAY)
        # Pass 1: inverted grayscale (crisp dark text on light background)
        inv = cv2.resize(255 - gray, None, fx=2.0, fy=2.0, interpolation=cv2.INTER_CUBIC)
        uid = parse_uid_lines(self.ocr.recognize(inv))
        if not uid:
            # Pass 2: isolate bright white watermark pixels (handles bright snow/desert backgrounds)
            b, g, r = cv2.split(shot)
            mask = np.where((r > 175) & (g > 175) & (b > 175), 0, 255).astype(np.uint8)
            up = cv2.resize(mask, None, fx=2.0, fy=2.0, interpolation=cv2.INTER_CUBIC)
            uid = parse_uid_lines(self.ocr.recognize(up))
        if not uid:
            return None
        if uid == self._uid_candidate:
            self._uid_hits += 1
        else:
            self._uid_candidate = uid
            self._uid_hits = 1
        return uid if self._uid_hits >= 2 else None

    def start_fast_scan(self):
        self.fast_active = True
        self.last_digest = None
        self._fast_prev_digest = None
        self._fast_seen_digests = []
        self.fast_stats = {"active": True, "queued": 0, "captured": 0, "saved": 0, "dupes": 0, "failed": 0, "lastName": ""}
        if self._fast_worker is None or not self._fast_worker.is_alive():
            self._fast_worker = threading.Thread(target=self._drain_fast_queue, daemon=True)
            self._fast_worker.start()
        return dict(self.fast_stats)

    def stop_fast_scan(self):
        self.fast_active = False
        self.fast_stats["active"] = False
        if self._fast_dirty:
            optimizer.save_inventory()
            self._fast_dirty = 0
        return dict(self.fast_stats)

    def fast_status(self):
        st = dict(self.fast_stats)
        st["active"] = self.fast_active
        st["queued"] = self.fast_queue.qsize()
        return st

    def _drain_fast_queue(self):
        while self.fast_active or not self.fast_queue.empty():
            try:
                header_bgr, body_bgr, rarity = self.fast_queue.get(timeout=0.3)
            except queue.Empty:
                if self._fast_dirty:
                    optimizer.save_inventory()
                    self._fast_dirty = 0
                continue
            try:
                body_lines = self._ocr_body_lines(body_bgr)
                parsed = parse_artifact_lines(body_lines)
                if parsed is None:
                    self.fast_stats["failed"] += 1
                    continue
                level, substats = parsed
                header_lines = self._ocr_header_lines(header_bgr) if header_bgr is not None and header_bgr.size else []
                slot, main_prop, main_val, set_name = parse_header_and_set(header_lines, body_lines, rarity=rarity, level=level)
                if not slot or not main_prop:
                    self.fast_stats["failed"] += 1
                    continue
                entry, is_new = optimizer.upsert_artifact(slot, set_name, rarity, level, main_prop, main_val, substats, owner="", source="scan")
                if entry:
                    if is_new:
                        self.fast_stats["saved"] += 1
                    else:
                        self.fast_stats["dupes"] += 1
                    self.fast_stats["lastName"] = f"{slot.title()} +{level} ({akasha.STAT_SHORT.get(main_prop, main_prop)})"
                    self._fast_dirty += 1
                    if self._fast_dirty >= 5:
                        optimizer.save_inventory()
                        self._fast_dirty = 0
            except Exception:
                self.fast_stats["failed"] += 1
            finally:
                self.fast_stats["queued"] = self.fast_queue.qsize()
        if self._fast_dirty:
            optimizer.save_inventory()
            self._fast_dirty = 0

    def crop_region(self, client):
        left, top, width, height = client
        return {
            "left": left + int(width * 0.34),
            "top": top + int(height * 0.06),
            "width": int(width * 0.65),
            "height": int(height * 0.88),
        }

    def clear(self):
        self.last_digest = None
        self.last_result = None
        self.session_best = None
        self._fast_prev_digest = None

    def _ocr_body_lines(self, body):
        gray = cv2.cvtColor(body, cv2.COLOR_BGR2GRAY)
        # Safely invert ONLY the compact dark '+20' badge in top-left (never stretching down into Substat Line 1!)
        pill_h = max(int(gray.shape[0] * 0.13), 18)
        pill_w = max(int(gray.shape[1] * 0.24), 48)
        roi = (gray[:pill_h, :pill_w] < 95).astype(np.uint8)
        num, _, stats, _ = cv2.connectedComponentsWithStats(roi, connectivity=4)
        for i in range(1, num):
            x0, y0, cw, ch, area = stats[i]
            if cw >= 18 and 10 <= ch <= pill_h * 0.85 and (cw / max(ch, 1)) >= 1.2 and (area / max(cw * ch, 1)) >= 0.45:
                gray = gray.copy()
                gray[y0:y0 + ch, x0:x0 + cw] = 255 - gray[y0:y0 + ch, x0:x0 + cw]
                break
        up = cv2.resize(gray, None, fx=2.0, fy=2.0, interpolation=cv2.INTER_CUBIC)
        return self.ocr.recognize(up)

    def _ocr_header_lines(self, header_bgr):
        # Header has bright white text on orange/purple gradient -> invert grayscale so text is dark on white
        gray = 255 - cv2.cvtColor(header_bgr, cv2.COLOR_BGR2GRAY)
        up = cv2.resize(gray, None, fx=2.0, fy=2.0, interpolation=cv2.INTER_CUBIC)
        return self.ocr.recognize(up)

    def _ocr_card(self, shot, card, with_owner=False):
        cx, cy, cw, ch, rarity = card
        sub_h = max(int(ch * 0.68), 105)
        body = shot[cy:cy + sub_h, cx:cx + cw]
        if body.size == 0:
            return None
        lines = self._ocr_body_lines(body)
        parsed = parse_artifact_lines(lines)
        if parsed is None:
            return None
        level, substats = parsed
        scored = akasha.score_artifact(substats, rarity=rarity, level=level)
        best_for = None
        if with_owner:
            hdr_h = max(int(ch * 0.42), 90)
            hdr_y0 = max(0, cy - hdr_h)
            header_crop = shot[hdr_y0:cy, cx:cx + int(cw * 0.72)]
            hdr_lines = self._ocr_header_lines(header_crop) if header_crop.size else []
            slot, main_prop, _, _ = parse_header_and_set(hdr_lines, lines, rarity=rarity, level=level)
            best_for = optimizer.suggest_best_owner(slot, main_prop, substats, rarity=rarity, level=level)
        return {"rarity": rarity, "level": level, "bestFor": best_for, **scored}

    def scan(self, screen, client, now=None):
        """Returns scored artifact dict (or fast-scan status pill during 15s burst capture), or None."""
        now = time.time() if now is None else now
        reg = self.crop_region(client)
        if reg["width"] < 160 or reg["height"] < 160:
            self.clear()
            return None
        shot = np.array(screen.grab(reg))[:, :, :3]
        cards = find_artifact_cards(shot, client[2], client[3])
        if not cards:
            self.last_digest = None
            self.last_result = None
            return None
        digests = []
        for cx, cy, cw, ch, _ in cards:
            sub_h = max(int(ch * 0.68), 105)
            body = shot[cy:cy + sub_h, cx:cx + cw]
            if body.size:
                digests.append(cv2.resize(cv2.cvtColor(body, cv2.COLOR_BGR2GRAY), (48, 36), interpolation=cv2.INTER_AREA))
        if not digests:
            return None
        combo_digest = np.hstack(digests)
        same_card = (
            self.last_digest is not None
            and self.last_digest.shape == combo_digest.shape
            and float(np.abs(combo_digest.astype(np.int16) - self.last_digest.astype(np.int16)).mean()) < 2.2
        )

        # 15-second Passive Speed-Click Fast Bag Scan Mode: wait 1 tick for fade-in settle, dedupe against recent 40 cards!
        if self.fast_active:
            primary_card = cards[-1]
            cx, cy, cw, ch, rarity = primary_card
            screen_rect = [reg["left"] + cx, reg["top"] + cy, cw, ch]
            settled = (
                self._fast_prev_digest is not None
                and self._fast_prev_digest.shape == combo_digest.shape
                and float(np.abs(combo_digest.astype(np.int16) - self._fast_prev_digest.astype(np.int16)).mean()) < 1.8
            )
            self._fast_prev_digest = combo_digest
            already_seen = any(
                d.shape == combo_digest.shape
                and float(np.abs(combo_digest.astype(np.int16) - d.astype(np.int16)).mean()) < 3.6
                for d in self._fast_seen_digests
            )
            if settled and not same_card and not already_seen:
                self.last_digest = combo_digest
                self._fast_seen_digests.append(combo_digest)
                if len(self._fast_seen_digests) > 40:
                    self._fast_seen_digests.pop(0)
                hdr_h = max(int(ch * 0.42), 90)
                hdr_y0 = max(0, cy - hdr_h)
                header_crop = shot[hdr_y0:cy, cx:cx + int(cw * 0.72)].copy()
                body_crop = shot[cy:cy + max(int(ch * 0.74), 115), cx:cx + cw].copy()
                try:
                    self.fast_queue.put_nowait((header_crop, body_crop, rarity))
                    self.fast_stats["captured"] += 1
                    self.fast_stats["queued"] = self.fast_queue.qsize()
                    if self.on_fast_capture:
                        self.on_fast_capture()
                except queue.Full:
                    pass
            st = self.fast_status()
            self.last_result = {"fastScan": st, "rect": screen_rect, "time": now}
            return self.last_result

        if same_card and self.last_result is not None and not self.last_result.get("fastScan"):
            self.last_seen = now
            return self.last_result
        primary_card = cards[-1]
        primary = self._ocr_card(shot, primary_card, with_owner=True)
        if primary is None:
            if len(cards) > 1:
                primary_card = cards[0]
                primary = self._ocr_card(shot, primary_card, with_owner=True)
            if primary is None:
                self.last_digest = combo_digest
                self.last_result = None
                return None
        cx, cy, cw, ch, _ = primary_card
        screen_rect = [reg["left"] + cx, reg["top"] + cy, cw, ch]
        compare = None
        if len(cards) == 2 and primary_card is cards[-1]:
            other = self._ocr_card(shot, cards[0])
            if other is not None:
                compare = {
                    "otherRv": other["rvUseful"],
                    "otherCv": other["cv"],
                    "deltaRv": int(primary["rvUseful"] - other["rvUseful"]),
                    "deltaCv": round(primary["cv"] - other["cv"], 1),
                }
        if self.session_best is None or (primary["rvUseful"], primary["cv"]) > (self.session_best["rv"], self.session_best["cv"]):
            self.session_best = {"rv": primary["rvUseful"], "cv": primary["cv"]}
        result = {
            **primary,
            "rect": screen_rect,
            "compare": compare,
            "best": dict(self.session_best),
            "time": now,
        }
        self.last_digest = combo_digest
        self.last_result = result
        self.last_seen = now
        return result

    def close(self):
        self.stop_fast_scan()
        self.ocr.close()
