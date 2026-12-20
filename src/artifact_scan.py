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


def find_artifact_card(right_bgr):
    """Detects Genshin's cream parchment artifact body (#EDE5D8) inside the right-side crop (<1 ms).

    Returns (x, y, w, h, rarity) inside right_bgr, or None if no artifact panel is open.
    """
    h, w = right_bgr.shape[:2]
    if h < 120 or w < 100:
        return None
    b, g, r = cv2.split(right_bgr)
    # Genshin's artifact card body is warm parchment cream: R ~232-242, G ~224-235, B ~210-224
    cream = ((r >= 210) & (r <= 248) & (g >= 200) & (g <= 242) & (b >= 184) & (b <= 232)
             & (r.astype(np.int16) - b.astype(np.int16) >= 8)
             & (r.astype(np.int16) - b.astype(np.int16) <= 38)).astype(np.uint8)
    if cream.mean() < 0.14:
        return None
    # Close tiny text gaps inside the parchment body so the card forms one solid rectangle
    kernel = np.ones((11, 11), np.uint8)
    closed = cv2.morphologyEx(cream, cv2.MORPH_CLOSE, kernel)
    num, _, stats, _ = cv2.connectedComponentsWithStats(closed, connectivity=4)
    if num <= 1:
        return None
    best = None
    for i in range(1, num):
        cx, cy, cw, ch, area = stats[i]
        if cw < w * 0.45 or ch < h * 0.28:
            continue
        fill = area / max(cw * ch, 1)
        if fill < 0.72:
            continue
        if best is None or area > best[4]:
            best = (int(cx), int(cy), int(cw), int(ch), int(area))
    if best is None:
        return None
    cx, cy, cw, ch, _ = best
    # Detect rarity from the colored banner strip right above the cream body
    rarity = 5
    band_y0 = max(0, cy - max(int(ch * 0.14), 16))
    band_y1 = max(band_y0 + 4, cy - 2)
    band = right_bgr[band_y0:band_y1, cx + int(cw * 0.08):cx + int(cw * 0.55)]
    if band.size > 0:
        hsv = cv2.cvtColor(band, cv2.COLOR_BGR2HSV)
        hue, sat = hsv[:, :, 0], hsv[:, :, 1]
        vivid = sat > 60
        if vivid.sum() >= 12:
            med_h = float(np.median(hue[vivid]))
            if 125 <= med_h <= 165:  # purple 4-star
                rarity = 4
            elif 95 <= med_h < 125:  # blue 3-star
                rarity = 3
            elif 6 <= med_h <= 28:  # orange/gold 5-star
                rarity = 5
    return cx, cy, cw, ch, rarity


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
    """Stateful passive scanner: caches the last card digest so unchanged frames cost <1 ms."""

    def __init__(self):
        self.ocr = WinOcrWorker()
        self.last_digest = None
        self.last_result = None
        self.last_seen = 0.0

    def crop_region(self, client):
        left, top, width, height = client
        return {
            "left": left + int(width * 0.67),
            "top": top + int(height * 0.10),
            "width": int(width * 0.295),
            "height": int(height * 0.64),
        }

    def clear(self):
        self.last_digest = None
        self.last_result = None

    def scan(self, screen, client, now=None):
        """Returns scored artifact dict with screen rect, or None when no artifact card is visible."""
        now = time.time() if now is None else now
        reg = self.crop_region(client)
        if reg["width"] < 120 or reg["height"] < 140:
            self.clear()
            return None
        shot = np.array(screen.grab(reg))[:, :, :3]
        card = find_artifact_card(shot)
        if card is None:
            self.clear()
            return None
        cx, cy, cw, ch, rarity = card
        # Focus OCR on the top ~55% of the cream parchment body (level + 4 substats; skips long set description)
        sub_h = max(int(ch * 0.56), 90)
        body = shot[cy:cy + sub_h, cx:cx + cw]
        if body.size == 0:
            return None
        # Cheap visual digest to skip OCR when the user is still looking at the exact same artifact
        small = cv2.resize(cv2.cvtColor(body, cv2.COLOR_BGR2GRAY), (48, 36), interpolation=cv2.INTER_AREA)
        if self.last_digest is not None and self.last_result is not None:
            diff = float(np.abs(small.astype(np.int16) - self.last_digest.astype(np.int16)).mean())
            if diff < 2.2:
                self.last_seen = now
                return self.last_result
        # Prepare crisp dark-text-on-white image (inverts dark level pill at top-left so '+0' reads reliably too!)
        gray = cv2.cvtColor(body, cv2.COLOR_BGR2GRAY)
        pill_h = max(int(gray.shape[0] * 0.24), 24)
        pill_w = max(int(gray.shape[1] * 0.30), 60)
        pill = gray[:pill_h, :pill_w]
        if (pill < 95).mean() > 0.08:
            # Dark rounded badge with white '+0..+20' text -> invert the entire badge bounding box (bg->white, text->black)
            ys, xs = np.nonzero(pill < 110)
            if len(xs) > 16:
                gray = gray.copy()
                y0, y1, x0, x1 = int(ys.min()), int(ys.max()) + 1, int(xs.min()), int(xs.max()) + 1
                gray[y0:y1, x0:x1] = 255 - gray[y0:y1, x0:x1]
        up = cv2.resize(gray, None, fx=2.0, fy=2.0, interpolation=cv2.INTER_CUBIC)
        lines = self.ocr.recognize(up)
        parsed = parse_artifact_lines(lines)
        if parsed is None:
            self.last_digest = small
            self.last_result = None
            return None
        level, substats = parsed
        scored = akasha.score_artifact(substats, rarity=rarity, level=level)
        screen_rect = [reg["left"] + cx, reg["top"] + cy, cw, ch]
        result = {
            "rarity": rarity,
            "level": level,
            "rect": screen_rect,
            "time": now,
            **scored,
        }
        self.last_digest = small
        self.last_result = result
        self.last_seen = now
        return result

    def close(self):
        self.ocr.close()
