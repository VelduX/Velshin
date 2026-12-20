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
        ("switch", "Artifact CV / RV%", "overlayArtifact"),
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
    painter.button((MENU_PAD, middle - 16, MENU_PAD + 158, middle + 16), tr("Builds / Akasha"), ("builds",), primary=True)
    painter.button((MENU_PAD + 168, middle - 16, MENU_PAD + 324, middle + 16), tr("Tuş atamaları"), ("keys",), glyph=ICON_KEYS)
    painter.button((MENU_PAD + 334, middle - 16, MENU_PAD + 486, middle + 16), tr("Yeniden başlat"), ("restart",), glyph=ICON_RESTART)
    painter.text(width - MENU_PAD, middle, tr("Ayarlar web sayfasıyla ortak"), "regular", 11, SOFT, "rm")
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
    "god": ((126, 232, 255, 255), (24, 62, 74, 235)),
    "great": ((255, 212, 102, 255), (72, 56, 24, 235)),
    "good": ((104, 224, 184, 255), (26, 62, 52, 235)),
    "mid": ((220, 224, 232, 255), (52, 58, 70, 235)),
    "low": ((166, 174, 188, 255), (44, 49, 58, 235)),
}


def render_fast_pill(fs, scale):
    """Sleek floating top-center bar while 15s Passive Fast Bag Scan is active (never blocks bag or center!)."""
    width, height, pad = 420, 42, 12
    painter = Painter(width, height, scale)
    painter.body()
    # Live emerald indicator dot
    painter.draw.ellipse(painter.box(pad, height / 2 - 4, pad + 8, height / 2 + 4), fill=(104, 224, 184, 255))
    saved = int(fs.get("saved", 0))
    dupes = int(fs.get("dupes", 0))
    queued = int(fs.get("queued", 0))
    title = f"{tr('Çanta Kaydı')}: {saved} {tr('yeni')}" + (f" · {dupes} {tr('aynı')}" if dupes else "") + (f" · {queued}…" if queued else "")
    stop_box = (width - pad - 76, 6, width - pad, height - 6)
    painter.text(pad + 15, height / 2, painter.fit(title, "semi", 12, stop_box[0] - pad - 22), "semi", 12, TEXT)
    painter.button(stop_box, tr("Durdur"), ("fast_stop",), primary=True)
    return painter.done()


def render_artifact_card(art, scale):
    """Compact click-through Artifact RV% / CV / Compare / Best-Character card drawn beside the in-game panel."""
    if art.get("fastScan"):
        return None
    subs = art.get("substats") or []
    pot = art.get("potential")
    cmp_info = art.get("compare")
    best_for = art.get("bestFor")
    best = art.get("best")
    width = 264
    pad = 14
    header_h = 58
    sub_h = 22
    cmp_h = 36 if cmp_info else 0
    pot_h = 44 if pot else 0
    owner_h = 34 if best_for else 0
    best_h = 22 if (best and not cmp_info) else 0
    height = (header_h + 10 + len(subs) * sub_h
              + (8 + cmp_h if cmp_info else 0)
              + (8 + owner_h if best_for else 0)
              + (8 + pot_h if pot else 0)
              + (6 + best_h if best_h else 0) + 8)
    painter = Painter(width, height, scale)
    painter.body()
    tier_fg, tier_bg = _ART_TIER_COLORS.get(art.get("tierId", "mid"), _ART_TIER_COLORS["mid"])
    # Header row 1: prominent RV% + CV together
    rv_txt = f"{art.get('rvUseful', 0)}% RV"
    painter.text(pad, 20, rv_txt, "bold", 16.5, tier_fg)
    cv_txt = f"{art.get('cv', 0):.1f} CV"
    painter.text(width - pad, 20, cv_txt, "bold", 14.5, GOLD, "rm")
    # Header row 2: Tier pill + level/rarity
    tier_lbl = tr(art.get("tier", ""))
    tw = painter.width_of(tier_lbl, "bold", 10.5) + 16
    painter.draw.rounded_rectangle(painter.box(pad, 35, pad + tw, 53), painter.px(7), fill=tier_bg)
    painter.text(pad + tw / 2, 44, tier_lbl, "bold", 10.5, tier_fg, "mm")
    lvl_txt = f"+{art.get('level', 20)} · {art.get('rarity', 5)}★"
    painter.text(width - pad, 44, lvl_txt, "semi", 11, SOFT, "rm")
    painter.draw.line((*painter.at(pad, header_h + 2), *painter.at(width - pad, header_h + 2)), fill=LINE, width=max(painter.px(1), 1))
    # Substat rows with individual RV%
    y = header_h + 10
    for s in subs:
        col = TEXT if s.get("useful") else SOFT
        val_s = f"{s.get('value', 0)}{'%' if s.get('pct') else ''}"
        painter.text(pad, y + sub_h / 2, f"{s.get('label', '')} +{val_s}", "semi" if s.get("useful") else "regular", 12, col)
        painter.text(width - pad, y + sub_h / 2, f"{s.get('rv', 0)}%", "semi", 11.5, GOLD if s.get("useful") else SOFT, "rm")
        y += sub_h
    if cmp_info:
        y += 4
        painter.draw.line((*painter.at(pad, y), *painter.at(width - pad, y)), fill=LINE, width=max(painter.px(1), 1))
        y += 7
        drv = int(cmp_info.get("deltaRv", 0))
        dcv = float(cmp_info.get("deltaCv", 0.0))
        better = drv > 0 or (drv == 0 and dcv > 0)
        c_col = (104, 224, 184, 255) if better else ((240, 138, 134, 255) if drv < 0 else GOLD)
        verdict = tr("Takılıdan DAHA İYİ") if better else (tr("Takılı daha iyi") if drv < 0 else tr("Benzer değer"))
        painter.text(pad, y + 7, verdict, "bold", 11.5, c_col)
        painter.text(pad, y + 23, f"{drv:+d}% RV  ·  {dcv:+.1f} CV", "semi", 11, c_col)
        y += cmp_h - 3
    if best_for:
        y += 4
        painter.draw.line((*painter.at(pad, y), *painter.at(width - pad, y)), fill=LINE, width=max(painter.px(1), 1))
        y += 7
        bf_delta = int(best_for.get("deltaRv", 0))
        bf_char = best_for.get("character", "")
        bf_col = (104, 224, 184, 255) if bf_delta > 0 else GOLD
        line1 = f"{tr('En uygun')}: {bf_char} ({best_for.get('rv', 0)}% RV)"
        line2 = f"{tr('Takılıdan')} {bf_delta:+d}% RV {tr('artış!')}" if bf_delta > 0 else tr("Alternatif / yedek parça")
        painter.text(pad, y + 7, painter.fit(line1, "bold", 11.5, width - pad * 2), "bold", 11.5, bf_col)
        painter.text(pad, y + 22, painter.fit(line2, "regular", 10.5, width - pad * 2), "regular", 10.5, bf_col if bf_delta > 0 else SOFT)
        y += owner_h - 3
    if pot:
        y += 4
        painter.draw.line((*painter.at(pad, y), *painter.at(width - pad, y)), fill=LINE, width=max(painter.px(1), 1))
        y += 8
        verdict = tr(pot.get("verdict", ""))
        v_col = (104, 224, 184, 255) if pot.get("verdictId") == "must" else (GOLD if pot.get("verdictId") == "try" else SOFT)
        painter.text(pad, y + 8, f"+20: {verdict}", "bold", 11.5, v_col)
        painter.text(pad, y + 25, f"Avg {pot.get('avgCv', 0):.1f} CV · Max {pot.get('maxCv', 0):.1f} CV", "regular", 11, SOFT)
        y += pot_h - 4
    if best_h:
        y += 4
        painter.draw.line((*painter.at(pad, y), *painter.at(width - pad, y)), fill=LINE, width=max(painter.px(1), 1))
        painter.text(pad, y + 13, f"{tr('Oturum en iyi')}: {best['rv']}% RV · {best['cv']:.1f} CV", "regular", 10.5, SOFT)
    image, _ = painter.done()
    return image


def _rank_colors(top_pct):
    if top_pct <= 1.5:
        return (126, 232, 255, 255), (24, 62, 74, 235)
    if top_pct <= 6.0:
        return (245, 214, 139, 255), (72, 56, 24, 235)
    if top_pct <= 20.0:
        return (212, 168, 255, 255), (56, 38, 78, 235)
    return (195, 202, 214, 255), (46, 52, 64, 235)


def render_builds(settings, akasha_data, char_idx, uid_text, uid_editing, status_msg, scale, fast_scan=False, opt_result=None, opt_busy=False):
    """In-game Builds & Akasha page with direct UID input, Fast Bag Scan toggle, Akasha Top %, artifact CV/RV% & weapon comparator."""
    width = MENU_PAD * 2 + MENU_COLUMN * 2 + MENU_GAP
    height = 570
    pad = MENU_PAD
    painter = Painter(width, height, scale)
    painter.body()
    subtitle = tr("UID kutusuna tıkla ve yaz (veya Yapıştır) · Enter: Çek · Esc: İptal") if uid_editing else tr("Enka.Network + Akasha.cv · Sadece herkese açık UID okunur")
    header(painter, width, tr("Builds / Akasha"), subtitle, back=True)

    # Row 1: UID input box + Paste + Fetch + Refresh + Fast Bag Scan toggle
    bar_y = MENU_HEADER + 12
    bar_h = 34
    uid_box = (pad, bar_y, pad + 210, bar_y + bar_h)
    uid_fill = (42, 48, 60, 255) if uid_editing else (38, 43, 54, 245)
    uid_edge = GOLD if uid_editing else BUTTON_EDGE
    painter.draw.rounded_rectangle(painter.box(*uid_box), painter.px(9), fill=uid_fill, outline=uid_edge, width=max(painter.px(1.5 if uid_editing else 1), 1))
    shown_uid = (uid_text + ("|" if uid_editing else "")) if (uid_text or uid_editing) else tr("Genshin UID gir…")
    painter.text(uid_box[0] + 12, bar_y + bar_h / 2, shown_uid, "semi" if uid_text else "regular", 13.5, TEXT if (uid_text or uid_editing) else SOFT)
    painter.hit(*uid_box, ("uid_edit",))

    paste_box = (uid_box[2] + 6, bar_y, uid_box[2] + 82, bar_y + bar_h)
    painter.button(paste_box, tr("Yapıştır"), ("uid_paste",))
    fetch_box = (paste_box[2] + 6, bar_y, paste_box[2] + 68, bar_y + bar_h)
    painter.button(fetch_box, tr("Çek"), ("uid_fetch",), primary=True)
    ref_box = (fetch_box[2] + 6, bar_y, fetch_box[2] + 42, bar_y + bar_h)
    painter.button(ref_box, "↻", ("uid_refresh",))
    fast_box = (width - pad - 156, bar_y, width - pad, bar_y + bar_h)
    painter.button(fast_box, tr("Kaydı Durdur") if fast_scan else tr("15sn Çanta Kaydı"), ("fast_scan",), primary=fast_scan)

    # Player summary / status between refresh and fast-scan button
    status_x = ref_box[2] + 10
    max_status_w = max(fast_box[0] - status_x - 8, 60)
    if status_msg:
        painter.text(status_x, bar_y + bar_h / 2, painter.fit(status_msg, "regular", 11.5, max_status_w), "regular", 11.5, GOLD)
    elif akasha_data and akasha_data.get("player"):
        pl = akasha_data["player"]
        p_txt = f"{pl.get('nickname', '')} · AR {pl.get('ar', '')}" + (f" · Abyss {pl['abyss']}" if pl.get("abyss") else "")
        painter.text(status_x, bar_y + bar_h / 2, painter.fit(p_txt, "semi", 12, max_status_w), "semi", 12, TEXT)

    chars = (akasha_data or {}).get("characters") or []
    if not chars:
        msg = status_msg or tr("Başlamak için yukarıya 9-10 haneli Genshin UID'ni gir veya Yapıştır'a tıkla.")
        painter.text(width / 2, height / 2 - 12, tr("Akasha & Build Analizi"), "bold", 16, GOLD, "mm")
        painter.text(width / 2, height / 2 + 16, painter.fit(msg, "regular", 13, width - pad * 4), "regular", 13, SOFT, "mm")
        painter.text(width / 2, height / 2 + 42, tr("Oyunda Profil > Karakter Vitrini > Detayları Göster açık olmalıdır."), "regular", 11.5, SOFT, "mm")
        return painter.done()

    # Row 2: Character selector strip (horizontal pills)
    char_idx = max(0, min(char_idx, len(chars) - 1))
    strip_y = bar_y + bar_h + 10
    strip_h = 30
    gap = 6
    max_pills = min(len(chars), 6)
    page_start = max(0, min(char_idx - max_pills + 1, len(chars) - max_pills)) if char_idx >= max_pills else 0
    visible_chars = chars[page_start:page_start + max_pills]
    nav_w = 24 if len(chars) > max_pills else 0
    avail_w = width - pad * 2 - (nav_w * 2 + 8 if nav_w else 0)
    pill_w = (avail_w - gap * (max_pills - 1)) / max(max_pills, 1)
    cx = pad + (nav_w + 4 if nav_w else 0)
    if nav_w:
        if page_start > 0:
            painter.button((pad, strip_y, pad + nav_w, strip_y + strip_h), "<", ("char_step", -1))
        if page_start + max_pills < len(chars):
            painter.button((width - pad - nav_w, strip_y, width - pad, strip_y + strip_h), ">", ("char_step", 1))
    for i, c in enumerate(visible_chars):
        real_i = page_start + i
        active = real_i == char_idx
        bx = (cx + i * (pill_w + gap), strip_y, cx + i * (pill_w + gap) + pill_w, strip_y + strip_h)
        painter.draw.rounded_rectangle(painter.box(*bx), painter.px(9), fill=CREAM if active else BUTTON, outline=GOLD if active else BUTTON_EDGE, width=max(painter.px(1), 1))
        ak_c = c.get("akasha")
        short_tag = f" {ak_c['topPct']:.0f}%" if ak_c else f" {c.get('totalCv', 0):.0f}"
        label = painter.fit(c.get("name", "") + short_tag, "semi", 11.5, pill_w - 10)
        painter.text((bx[0] + bx[2]) / 2, strip_y + strip_h / 2, label, "semi", 11.5, DARK if active else TEXT, "mm")
        painter.hit(*bx, ("char_pick", real_i))

    # Row 3: 2-Column Character Details
    ch = chars[char_idx]
    body_y = strip_y + strip_h + 12
    painter.draw.line((*painter.at(pad, body_y), *painter.at(width - pad, body_y)), fill=LINE, width=max(painter.px(1), 1))
    body_y += 10

    left_x0, left_x1 = pad, pad + MENU_COLUMN + 18
    right_x0, right_x1 = left_x1 + 22, width - pad
    painter.draw.line((*painter.at(left_x1 + 11, body_y), *painter.at(left_x1 + 11, height - pad)), fill=LINE, width=max(painter.px(1), 1))

    # --- LEFT COLUMN: Character Hero + Stats + 5 Artifacts ---
    y = body_y
    st = ch.get("stats") or {}
    wep = ch.get("weapon") or {}
    title_s = f"{ch.get('name', '')}  Lv.{ch.get('level', 90)} C{ch.get('constellation', 0)}"
    painter.text(left_x0, y + 10, painter.fit(title_s, "bold", 15, left_x1 - left_x0 - 115), "bold", 15, TEXT)
    ak = ch.get("akasha")
    if ak:
        rfg, rbg = _rank_colors(ak["topPct"])
        rtxt = f"Top {ak['topPct']}%"
        rw = painter.width_of(rtxt, "bold", 11) + 14
        painter.draw.rounded_rectangle(painter.box(left_x1 - rw, y + 1, left_x1, y + 20), painter.px(8), fill=rbg)
        painter.text(left_x1 - rw / 2, y + 10.5, rtxt, "bold", 11, rfg, "mm")
    else:
        painter.text(left_x1, y + 10, tr("Akasha yok"), "regular", 11, SOFT, "rm")
    y += 26

    wep_line = f"{wep.get('name', '')} R{wep.get('refinement', 1)}" + (f" · {', '.join(ch.get('sets') or [])}" if ch.get("sets") else "")
    painter.text(left_x0, y + 7, painter.fit(wep_line, "regular", 11.5, left_x1 - left_x0), "regular", 11.5, GOLD)
    y += 20

    stat_line = f"CR {st.get('cr', 0)}% · CD {st.get('cd', 0)}% · ER {st.get('er', 0)}% · EM {st.get('em', 0)} · {ch.get('totalCv', 0)} CV · {ch.get('totalRv', 0)}% RV"
    painter.text(left_x0, y + 7, painter.fit(stat_line, "semi", 11, left_x1 - left_x0), "semi", 11, TEXT)
    y += 24

    painter.text(left_x0, y + 6, tr("ARTIFACTS (CV · AKASHA RV%)"), "bold", 10, SECTION)
    y += 18
    for a in (ch.get("artifacts") or [])[:5]:
        rh = 36
        row_fill = (68, 42, 44, 210) if a.get("weakest") else (46, 52, 64, 180)
        row_edge = (220, 110, 108, 200) if a.get("weakest") else LINE
        painter.draw.rounded_rectangle(painter.box(left_x0, y, left_x1, y + rh), painter.px(8), fill=row_fill, outline=row_edge, width=max(painter.px(1), 1))
        main_s = f"{a.get('slotLabel', '')} +{a.get('level', 20)} · {a.get('mainLabel', '')} {a.get('mainVal', 0)}{'%' if a.get('mainPct') else ''}"
        painter.text(left_x0 + 9, y + 11, painter.fit(main_s, "semi", 11.5, left_x1 - left_x0 - 135), "semi", 11.5, TEXT)
        tfg, _ = _ART_TIER_COLORS.get(a.get("tierId", "mid"), _ART_TIER_COLORS["mid"])
        cv_rv = f"{a.get('cv', 0):.1f} CV · {a.get('rvUseful', 0)}%"
        painter.text(left_x1 - 9, y + 11, cv_rv, "bold", 11.5, tfg, "rm")
        subs_txt = "  ".join(f"{s['label']}+{s['value']}{'%' if s['pct'] else ''}" for s in (a.get("substats") or [])[:4])
        sub_max_w = left_x1 - left_x0 - (88 if a.get("weakest") else 18)
        painter.text(left_x0 + 9, y + 26, painter.fit(subs_txt, "regular", 10, sub_max_w), "regular", 10, SOFT)
        if a.get("weakest"):
            painter.text(left_x1 - 9, y + 26, tr("Önce değiştir"), "bold", 9.5, (255, 160, 156, 255), "rm")
        y += rh + 5

    # Actionable tip at bottom of left column
    tips = ch.get("tips") or []
    if tips:
        y += 4
        painter.text(left_x0, y + 8, painter.fit(tips[0].get("text", ""), "regular", 10.5, left_x1 - left_x0), "regular", 10.5, GOLD)
        if len(tips) > 1 and y + 24 < height - pad:
            painter.text(left_x0, y + 23, painter.fit(tips[1].get("text", ""), "regular", 10.5, left_x1 - left_x0), "regular", 10.5, SOFT)

    # --- RIGHT COLUMN: 1-Click Build Optimizer Recommendation + Weapon Comparator ---
    ry = body_y
    opt_btn = (right_x1 - 138, ry - 2, right_x1, ry + 24)
    painter.text(right_x0, ry + 11, tr("EN İYİ BUİLD ÖNERİSİ"), "bold", 10.5, SECTION)
    painter.button(opt_btn, tr("Hesaplanıyor…") if opt_busy else tr("En İyi Buildi Bul"), ("run_opt",), primary=True)
    ry += 30
    if opt_result and not opt_result.get("error"):
        gain = float(opt_result.get("gainPct", 0.0))
        pool_n = int(opt_result.get("poolTotal", 0))
        best_res = (opt_result.get("results") or [None])[0]
        box_h = 84 if (best_res and gain > 0.3) else 44
        painter.draw.rounded_rectangle(painter.box(right_x0, ry, right_x1, ry + box_h), painter.px(9),
                                       fill=(28, 52, 46, 220) if gain > 0.3 else (46, 52, 64, 195),
                                       outline=(104, 224, 184, 210) if gain > 0.3 else LINE, width=max(painter.px(1), 1))
        if best_res and gain > 0.3:
            bs = best_res.get("stats") or {}
            head_s = f"+{gain:.1f}% {tr('Hasar Artışı')}  ·  CR {bs.get('cr', 0)}% / CD {bs.get('cd', 0)}%"
            painter.text(right_x0 + 9, ry + 14, painter.fit(head_s, "bold", 11.5, right_x1 - right_x0 - 18), "bold", 11.5, (104, 224, 184, 255))
            swapped = [p for p in (best_res.get("pieces") or []) if p.get("changed")]
            if swapped:
                slot_tr = {"flower": tr("Çiçek"), "plume": tr("Tüy"), "sands": tr("Kum"), "goblet": tr("Kadeh"), "circlet": tr("Taç")}
                s_lines = [f"{slot_tr.get(p['slot'], p['slot'])}: {p.get('mainLabel', '')}" + (f" ({p['owner']})" if p.get("owner") else f" ({tr('Çanta')})") for p in swapped[:4]]
                painter.text(right_x0 + 9, ry + 36, painter.fit(tr("Değiştir") + ": " + " · ".join(s_lines[:2]), "semi", 10.5, right_x1 - right_x0 - 18), "semi", 10.5, TEXT)
                if len(s_lines) > 2:
                    painter.text(right_x0 + 9, ry + 54, painter.fit(" · ".join(s_lines[2:]), "semi", 10.5, right_x1 - right_x0 - 18), "semi", 10.5, TEXT)
                sets_s = ", ".join(best_res.get("sets") or []) or tr("Karma set")
                painter.text(right_x0 + 9, ry + 72, painter.fit(f"{sets_s} · {pool_n} {tr('parça tarandı')}", "regular", 9.8, right_x1 - right_x0 - 18), "regular", 9.8, SOFT)
        else:
            msg_o = f"{tr('Mevcut build havuzdaki en iyisi!')} ({pool_n} {tr('parça')})"
            painter.text(right_x0 + 9, ry + 22, painter.fit(msg_o, "semi", 11, right_x1 - right_x0 - 18), "semi", 11, GOLD)
        ry += box_h + 10
    elif opt_result and opt_result.get("error"):
        painter.text(right_x0, ry + 10, painter.fit(opt_result["error"], "regular", 10.5, right_x1 - right_x0), "regular", 10.5, (240, 138, 134, 255))
        ry += 24
    else:
        painter.text(right_x0, ry + 10, painter.fit(tr("Elindeki tüm parçalardan (Enka + Çanta) en yüksek hasarı bulur."), "regular", 10.5, right_x1 - right_x0), "regular", 10.5, SOFT)
        ry += 24

    painter.draw.line((*painter.at(right_x0, ry), *painter.at(right_x1, ry)), fill=LINE, width=max(painter.px(1), 1))
    ry += 10
    painter.text(right_x0, ry + 6, tr("HANGİ SİLAH DAHA İYİ?") + f" ({ch.get('scaling', 'ATK')})", "bold", 10.5, SECTION)
    ry += 20
    max_weps = 4 if (opt_result and float(opt_result.get("gainPct", 0.0)) > 0.3) else 5
    for w in (ch.get("weaponCompare") or [])[:max_weps]:
        rh = 25
        is_eq = bool(w.get("equipped"))
        if is_eq:
            painter.draw.rounded_rectangle(painter.box(right_x0, ry, right_x1, ry + rh), painter.px(7), fill=(68, 60, 42, 220), outline=GOLD, width=max(painter.px(1), 1))
        w_lbl = f"{w.get('name', '')} R{w.get('refinement', 1)}"
        painter.text(right_x0 + 8, ry + rh / 2, painter.fit(w_lbl, "semi" if is_eq else "regular", 11.5, right_x1 - right_x0 - 82), "semi" if is_eq else "regular", 11.5, GOLD if is_eq else TEXT)
        dv = float(w.get("deltaPct", 0.0))
        if is_eq:
            dtxt, dcol = tr("Takılı"), GOLD
        elif dv > 0.05:
            dtxt, dcol = f"+{dv:.1f}%", (104, 224, 184, 255)
        elif dv < -0.05:
            dtxt, dcol = f"{dv:.1f}%", (240, 138, 134, 255)
        else:
            dtxt, dcol = "0.0%", SOFT
        painter.text(right_x1 - 8, ry + rh / 2, dtxt, "bold", 11.5, dcol, "rm")
        ry += rh + 3

    ry += 8
    painter.draw.line((*painter.at(right_x0, ry), *painter.at(right_x1, ry)), fill=LINE, width=max(painter.px(1), 1))
    ry += 8
    painter.text(right_x0, ry + 6, tr("MAIN STAT KIYASLAYICI"), "bold", 10.5, SECTION)
    ry += 18
    swaps = ch.get("mainSwaps") or {}
    for slot_key, slot_lbl in (("sands", "Sands"), ("goblet", "Goblet"), ("circlet", "Circlet")):
        rows = swaps.get(slot_key) or []
        if not rows or ry + 20 > height - pad:
            continue
        painter.text(right_x0, ry + 8, slot_lbl, "semi", 11, GOLD)
        parts = []
        for r in rows[:3]:
            tag = tr("Takılı") if r["equipped"] else f"{r['deltaPct']:+.1f}%"
            parts.append(f"{r['label']} ({tag})")
        summary = "   ".join(parts)
        painter.text(right_x0 + 54, ry + 8, painter.fit(summary, "regular", 10.5, right_x1 - right_x0 - 54), "regular", 10.5, TEXT)
        ry += 22

    if ak and ak.get("name") and ry + 16 <= height - pad:
        ry += 4
        lb = f"Akasha: {ak['name']}" + (f" ({ak['variant']})" if ak.get("variant") else "") + f" · #{ak['rank']:,}/{ak['outOf']:,}"
        painter.text(right_x0, min(ry + 8, height - pad - 8), painter.fit(lb, "regular", 10.5, right_x1 - right_x0), "regular", 10.5, SOFT)

    return painter.done()
