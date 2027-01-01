"""The translite (PAD-2713): the art in the backbox, at the size of the machine's glass.

:func:`draw` puts the picture, the logo and the title together at any resolution, bleed and all.  The window's preview
and what :func:`to_pdf` prints are the same drawing, so they cannot differ.  What the user set is kept in the project's
:data:`~.checksums.TRANSLITE_DIR` folder: ``translite.json`` and a copy of the picture and the logo.

The window is ``webui/shellx_translite.py``; a mod pack carries the translite through :func:`pack` and :func:`unpack`.
"""
from __future__ import annotations

import hashlib
import io
import json
import math
import os
import re
import sys
from collections import namedtuple

from .apron_cards import _HEX, MM, _dict, _number, _rgb, _text, _write, size_words
from .checksums import TRANSLITE_DIR

FILE = "translite.json"
DPI = 300                               # what the PDF is drawn at
SHARP = 150                             # dots per inch print shops ask for at the least
SAFE = 10.0                             # mm of the glass the title and the logo keep clear of
MIN_SIDE, MAX_SIDE = 100.0, 800.0       # what can be typed, mm
MIN_OPENING = 20.0                      # the same for a side of the screen opening
BLEED, MAX_BLEED = 6.35, 30.0           # mm of picture past the cut line
MOST_PX = 12000                         # the longest side of a kept picture
MOST_SHARPEN = 10_000_000               # pixels of a picture the sharpener takes: it makes 16 of each
PRINT_MM = 25.4
SCREEN = (14, 14, 17)                   # the opening in the preview

Cabinet = namedtuple("Cabinet", "key makers label w h source url note opening", defaults=(None,))
#: The part of the glass left without art for the screen behind it, in mm from the glass's left and bottom edges.
Opening = namedtuple("Opening", "w h left bottom")


def _in(whole, part=0.0):
    return round((whole + part) * PRINT_MM, 3)


#: Jersey Jack's screen shows through the glass.  Nobody publishes the opening.  Scaled from the seller's photo of The
#: Hobbit's glass (the page below), it is the picture of a 27 in 16:9 screen, centered, 2-3/8 in from the bottom; a photo
#: of The Wizard of Oz's has the same layout.
_JJP_OPENING = Opening(_in(23.53), _in(13.24), _in(1.735), _in(2, 3 / 8))
_STERN = "the size sellers list for these games' translites"
_WIKI = "https://www.pinwiki.com/wiki/index.php/General"
#: The cabinets with a size somebody published: the glass's width and height in mm, and where the number came from.
#: ``makers``: the makers, or maker and era, whose projects start with it.  None of these is the maker's own word
#: except Williams', so the window asks for the glass to be measured.
CABINETS = (
    Cabinet("stern-spike3", ("stern/spike3",), "Stern Spike 3", _in(25, 7 / 8), _in(16.5), _STERN,
            "https://littleshopofgames.com/shop/stern-accessories/"
            "led-backlight-translite-frame-for-stern-spike-2-pinball-machine-art-lcd-game-display-style/", ""),
    Cabinet("stern-spike2", ("stern/spike2",), "Stern Spike 2", _in(25, 7 / 8), _in(16.5), _STERN,
            "https://www.pinballlife.com/led-backlit-translite-frame-for-stern-spike-2-machines-with-lcd-displays-"
            "black-colored-frame-21197.html", ""),
    Cabinet("stern-dmd", ("stern/spike1", "stern/sam", "stern/whitestar"), "Stern Spike 1, SAM and Whitestar",
            _in(25, 7 / 8), _in(19, 1 / 8), _STERN,
            "https://www.pinballlife.com/z_led-back-lit-translite-frame-for-stern-whitestar-sam-spike-1-machines-with-"
            "dot-matrix-displays.html", ""),
    Cabinet("jjp", ("jjp",), "Jersey Jack", _in(27), _in(24.5), "the size listed for The Hobbit's replacement backglass",
            "https://www.pinballlife.com/hobbit-backglass.html",
            "One mirrored backglass was listed at 27.5 in wide.", _JJP_OPENING),
    Cabinet("wpc", ("williams",), "Williams and Bally WPC", _in(27), _in(18, 7 / 8),
            "the glass in the Williams parts catalog", "https://www.planetarypinball.com", ""),
    Cabinet("de-16", (), "Data East, small display (128 x 16)", _in(26), _in(23), "the size listed on PinWiki", _WIKI, ""),
    Cabinet("de-32", (), "Data East and Sega, 128 x 32 display", _in(26), _in(22.5), "the size listed on PinWiki", _WIKI,
            ""),
    Cabinet("sega-64", (), "Sega, large display (192 x 64)", _in(26.5), _in(19.75), "the size listed on PinWiki", _WIKI,
            ""),
)
_BY_KEY = {c.key: c for c in CABINETS}


class TransliteError(Exception):
    """Why the translite could not be made, in words for the user."""


def offered(mfr):
    """Every maker: the window needs only a project."""
    return mfr is not None


def cabinet(key):
    return _BY_KEY.get(key)


def cabinet_for(maker, era=""):
    """The cabinet a project of *maker* (Stern: on *era*) starts with, or None: its size is picked or typed."""
    want = "%s/%s" % (maker, era or "spike2") if maker == "stern" else maker    # parity: dispatch, only Stern has eras
    return next((c for c in CABINETS if want in c.makers), None)


# ---------------------------------------------------------------- what is kept
_PICTURE = re.compile(r"picture-[0-9a-f]{12}\.jpg")
_LOGO = re.compile(r"logo-[0-9a-f]{12}\.png")


def _color(v, default):
    return v.lower() if isinstance(v, str) and _HEX.fullmatch(v) else default


def _file(v, kind):
    return v if isinstance(v, str) and kind.fullmatch(v) else ""


def _opening(v):
    """An opening as it is kept: None is the cabinet's own, False none at all."""
    if v is False:
        return False
    v = _dict(v)
    got = {k: round(_number(v.get(k), low, MAX_SIDE, -1), 3) for k, low in
           (("w", MIN_OPENING), ("h", MIN_OPENING), ("left", 0), ("bottom", 0))}
    return got if min(got.values()) >= 0 else None


def clean(data):
    """*data* with every field there and of its kind, whatever a file or a pack held."""
    data = _dict(data)
    pic, title, logo, size = _dict(data.get("picture")), _dict(data.get("title")), _dict(data.get("logo")), data.get("size")
    if isinstance(size, (list, tuple)) and len(size) == 2:
        size = [round(_number(v, MIN_SIDE, MAX_SIDE, 0), 3) for v in size]
    else:
        size = None

    def pct(d, key, default, low=0, high=100):
        return round(_number(d.get(key), low, high, default))
    words = [" ".join(line.split()) for line in _text(title.get("text"), 200, True).split("\n")]
    return {
        "cabinet": data.get("cabinet") if data.get("cabinet") in _BY_KEY else "",
        "size": size if size and all(size) else None,
        "opening": _opening(data.get("opening")),
        "unit": "mm" if data.get("unit") == "mm" else "in",
        "picture": {"file": _file(pic.get("file"), _PICTURE), "original": _file(pic.get("original"), _PICTURE),
                    "zoom": pct(pic, "zoom", 100, 100, 400), "x": pct(pic, "x", 50), "y": pct(pic, "y", 50),
                    "dark": pct(pic, "dark", 0, 0, 80), "color": _color(pic.get("color"), "#101014")},
        "title": {"text": "\n".join(words[:4]).strip("\n"), "font": _text(title.get("font"), 120),
                  "size": pct(title, "size", 16, 3, 60), "x": pct(title, "x", 50), "y": pct(title, "y", 96),
                  "color": _color(title.get("color"), "#ffffff"), "edge": _color(title.get("edge"), "#000000"),
                  "outline": pct(title, "outline", 6, 0, 15)},
        "logo": {"file": _file(logo.get("file"), _LOGO), "size": pct(logo, "size", 45, 5),
                 "x": pct(logo, "x", 50), "y": pct(logo, "y", 4)},
        "bleed": round(_number(data.get("bleed"), 0, MAX_BLEED, BLEED), 3),
        "marks": data.get("marks") is not False}


def opening(data, cab):
    """The :class:`Opening` of the translite *data* on the cabinet *cab* (or None), or None when it has none."""
    own = data["opening"]
    if own:
        return Opening(**own)
    return cab.opening if cab and own is None else None


def fits(hole, size):
    """Whether the opening *hole* is inside a glass of *size*."""
    return hole.left + hole.w <= size[0] + 0.05 and hole.bottom + hole.h <= size[1] + 0.05


def folder(project):
    return os.path.join(project, TRANSLITE_DIR)


def exists(project):
    return bool(project) and os.path.isfile(os.path.join(folder(project), FILE))


def load(project):
    try:
        with open(os.path.join(folder(project), FILE), "r", encoding="utf-8") as f:
            return clean(json.load(f))
    except (OSError, ValueError, RecursionError):
        return clean({})


def save(project, data):
    """Keep the translite, and drop the pictures it does not use any more."""
    data = clean(data)
    os.makedirs(folder(project), exist_ok=True)
    _write(os.path.join(folder(project), FILE), json.dumps(data, indent=1, ensure_ascii=False).encode("utf-8"))
    used = {data["picture"]["file"], data["picture"]["original"], data["logo"]["file"]}
    for name in os.listdir(folder(project)):
        if (_PICTURE.fullmatch(name) or _LOGO.fullmatch(name)) and name not in used:
            try:
                os.remove(os.path.join(folder(project), name))
            except OSError:
                pass
    return data


def _srgb(im):
    """*im* in the colors a screen shows: a photo saved for print or in a wider color space comes with its own."""
    profile = im.info.get("icc_profile")
    if profile and im.mode in ("RGB", "CMYK"):
        from PIL import ImageCms
        try:
            return ImageCms.profileToProfile(im, ImageCms.ImageCmsProfile(io.BytesIO(profile)),
                                             ImageCms.createProfile("sRGB"), outputMode="RGB")
        except (ImageCms.PyCMSError, OSError, ValueError):
            pass
    return im


def _as_picture(im):
    from PIL import Image
    if "A" in im.getbands() or "transparency" in im.info:
        im = im.convert("RGBA")
        flat = Image.new("RGB", im.size, "black")
        flat.paste(im, mask=im.getchannel("A"))
        im = flat
    im = _srgb(im).convert("RGB")
    im.thumbnail((MOST_PX, MOST_PX), Image.LANCZOS)
    out = io.BytesIO()
    im.save(out, "JPEG", quality=95, subsampling=0)
    return out.getvalue()


def _as_logo(im):
    """A logo keeps its see-through parts, and loses the empty border around it."""
    from PIL import Image
    im = (_srgb(im) if im.mode in ("RGB", "CMYK") else im).convert("RGBA")
    box = im.getchannel("A").getbbox()
    if box is None:
        raise TransliteError("This picture is see-through all over. Pick another one.")
    im = im.crop(box)
    im.thumbnail((MOST_PX // 2, MOST_PX // 2), Image.LANCZOS)
    out = io.BytesIO()
    im.save(out, "PNG")
    return out.getvalue()


def _keep(project, what, data):
    name = "%s-%s.%s" % (what, hashlib.sha256(data).hexdigest()[:12], "png" if what == "logo" else "jpg")
    os.makedirs(folder(project), exist_ok=True)
    path = os.path.join(folder(project), name)
    if not os.path.isfile(path):
        _write(path, data)
    return name


def keep(project, what, path):
    """Copy the picture *path* into the project as its "picture" or "logo"; the name :func:`clean` takes for it."""
    from PIL import ImageOps

    from .image import open_picture
    try:
        with open_picture(path) as im:
            im.load()
            data = (_as_logo if what == "logo" else _as_picture)(ImageOps.exif_transpose(im) or im)
    except TransliteError:
        raise
    except Exception as e:                              # noqa: BLE001 - Pillow raises many kinds
        raise TransliteError("This picture could not be read: %s" % e) from e
    return _keep(project, what, data)


# ------------------------------------------------------------------- the fonts
_FACES = {}


def _font_dirs():
    home = os.path.expanduser("~")
    if sys.platform == "win32":
        return [os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts"),
                os.path.join(os.environ.get("LOCALAPPDATA", home), "Microsoft", "Windows", "Fonts")]
    if sys.platform == "darwin":
        return ["/System/Library/Fonts", "/Library/Fonts", os.path.join(home, "Library", "Fonts")]
    return ["/usr/share/fonts", "/usr/local/share/fonts", os.path.join(home, ".local", "share", "fonts"),
            os.path.join(home, ".fonts")]


def faces():
    """The fonts installed on this PC that can write a title, ``{name: (file, index)}``.  Slow the first time."""
    if not _FACES:
        from PIL import ImageFont
        found = {}
        for top in _font_dirs():
            for root, _dirs, files in os.walk(top):
                for f in sorted(files):
                    if not f.lower().endswith((".ttf", ".otf", ".ttc")):
                        continue
                    path = os.path.join(root, f)
                    for index in range(32 if f.lower().endswith(".ttc") else 1):
                        try:
                            family, style = ImageFont.truetype(path, 20, index=index).getname()
                        except (OSError, ValueError):
                            break
                        name = " ".join(w for w in (family, "" if style in ("Regular", "Normal", "Book", None) else style)
                                        if w)
                        if name and not name.startswith("."):
                            found.setdefault(name, (path, index))
        _FACES.update(found)
    return _FACES


def _font(name, px, text):
    """The font *name* at *px*, and whether it is here; the app's own face, or one with the letters, when it is not."""
    from PIL import ImageFont

    from . import video_paint
    if name:
        at = faces().get(name)
        if at:
            try:
                return ImageFont.truetype(at[0], px, index=at[1]), True
            except OSError:
                pass
    return video_paint.font(px, text), not name


# ----------------------------------------------------------------- the picture
Drawn = namedtuple("Drawn", "dpi logo_dpi need smaller lost font_gone gone covered")


def _open(project, name):
    from PIL import Image
    if not name:
        return None
    try:
        with Image.open(os.path.join(folder(project), name)) as im:
            im.load()
            return im
    except (OSError, ValueError, Image.DecompressionBombError):
        return None


def _title(t, room, height, k):
    """The title's fill and outline as masks no larger than *room* px, and ``(made smaller, letters lost, font gone)``.
    *height*: the glass's, in mm; *k*: px in a mm."""
    from PIL import Image, ImageDraw

    from . import video_paint
    pen = ImageDraw.Draw(Image.new("L", (1, 1)))
    text, px = t["text"], max(4, round(height * t["size"] / 100 * k))
    lines, asked = text.split("\n"), px

    def measure(px):
        """The font, how thick its outline is, where each line's middle and foot go, and the box around it all."""
        font, here = _font(t["font"], px, text)
        stroke, step = round(px * t["outline"] / 100), round(px * 1.1)
        boxes = [pen.textbbox((0, i * step), line, font=font, anchor="ms", stroke_width=stroke)
                 for i, line in enumerate(lines) if line]
        box = [f(b[i] for b in boxes) for i, f in enumerate((min, min, max, max))]
        return font, stroke, step, box, here
    while True:
        font, stroke, step, box, here = measure(px)
        over = max((box[2] - box[0]) / room[0], (box[3] - box[1]) / room[1])
        if over <= 1 or px <= 4:
            break
        px = max(4, min(px - 1, int(px / over)))
    size = tuple(max(1, min(room[i], round(box[i + 2] - box[i]))) for i in (0, 1))
    fill, line = Image.new("L", size), Image.new("L", size)
    for mask, width in ((line, stroke), (fill, 0)):
        for i, words in enumerate(lines):
            if words and (width or mask is fill):
                ImageDraw.Draw(mask).text((-box[0], i * step - box[1]), words, 255, font=font, anchor="ms",
                                          stroke_width=width)
    lost = sorted({c for c in text if not c.isspace() and video_paint.missing(font, c)})
    return fill, line, (px < asked * 0.97, "".join(lost), not here)


def _bands(room, hole, least):
    """The parts of the box *room* above, below, left and right of the box *hole*, at least *least* each way."""
    x0, y0, x1, y1 = room
    found = ((x0, y0, x1, min(y1, hole[1])), (x0, max(y0, hole[3]), x1, y1),
             (x0, y0, min(x1, hole[0]), y1), (max(x0, hole[2]), y0, x1, y1))
    return [b for b in found if b[2] - b[0] >= least and b[3] - b[1] >= least]


def draw(project, data, size, dpi=DPI, bleed=0.0, hole=None):
    """The translite as an RGB picture, with *bleed* mm past each side of the glass, and what there is to say of it as
    a :class:`Drawn`.  The title and the logo keep clear of the :class:`Opening` *hole*; the picture runs across it."""
    from PIL import Image
    pic, logo, title, k = data["picture"], data["logo"], data["title"], dpi / PRINT_MM
    box = tuple(v + 2 * bleed for v in size)
    px = tuple(max(1, round(v * k)) for v in box)
    art, gone, dots = _open(project, pic["file"]), [], None
    if art is not None:
        art = art.convert("RGB")
        mm = max(box[0] / art.width, box[1] / art.height) * pic["zoom"] / 100      # of the glass one of its pixels covers
        dots = PRINT_MM / mm
        w, h = min(art.width, box[0] / mm), min(art.height, box[1] / mm)
        x, y = (art.width - w) * pic["x"] / 100, (art.height - h) * pic["y"] / 100
        im = art.resize(px, Image.LANCZOS, box=(x, y, x + w, y + h))
        if pic["dark"]:
            keep_ = 1 - pic["dark"] / 100
            im = im.point(lambda v: round(v * keep_))
    else:
        im = Image.new("RGB", px, _rgb(pic["color"]))
        if pic["file"]:
            gone.append("picture")
    edge = (bleed + SAFE) * k
    room = tuple(max(1, int(v * k - 2 * SAFE * k)) for v in size)

    bands = [(edge, edge, edge + room[0], edge + room[1])]
    if hole:
        top = size[1] - hole.bottom - hole.h
        shut = tuple((bleed + v) * k for v in (hole.left - SAFE, top - SAFE, hole.left + hole.w + SAFE,
                                               top + hole.h + SAFE))
        bands = _bands(bands[0], shut, SAFE * k)
    covered = not bands and bool(logo["file"] or title["text"])
    spaces = [(int(b[2] - b[0]), int(b[3] - b[1])) for b in bands] or [room]

    def spot(what, at):
        """Where *what* goes: where it was put, or the nearest place clear of the opening."""
        want = [edge + (room[i] - what[i]) * at["xy"[i]] / 100 for i in (0, 1)]
        near = [[min(max(want[i], b[i]), b[i + 2] - what[i]) for i in (0, 1)]
                for b, s in zip(bands, spaces) if what[0] <= s[0] and what[1] <= s[1]]
        return tuple(round(v) for v in min(near, key=lambda p: math.dist(p, want), default=want))
    logo_dots = None
    mark = _open(project, logo["file"])
    if mark is not None:
        mark = mark.convert("RGBa")
        scale = min(room[0] * logo["size"] / 100 / mark.width,
                    max(min(s[0] / mark.width, s[1] / mark.height) for s in spaces))
        logo_dots = dpi / scale
        mark = mark.resize(tuple(max(1, int(v * scale + 1e-6)) for v in mark.size), Image.LANCZOS).convert("RGBA")
        im.paste(mark, spot(mark.size, logo), mark)
    elif logo["file"]:
        gone.append("logo")
    smaller, lost, font_gone = False, "", False
    if title["text"]:
        made = _title(title, room, size[1], k)
        if not any(made[0].width <= s[0] and made[0].height <= s[1] for s in spaces):
            made = max((_title(title, s, size[1], k) for s in spaces), key=lambda m: m[0].height)
        fill, line, (smaller, lost, font_gone) = made
        at = spot(fill.size, title)
        im.paste(_rgb(title["edge"]), at, line)
        im.paste(_rgb(title["color"]), at, fill)
    need = tuple(int(-(-v / PRINT_MM * SHARP * pic["zoom"] / 100 // 1)) for v in box)
    return im, Drawn(dots, logo_dots, need, smaller, lost, font_gone, gone, covered)


def preview(project, data, size, width=1100, hole=None):
    """The glass alone, small enough for the window, cropped as the PDF is, with the opening dark like a screen that is off."""
    from PIL import Image
    bleed = data["bleed"] if data["marks"] else 0.0
    dpi = min(width / size[0], width * 0.8 / size[1]) * PRINT_MM
    im, said = draw(project, data, size, dpi, bleed, hole)
    b = round(bleed / PRINT_MM * dpi)
    im = (im.crop((b, b, im.width - b, im.height - b)) if b else im).convert("RGB")
    if hole:
        k = dpi / PRINT_MM
        top = size[1] - hole.bottom - hole.h
        im.paste(SCREEN, tuple(round(v * k) for v in (hole.left, top, hole.left + hole.w, top + hole.h)))
    return im, said


# ------------------------------------------------------------------ sharpening
def can_sharpen(project, name):
    """Whether the sharpener can make the kept picture *name* larger."""
    im = _open(project, name)
    return im is not None and im.width * im.height <= MOST_SHARPEN and max(im.size) < MOST_PX


def sharpen_job(project, name):
    """The :class:`~.sharpen.Job` that makes the kept picture *name* four times as wide and high, or as large as one is
    kept."""
    from . import sharpen
    im = _open(project, name)
    if im is None:
        raise TransliteError("The picture is no longer in the project.")
    k = min(4.0, MOST_PX / max(im.size))
    return sharpen.Job(project, os.path.join(folder(project), name), "picture", tuple(round(v * k) for v in im.size))


# --------------------------------------------------------------------- the PDF
_GAP, _MARK, _EDGE = 2.0, 8.0, 3.0      # mm between the bleed and a cut mark, a mark, and around it all


def page_size(data, size):
    """The PDF's page in mm."""
    off = data["bleed"] + _GAP + _MARK + _EDGE if data["marks"] else 0.0
    return size[0] + 2 * off, size[1] + 2 * off


def _far(mm):
    return "%s in (%.1f mm)" % (("%.2f" % (mm / PRINT_MM)).rstrip("0").rstrip("."), mm)


def to_pdf(project, data, size, title="Translite", dpi=DPI, hole=None):
    """The PDF's bytes.  With marks the page is the glass, its bleed and the cut marks around them; without, the page is
    the glass and nothing else.  Nothing is printed in the opening *hole*; with marks the picture goes past its edge by
    the bleed too, and a thin magenta line is on the edge to cut along."""
    from . import pdf_sheet
    if data["picture"]["file"] and _open(project, data["picture"]["file"]) is None:
        raise TransliteError("The picture is no longer in the project. Pick it again.")
    bleed = data["bleed"] if data["marks"] else 0.0
    im, _said = draw(project, data, size, dpi, bleed, hole)
    out = io.BytesIO()
    im.save(out, "JPEG", quality=95, subsampling=0, dpi=(dpi, dpi))
    page, (pw, ph), (w, h) = pdf_sheet._Page(), page_size(data, size), size
    page.size = (pw * MM, ph * MM)
    x, y = (pw - w) / 2, (ph - h) / 2
    page.image((out.getvalue(), im.width, im.height), (x - bleed) * MM, (y - bleed) * MM, (w + 2 * bleed) * MM,
               (h + 2 * bleed) * MM)
    page.trim = tuple(v * MM for v in (x, y, x + w, y + h))
    page.bleed = tuple(v * MM for v in (x - bleed, y - bleed, x + w + bleed, y + h + bleed))
    if hole:
        ox, oy, in_ = x + hole.left, y + hole.bottom, min(bleed, hole.w / 4, hole.h / 4)
        page.rect((ox + in_) * MM, (oy + in_) * MM, (hole.w - 2 * in_) * MM, (hole.h - 2 * in_) * MM, 1)
        if data["marks"]:
            page.ops.append("1 0 1 RG 1 w %.4f %.4f %.4f %.4f re S" % tuple(v * MM for v in (ox, oy, hole.w, hole.h)))
    if data["marks"]:
        near, far = bleed + _GAP, bleed + _GAP + _MARK
        for ex in (x, x + w):
            for a, b in ((y - near, y - far), (y + h + near, y + h + far)):
                page.line(ex * MM, a * MM, ex * MM, b * MM)
        for ey in (y, y + h):
            for a, b in ((x - near, x - far), (x + w + near, x + w + far)):
                page.line(a * MM, ey * MM, b * MM, ey * MM)
        if hole:
            page.text((x + 6) * MM, (y - far + 1) * MM, "Cut out the opening for the screen along the magenta line: %s. "
                      "It is %s from the left edge and %s from the bottom edge."
                      % (size_words((hole.w, hole.h)), _far(hole.left), _far(hole.bottom)), 9)
        page.text((x + 6) * MM, (y - far + (5 if hole else 2)) * MM, "Print at 100% (actual size). Cut along the marks to " + size_words(size)
                  + ".", 9)
    return pdf_sheet._document([page], 0, 0, title, exact=True)


# ---------------------------------------------------------------- the mod pack
PACK_DIR = ".modpack_translite"
_MOST_PACKED = 256 << 20


def pack(project):
    """The project's translite as a mod pack carries it: ``(record, [(file, member)])``, or ``(None, [])``."""
    if not exists(project):
        return None, []
    data, files = load(project), []
    data["picture"]["original"] = ""                    # only there to undo the sharpening
    for part in ("picture", "logo"):
        name = data[part]["file"]
        path = os.path.join(folder(project), name)
        if name and os.path.isfile(path):
            files.append((path, "%s/%s" % (PACK_DIR, name)))
    return data, files


def unpack(zf, record, project):
    """Put a pack's translite in *project*, in place of its own; the number of pictures that could not be read."""
    from PIL import Image
    data, bad = clean(record), 0
    data["picture"]["original"] = ""
    for part, kind in (("picture", "JPEG"), ("logo", "PNG")):
        name = data[part]["file"]
        if not name:
            continue
        try:
            info = zf.getinfo("%s/%s" % (PACK_DIR, name))
            if info.file_size > _MOST_PACKED:
                raise ValueError("too large")
            raw = zf.read(info)
            with Image.open(io.BytesIO(raw), formats=[kind]) as im:
                if max(im.size) > MOST_PX:
                    raise ValueError("too large")
                im.load()
            data[part]["file"] = _keep(project, part, raw)
        except Exception:                               # noqa: BLE001 - a damaged picture leaves the rest
            data[part]["file"], bad = "", bad + 1
    save(project, data)
    return bad
