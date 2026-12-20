"""Draws the in-game panels (settings, keys, characters, map filters) matching Genshin's native slate & cream UI.

Every function returns (PIL RGBA image, hit areas) where each hit is (left, top, right, bottom, action) in shown
pixels so PanelWindow only has to look up what was clicked.
"""
from PIL import Image, ImageDraw, ImageFilter, ImageFont

from i18n import say, tr

FONTS = {"bold": r"C:\Windows\Fonts\segoeuib.ttf", "semi": r"C:\Windows\Fonts\seguisb.ttf",
         "regular": r"C:\Windows\Fonts\segoeui.ttf", "icon": r"C:\Windows\Fonts\SegoeIcons.ttf"}
SUPERSAMPLE = 2
MARGIN = 14  # room for the shadow, at 1080p

# Native Genshin map panel palette: warm slate body, lighter header band, parchment cream text & active accents
PANEL = (42, 50, 60, 246)
HEADER_BAND = (61, 69, 85, 250)
PANEL_EDGE = (72, 81, 98, 255)
LINE = (58, 66, 79, 246)
TEXT = (236, 229, 216, 255)
SOFT = (158, 164, 174, 255)
GOLD = (211, 188, 142, 255)
SECTION = (192, 168, 128, 255)
DARK = (52, 60, 74, 255)  # text on cream
CREAM = (236, 229, 216, 255)
ACCENT = (243, 144, 0, 255)
TRACK = (74, 82, 98, 255)
KNOB = (158, 164, 174, 255)
CHIP = (49, 57, 72, 246)
BUTTON, BUTTON_EDGE = (49, 57, 72, 246), (72, 81, 98, 255)
ROUND = (49, 57, 72, 246)
BOX_EDGE = (120, 128, 140, 255)
SCROLL, THUMB = (52, 60, 72, 246), (168, 174, 186, 255)
WARN = (255, 140, 120, 255)

ICON_CLOSE, ICON_BACK, ICON_RIGHT, ICON_DOWN, ICON_FILTER, ICON_LEFT = "\ue8bb", "\ue72b", "\ue76c", "\ue70d", "\ue71c", "\ue76b"
ICON_UP, ICON_CHECK, ICON_KEYS, ICON_RESTART = "\ue70e", "\ue73e", "\ue765", "\ue72c"

MENU_COLUMN, MENU_ROW, MENU_SECTION, MENU_PAD, MENU_GAP = 332, 34, 28, 20, 26
MENU_HEADER, MENU_FOOTER = 58, 58
FILTER_WIDTH, FILTER_ROW, FILTER_HEADER, FILTER_FOOTER = 314, 33, 62, 38
FACE_COLUMNS, FACE_ROWS, FACE_CELL, FACE_SIZE = 8, 3, 94, 54  # the character page
TAB_SIZE = (116, 36)  # sleek top-bar filter pill, clear of Genshin's zoom bar & underground stack


class Painter:
    """Draws at twice the size and shrinks at the end, so curves and text stay crisp."""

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
        return self.margin + self.px(x), self.margin + self.px(y)

    def box(self, left, top, right, bottom):
        return (*self.at(left, top), *self.at(right, bottom))

    def body(self, radius=8, fill=PANEL, edge=PANEL_EDGE):
        card = (self.margin, self.margin, self.margin + self.size[0], self.margin + self.size[1])
        shadow = Image.new("RGBA", (max(self.image.width // 4, 1), max(self.image.height // 4, 1)), (0, 0, 0, 0))
        ImageDraw.Draw(shadow).rounded_rectangle([value // 4 for value in card], max(self.px(radius) // 4, 1), fill=(0, 0, 0, 145))
        shadow = shadow.filter(ImageFilter.GaussianBlur(max(self.px(5) / 4, 1))).resize(self.image.size, Image.BILINEAR)
        self.image.alpha_composite(shadow)
        self.draw = ImageDraw.Draw(self.image)
        self.draw.rounded_rectangle(card, self.px(radius), fill=fill, outline=edge, width=max(self.px(1), 1))

    def band(self, height, radius=7):
        """The lighter strip Genshin puts behind a panel's title."""
        inset = max(self.px(1), 1)
        top = (self.margin + inset, self.margin + inset)
        self.draw.rounded_rectangle((*top, self.margin + self.size[0] - inset, self.margin + self.px(height)), self.px(radius), fill=HEADER_BAND)
        self.draw.rectangle((top[0], self.margin + self.px(height) - self.px(radius), self.margin + self.size[0] - inset,
                             self.margin + self.px(height)), fill=HEADER_BAND)

    def hit(self, left, top, right, bottom, action):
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
        widths = [self.width_of(name, "semi", 11.5) + 14 for name in names]
        x = right - sum(widths) - 4 * (len(names) - 1)
        height = 22
        for index, (name, width, value) in enumerate(zip(names, widths, selected)):
            box = (x, middle - height / 2, x + width, middle + height / 2)
            self.draw.rounded_rectangle(self.box(*box), self.px(4), fill=CREAM if value else CHIP,
                                        outline=None if value else BUTTON_EDGE, width=max(self.px(1), 1))
            self.text(x + width / 2, middle, name, "semi", 11.5, DARK if value else TEXT, "mm")
            self.hit(*box, action(index))
            x += width + 4

    def button(self, box, label, action, primary=False, glyph=None):
        fill = CREAM if primary else BUTTON
        height = box[3] - box[1]
        self.draw.rounded_rectangle(self.box(*box), self.px(height / 2), fill=fill,
                                    outline=None if primary else BUTTON_EDGE, width=max(self.px(1), 1))
        color = DARK if primary else TEXT
        middle = (box[1] + box[3]) / 2
        if glyph:
            width = self.width_of(label, "semi", 13) + 22
            start = (box[0] + box[2]) / 2 - width / 2
            self.icon(start + 7, middle, glyph, 13, color)
            self.text(start + 22, middle, label, "semi", 13, color)
        else:
            self.text((box[0] + box[2]) / 2, middle, label, "bold" if primary else "semi", 13, color, "mm")
        self.hit(*box, action)

    def key_chip(self, right, middle, label, waiting):
        width = max(self.width_of(label, "bold", 12) + 18, 30)
        box = (right - width, middle - 12, right, middle + 12)
        if waiting:
            self.draw.rounded_rectangle(self.box(*box), self.px(4), outline=CREAM, width=max(self.px(1.5), 1))
            self.text((box[0] + box[2]) / 2, middle, label, "semi", 12, CREAM, "mm")
        else:
            self.draw.rounded_rectangle(self.box(*box), self.px(4), fill=CREAM)
            self.text((box[0] + box[2]) / 2, middle, label, "bold", 12, DARK, "mm")

    def done(self):
        image = self.image.resize((self.image.width // SUPERSAMPLE, self.image.height // SUPERSAMPLE), Image.LANCZOS)
        return image, self.hits


def menu_rows(settings):
    """The two columns of the settings page: (kind, title, setting or action, extra)."""
    pick = settings.get("pick") or {"area": "–", "sub": "–", "count": 0}
    left = [
        ("section", "Katman"),
        ("switch", "Oyun içi katman", "overlayOn"),
        ("switch", "Büyük haritada", "overlayBig"),
        ("switch", "Kaydırırken gizle", "overlayBigStill"),
        ("switch", "Yayında göster", "share"),
        ("section", "Minimapte"),
        ("switch", "Sandıklar", "overlayChest"),
        ("switch", "Oculuslar", "overlayOculus"),
        ("switch", "Bulmacalar", "overlayPuzzle"),
        ("section", "Görünüm"),
        ("choice", "İkon boyutu", "overlayBadge", ((14, "Küçük"), (18, "Orta"), (24, "Büyük"))),
        ("choice", "Saydamlık", "overlayAlpha", ((100, "Yok"), (85, "Az"), (65, "Orta"), (45, "Çok"))),
        ("choice", "Kart görselleri", "cardSource", (("appsample", "AppSample"), ("hoyolab", "HoYoLAB"))),
        ("choice", "Ses seviyesi", "soundVolume", ((0, "Kapalı"), (15, "Kısık"), (35, "Normal"), (70, "Yüksek"))),
        ("choice", "Dil", "language", (("tr", "Türkçe"), ("en", "English"))),
    ]
    right = [
        ("section", "Rehber"),
        ("switch", "Balon", "overlayBubble"),
        ("face", "Karakter", None),
        ("switch", "Rota rehberi", "overlayGuide"),
        ("switch", "Takip çizgisi", "overlayTrail"),
        ("switch", "Yakın nokta ipucu", "overlayHint"),
        ("switch", "Gezerken uyar", "overlayRoam"),
        ("choice", "Uyarı mesafesi", "roamRadius", ((60, "Yakın"), (120, "Orta"), (200, "Uzak"))),
        ("switch", "Sandık açınca sor", "autoChest"),
        ("choice", "Oculus alınca", "autoOculus", (("auto", "Oto"), ("ask", "Sor"), ("off", "Kapalı"))),
        ("switch", "Rotada mini pencere", "overlayMini"),
        ("section", "Rota"),
        ("step", "Bölge", "area", pick["area"]),
        ("step", "Alt bölge", "sub", pick["sub"]),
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
        painter.draw.ellipse(painter.box(pad - 2, MENU_HEADER / 2 - 14, pad + 26, MENU_HEADER / 2 + 14), fill=ROUND)
        painter.icon(pad + 12, MENU_HEADER / 2, ICON_BACK, 13, TEXT)
        painter.hit(0, 0, pad + 34 + painter.width_of(title, "bold", 17), MENU_HEADER, ("back",))
        x += 36
    painter.text(x, MENU_HEADER / 2 - 8, title, "bold", 17, GOLD)
    painter.text(x, MENU_HEADER / 2 + 11, subtitle, "regular", 11.5, SOFT)
    cx = width - pad - 14
    painter.draw.ellipse(painter.box(cx - 14, MENU_HEADER / 2 - 14, cx + 14, MENU_HEADER / 2 + 14), fill=ROUND)
    painter.icon(cx, MENU_HEADER / 2, ICON_CLOSE, 12, TEXT)
    painter.hit(cx - 18, MENU_HEADER / 2 - 18, cx + 18, MENU_HEADER / 2 + 18, ("close",))


def render_menu(settings, scale, face):
    """The settings page in Genshin's clean native slate-and-cream layout."""
    left, right = menu_rows(settings)
    body = max(sum(row_height(row[0]) for row in column) for column in (left, right))
    width = MENU_PAD * 2 + MENU_COLUMN * 2 + MENU_GAP
    height = MENU_HEADER + 10 + body + 12 + MENU_FOOTER
    painter = Painter(width, height, scale)
    painter.body()
    header(painter, width, "Velshin", tr("Oyun içi ayarlar · Alt basılıyken fare çıkar"))
    divider = MENU_PAD + MENU_COLUMN + MENU_GAP / 2
    painter.draw.line((*painter.at(divider, MENU_HEADER + 14), *painter.at(divider, height - MENU_FOOTER - 12)), fill=LINE, width=max(painter.px(1), 1))
    for column, rows in enumerate((left, right)):
        x0 = MENU_PAD + column * (MENU_COLUMN + MENU_GAP)
        x1 = x0 + MENU_COLUMN
        y = MENU_HEADER + 10
        for row in rows:
            kind, label = row[0], tr(row[1]) if row[0] != "route" else row[1]
            rh = row_height(kind)
            middle = y + rh / 2
            if kind == "section":
                painter.text(x0, middle + 4, label.upper(), "bold", 10.5, SECTION)
                painter.draw.line((*painter.at(x0, y + rh - 2), *painter.at(x1, y + rh - 2)), fill=LINE, width=max(painter.px(1), 1))
            elif kind == "switch":
                action = ("share",) if row[2] == "share" else ("toggle", row[2])
                painter.text(x0, middle, label, "regular", 13.5, TEXT)
                painter.switch(x1, middle, is_on(settings, row[2]))
                painter.hit(x0 - 4, y, x1 + 4, y + rh, action)
            elif kind == "choice":
                painter.text(x0, middle, label, "regular", 13.5, TEXT)
                values = row[3]
                current = settings.get(row[2])
                names = [name for _, name in values]
                painter.chips(x1, middle, [tr(name) for name in names], [value == current for value, _ in values],
                              lambda index, key=row[2], values=values: ("set", key, values[index][0]))
            elif kind == "face":
                painter.text(x0, middle, label, "regular", 13.5, TEXT)
                painter.icon(x1 - 5, middle, ICON_RIGHT, 10, SOFT)
                picture = face(settings.get("bubbleFace"), painter.px(24))
                if picture:
                    painter.image.alpha_composite(picture, (painter.at(x1 - 40, middle)[0], painter.at(x1, middle - 12)[1]))
                painter.text(x1 - 48, middle, painter.fit(face_name(settings), "semi", 13, 145), "semi", 13, GOLD, "rm")
                painter.hit(x0 - 4, y, x1 + 4, y + rh, ("faces",))
            elif kind == "step":
                painter.text(x0, middle, label, "regular", 13.5, TEXT)
                arrows = 22
                value_right = x1 - arrows - 4
                space = (x1 - x0) - painter.width_of(label, "regular", 13.5) - arrows * 2 - 18
                value = painter.fit(str(row[3]), "semi", 13, max(space, 60))
                value_left = value_right - painter.width_of(value, "semi", 13)
                painter.text(value_right, middle, value, "semi", 13, GOLD, "rm")
                for glyph, ax, step in ((ICON_LEFT, value_left - arrows / 2 - 4, -1), (ICON_RIGHT, x1 - arrows / 2, 1)):
                    painter.draw.ellipse(painter.box(ax - 10, middle - 10, ax + 10, middle + 10), fill=ROUND)
                    painter.icon(ax, middle, glyph, 9, TEXT)
                    painter.hit(ax - 13, y, ax + 13, y + rh, ("pick", row[2], step))
            elif kind == "route":
                painter.button((x0, y + 5, x1, y + rh - 2), label, ("route",), primary=not settings.get("route"))
            y += rh
    footer = height - MENU_FOOTER
    painter.draw.line((*painter.at(MENU_PAD, footer), *painter.at(width - MENU_PAD, footer)), fill=LINE, width=max(painter.px(1), 1))
    middle = footer + MENU_FOOTER / 2
    painter.button((MENU_PAD, middle - 16, MENU_PAD + 168, middle + 16), tr("Tuş atamaları"), ("keys",), glyph=ICON_KEYS)
    painter.button((MENU_PAD + 180, middle - 16, MENU_PAD + 348, middle + 16), tr("Yeniden başlat"), ("restart",), glyph=ICON_RESTART)
    painter.text(width - MENU_PAD, middle, tr("Ayarlar web sayfasıyla ortak"), "regular", 11.5, SOFT, "rm")
    return painter.done()


def render_keys(settings, rows, capturing, warning, scale):
    """The key bindings page."""
    names = settings.get("keyNames") or {}
    half = (len(rows) + 1) // 2
    width = MENU_PAD * 2 + MENU_COLUMN * 2 + MENU_GAP
    height = MENU_HEADER + 16 + half * (MENU_ROW + 10) + 12 + MENU_FOOTER
    painter = Painter(width, height, scale)
    painter.body()
    header(painter, width, tr("Tuş atamaları"), tr("Satıra tıkla, sonra yeni tuşa bas · Esc ya da sağ tık: vazgeç"), back=True)
    for index, (title, key) in enumerate(rows):
        column, line = divmod(index, half)
        x0 = MENU_PAD + column * (MENU_COLUMN + MENU_GAP)
        x1 = x0 + MENU_COLUMN
        y = MENU_HEADER + 16 + line * (MENU_ROW + 10)
        middle = y + MENU_ROW / 2
        waiting = key == capturing
        painter.draw.rounded_rectangle(painter.box(x0, y, x1, y + MENU_ROW), painter.px(5), fill=BUTTON,
                                       outline=CREAM if waiting else BUTTON_EDGE, width=max(painter.px(1), 1))
        painter.text(x0 + 12, middle, tr(title), "regular", 13.5, TEXT)
        painter.key_chip(x1 - 10, middle, tr("Tuşa bas…") if waiting else names.get(str(settings.get(key)), "?"), waiting)
        painter.hit(x0, y, x1, y + MENU_ROW, ("capture", key))
    footer = height - MENU_FOOTER
    painter.draw.line((*painter.at(MENU_PAD, footer), *painter.at(width - MENU_PAD, footer)), fill=LINE, width=max(painter.px(1), 1))
    middle = footer + MENU_FOOTER / 2
    painter.button((MENU_PAD, middle - 16, MENU_PAD + 116, middle + 16), tr("Geri"), ("back",), glyph=ICON_BACK)
    note = warning or tr("Oyun da bu tuşu görür: atarken haritada ya da bir menüde ol")
    painter.text(width - MENU_PAD, middle, note, "semi" if warning else "regular", 11.5, WARN if warning else SOFT, "rm")
    return painter.done()


def render_faces(settings, page, face, scale):
    """The character picker page."""
    faces = settings.get("faces") or []
    per_page = FACE_COLUMNS * FACE_ROWS
    pages = max((len(faces) + per_page - 1) // per_page, 1)
    page %= pages
    width = MENU_PAD * 2 + MENU_COLUMN * 2 + MENU_GAP
    cell_width = (width - MENU_PAD * 2) / FACE_COLUMNS
    height = MENU_HEADER + 16 + FACE_ROWS * FACE_CELL + 12 + MENU_FOOTER
    painter = Painter(width, height, scale)
    painter.body()
    header(painter, width, tr("Karakter"), tr("Balonda kim konuşsun?"), back=True)
    chosen = settings.get("bubbleFace")
    for index, character in enumerate(faces[page * per_page:(page + 1) * per_page]):
        line, column = divmod(index, FACE_COLUMNS)
        left = MENU_PAD + column * cell_width
        top = MENU_HEADER + 16 + line * FACE_CELL
        middle = left + cell_width / 2
        if character["icon"] == chosen:
            painter.draw.rounded_rectangle(painter.box(left + 3, top + 2, left + cell_width - 3, top + FACE_CELL - 4), painter.px(6), fill=CREAM)
        else:
            painter.draw.rounded_rectangle(painter.box(left + 3, top + 2, left + cell_width - 3, top + FACE_CELL - 4), painter.px(6), fill=BUTTON)
        picture = face(character["icon"], painter.px(FACE_SIZE))
        spot = painter.at(middle - FACE_SIZE / 2, top + 8)
        if picture:
            painter.image.alpha_composite(picture, spot)
        else:
            painter.draw.ellipse(painter.box(middle - FACE_SIZE / 2, top + 8, middle + FACE_SIZE / 2, top + 8 + FACE_SIZE), fill=ROUND)
        name = painter.fit(character["name"], "regular", 11, cell_width - 10)
        painter.text(middle, top + FACE_SIZE + 20, name, "semi" if character["icon"] == chosen else "regular", 11,
                     DARK if character["icon"] == chosen else TEXT, "mm")
        painter.hit(left + 3, top + 2, left + cell_width - 3, top + FACE_CELL - 4, ("face", character["icon"]))
    footer = height - MENU_FOOTER
    painter.draw.line((*painter.at(MENU_PAD, footer), *painter.at(width - MENU_PAD, footer)), fill=LINE, width=max(painter.px(1), 1))
    middle = footer + MENU_FOOTER / 2
    painter.button((MENU_PAD, middle - 16, MENU_PAD + 116, middle + 16), tr("Geri"), ("back",), glyph=ICON_BACK)
    center = width / 2
    painter.text(center, middle, f"{page + 1} / {pages}", "semi", 13, TEXT, "mm")
    for glyph, x, step in ((ICON_LEFT, center - 54, -1), (ICON_RIGHT, center + 54, 1)):
        painter.draw.ellipse(painter.box(x - 14, middle - 14, x + 14, middle + 14), fill=ROUND)
        painter.icon(x, middle, glyph, 11, TEXT)
        painter.hit(x - 16, middle - 16, x + 16, middle + 16, ("facepage", step))
    painter.text(width - MENU_PAD, middle, painter.fit(face_name(settings), "semi", 13, 200), "semi", 13, GOLD, "rm")
    return painter.done(), page


def render_tab(open_, scale):
    """Clean native-styled filter pill in the empty top-left-center bar of the opened map."""
    width, height = TAB_SIZE
    painter = Painter(width, height, scale)
    painter.body(radius=height / 2, fill=CREAM if open_ else PANEL, edge=CREAM if open_ else GOLD)
    fg = DARK if open_ else TEXT
    painter.icon(22, height / 2 + 0.5, ICON_FILTER, 14, DARK if open_ else GOLD)
    painter.text(39, height / 2, tr("Filtreler"), "bold" if open_ else "semi", 13, fg)
    painter.hit(0, 0, width, height, ("tab",))
    return painter.done()


def render_filters(lines, height, scroll, scale, icon, has_extra=False):
    """The opened-map filter list with native Genshin slate-cream styling and clickable scroll controls."""
    width = FILTER_WIDTH
    painter = Painter(width, height, scale)
    painter.body()
    pad = 16
    painter.band(FILTER_HEADER)
    painter.text(pad, 22, tr("Haritada göster"), "bold", 16, GOLD)
    painter.text(pad, 44, tr("Tıkla: aç, kapat · ok: içindekiler"), "regular", 11, SOFT)
    if has_extra:
        clear_label = tr("Temizle")
        cw = painter.width_of(clear_label, "semi", 11) + 16
        box = (width - pad - cw, 11, width - pad, 33)
        painter.draw.rounded_rectangle(painter.box(*box), painter.px(11), fill=BUTTON, outline=GOLD, width=max(painter.px(1), 1))
        painter.text((box[0] + box[2]) / 2, 22, clear_label, "semi", 11, GOLD, "mm")
        painter.hit(*box, ("clear_extra",))
    needs_scroll = len(lines) * FILTER_ROW > (height - FILTER_HEADER - 12)
    footer_h = FILTER_FOOTER if needs_scroll else 8
    room = max(int((height - FILTER_HEADER - footer_h - 8) // FILTER_ROW), 1)
    max_scroll = max(len(lines) - room, 0)
    scroll = max(0, min(scroll, max_scroll))
    scroll_gutter = 18 if needs_scroll else 4
    for index, (depth, title, on, unfolded, count, label, action, fold) in enumerate(lines[scroll:scroll + room]):
        y = FILTER_HEADER + 6 + index * FILTER_ROW
        middle = y + FILTER_ROW / 2
        right = width - pad - scroll_gutter
        if index > 0 and depth == 0:
            painter.draw.line((*painter.at(pad, y), *painter.at(right, y)), fill=LINE, width=max(painter.px(1), 1))
        x = pad + depth * 18
        picture = icon(label, painter.px(22 if depth else 24)) if label is not None else None
        if picture:
            painter.image.alpha_composite(picture, (painter.at(x, middle)[0], painter.at(x, middle)[1] - picture.height // 2))
            x += 30
        elif depth == 0:
            x += 4
        else:
            x += 10
        if depth == 0:
            if fold:
                painter.icon(right - 50, middle, ICON_DOWN if unfolded else ICON_RIGHT, 10, GOLD if unfolded else SOFT)
                painter.hit(right - 64, y, right - 38, y + FILTER_ROW, fold)
            space = right - 68 - x - (painter.width_of(count, "regular", 11) + 8 if count else 0)
            painter.text(x, middle, painter.fit(title, "semi", 13, max(space, 40)), "semi", 13, TEXT if on else SOFT)
            if count:
                painter.text(right - 68, middle, count, "regular", 11, GOLD if on else SOFT, "rm")
            painter.switch(right, middle, on)
            painter.hit(6, y, right - 64, y + FILTER_ROW, action)
            painter.hit(right - 38, y, right + 4, y + FILTER_ROW, action)
        else:
            painter.text(x, middle, painter.fit(title, "regular", 12.5, max(right - 28 - x, 40)), "regular", 12.5, TEXT if on else SOFT)
            box = (right - 18, middle - 9, right, middle + 9)
            if on:
                painter.draw.rounded_rectangle(painter.box(*box), painter.px(4), fill=CREAM)
                painter.icon(right - 9, middle, ICON_CHECK, 11, DARK)
            else:
                painter.draw.rounded_rectangle(painter.box(*box), painter.px(4), outline=BOX_EDGE, width=max(painter.px(1.5), 1))
            painter.hit(6, y, right + 4, y + FILTER_ROW, action)
    if needs_scroll:
        track = width - 11
        top, bottom = FILTER_HEADER + 10, height - FILTER_FOOTER - 6
        thumb = max((bottom - top) * room / len(lines), 26)
        start = top + (bottom - top - thumb) * scroll / max(max_scroll, 1)
        painter.draw.rounded_rectangle(painter.box(track - 3, top, track + 3, bottom), painter.px(3), fill=SCROLL)
        painter.draw.rounded_rectangle(painter.box(track - 3, start, track + 3, start + thumb), painter.px(3), fill=THUMB)
        # Click anywhere along the scrollbar track to jump straight to that position (zero wheel needed)
        slots = 12
        span = max(bottom - top, 1)
        for i in range(slots):
            y0 = top + span * i / slots
            y1 = top + span * (i + 1) / slots
            target_scroll = round(max_scroll * i / max(slots - 1, 1))
            painter.hit(track - 14, y0, width, y1, ("scroll_to", target_scroll))
        # Clickable footer scroll buttons so users can scroll effortlessly without zooming Genshin's map
        fy = height - FILTER_FOOTER
        painter.draw.line((*painter.at(pad, fy), *painter.at(width - pad, fy)), fill=LINE, width=max(painter.px(1), 1))
        mid_y = fy + FILTER_FOOTER / 2
        btn_w = 88
        step = max(room // 2, 4)
        up_box = (pad, mid_y - 12, pad + btn_w, mid_y + 12)
        dn_box = (width - pad - btn_w, mid_y - 12, width - pad, mid_y + 12)
        up_on, dn_on = scroll > 0, scroll < max_scroll
        painter.draw.rounded_rectangle(painter.box(*up_box), painter.px(12), fill=BUTTON if up_on else PANEL,
                                       outline=BUTTON_EDGE, width=max(painter.px(1), 1))
        painter.icon(up_box[0] + 18, mid_y, ICON_UP, 10, TEXT if up_on else SOFT)
        painter.text(up_box[0] + 32, mid_y, tr("Yukarı"), "semi", 11.5, TEXT if up_on else SOFT)
        if up_on:
            painter.hit(*up_box, ("scroll", -step))
        painter.draw.rounded_rectangle(painter.box(*dn_box), painter.px(12), fill=BUTTON if dn_on else PANEL,
                                       outline=BUTTON_EDGE, width=max(painter.px(1), 1))
        painter.text(dn_box[0] + 14, mid_y, tr("Aşağı"), "semi", 11.5, TEXT if dn_on else SOFT)
        painter.icon(dn_box[2] - 18, mid_y, ICON_DOWN, 10, TEXT if dn_on else SOFT)
        if dn_on:
            painter.hit(*dn_box, ("scroll", step))
        page_now = (scroll // max(room, 1)) + 1
        page_tot = (len(lines) + max(room, 1) - 1) // max(room, 1)
        painter.text(width / 2, mid_y, f"{page_now}/{page_tot}", "regular", 11, SOFT, "mm")
    image, hits = painter.done()
    return image, hits, scroll


_ART_TIER_COLORS = {
    "unicorn": ((126, 232, 255, 255), (24, 62, 74, 235)),
    "god": ((255, 212, 102, 255), (72, 56, 24, 235)),
    "great": ((212, 168, 255, 255), (56, 38, 78, 235)),
    "good": ((104, 224, 184, 255), (26, 62, 52, 235)),
    "mid": ((220, 224, 232, 255), (52, 58, 70, 235)),
    "low": ((166, 174, 188, 255), (44, 49, 58, 235)),
}


def render_artifact_card(art, scale):
    """Compact click-through Artifact CV / Akasha RV% / +20 Potential card drawn beside the in-game panel."""
    subs = art.get("substats") or []
    pot = art.get("potential")
    width = 248
    pad = 14
    header_h = 56
    sub_h = 22
    pot_h = 44 if pot else 0
    height = header_h + 10 + len(subs) * sub_h + (10 + pot_h if pot else 10)
    painter = Painter(width, height, scale)
    painter.body()
    tier_fg, tier_bg = _ART_TIER_COLORS.get(art.get("tierId", "mid"), _ART_TIER_COLORS["mid"])
    # Header: large CV score + tier badge + Akasha RV% badge
    cv_txt = f"{art.get('cv', 0):.1f} CV"
    painter.text(pad, 20, cv_txt, "bold", 17.5, tier_fg)
    lvl_txt = f"+{art.get('level', 20)} · {art.get('rarity', 5)}★"
    painter.text(width - pad, 20, lvl_txt, "semi", 11.5, SOFT, "rm")
    # Tier + RV pills on row 2 of header
    tier_lbl = art.get("tier", "")
    tw = painter.width_of(tier_lbl, "bold", 10.5) + 14
    painter.draw.rounded_rectangle(painter.box(pad, 34, pad + tw, 52), painter.px(7), fill=tier_bg)
    painter.text(pad + tw / 2, 43, tier_lbl, "bold", 10.5, tier_fg, "mm")
    rv_lbl = f"{art.get('rvUseful', 0)}% RV"
    rw = painter.width_of(rv_lbl, "bold", 10.5) + 14
    painter.draw.rounded_rectangle(painter.box(width - pad - rw, 34, width - pad, 52), painter.px(7), fill=(62, 54, 36, 235))
    painter.text(width - pad - rw / 2, 43, rv_lbl, "bold", 10.5, GOLD, "mm")
    painter.draw.line((*painter.at(pad, header_h + 2), *painter.at(width - pad, header_h + 2)), fill=LINE, width=max(painter.px(1), 1))
    # Substat rows with individual RV%
    y = header_h + 10
    for s in subs:
        col = TEXT if s.get("useful") else SOFT
        val_s = f"{s.get('value', 0)}{'%' if s.get('pct') else ''}"
        painter.text(pad, y + sub_h / 2, f"{s.get('label', '')} +{val_s}", "semi" if s.get("useful") else "regular", 12, col)
        painter.text(width - pad, y + sub_h / 2, f"{s.get('rv', 0)}%", "semi", 11.5, GOLD if s.get("useful") else SOFT, "rm")
        y += sub_h
    if pot:
        y += 4
        painter.draw.line((*painter.at(pad, y), *painter.at(width - pad, y)), fill=LINE, width=max(painter.px(1), 1))
        y += 8
        verdict = pot.get("verdict", "")
        v_col = (104, 224, 184, 255) if pot.get("verdictId") == "must" else (GOLD if pot.get("verdictId") == "try" else SOFT)
        painter.text(pad, y + 8, f"+20: {verdict}", "bold", 11.5, v_col)
        painter.text(pad, y + 25, f"Avg {pot.get('avgCv', 0):.1f} CV · Max {pot.get('maxCv', 0):.1f} CV", "regular", 11, SOFT)
    image, _ = painter.done()
    return image
