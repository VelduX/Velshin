"""Draws the in-game panels (settings, keys, map filters) as pictures with soft edges.

Every function returns the picture and its hit areas: (left, top, right, bottom, action) in picture
pixels, so the window that shows it only has to look up what was clicked.
"""
from PIL import Image, ImageDraw, ImageFilter, ImageFont

from i18n import say, tr

FONTS = {"bold": r"C:\Windows\Fonts\segoeuib.ttf", "semi": r"C:\Windows\Fonts\seguisb.ttf",
         "regular": r"C:\Windows\Fonts\segoeui.ttf", "icon": r"C:\Windows\Fonts\SegoeIcons.ttf"}
SUPERSAMPLE = 2
MARGIN = 14  # room for the shadow, at 1080p

# the game's map panel: slate body, a lighter header band, cream text, pale gold titles, cream for what is chosen
PANEL = (42, 50, 60, 246)


def over(color, alpha):
    """A see-through color laid on the panel ahead of time: drawing on a picture with alpha replaces pixels, it does not blend."""
    return tuple(round(base + (value - base) * alpha) for base, value in zip(PANEL[:3], color)) + (PANEL[3],)


HEADER_BAND = (61, 69, 85, 250)
PANEL_EDGE = (72, 81, 98, 255)
LINE = (58, 66, 79, 246)
TEXT = (236, 229, 216, 255)
SOFT = (158, 164, 174, 255)
GOLD = (211, 188, 142, 255)
SECTION = (192, 168, 128, 255)
DARK = (73, 83, 102, 255)  # text on cream
CREAM = (236, 229, 216, 255)
ACCENT = (243, 144, 0, 255)  # the orange mark beside the chosen region in the game
TRACK = (74, 82, 98, 255)
KNOB = (158, 164, 174, 255)
CHIP = (49, 57, 72, 246)
BUTTON, BUTTON_EDGE = (49, 57, 72, 246), (72, 81, 98, 255)
ROUND = (49, 57, 72, 246)
BOX_EDGE = (120, 128, 140, 255)
SCROLL, THUMB = (52, 60, 72, 246), (158, 164, 174, 255)
WARN = (255, 140, 120, 255)

ICON_CLOSE, ICON_BACK, ICON_RIGHT, ICON_DOWN, ICON_FILTER, ICON_LEFT = "\ue8bb", "\ue72b", "\ue76c", "\ue70d", "\ue71c", "\ue76b"
ICON_CHECK, ICON_KEYS, ICON_RESTART = "\ue73e", "\ue765", "\ue72c"

MENU_COLUMN, MENU_ROW, MENU_SECTION, MENU_PAD, MENU_GAP = 300, 34, 30, 20, 28
MENU_HEADER, MENU_FOOTER = 58, 58
FILTER_WIDTH, FILTER_ROW, FILTER_HEADER = 300, 34, 62
FACE_COLUMNS, FACE_ROWS, FACE_CELL, FACE_SIZE = 8, 3, 94, 54  # the character page
TAB_SIZE = (46, 46)  # a round button like the game's own map buttons


class Painter:
    """Draws at twice the size and shrinks at the end, so curves stay smooth."""

    fonts = {}

    def __init__(self, width, height, scale):
        self.unit = scale * SUPERSAMPLE
        self.scale = scale
        self.margin = self.px(MARGIN)
        self.size = (self.px(width), self.px(height))
        self.image = Image.new("RGBA", (self.size[0] + self.margin * 2, self.size[1] + self.margin * 2), (0, 0, 0, 0))
        self.draw = ImageDraw.Draw(self.image)
        self.hits = []

    def px(self, value):
        return int(round(value * self.unit))

    def font(self, kind, size):
        key = (kind, self.px(size))
        if key not in Painter.fonts:
            Painter.fonts[key] = ImageFont.truetype(FONTS[kind], key[1])
        return Painter.fonts[key]

    def at(self, x, y):
        """1080p layout spot to picture pixels."""
        return self.margin + self.px(x), self.margin + self.px(y)

    def box(self, left, top, right, bottom):
        return (*self.at(left, top), *self.at(right, bottom))

    def body(self, radius=6, fill=PANEL, edge=PANEL_EDGE):
        card = (self.margin, self.margin, self.margin + self.size[0], self.margin + self.size[1])
        shadow = Image.new("RGBA", (self.image.width // 4, self.image.height // 4), (0, 0, 0, 0))
        ImageDraw.Draw(shadow).rounded_rectangle([value // 4 for value in card], self.px(radius) // 4, fill=(0, 0, 0, 140))
        shadow = shadow.filter(ImageFilter.GaussianBlur(self.px(5) / 4)).resize(self.image.size, Image.BILINEAR)
        self.image.alpha_composite(shadow)
        self.draw.rounded_rectangle(card, self.px(radius), fill=fill, outline=edge, width=max(self.px(1), 1))

    def band(self, height):
        """The lighter strip the game puts behind a panel's title."""
        top = (self.margin + max(self.px(1), 1), self.margin + max(self.px(1), 1))
        self.draw.rounded_rectangle((*top, self.margin + self.size[0] - max(self.px(1), 1), self.margin + self.px(height)), self.px(5), fill=HEADER_BAND)
        self.draw.rectangle((top[0], self.margin + self.px(height) - self.px(6), self.margin + self.size[0] - max(self.px(1), 1),
                             self.margin + self.px(height)), fill=HEADER_BAND)

    def hit(self, left, top, right, bottom, action):
        """Hit areas are kept in shown pixels: the picture is shrunk by SUPERSAMPLE."""
        x0, y0, x1, y1 = self.box(left, top, right, bottom)
        self.hits.append((x0 // SUPERSAMPLE, y0 // SUPERSAMPLE, x1 // SUPERSAMPLE, y1 // SUPERSAMPLE, action))

    def text(self, x, y, value, kind="regular", size=14, fill=TEXT, anchor="lm"):
        self.draw.text(self.at(x, y), value, font=self.font(kind, size), fill=fill, anchor=anchor)

    def width_of(self, value, kind="regular", size=14):
        return self.draw.textlength(value, font=self.font(kind, size)) / self.unit

    def fit(self, value, kind, size, width):
        if self.width_of(value, kind, size) <= width:
            return value
        while value and self.width_of(value + "…", kind, size) > width:
            value = value[:-1]
        return value + "…"

    def icon(self, x, y, glyph, size=14, fill=TEXT):
        self.text(x, y, glyph, "icon", size, fill, "mm")

    def switch(self, right, middle, on):
        width, height = 36, 20
        left = right - width
        self.draw.rounded_rectangle(self.box(left, middle - height / 2, right, middle + height / 2), self.px(height / 2), fill=CREAM if on else TRACK)
        knob = right - height / 2 if on else left + height / 2
        radius = height / 2 - 3
        self.draw.ellipse(self.box(knob - radius, middle - radius, knob + radius, middle + radius), fill=DARK if on else KNOB)

    def chips(self, right, middle, names, selected, action):
        """A row of choices, the selected one filled; right aligned."""
        widths = [self.width_of(name, "semi", 12) + 16 for name in names]
        x = right - sum(widths) - 4 * (len(names) - 1)
        height = 22
        for index, (name, width, value) in enumerate(zip(names, widths, selected)):
            box = (x, middle - height / 2, x + width, middle + height / 2)
            self.draw.rounded_rectangle(self.box(*box), self.px(3), fill=CREAM if value else CHIP, outline=None if value else BUTTON_EDGE,
                                        width=max(self.px(1), 1))
            self.text(x + width / 2, middle, name, "semi", 12, DARK if value else TEXT, "mm")
            self.hit(*box, action(index))
            x += width + 4

    def button(self, box, label, action, primary=False, glyph=None):
        fill = CREAM if primary else BUTTON
        height = box[3] - box[1]
        self.draw.rounded_rectangle(self.box(*box), self.px(height / 2), fill=fill, outline=None if primary else BUTTON_EDGE, width=max(self.px(1), 1))
        color = DARK if primary else TEXT
        middle = (box[1] + box[3]) / 2
        if glyph:
            width = self.width_of(label, "semi", 13) + 22
            start = (box[0] + box[2]) / 2 - width / 2
            self.icon(start + 7, middle, glyph, 13, color)
            self.text(start + 22, middle, label, "semi", 13, color)
        else:
            self.text((box[0] + box[2]) / 2, middle, label, "semi", 13, color, "mm")
        self.hit(*box, action)

    def key_chip(self, right, middle, label, waiting):
        width = max(self.width_of(label, "bold", 12) + 18, 30)
        box = (right - width, middle - 12, right, middle + 12)
        if waiting:
            self.draw.rounded_rectangle(self.box(*box), self.px(3), outline=CREAM, width=max(self.px(1.5), 1))
            self.text((box[0] + box[2]) / 2, middle, label, "semi", 12, CREAM, "mm")
        else:
            self.draw.rounded_rectangle(self.box(*box), self.px(3), fill=CREAM)
            self.text((box[0] + box[2]) / 2, middle, label, "bold", 12, DARK, "mm")

    def done(self):
        image = self.image.resize((self.image.width // SUPERSAMPLE, self.image.height // SUPERSAMPLE), Image.LANCZOS)
        return image, self.hits


def menu_rows(settings):
    """The two columns of the settings page: (kind, title, setting or action, extra)."""
    pick = settings.get("pick") or {"area": "–", "sub": "–", "count": 0}
    left = [
        ("section", "Katman"),
        ("switch", "Oyun içi katman", "overlayOn"), ("switch", "Büyük haritada", "overlayBig"), ("switch", "Kaydırırken gizle", "overlayBigStill"),
("switch", "Yayında göster", "share"),
        ("section", "Minimapte"),
        ("switch", "Sandıklar", "overlayChest"), ("switch", "Oculuslar", "overlayOculus"), ("switch", "Bulmacalar", "overlayPuzzle"),
        ("section", "Görünüm"),
        ("choice", "İkon boyutu", "overlayBadge", ((14, "Küçük"), (18, "Orta"), (24, "Büyük"))),
        ("choice", "Saydamlık", "overlayAlpha", ((100, "Yok"), (85, "Az"), (65, "Orta"), (45, "Çok"))),
        ("choice", "Kart görselleri", "cardSource", (("appsample", "AppSample"), ("hoyolab", "HoYoLAB"))),
        ("choice", "Dil", "language", (("tr", "Türkçe"), ("en", "English"))),
    ]
    right = [
        ("section", "Rehber"),
        ("switch", "Balon", "overlayBubble"), ("face", "Karakter", None),
        ("switch", "Rota rehberi", "overlayGuide"), ("switch", "Takip çizgisi", "overlayTrail"),
        ("switch", "Gezerken uyar", "overlayRoam"), ("switch", "Sandık açınca sor", "autoChest"),
        ("section", "Rota"),
        ("step", "Bölge", "area", pick["area"]), ("step", "Alt bölge", "sub", pick["sub"]),
        ("route", tr("Rotayı bitir") if settings.get("route") else say("Rotayı başlat · {0} nokta", pick["count"]), None),
    ]
    return left, right


def row_height(kind):
    return MENU_SECTION if kind == "section" else MENU_ROW + (6 if kind == "route" else 0)


def is_on(settings, key):
    value = settings.get(key)
    return value == "ask" if key == "autoChest" else bool(value)


def face_name(settings):
    icon = settings.get("bubbleFace")
    return next((face["name"] for face in settings.get("faces") or [] if face["icon"] == icon), "Paimon")


def header(painter, width, title, subtitle, back=False):
    pad = MENU_PAD
    x = pad
    painter.band(MENU_HEADER)
    if back:
        painter.icon(pad + 8, MENU_HEADER / 2, ICON_BACK, 15, GOLD)
        painter.hit(0, 0, pad + 20 + painter.width_of(title, "bold", 19), MENU_HEADER, ("back",))
        x += 24
    painter.text(x, MENU_HEADER / 2 - 7, title, "bold", 19, GOLD)
    painter.text(x, MENU_HEADER / 2 + 13, subtitle, "regular", 12, SOFT)
    painter.icon(width - pad - 6, MENU_HEADER / 2, ICON_CLOSE, 16, TEXT)
    painter.hit(width - pad - 22, MENU_HEADER / 2 - 16, width - pad + 10, MENU_HEADER / 2 + 16, ("close",))


def render_menu(settings, scale, face):
    """The settings page. face(icon, size): a round picture of a character, or None while it downloads."""
    left, right = menu_rows(settings)
    body = max(sum(row_height(row[0]) for row in rows) for rows in (left, right))
    width = MENU_PAD * 2 + MENU_COLUMN * 2 + MENU_GAP
    height = MENU_HEADER + 8 + body + MENU_FOOTER
    painter = Painter(width, height, scale)
    painter.body()
    header(painter, width, "VelShin", tr("Oyun içi ayarlar · Alt basılıyken fare çıkar"))
    for column, rows in enumerate((left, right)):
        x0 = MENU_PAD + column * (MENU_COLUMN + MENU_GAP)
        x1 = x0 + MENU_COLUMN
        y = MENU_HEADER + 8
        for row in rows:
            kind, title = row[0], tr(row[1]) if row[0] != "route" else row[1]
            height_of = row_height(kind)
            middle = y + height_of / 2
            if kind == "section":
                painter.text(x0, middle + 4, title.upper(), "bold", 11, SECTION)
            elif kind == "switch":
                action = ("share",) if row[2] == "share" else ("toggle", row[2])
                painter.text(x0, middle, title, "regular", 14, TEXT)
                painter.switch(x1, middle, is_on(settings, row[2]))
                painter.hit(x0 - 8, y, x1 + 8, y + height_of, action)
            elif kind == "choice":
                painter.text(x0, middle, title, "regular", 14, TEXT)
                values = row[3]
                current = settings.get(row[2])
                names = [name for _, name in values]
                painter.chips(x1, middle, [tr(name) for name in names], [value == current for value, _ in values],
                              lambda index, key=row[2], values=values: ("set", key, values[index][0]))
            elif kind == "face":
                painter.text(x0, middle, title, "regular", 14, TEXT)
                painter.icon(x1 - 6, middle, ICON_RIGHT, 10, SOFT)
                picture = face(settings.get("bubbleFace"), painter.px(26))
                if picture:
                    painter.image.alpha_composite(picture, (painter.at(x1 - 44, middle)[0], painter.at(x1, middle - 13)[1]))
                painter.text(x1 - 52, middle, painter.fit(face_name(settings), "semi", 13, 150), "semi", 13, GOLD, "rm")
                painter.hit(x0 - 8, y, x1 + 8, y + height_of, ("faces",))
            elif kind == "step":
                painter.text(x0, middle, title, "regular", 14, TEXT)
                arrows = 22
                value_right = x1 - arrows
                space = MENU_COLUMN - painter.width_of(title, "regular", 14) - arrows * 2 - 16
                value = painter.fit(str(row[3]), "semi", 13, space)
                value_left = value_right - painter.width_of(value, "semi", 13)
                painter.text(value_right, middle, value, "semi", 13, GOLD, "rm")
                for glyph, x, step in ((ICON_LEFT, value_left - arrows / 2 - 2, -1), (ICON_RIGHT, x1 - arrows / 2, 1)):
                    painter.draw.ellipse(painter.box(x - 11, middle - 11, x + 11, middle + 11), fill=ROUND)
                    painter.icon(x, middle, glyph, 10, TEXT)
                    painter.hit(x - 12, y, x + 12, y + height_of, ("pick", row[2], step))
            elif kind == "route":
                painter.button((x0, y + 6, x1, y + height_of - 2), title, ("route",), primary=not settings.get("route"))
            y += height_of
    footer = height - MENU_FOOTER
    painter.draw.line((*painter.at(MENU_PAD, footer), *painter.at(width - MENU_PAD, footer)), fill=LINE, width=max(painter.px(1), 1))
    middle = footer + MENU_FOOTER / 2
    painter.button((MENU_PAD, middle - 16, MENU_PAD + 170, middle + 16), tr("Tuş atamaları"), ("keys",), glyph=ICON_KEYS)
    painter.button((MENU_PAD + 180, middle - 16, MENU_PAD + 350, middle + 16), tr("Yeniden başlat"), ("restart",), glyph=ICON_RESTART)
    painter.text(width - MENU_PAD, middle, tr("Ayarlar web sayfasıyla ortak"), "regular", 12, SOFT, "rm")
    return painter.done()


def render_keys(settings, rows, capturing, warning, scale):
    """The key page: rows are (title, setting)."""
    names = settings.get("keyNames") or {}
    half = (len(rows) + 1) // 2
    width = MENU_PAD * 2 + MENU_COLUMN * 2 + MENU_GAP
    height = MENU_HEADER + 12 + half * (MENU_ROW + 6) + MENU_FOOTER
    painter = Painter(width, height, scale)
    painter.body()
    header(painter, width, tr("Tuş atamaları"), tr("Satıra tıkla, sonra yeni tuşa bas · Esc ya da sağ tık: vazgeç"), back=True)
    for index, (title, key) in enumerate(rows):
        column, line = divmod(index, half)
        x0 = MENU_PAD + column * (MENU_COLUMN + MENU_GAP)
        x1 = x0 + MENU_COLUMN
        y = MENU_HEADER + 12 + line * (MENU_ROW + 6)
        middle = y + MENU_ROW / 2
        waiting = key == capturing
        if waiting:
            painter.draw.rounded_rectangle(painter.box(x0 - 8, y, x1 + 8, y + MENU_ROW), painter.px(7), fill=BUTTON)
        painter.text(x0, middle, tr(title), "regular", 14, TEXT)
        painter.key_chip(x1, middle, tr("Tuşa bas…") if waiting else names.get(str(settings.get(key)), "?"), waiting)
        painter.hit(x0 - 8, y, x1 + 8, y + MENU_ROW, ("capture", key))
    footer = height - MENU_FOOTER
    painter.draw.line((*painter.at(MENU_PAD, footer), *painter.at(width - MENU_PAD, footer)), fill=LINE, width=max(painter.px(1), 1))
    middle = footer + MENU_FOOTER / 2
    painter.button((MENU_PAD, middle - 16, MENU_PAD + 120, middle + 16), tr("Geri"), ("back",), glyph=ICON_BACK)
    note = warning or tr("Oyun da bu tuşu görür: atarken haritada ya da bir menüde ol")
    painter.text(width - MENU_PAD, middle, note, "semi" if warning else "regular", 12, WARN if warning else SOFT, "rm")
    return painter.done()


def render_faces(settings, page, face, scale):
    """The character page: who talks in the bubble. face(icon, size): a round picture, or None while it downloads."""
    faces = settings.get("faces") or []
    per_page = FACE_COLUMNS * FACE_ROWS
    pages = max((len(faces) + per_page - 1) // per_page, 1)
    page %= pages
    width = MENU_PAD * 2 + MENU_COLUMN * 2 + MENU_GAP
    cell_width = (width - MENU_PAD * 2) / FACE_COLUMNS
    height = MENU_HEADER + 12 + FACE_ROWS * FACE_CELL + MENU_FOOTER
    painter = Painter(width, height, scale)
    painter.body()
    header(painter, width, tr("Karakter"), tr("Balonda kim konuşsun?"), back=True)
    chosen = settings.get("bubbleFace")
    for index, character in enumerate(faces[page * per_page:(page + 1) * per_page]):
        line, column = divmod(index, FACE_COLUMNS)
        left = MENU_PAD + column * cell_width
        top = MENU_HEADER + 12 + line * FACE_CELL
        middle = left + cell_width / 2
        if character["icon"] == chosen:
            painter.draw.rounded_rectangle(painter.box(left + 3, top + 2, left + cell_width - 3, top + FACE_CELL - 4), painter.px(4), fill=CREAM)
            painter.draw.rectangle(painter.box(left + 3, top + 6, left + 6, top + FACE_CELL - 8), fill=ACCENT)
        picture = face(character["icon"], painter.px(FACE_SIZE))
        spot = painter.at(middle - FACE_SIZE / 2, top + 8)
        if picture:
            painter.image.alpha_composite(picture, spot)
        else:
            painter.draw.ellipse(painter.box(middle - FACE_SIZE / 2, top + 8, middle + FACE_SIZE / 2, top + 8 + FACE_SIZE), fill=ROUND)
        name = painter.fit(character["name"], "regular", 11, cell_width - 8)
        painter.text(middle, top + FACE_SIZE + 20, name, "semi" if character["icon"] == chosen else "regular", 11,
                     DARK if character["icon"] == chosen else TEXT, "mm")
        painter.hit(left + 3, top + 2, left + cell_width - 3, top + FACE_CELL - 4, ("face", character["icon"]))
    footer = height - MENU_FOOTER
    painter.draw.line((*painter.at(MENU_PAD, footer), *painter.at(width - MENU_PAD, footer)), fill=LINE, width=max(painter.px(1), 1))
    middle = footer + MENU_FOOTER / 2
    painter.button((MENU_PAD, middle - 16, MENU_PAD + 120, middle + 16), tr("Geri"), ("back",), glyph=ICON_BACK)
    center = width / 2
    painter.text(center, middle, f"{page + 1} / {pages}", "semi", 13, TEXT, "mm")
    for glyph, x, step in ((ICON_LEFT, center - 52, -1), (ICON_RIGHT, center + 52, 1)):
        painter.draw.ellipse(painter.box(x - 14, middle - 14, x + 14, middle + 14), fill=ROUND)
        painter.icon(x, middle, glyph, 11, TEXT)
        painter.hit(x - 16, middle - 16, x + 16, middle + 16, ("facepage", step))
    painter.text(width - MENU_PAD, middle, painter.fit(face_name(settings), "semi", 13, 200), "semi", 13, GOLD, "rm")
    return painter.done(), page


def render_tab(open_, scale):
    """The handle on the map's left edge that opens the filters."""
    width, height = TAB_SIZE
    painter = Painter(width, height, scale)
    painter.body(radius=width / 2, fill=CREAM if open_ else PANEL, edge=CREAM if open_ else PANEL_EDGE)
    painter.icon(width / 2, height / 2 + 1, ICON_FILTER, 18, DARK if open_ else TEXT)
    painter.hit(0, 0, width, height, ("tab",))
    return painter.done()


def render_filters(lines, height, scroll, scale, icon):
    """The filter list. lines: (depth, title, on, unfolded or None, count text, label or None, action, fold action);
    icon(label, size): a picture or None."""
    width = FILTER_WIDTH
    painter = Painter(width, height, scale)
    painter.body()
    pad = 16
    painter.band(FILTER_HEADER - 4)
    painter.text(pad, 22, tr("Haritada göster"), "bold", 17, GOLD)
    painter.text(pad, 42, tr("Tıkla: aç, kapat · ok: içindekiler"), "regular", 11, SECTION)
    room = int((height - FILTER_HEADER - 8) // FILTER_ROW)
    scroll = max(0, min(scroll, len(lines) - room))
    track = width - 7
    for index, (depth, title, on, unfolded, count, label, action, fold) in enumerate(lines[scroll:scroll + room]):
        y = FILTER_HEADER + 4 + index * FILTER_ROW
        middle = y + FILTER_ROW / 2
        right = width - pad - 4
        x = pad + depth * 18
        picture = icon(label, painter.px(22 if depth else 24)) if label is not None else None
        if picture:
            painter.image.alpha_composite(picture, (painter.at(x, middle)[0], painter.at(x, middle)[1] - picture.height // 2))
        x += 30
        if depth == 0:
            if fold:
                painter.icon(right - 52, middle, ICON_DOWN if unfolded else ICON_RIGHT, 10, SOFT)
                painter.hit(right - 66, y, right - 40, y + FILTER_ROW, fold)
            space = right - 72 - x - (painter.width_of(count, "regular", 11) + 8 if count else 0)
            painter.text(x, middle, painter.fit(title, "semi", 14, space), "semi", 14, TEXT if on else SOFT)
            if count:
                painter.text(right - 72, middle, count, "regular", 11, SOFT, "rm")
            painter.switch(right, middle, on)
            painter.hit(6, y, right - 66, y + FILTER_ROW, action)
            painter.hit(right - 40, y, width - 12, y + FILTER_ROW, action)
        else:
            painter.text(x, middle, painter.fit(title, "regular", 13, right - 28 - x), "regular", 13, TEXT if on else SOFT)
            box = (right - 18, middle - 9, right, middle + 9)
            if on:
                painter.draw.rounded_rectangle(painter.box(*box), painter.px(3), fill=CREAM)
                painter.icon(right - 9, middle, ICON_CHECK, 11, DARK)
            else:
                painter.draw.rounded_rectangle(painter.box(*box), painter.px(3), outline=BOX_EDGE, width=max(painter.px(1.5), 1))
            painter.hit(6, y, width - 12, y + FILTER_ROW, action)
    if len(lines) > room:  # a scroll bar; clicking above or below the thumb turns a page
        top, bottom = FILTER_HEADER + 6, height - 8
        thumb = max((bottom - top) * room / len(lines), 24)
        start = top + (bottom - top - thumb) * scroll / max(len(lines) - room, 1)
        painter.draw.rounded_rectangle(painter.box(track - 2, top, track + 2, bottom), painter.px(2), fill=SCROLL)
        painter.draw.rounded_rectangle(painter.box(track - 2, start, track + 2, start + thumb), painter.px(2), fill=THUMB)
        painter.hit(track - 6, top, width, start, ("scroll", -room))
        painter.hit(track - 6, start + thumb, width, bottom, ("scroll", room))
    image, hits = painter.done()
    return image, hits, scroll
