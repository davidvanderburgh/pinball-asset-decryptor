"""Apron cards (PAD-2656): the two cards beside the flippers, at the size the machine's card holders take.

The left card carries the rules, the right one the price or free play line and the scores to beat.  Each card is drawn
once, as a picture (:func:`draw`), and that picture is both the preview and what :func:`to_pdf` prints, so what does not
fit on the one does not fit on the other either.  The cards are kept in the project's :data:`~.checksums.APRON_DIR`
folder: ``cards.json`` and a copy of each background, so moving the picture they came from cannot break a card.

The window is ``webui/shellx_apron.py``; a mod pack carries the cards through :func:`pack` and :func:`unpack`.
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import re
import tempfile
from collections import namedtuple

from .checksums import APRON_DIR

CARDS_FILE = "cards.json"
MM = 72 / 25.4                          # points in a millimeter
DPI = 600
BLEED = 1.5                             # mm of background printed past the cut line
SAFE = 3.0                              # mm kept clear inside it
MIN_SIDE, MAX_SIDE = 40.0, 250.0        # what can be typed, mm
MIN_PT, USUAL_PT, MAX_PT = 5.5, 9.0, 13.0
SIDES = ("left", "right")
PAPERS = {"letter": (215.9, 279.4), "a4": (210.0, 297.0)}

CardSize = namedtuple("CardSize", "w h source url")

_LIST = "https://www.pinballrebel.com/pinball/cards/Card_sizes.htm"
#: One row per maker: the card's width and height in mm, and where the number came from.  A maker with no row has no
#: size anyone published or we measured: its cards are made at a size the user types.
SIZES = {
    "stern": CardSize(139.7, 76.2, "measured between the cut marks of Stern's own card files for Rush (755-51T2) and "
                      "The Mandalorian (755-51S6)",
                      "https://www.pinballrebel.com/pinball/cards/Stern/Stern_Rush_755-51T2-XX.pdf"),
    "williams": CardSize(152.0, 82.0, "published reproduction card size for Williams and Bally WPC games", _LIST),
    "data_east": CardSize(140.0, 76.0, "published reproduction card size for Data East games", _LIST),
    "sega": CardSize(138.0, 75.0, "published reproduction card size for Sega games", _LIST),
    "capcom": CardSize(143.0, 83.0, "published reproduction card size for Capcom games", _LIST),
}


class CardError(Exception):
    """Why the cards could not be made, in words for the user."""


def offered(mfr):
    """Every maker: the window needs only a project."""
    return mfr is not None


def size_for(key):
    return SIZES.get(key)


# ---------------------------------------------------------------- what is kept
_BACK_FILE = re.compile(r"background-[0-9a-f]{12}\.jpg")
_HEX = re.compile(r"#[0-9a-fA-F]{6}")
PRICES = ("free", "price", "none")
DETAILS = ("short", "full")


def _text(v, most, lines=False):
    v = "" if v is None or isinstance(v, (dict, list)) else str(v)
    v = "".join(c for c in v.replace("\r\n", "\n").replace("\r", "\n") if c == "\n" or c >= " ")
    return v[:most] if lines else " ".join(v.split())[:most]


def _number(v, low, high, default):
    try:
        v = float(v)
    except (TypeError, ValueError):
        return default
    return min(high, max(low, v)) if v == v else default


def _dict(v):
    return v if isinstance(v, dict) else {}


def _list(v):
    return v if isinstance(v, list) else []


def _back(v):
    v = _dict(v)
    file = v.get("file")
    color = v.get("color")
    return {"file": file if isinstance(file, str) and _BACK_FILE.fullmatch(file) else "",
            "shift": round(_number(v.get("shift"), 0, 100, 50)), "dark": round(_number(v.get("dark"), 0, 80, 55)),
            "color": color.lower() if isinstance(color, str) and _HEX.fullmatch(color) else "#ffffff"}


def _ink(v):
    return v.lower() if isinstance(v, str) and _HEX.fullmatch(v) else ""


def clean(data):
    """*data* with every field there and of its kind, whatever a file or a pack held."""
    data = _dict(data)
    left, right, size = _dict(data.get("left")), _dict(data.get("right")), data.get("size")
    if isinstance(size, (list, tuple)) and len(size) == 2:
        size = [round(_number(v, MIN_SIDE, MAX_SIDE, 0), 2) for v in size]
    else:
        size = None
    scores = [{"name": _text(s.get("name"), 80), "score": _text(s.get("score"), 40)}
              for s in map(_dict, _list(right.get("scores"))[:20])]
    return {
        "size": size if size and all(size) else None,
        "unit": "in" if data.get("unit") == "in" else "mm",
        "paper": data.get("paper") if data.get("paper") in tuple(PAPERS) else "letter",
        "same": data.get("same") is not False,
        "left": {"title": _text(left.get("title"), 120),
                 "detail": left.get("detail") if left.get("detail") in DETAILS else "short",
                 "off": [str(s)[:200] for s in _list(left.get("off"))[:500] if isinstance(s, str)],
                 "before": _text(left.get("before"), 4000, True), "after": _text(left.get("after"), 4000, True),
                 "back": _back(left.get("back")), "ink": _ink(left.get("ink"))},
        "right": {"title": _text(right.get("title"), 120),
                  "price": right.get("price") if right.get("price") in PRICES else "free",
                  "price_text": _text(right.get("price_text"), 200),
                  "scores_title": _text(right.get("scores_title", "Scores to beat"), 80),
                  "scores": scores, "lines": _text(right.get("lines"), 4000, True),
                  "back": _back(right.get("back")), "ink": _ink(right.get("ink"))}}


def folder(project):
    return os.path.join(project, APRON_DIR)


def exists(project):
    return bool(project) and os.path.isfile(os.path.join(folder(project), CARDS_FILE))


def load(project):
    try:
        with open(os.path.join(folder(project), CARDS_FILE), "r", encoding="utf-8") as f:
            return clean(json.load(f))
    except (OSError, ValueError, RecursionError):
        return clean({})


def _write(path, data):
    fd, tmp = tempfile.mkstemp(prefix=".apron-", dir=os.path.dirname(path))
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise


def save(project, data):
    """Keep the cards, and drop the backgrounds none of them uses any more."""
    data = clean(data)
    os.makedirs(folder(project), exist_ok=True)
    _write(os.path.join(folder(project), CARDS_FILE),
           json.dumps(data, indent=1, ensure_ascii=False).encode("utf-8"))
    used = {data[s]["back"]["file"] for s in SIDES}
    for name in os.listdir(folder(project)):
        if _BACK_FILE.fullmatch(name) and name not in used:
            try:
                os.remove(os.path.join(folder(project), name))
            except OSError:
                pass
    return data


def _as_jpeg(im):
    """A picture as the project keeps it: no larger than a card prints, see-through parts white."""
    from PIL import Image
    im.load()
    if "A" in im.getbands() or "transparency" in im.info:
        im = im.convert("RGBA")
        flat = Image.new("RGB", im.size, "white")
        flat.paste(im, mask=im.getchannel("A"))
        im = flat
    im = im.convert("RGB")
    im.thumbnail((4000, 4000), Image.LANCZOS)
    out = io.BytesIO()
    im.save(out, "JPEG", quality=95, subsampling=0)
    return out.getvalue()


def keep_background(project, path):
    """Copy the picture *path* into the project for a card; the name :func:`clean` takes as a background's file."""
    from .image import open_picture
    try:
        with open_picture(path) as im:
            data = _as_jpeg(im)
    except Exception as e:                              # noqa: BLE001 - Pillow raises many kinds
        raise CardError("This picture could not be read: %s" % e) from e
    return _keep(project, data)


def _keep(project, data):
    name = "background-%s.jpg" % hashlib.sha256(data).hexdigest()[:12]
    os.makedirs(folder(project), exist_ok=True)
    path = os.path.join(folder(project), name)
    if not os.path.isfile(path):
        _write(path, data)
    return name


# --------------------------------------------------------------- what they say
Block = namedtuple("Block", "kind runs scale label")    # kind: title, text, price, head, score; runs: [(text, bold)]


def _own(text):
    """The user's own lines, a "Name: words" line with its name in bold as on a factory card."""
    out = []
    for line in text.split("\n"):
        line = " ".join(line.split())
        if not line:
            continue
        name, colon, rest = line.partition(": ")
        runs = [(name + ": ", True), (rest, False)] if colon and rest and len(name) <= 40 else [(line, False)]
        out.append(Block("text", runs, 1.0, line))
    return out


def blocks(data, side, rules=None):
    """The card's lines, top to bottom.  *rules*: ``{"title", "rows": [{"slug", "name", "start", "stages"}]}``, the
    project's custom modes as the rules sheet words them."""
    c, rules = data[side], rules or {}
    title = c["title"] or rules.get("title" if side == "left" else "game") or ""
    out = [Block("title", [(title, True)], 1.55, title)] if title else []
    if side == "left":
        out += _own(c["before"])
        off = set(c["off"])
        for r in rules.get("rows") or ():
            if r["slug"] in off:
                continue
            words = [r.get("start") or ""] + (list(r.get("stages") or ()) if c["detail"] == "full" else [])
            words = " ".join(w if w[-1] in ".!?" else w + "." for w in (" ".join(w.split()) for w in words) if w)
            out.append(Block("text", [(r["name"] + (": " if words else ""), True)] + ([(words, False)] if words else []),
                             1.0, r["name"]))
        return out + _own(c["after"])
    price = "" if c["price"] == "none" else c["price_text"] or ("Free play" if c["price"] == "free" else "")
    if price:
        out.append(Block("price", [(price, True)], 1.4, price))
    scores = [s for s in c["scores"] if s["name"] or s["score"]]
    if scores and c["scores_title"]:
        out.append(Block("head", [(c["scores_title"], True)], 1.1, c["scores_title"]))
    out += [Block("score", [(s["name"], False), (s["score"], True)], 1.0, s["name"] or s["score"]) for s in scores]
    return out + _own(c["lines"])


# -------------------------------------------------------------------- the type
_REF = 200                              # px the words are measured at
_LINE, _BASE = 1.25, 0.98               # a line's height and its baseline, in type sizes
_OUTLINE = 0.055


class _Faces:
    """The app's own face, and for a word with letters it lacks the system's face that lacks the fewest."""

    def __init__(self):
        self._at, self._pick, self._width = {}, {}, {}

    def pick(self, word, bold):
        from PIL import ImageFont

        from . import video_paint
        key = (word, bold)
        if key not in self._pick:
            f = video_paint.font(40, word)
            path = getattr(f, "path", None)
            if path == video_paint_face() and not bold:
                light = path.replace("-600-", "-500-")
                try:
                    ImageFont.truetype(light, 40)
                    path = light
                except OSError:
                    pass
            self._pick[key] = (path, video_paint.missing(f, word))
        return self._pick[key]

    def font(self, path, px):
        from PIL import ImageFont
        key = (path, px)
        if key not in self._at:
            try:
                self._at[key] = ImageFont.truetype(path, px) if path else ImageFont.load_default(px)
            except OSError:
                self._at[key] = ImageFont.load_default(px)
        return self._at[key]

    def width(self, text, path):
        """In type sizes."""
        key = (text, path)
        if key not in self._width:
            self._width[key] = self.font(path, _REF).getlength(text) / _REF * 1.004     # hinting at the drawn size
        return self._width[key]


def video_paint_face():
    from .video_mode.fonts import STAND_IN_FACE
    return STAND_IN_FACE


class _Setter:
    """Breaks blocks into lines at any size, the words measured once."""

    def __init__(self, blocks_):
        self.faces, self.lost = _Faces(), set()
        self.blocks = [(b, [self._words(text, bold) for text, bold in b.runs]) for b in blocks_]

    def _words(self, text, bold):
        out = []
        for w in text.split():
            path, lost = self.faces.pick(w, bold)
            if lost:
                self.lost.add(w)
            out.append((w, path, self.faces.width(w, path)))
        return out

    def _space(self, path):
        return self.faces.width("\u00a0", path)

    def _wrap(self, words, room):
        """*words* in lines no wider than *room* (type sizes): ``[([(x, text, path)], width)]``; a word wider than the
        room is cut."""
        lines, line, x = [], [], 0.0
        for w, path, width in words:
            gap = self._space(path) if line else 0.0
            if line and x + gap + width > room:
                lines.append((line, x))
                line, x, gap = [], 0.0, 0.0
            while width > room and len(w) > 1:
                n = len(w) - 1
                while n > 1 and self.faces.width(w[:n], path) > room:
                    n -= 1
                lines.append(([(0.0, w[:n], path)], self.faces.width(w[:n], path)))
                w = w[n:]
                width = self.faces.width(w, path)
            line.append((x + gap, w, path))
            x += gap + width
        return lines + ([(line, x)] if line else [])

    def set(self, block, runs, pt, room, centre):
        """A block at body size *pt* in *room* points: ``(height, [(x, y of the baseline, size, text, path)])``."""
        size, out, y = pt * block.scale, [], 0.0
        wide = room / size
        if block.kind == "score":
            # the score at the right edge, the name in what is left of the line
            right = self._wrap(runs[1], wide * 0.6)
            taken = max((w for _l, w in right), default=0.0)
            name = self._wrap(runs[0], wide - taken - (0.8 if taken else 0))
            for i in range(max(len(right), len(name))):
                for x, text, path in name[i][0] if i < len(name) else ():
                    out.append((x * size, (i * _LINE + _BASE) * size, size, text, path))
                for x, text, path in right[i][0] if i < len(right) else ():
                    out.append(((wide - right[i][1] + x) * size, (i * _LINE + _BASE) * size, size, text, path))
            return max(len(right), len(name)) * _LINE * size, out
        for line, width in self._wrap([w for run in runs for w in run], wide):
            left = (wide - width) / 2 if centre else 0.0
            out += [((left + x) * size, y + _BASE * size, size, text, path) for x, text, path in line]
            y += _LINE * size
        return y, out


Layout = namedtuple("Layout", "pt left_out lost items")  # items: [(x, y, size, text, path)] in points in the safe area


def _flow(setter, some, pt, w, h, cols, centre):
    """The blocks *some* in *cols* columns at *pt*, or None when they do not fit."""
    gap, gutter, y, items = pt * 0.32, pt * 1.4, 0.0, []
    if some and some[0][0].kind == "title":
        y, items = setter.set(*some[0], pt, w, centre)
        y += gap * 1.3
        some = some[1:]
        if y - gap * 1.3 > h:
            return None
    top, col, room = y, 0, (w - gutter * (cols - 1)) / cols
    if centre and any(b.kind == "score" for b, _r in some):
        room = min(w, max(w * 0.62, 26 * pt))           # names and scores close enough to read across
    inset = (w - room) / 2 if centre else 0.0
    for b, runs in some:
        wide = w if centre and b.kind != "score" else room
        tall, lines = setter.set(b, runs, pt, wide, centre)
        extra = gap * 1.6 if b.kind in ("price", "head") and y > top else 0
        if y + extra + tall > h and col + 1 < cols and y > top:
            col, y, extra = col + 1, top, 0
        if y + extra + tall > h:
            return None
        dx = (inset if b.kind == "score" else 0.0) if centre else col * (room + gutter)
        items += [(x + dx, y + extra + ly, size, text, path) for x, ly, size, text, path in lines]
        y += extra + tall + gap
    if centre and not col:                              # the short card stands in the middle
        down = max(0.0, (h - (y - gap)) / 2)
        items = [(x, ly + down, *rest) for x, ly, *rest in items]
    return items


def _largest(setter, some, w, h, cols, centre):
    """The largest type everything fits at: ``(pt, items)``, or None at the smallest."""
    steps = [MIN_PT + 0.25 * i for i in range(int((MAX_PT - MIN_PT) / 0.25) + 1)]
    low, high, best = 0, len(steps) - 1, None
    while low <= high:
        mid = (low + high) // 2
        items = _flow(setter, some, steps[mid], w, h, cols, centre)
        if items is None:
            high = mid - 1
        else:
            best, low = (steps[mid], items), mid + 1
    return best


def layout(blocks_, size, side):
    """Fit the lines in the card's safe area: the largest type everything fits at, down to :data:`MIN_PT`.  Lines that
    do not fit even then are left out whole, the last ones first, and named."""
    # the outline of the largest letter stands inside the area too
    edge = SAFE * MM + MAX_PT * 1.55 * _OUTLINE
    w, h = size[0] * MM - 2 * edge, size[1] * MM - 2 * edge
    setter, centre = _Setter(blocks_), side == "right"
    some, out = list(setter.blocks), []
    while some:
        one = _largest(setter, some, w, h, 1, centre)
        two = None if centre or len(some) < 4 else _largest(setter, some, w, h, 2, centre)
        best = two if two and (one is None or two[0] > one[0] * 1.1) else one
        if best:
            return Layout(best[0], out[::-1], sorted(setter.lost), best[1])
        out.append(some.pop()[0].label)
    return Layout(MIN_PT if out else MAX_PT, out[::-1], sorted(setter.lost), [])


# ----------------------------------------------------------------- the picture
def _rgb(color):
    return tuple(int(color[i:i + 2], 16) for i in (1, 3, 5))


def _light(rgb):
    return 0.299 * rgb[0] + 0.587 * rgb[1] + 0.114 * rgb[2] > 140


def back_of(data, side):
    return data["left" if data["same"] else side]["back"]


def background(project, back, size, dpi=DPI):
    """The card's background with its bleed, and whether it is a picture."""
    from PIL import Image
    px = tuple(round((v + 2 * BLEED) / 25.4 * dpi) for v in size)
    if back["file"]:
        try:
            with Image.open(os.path.join(folder(project), back["file"])) as im:
                im = im.convert("RGB")
        except (OSError, ValueError):
            im = None
        if im is not None:
            k = max(px[0] / im.width, px[1] / im.height)
            w, h = min(im.width, px[0] / k), min(im.height, px[1] / k)
            x, y = (im.width - w) * back["shift"] / 100, (im.height - h) * back["shift"] / 100
            im = im.resize(px, Image.LANCZOS, box=(x, y, x + w, y + h))
            if back["dark"]:
                keep = 1 - back["dark"] / 100
                im = im.point(lambda v: round(v * keep))
            return im, True
    return Image.new("RGB", px, _rgb(back["color"])), False


def draw(project, data, side, size, rules=None, dpi=DPI):
    """The card as it prints, bleed and all, and its :class:`Layout`."""
    from PIL import Image, ImageDraw
    back = back_of(data, side)
    im, pictured = background(project, back, size, dpi)
    lay = layout(blocks(data, side, rules), size, side)
    ink = data[side]["ink"]
    ink = _rgb(ink) if ink else (255, 255, 255) if pictured or not _light(_rgb(back["color"])) else (17, 17, 17)
    edge = (0, 0, 0) if _light(ink) else (255, 255, 255)
    k = dpi / 72
    # drawn on a sheet of the safe area's own size, so no letter can reach past it
    at = round((BLEED + SAFE) / 25.4 * dpi)
    area = (im.width - 2 * at, im.height - 2 * at)
    fill, line = Image.new("L", area), Image.new("L", area)
    d_fill, d_line, off = ImageDraw.Draw(fill), ImageDraw.Draw(line), MAX_PT * 1.55 * _OUTLINE * k
    faces = _Faces()
    for x, y, pt, text, path in lay.items:
        font, where = faces.font(path, max(1, round(pt * k))), (x * k + off, y * k + off)
        d_fill.text(where, text, 255, font, anchor="ls")
        if pictured:
            d_line.text(where, text, 255, font, anchor="ls", stroke_width=max(1, round(pt * k * _OUTLINE)))
    if pictured:
        im.paste(edge, (at, at), line)
    im.paste(ink, (at, at), fill)
    return im, lay


def preview(im, dpi=DPI, width=900):
    """The card cut out of its bleed, small enough for the window."""
    from PIL import Image
    b = round(BLEED / 25.4 * dpi)
    im = im.crop((b, b, im.width - b, im.height - b))
    return im.resize((width, max(1, round(im.height * width / im.width))), Image.LANCZOS)


# --------------------------------------------------------------------- the PDF
_GAP, _MARK, _PAGE_EDGE, _FOOT = 2.0, 6.0, 6.0, 20.0    # mm


def arrange(size, paper):
    """Where the cards go: ``[(page width, page height, [(side, x, y)])]`` in mm from the page's bottom left, both on
    one page where they fit with their cut marks."""
    pw, ph = PAPERS[paper]
    off = _GAP + _MARK
    cw, ch = size[0] + 2 * off, size[1] + 2 * off
    for across, down, w, h in ((1, 2, pw, ph), (2, 1, ph, pw), (1, 2, ph, pw), (2, 1, pw, ph),
                               (1, 1, pw, ph), (1, 1, ph, pw)):
        if across * cw > w - 2 * _PAGE_EDGE or down * ch > h - 2 * _PAGE_EDGE - _FOOT:
            continue
        x0 = (w - across * cw) / 2 + off
        y0 = _PAGE_EDGE + _FOOT + (h - 2 * _PAGE_EDGE - _FOOT - down * ch) / 2 + off
        if across * down == 1:
            return [(w, h, [(s, x0, y0)]) for s in SIDES]
        return [(w, h, [("left", x0, y0 + (down - 1) * ch), ("right", x0 + (across - 1) * cw, y0)])]
    raise CardError("A card of this size does not fit on %s paper with its cut marks. Pick a smaller size."
                    % ("A4" if paper == "a4" else "Letter"))


def size_words(size):
    def n(v, places):
        return ("%.*f" % (places, v)).rstrip("0").rstrip(".")
    return "%s x %s mm (%s x %s in)" % (n(size[0], 1), n(size[1], 1), n(size[0] / 25.4, 2), n(size[1] / 25.4, 2))


def to_pdf(cards, size, paper, title="Apron cards"):
    """The PDF of *cards*, ``{side: picture with its bleed}``, each at its exact size with cut marks."""
    from . import pdf_sheet
    jpegs = {}
    for side, im in cards.items():
        out = io.BytesIO()
        im.save(out, "JPEG", quality=95, subsampling=0, dpi=(DPI, DPI))
        jpegs[side] = (out.getvalue(), im.width, im.height)
    pages = []
    for w, h, spots in arrange(size, paper):
        pg = pdf_sheet._Page()
        pg.size, pg.images = (w * MM, h * MM), []
        for side, x, y in spots:
            pg.image(jpegs[side], (x - BLEED) * MM, (y - BLEED) * MM, (size[0] + 2 * BLEED) * MM,
                     (size[1] + 2 * BLEED) * MM)
            for ex in (x, x + size[0]):
                for a, b in ((y - _GAP, y - _GAP - _MARK), (y + size[1] + _GAP, y + size[1] + _GAP + _MARK)):
                    pg.line(ex * MM, a * MM, ex * MM, b * MM)
            for ey in (y, y + size[1]):
                for a, b in ((x - _GAP, x - _GAP - _MARK), (x + size[0] + _GAP, x + size[0] + _GAP + _MARK)):
                    pg.line(a * MM, ey * MM, b * MM, ey * MM)
        fx, fy = 14.0, _PAGE_EDGE + 4
        pg.text(fx * MM, (fy + 9) * MM, "Print at 100% (actual size). Each card is " + size_words(size)
                + ". Cut along the marks.", 9)
        for i in range(6):                              # a ruler to check the print with
            pg.line((fx + 10 * i) * MM, fy * MM, (fx + 10 * i) * MM, (fy + (4 if i in (0, 5) else 2.5)) * MM)
        pg.line(fx * MM, fy * MM, (fx + 50) * MM, fy * MM)
        pg.text((fx + 53) * MM, fy * MM, "This line is 50 mm long when the size is right.", 8)
        pages.append(pg)
    return pdf_sheet._document(pages, 0, 0, title, exact=True)


# ---------------------------------------------------------------- the mod pack
PACK_DIR = ".modpack_apron"


def pack(project):
    """The project's cards as a mod pack carries them: ``(record, [(file, member)])``, or ``(None, [])``."""
    if not exists(project):
        return None, []
    data, files = load(project), []
    for name in sorted({data[s]["back"]["file"] for s in SIDES} - {""}):
        path = os.path.join(folder(project), name)
        if os.path.isfile(path):
            files.append((path, "%s/%s" % (PACK_DIR, name)))
    return data, files


def unpack(zf, record, project):
    """Put a pack's cards in *project*, in place of its own; the number of backgrounds that could not be read."""
    data, bad, names = clean(record), 0, {}
    for side in SIDES:
        name = data[side]["back"]["file"]
        if name and name not in names:
            try:
                info = zf.getinfo("%s/%s" % (PACK_DIR, name))
                if info.file_size > 64 << 20:
                    raise ValueError("too large")
                from PIL import Image
                with Image.open(io.BytesIO(zf.read(info))) as im:
                    names[name] = _keep(project, _as_jpeg(im))
            except Exception:                           # noqa: BLE001 - a damaged picture leaves the words
                names[name], bad = "", bad + 1
        data[side]["back"]["file"] = names.get(name, "")
    save(project, data)
    return bad
