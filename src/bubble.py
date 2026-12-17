"""Paimon's speech bubble: drawn with soft edges and shown in a click-through window."""
import ctypes
import io
import queue
import threading
import time
import tkinter
import urllib.request
from ctypes import wintypes
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

import paths
from i18n import tr

FACE_URLS = (
    "https://enka.network/ui/UI_AvatarIcon_Paimon.png",
    "https://gi.yatta.moe/assets/UI/UI_AvatarIcon_Paimon.png",
)
FACE_FILE = paths.DATA_DIR / "paimon_face.png"
FACE_DIR = paths.DATA_DIR / "faces"
FACE_URL = "https://gi.yatta.moe/assets/UI/{}.png"
PAIMON = "UI_AvatarIcon_Paimon"
FACE_KEEP = 96  # pixels; the bubble draws a face at most 88 (at 1440p)
FONT_BOLD, FONT_REGULAR = r"C:\Windows\Fonts\segoeuib.ttf", r"C:\Windows\Fonts\segoeui.ttf"
FONT_ITALIC, FONT_ICON = r"C:\Windows\Fonts\segoeuii.ttf", r"C:\Windows\Fonts\SegoeIcons.ttf"
SUPERSAMPLE = 2

CARD = (42, 50, 60, 240)  # native Genshin map panel colors
EDGE = (72, 81, 98, 255)
GOLD = (211, 188, 142, 255)
GOLD_BRIGHT = (224, 202, 156, 255)
TEXT = (236, 229, 216, 255)
SOFT_TEXT = (180, 184, 190, 255)
KEY_FILL = (236, 229, 216, 255)
KEY_EDGE = (236, 229, 216, 255)
KEY_TEXT = (52, 60, 74, 255)
TRACK = (74, 82, 98, 255)  # opaque recessed track (prevents alpha-replace white bar)

WIDTH, FACE, PAD = 356, 66, 14
CARD_WIDTH, CARD_PHOTO_HEIGHT = 348, 194
CARD_CLOSE = 30  # the cross in the photo's top right corner
MARGIN = 14  # room for soft drop shadow

GWL_EXSTYLE = -20
WS_EX_LAYERED, WS_EX_TRANSPARENT = 0x00080000, 0x00000020
WS_EX_TOOLWINDOW, WS_EX_NOACTIVATE = 0x00000080, 0x08000000
WDA_NONE, WDA_EXCLUDEFROMCAPTURE = 0x00, 0x11
ULW_ALPHA = 2
FADE_STEP = 40
HWND_TOPMOST, SWP_NOSIZE, SWP_NOMOVE, SWP_NOACTIVATE = -1, 0x1, 0x2, 0x10
RAISE_SECONDS = 1.0


def face_file(icon):
    return FACE_FILE if icon == PAIMON else FACE_DIR / f"{icon}.png"


faces_wanted = queue.Queue()
faces_asked = set()
faces_ready = [0]  # counts downloaded faces, so pictures showing them are drawn again


def download_faces():
    """Fetches the faces asked for, one at a time, as small pictures."""
    while True:
        icon = faces_wanted.get()
        target = face_file(icon)
        urls = FACE_URLS if icon == PAIMON else (FACE_URL.format(icon),)
        for url in urls:
            try:
                with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=15) as response:
                    picture = Image.open(io.BytesIO(response.read())).convert("RGBA")
                picture.thumbnail((FACE_KEEP, FACE_KEEP), Image.LANCZOS)
                target.parent.mkdir(exist_ok=True)
                temp = target.with_suffix(".tmp.png")
                picture.save(temp)
                temp.replace(target)  # whole or not at all: the drawing thread may be reading it
                faces_ready[0] += 1
                break
            except (OSError, ValueError):
                continue


def face_ready(icon):
    """Whether a face is on disk; asks for it once when not."""
    if face_file(icon).exists():
        return True
    if icon not in faces_asked:
        faces_asked.add(icon)
        faces_wanted.put(icon)
    return False


threading.Thread(target=download_faces, daemon=True).start()


def round_face(size, icon=PAIMON):
    """A character inside a gold ring, or None until the picture has been downloaded."""
    if not face_ready(icon):
        return None
    try:
        face = Image.open(face_file(icon)).convert("RGBA").resize((size, size), Image.LANCZOS)
    except OSError:  # a broken file: fetched again next run
        face_file(icon).unlink(missing_ok=True)
        return None
    canvas = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).ellipse((0, 0, size - 1, size - 1), fill=255)
    disc = Image.new("RGBA", (size, size), (42, 50, 60, 255))
    disc.alpha_composite(face)
    canvas.paste(disc, (0, 0), mask)
    ring = max(size // 26, 2)
    ImageDraw.Draw(canvas).ellipse((1, 1, size - 2, size - 2), outline=GOLD, width=ring)
    return canvas


def obsidian_panel(canvas_size, card, radius, px):
    """Creates a clean native-Genshin slate card with soft drop shadow."""
    shadow = Image.new("RGBA", (max(canvas_size[0] // 4, 1), max(canvas_size[1] // 4, 1)), (0, 0, 0, 0))
    ImageDraw.Draw(shadow).rounded_rectangle([v // 4 for v in card], max(radius // 4, 1), fill=(0, 0, 0, 145))
    image = shadow.filter(ImageFilter.GaussianBlur(max(px(5) / 4, 1))).resize(canvas_size, Image.BILINEAR)
    ImageDraw.Draw(image).rounded_rectangle(card, radius, fill=CARD, outline=EDGE, width=max(px(1), 1))
    return image


def bubble_size(scale):
    """Outer width of the picture, which the placement needs before anything is drawn."""
    return int((WIDTH + MARGIN * 2) * scale)


def wrap_text(draw, text, font, width, lines):
    """Breaks text into at most the given number of lines."""
    result, line = [], ""
    for word in text.split():
        trial = f"{line} {word}".strip()
        if draw.textlength(trial, font=font) <= width:
            line = trial
        else:
            result.append(line)
            line = word
    result.append(line)
    if len(result) > lines:
        result = result[:lines]
        result[-1] = fit_text(draw, result[-1] + " …", font, width)
    return [line for line in result if line]


def render_card(content, scale):
    """The in-game pin card: photo on top, name and how to get there below.
    content: title, text, photo (a file or None), note, and for several photos index, count, source, caption."""
    unit = scale * SUPERSAMPLE
    px = lambda value: int(round(value * unit))
    width, pad, margin, photo_height = px(CARD_WIDTH), px(PAD), px(MARGIN), px(CARD_PHOTO_HEIGHT)
    title_font = ImageFont.truetype(FONT_BOLD, px(17))
    text_font = ImageFont.truetype(FONT_REGULAR, px(14))
    caption_font = ImageFont.truetype(FONT_ITALIC, px(13))
    probe = ImageDraw.Draw(Image.new("RGBA", (8, 8)))
    caption = wrap_text(probe, f"“{content['caption']}”", caption_font, width - pad * 2, 2) if content.get("caption") else []
    lines = wrap_text(probe, content.get("text", ""), text_font, width - pad * 2, 5)
    height = photo_height + pad * 2 + px(26) + px(19) * len(caption) + (px(6) if caption else 0) + px(20) * len(lines) + px(6)
    canvas_size = (width + margin * 2, height + margin * 2)
    card = (margin, margin, margin + width, margin + height)
    radius = px(12)
    image = obsidian_panel(canvas_size, card, radius, px)

    photo = content.get("photo")
    if photo and Path(photo).exists():
        picture = Image.open(photo).convert("RGBA")
        ratio = max(width / picture.width, photo_height / picture.height)
        picture = picture.resize((int(picture.width * ratio) + 1, int(picture.height * ratio) + 1), Image.LANCZOS)
        left = (picture.width - width) // 2
        top = (picture.height - photo_height) // 2
        picture = picture.crop((left, top, left + width, top + photo_height))
        mask = Image.new("L", (width, photo_height + radius), 0)
        ImageDraw.Draw(mask).rounded_rectangle((0, 0, width - 1, photo_height + radius), radius, fill=255)
        image.paste(picture, (margin, margin), mask.crop((0, 0, width, photo_height)))
        photo = None

    draw = ImageDraw.Draw(image)
    if photo is None and content.get("note") and not (content.get("photo") and Path(content["photo"]).exists()):
        draw.text((margin + width / 2, margin + photo_height / 2), content["note"], font=text_font, fill=TEXT, anchor="mm")
    photo_marks(image, content, (margin, margin, margin + width, margin + photo_height), px)
    draw = ImageDraw.Draw(image)
    y = margin + photo_height + pad - px(2)
    draw.text((margin + pad, y), fit_text(draw, content["title"], title_font, width - pad * 2), font=title_font, fill=GOLD)
    y += px(26)
    for line in caption:
        draw.text((margin + pad, y), line, font=caption_font, fill=SOFT_TEXT)
        y += px(19)
    if caption:
        y += px(6)
    for line in lines:
        draw.text((margin + pad, y), line, font=text_font, fill=TEXT)
        y += px(20)
    return image.resize((canvas_size[0] // SUPERSAMPLE, canvas_size[1] // SUPERSAMPLE), Image.LANCZOS)


def photo_marks(image, content, box, px):
    """Where the photo came from, which one of how many, and the arrows to the others; laid over the photo."""
    marks = Image.new("RGBA", image.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(marks)
    small = ImageFont.truetype(FONT_BOLD, px(11))
    icons = ImageFont.truetype(FONT_ICON, px(12))
    left, top, right, bottom = box
    if content.get("source"):
        label_width = draw.textlength(content["source"], font=small) + px(14)
        draw.rounded_rectangle((left + px(8), top + px(8), left + px(8) + label_width, top + px(28)), px(6), fill=(14, 18, 28, 190))
        draw.text((left + px(8) + label_width / 2, top + px(18)), content["source"], font=small, fill=GOLD, anchor="mm")
    close = px(CARD_CLOSE)
    draw.ellipse((right - close + px(4), top + px(4), right - px(4), top + close - px(4)), fill=(14, 18, 28, 190))
    draw.text((right - close / 2, top + close / 2), "\ue8bb", font=ImageFont.truetype(FONT_ICON, px(10)), fill=TEXT, anchor="mm")
    if content.get("video"):  # a player's video: the middle of the picture plays it
        middle_x, middle_y, radius = (left + right) / 2, (top + bottom) / 2, px(26)
        draw.ellipse((middle_x - radius, middle_y - radius, middle_x + radius, middle_y + radius), fill=(14, 18, 28, 200), outline=TEXT, width=max(px(2), 1))
        draw.text((middle_x + px(2), middle_y), "\ue768", font=ImageFont.truetype(FONT_ICON, px(20)), fill=TEXT, anchor="mm")
    count = content.get("count", 0)
    if count > 1:
        label = f"{content['index'] + 1} / {count}"
        label_width = draw.textlength(label, font=small) + px(16)
        draw.rounded_rectangle((right - px(8) - label_width, bottom - px(28), right - px(8), bottom - px(8)), px(6), fill=(14, 18, 28, 190))
        draw.text((right - px(8) - label_width / 2, bottom - px(18)), label, font=small, fill=TEXT, anchor="mm")
        middle = (top + bottom) / 2
        for x, glyph in ((left + px(22), "\ue76b"), (right - px(22), "\ue76c")):
            draw.ellipse((x - px(14), middle - px(14), x + px(14), middle + px(14)), fill=(14, 18, 28, 170))
            draw.text((x, middle), glyph, font=icons, fill=TEXT, anchor="mm")
    image.alpha_composite(marks)


def fit_text(draw, text, font, width):
    if draw.textlength(text, font=font) <= width:
        return text
    while text and draw.textlength(text + "…", font=font) > width:
        text = text[:-1]
    return text + "…"


def key_rows(draw, keys, key_font, label_font, width, px):
    """Splits the key chips into rows that fit the width."""
    rows, used = [[]], 0
    for key, label in keys:
        chip = max(int(draw.textlength(key, font=key_font)) + px(14), px(24)) + px(6)
        chip += int(draw.textlength(label, font=label_font)) + px(14)
        if rows[-1] and used + chip - px(14) > width:
            rows.append([])
            used = 0
        rows[-1].append((key, label))
        used += chip
    return rows


def render(content, scale):
    """Returns the bubble as an RGBA image. content: title, text, keys, progress, count, corner."""
    unit = scale * SUPERSAMPLE
    px = lambda value: int(round(value * unit))
    title_font = ImageFont.truetype(FONT_BOLD, px(16))
    text_font = ImageFont.truetype(FONT_REGULAR, px(15))
    key_font = ImageFont.truetype(FONT_BOLD, px(12))
    label_font = ImageFont.truetype(FONT_REGULAR, px(13))

    keys = content.get("keys") or []
    probe = ImageDraw.Draw(Image.new("RGBA", (8, 8)))
    rows = key_rows(probe, keys, key_font, label_font, px(WIDTH - FACE - PAD * 3), px) if keys else []
    progress = content.get("progress")
    height = max(PAD * 2 + 42 + (4 + 26 * len(rows) if rows else 0) + (10 if progress is not None else 0), PAD * 2 + FACE)
    width, height, margin, face_size, pad = map(px, (WIDTH, height, MARGIN, FACE, PAD))
    canvas_size = (width + margin * 2, height + margin * 2)

    left, top = margin, margin
    card = (left, top, left + width, top + height)
    radius = px(12)
    image = obsidian_panel(canvas_size, card, radius, px)

    draw = ImageDraw.Draw(image)
    face = round_face(face_size, content.get("face", PAIMON))
    text_left = left + pad
    if face:
        image.alpha_composite(face, (left + pad, top + pad))
        text_left += face_size + pad
    text_right = left + width - pad
    y = top + pad - px(2)

    count = content.get("count")
    corner = content.get("corner")
    corner_width = note_width = 0
    if corner:  # the info key, out of the way of the other keys
        chip_width = max(int(draw.textlength(corner, font=key_font)) + px(16), px(26))
        chip = (text_right - chip_width, y, text_right, y + px(22))
        draw.rounded_rectangle(chip, px(6), fill=KEY_FILL, outline=KEY_EDGE, width=max(px(1), 1))
        draw.text(((chip[0] + chip[2]) / 2, y + px(11)), corner, font=key_font, fill=KEY_TEXT, anchor="mm")
        draw.text((text_right, y + px(25)), tr("Bilgi"), font=label_font, fill=SOFT_TEXT, anchor="ra")
        corner_width = chip_width + px(8)
        note_width = int(draw.textlength(tr("Bilgi"), font=label_font)) + px(8)
    title_width = text_right - text_left - corner_width - (px(54) if count else 0)
    draw.text((text_left, y), fit_text(draw, content["title"], title_font, title_width), font=title_font, fill=GOLD_BRIGHT)
    if count:
        draw.text((text_right - corner_width, y + px(2)), count, font=label_font, fill=SOFT_TEXT, anchor="ra")
    y += px(23)
    draw.text((text_left, y), fit_text(draw, content.get("text", ""), text_font, text_right - text_left - note_width), font=text_font, fill=TEXT)
    y += px(26)

    if progress is not None:
        bar = (text_left, y, text_right, y + px(5))
        draw.rounded_rectangle(bar, px(2.5), fill=TRACK)
        filled = text_left + int((text_right - text_left) * max(min(progress, 1), 0))
        if filled > text_left + px(4):
            draw.rounded_rectangle((text_left, y, filled, y + px(5)), px(2.5), fill=GOLD_BRIGHT)
        y += px(11)

    for row in rows:
        x = text_left
        for key, label in row:
            key_width = int(draw.textlength(key, font=key_font)) + px(16)
            key_box = (x, y, x + max(key_width, px(26)), y + px(22))
            draw.rounded_rectangle(key_box, px(6), fill=KEY_FILL, outline=KEY_EDGE, width=max(px(1), 1))
            draw.text(((key_box[0] + key_box[2]) / 2, y + px(11)), key, font=key_font, fill=KEY_TEXT, anchor="mm")
            x = key_box[2] + px(6)
            draw.text((x, y + px(11)), label, font=label_font, fill=SOFT_TEXT, anchor="lm")
            x += int(draw.textlength(label, font=label_font)) + px(14)
        y += px(26)

    return image.resize((canvas_size[0] // SUPERSAMPLE, canvas_size[1] // SUPERSAMPLE), Image.LANCZOS)


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG), ("biHeight", wintypes.LONG),
                ("biPlanes", wintypes.WORD), ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD),
                ("biSizeImage", wintypes.DWORD), ("biXPelsPerMeter", wintypes.LONG), ("biYPelsPerMeter", wintypes.LONG),
                ("biClrUsed", wintypes.DWORD), ("biClrImportant", wintypes.DWORD)]


class BLENDFUNCTION(ctypes.Structure):
    _fields_ = [("BlendOp", ctypes.c_ubyte), ("BlendFlags", ctypes.c_ubyte),
                ("SourceConstantAlpha", ctypes.c_ubyte), ("AlphaFormat", ctypes.c_ubyte)]


class Bubble:
    """A layered window: unlike the pin overlay it has real per-pixel transparency."""

    def __init__(self, parent, renderer=render):
        self.renderer = renderer
        self.clickable = False
        self.window = tkinter.Toplevel(parent)
        self.window.overrideredirect(True)
        self.window.attributes("-topmost", True)
        self.window.geometry("1x1+-100+-100")
        self.window.update_idletasks()
        user32 = ctypes.windll.user32
        user32.GetParent.restype = wintypes.HWND
        user32.GetParent.argtypes = [wintypes.HWND]
        user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
        user32.SetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_long]
        user32.SetWindowDisplayAffinity.argtypes = [wintypes.HWND, wintypes.DWORD]
        user32.UpdateLayeredWindow.argtypes = [wintypes.HWND, wintypes.HDC, ctypes.c_void_p, ctypes.c_void_p, wintypes.HDC,
                                               ctypes.c_void_p, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD]
        user32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND] + [ctypes.c_int] * 4 + [wintypes.UINT]
        self.handle = user32.GetParent(self.window.winfo_id())
        style = user32.GetWindowLongW(self.handle, GWL_EXSTYLE)
        user32.SetWindowLongW(self.handle, GWL_EXSTYLE, style | WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE)
        user32.SetWindowDisplayAffinity(self.handle, WDA_EXCLUDEFROMCAPTURE)
        gdi = ctypes.windll.gdi32
        gdi.CreateCompatibleDC.restype = wintypes.HDC
        gdi.CreateCompatibleDC.argtypes = [wintypes.HDC]
        gdi.SelectObject.restype = wintypes.HGDIOBJ
        gdi.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
        gdi.DeleteObject.argtypes = [wintypes.HGDIOBJ]
        gdi.CreateDIBSection.restype = wintypes.HBITMAP
        gdi.CreateDIBSection.argtypes = [wintypes.HDC, ctypes.c_void_p, wintypes.UINT, ctypes.c_void_p, wintypes.HANDLE, wintypes.DWORD]
        user32.GetDC.restype = wintypes.HDC
        user32.GetDC.argtypes = [wintypes.HWND]
        self.screen = user32.GetDC(None)
        self.memory = gdi.CreateCompatibleDC(self.screen)
        self.bitmap = None
        self.content = None
        self.position = (0, 0)
        self.size = (1, 1)
        self.alpha = 0
        self.target = 0
        self.raised = 0.0

    def set_clickable(self, clickable):
        """Lets the mouse reach the bubble while it is being moved."""
        if clickable == self.clickable:
            return
        self.clickable = clickable
        user32 = ctypes.windll.user32
        style = user32.GetWindowLongW(self.handle, GWL_EXSTYLE)
        style = style & ~WS_EX_TRANSPARENT if clickable else style | WS_EX_TRANSPARENT
        user32.SetWindowLongW(self.handle, GWL_EXSTYLE, style)

    def set_shared(self, shared):
        ctypes.windll.user32.SetWindowDisplayAffinity(self.handle, WDA_NONE if shared else WDA_EXCLUDEFROMCAPTURE)

    def load(self, image):
        pixels = np.array(image, dtype=np.float32)
        pixels[:, :, :3] *= pixels[:, :, 3:] / 255  # the system wants premultiplied alpha
        bgra = pixels[:, :, [2, 1, 0, 3]].astype(np.uint8)
        info = BITMAPINFOHEADER(ctypes.sizeof(BITMAPINFOHEADER), image.width, -image.height, 1, 32, 0, 0, 0, 0, 0, 0)
        bits = ctypes.c_void_p()
        gdi = ctypes.windll.gdi32
        bitmap = gdi.CreateDIBSection(self.memory, ctypes.byref(info), 0, ctypes.byref(bits), None, 0)
        ctypes.memmove(bits, bgra.tobytes(), bgra.size)
        gdi.SelectObject(self.memory, bitmap)
        if self.bitmap:
            gdi.DeleteObject(self.bitmap)
        self.bitmap = bitmap
        self.size = image.size

    def present(self):
        if not self.bitmap:
            return
        point = wintypes.POINT(*self.position)
        size = wintypes.SIZE(*self.size)
        source = wintypes.POINT(0, 0)
        blend = BLENDFUNCTION(0, 0, self.alpha, 1)
        ctypes.windll.user32.UpdateLayeredWindow(self.handle, self.screen, ctypes.byref(point), ctypes.byref(size), self.memory,
                                                 ctypes.byref(source), 0, ctypes.byref(blend), ULW_ALPHA)

    def prepare(self, content, scale):
        """Draws the picture, which also settles its size."""
        if content != self.content:
            self.content = content
            self.load(self.renderer(content, scale))

    def show(self, content, position, scale):
        self.target = 255
        self.position = position
        self.prepare(content, scale)
        self.step()
        now = time.time()
        if now - self.raised > RAISE_SECONDS:
            ctypes.windll.user32.SetWindowPos(self.handle, HWND_TOPMOST, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE)
            self.raised = now

    def hide(self):
        self.target = 0
        self.step()

    def step(self):
        """Moves one frame toward the wanted opacity, which gives the bubble a short fade."""
        if self.alpha != self.target:
            change = FADE_STEP if self.target > self.alpha else -FADE_STEP
            self.alpha = max(min(self.alpha + change, 255), 0)
            if abs(self.alpha - self.target) < FADE_STEP:
                self.alpha = self.target
        self.present()
