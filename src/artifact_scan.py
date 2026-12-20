"""100% passive live in-game Artifact CV, Akasha RV% and +20 Potential scanner.

Watches only the right-side artifact detail panel while the game is in a menu (Bag / Character),
detects Genshin's cream parchment artifact card in <1 ms, runs Windows' built-in WinRT OCR
(zero extra dependencies, zero mouse/keyboard automation), and returns live CV / RV% / +20 scores.
"""
import base64
import json
import re
import subprocess
import threading
import time

import cv2
import numpy as np

import akasha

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
    ("ATK_ANY", re.compile(r"\b(?:atk|saldiri)\b", re.I)),
    ("HP_ANY", re.compile(r"\b(?:hp|can)\b", re.I)),
    ("DEF_ANY", re.compile(r"\b(?:def|savunma)\b", re.I)),
]
_NUM_RE = re.compile(r"[+]?\s*(\d+(?:[.,]\d+)?)\s*(%?)")
_LVL_RE = re.compile(r"^\s*\+\s*(\d{1,2})\b")
_PCT_FIX_RE = re.compile(r"(?:[0oO°]\s*/\s*[0oO])")


def _norm_ocr(text):
    """Normalizes Turkish WinRT OCR quirks: İ/ı folding and '%' misread as '0/0'."""
    t = text.replace("\u0130", "I").replace("\u0131", "i").replace("\u0307", "")
    t = _PCT_FIX_RE.sub("%", t)
    return t.strip()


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
    cream = ((r >= 200) & (r <= 250) & (g >= 190) & (g <= 245) & (b >= 172) & (b <= 235)
             & (diff_rb >= 6) & (diff_rb <= 44)).astype(np.uint8)
    if cream.mean() < 0.05:
        return []
    kernel = np.ones((11, 11), np.uint8)
    closed = cv2.morphologyEx(cream, cv2.MORPH_CLOSE, kernel)
    num, _, stats, _ = cv2.connectedComponentsWithStats(closed, connectivity=4)
    if num <= 1:
        return []
    min_cw, max_cw = win_w * 0.145, win_w * 0.31
    min_ch, max_ch = win_h * 0.145, win_h * 0.64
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
        num_str, pct = nums[0]
        try:
            val = float(num_str.replace(",", "."))
        except ValueError:
            continue
        # Resolve flat vs percent for ATK / HP / DEF
        if matched_key == "ATK_ANY":
            prop = "FIGHT_PROP_ATTACK_PERCENT" if (pct == "%" or ("." in num_str or "," in num_str)) else "FIGHT_PROP_ATTACK"
        elif matched_key == "HP_ANY":
            prop = "FIGHT_PROP_HP_PERCENT" if (pct == "%" or ("." in num_str or "," in num_str)) else "FIGHT_PROP_HP"
        elif matched_key == "DEF_ANY":
            prop = "FIGHT_PROP_DEFENSE_PERCENT" if (pct == "%" or ("." in num_str or "," in num_str)) else "FIGHT_PROP_DEFENSE"
        else:
            prop = matched_key
        lo, hi = SUBSTAT_BOUNDS.get(prop, (0, 0))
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
    """Stateful passive scanner supporting Bag (B), Character (C), Switch, and side-by-side Compare screens."""

    def __init__(self):
        self.ocr = WinOcrWorker()
        self.last_digest = None
        self.last_result = None
        self.last_seen = 0.0
        self.session_best = None  # {"rv": int, "cv": float} best artifact seen in current menu session

    def crop_region(self, client):
        left, top, width, height = client
        return {
            "left": left + int(width * 0.42),
            "top": top + int(height * 0.08),
            "width": int(width * 0.56),
            "height": int(height * 0.80),
        }

    def clear(self):
        self.last_digest = None
        self.last_result = None
        self.session_best = None

    def _ocr_card(self, shot, card):
        cx, cy, cw, ch, rarity = card
        sub_h = max(int(ch * 0.62), 95)
        body = shot[cy:cy + sub_h, cx:cx + cw]
        if body.size == 0:
            return None
        gray = cv2.cvtColor(body, cv2.COLOR_BGR2GRAY)
        pill_h = max(int(gray.shape[0] * 0.24), 24)
        pill_w = max(int(gray.shape[1] * 0.30), 60)
        pill = gray[:pill_h, :pill_w]
        if (pill < 95).mean() > 0.08:
            ys, xs = np.nonzero(pill < 110)
            if len(xs) > 16:
                gray = gray.copy()
                y0, y1, x0, x1 = int(ys.min()), int(ys.max()) + 1, int(xs.min()), int(xs.max()) + 1
                gray[y0:y1, x0:x1] = 255 - gray[y0:y1, x0:x1]
        up = cv2.resize(gray, None, fx=2.0, fy=2.0, interpolation=cv2.INTER_CUBIC)
        lines = self.ocr.recognize(up)
        parsed = parse_artifact_lines(lines)
        if parsed is None:
            return None
        level, substats = parsed
        scored = akasha.score_artifact(substats, rarity=rarity, level=level)
        return {"rarity": rarity, "level": level, **scored}

    def scan(self, screen, client, now=None):
        """Returns scored artifact dict (plus side-by-side compare delta when 2 cards are open), or None."""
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
        # Build cheap digest covering all detected cards so unchanged frames skip OCR (<1 ms)
        digests = []
        for cx, cy, cw, ch, _ in cards:
            sub_h = max(int(ch * 0.62), 95)
            body = shot[cy:cy + sub_h, cx:cx + cw]
            if body.size:
                digests.append(cv2.resize(cv2.cvtColor(body, cv2.COLOR_BGR2GRAY), (48, 36), interpolation=cv2.INTER_AREA))
        if not digests:
            return None
        combo_digest = np.hstack(digests)
        if (self.last_digest is not None and self.last_result is not None
                and self.last_digest.shape == combo_digest.shape):
            diff = float(np.abs(combo_digest.astype(np.int16) - self.last_digest.astype(np.int16)).mean())
            if diff < 2.2:
                self.last_seen = now
                return self.last_result
        primary_card = cards[-1]
        primary = self._ocr_card(shot, primary_card)
        if primary is None:
            # If rightmost failed (e.g. non-artifact panel), try leftmost card if present
            if len(cards) > 1:
                primary_card = cards[0]
                primary = self._ocr_card(shot, primary_card)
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
        # Track session best for effortless bag browsing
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
        self.ocr.close()
