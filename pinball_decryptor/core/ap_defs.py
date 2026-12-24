"""American Pinball's apiav screens: read, draw and change (PAD-2160).

Hot Wheels, Galactic Tank Force and Barry-O's BBQ Challenge draw their screens
with AP's own native player, ``apiav``, from ``<game>/assets/defs/*.json``.
The game's Python only switches containers on and off over a socket; where
everything sits, how big it is and its colors are in those files.

The files are JSON with ``#`` comments and trailing commas.  Each is a list of
``{"Type": {attributes}}`` entries: Container, Rectangle, Text, Image, Video,
Style, Font and others (sounds, transformers) this module leaves alone.
``<game>/assets/ROOT`` lists, in order, the files apiav loads (``JSON
defs/x.json``); a file it does not list is never read (seen on the rig).

Layout, measured on the rig with a calibration screen (apiav 1.7.1, PAD-2160):

* x / y are pixels or "N%" of the parent, from its top-left corner.
* halign / valign win over x / y: left/top 0, center/middle centred,
  right/bottom against the far edge, "N%" puts the near edge at N% of the
  parent.
* width / height are pixels or "N%" of the parent; a Container or Rectangle
  without them fills its parent.
* A border is drawn inside the box.
* A Text's box is its width/height when given (hjustify / vjustify place the
  words in it), else the words' own size; its letters take fillColor when it
  has one, else textColor.  borderWidth outlines the letters, which sit in by its width.
* An Image is its picture's size times ``scale``.

Changes go into the files in place (only the value changed, comments and
spacing kept); the untouched copies go to ``.pad/ap_original`` like the
loading screen's (core/ap_screens.py).
"""

import json
import os
import re
import subprocess

from . import ap_screens as A
from . import staged_originals

SCREEN_MAIN = (1920, 1080)
DRAWN = ("Rectangle", "Text", "Image", "Video")
KINDS = ("Container",) + DRAWN
TEXT_DEFAULT = [255, 255, 255]


class DefsError(Exception):
    pass


# -- commented JSON, with where each value sits ------------------------------------
class JVal:
    __slots__ = ("start", "end", "value")

    def __init__(self, start, end, value):
        self.start, self.end, self.value = start, end, value


class JObj:
    """An object: ``items`` is a list of (key, key_start, JVal); ``start`` is its ``{``."""
    __slots__ = ("start", "end", "items")

    def __init__(self, start):
        self.start, self.end, self.items = start, start, []

    def get(self, key):
        for k, _, v in self.items:
            if k == key:
                return v
        return None

    def plain(self):
        return {k: plain(v) for k, _, v in self.items}


class JArr:
    __slots__ = ("start", "end", "items")

    def __init__(self, start):
        self.start, self.end, self.items = start, start, []


def plain(v):
    if isinstance(v, JObj):
        return v.plain()
    if isinstance(v, JArr):
        return [plain(x) for x in v.items]
    return v.value


class _Parser:
    def __init__(self, text):
        self.t, self.i = text, 0

    def err(self, msg):
        line = self.t.count("\n", 0, self.i) + 1
        raise DefsError("line %d: %s" % (line, msg))

    def ws(self):
        t, n = self.t, len(self.t)
        while self.i < n:
            c = t[self.i]
            if c in " \t\r\n\ufeff":
                self.i += 1
            elif c == "#" or t.startswith("//", self.i):
                j = t.find("\n", self.i)
                self.i = n if j < 0 else j + 1
            else:
                break

    def value(self):
        self.ws()
        if self.i >= len(self.t):
            self.err("the file ends too soon")
        c = self.t[self.i]
        if c == "{":
            o = JObj(self.i)
            self.i += 1
            while True:
                self.ws()
                if self.t.startswith("}", self.i):
                    self.i += 1
                    break
                ks = self.i
                k = self.value()
                if not isinstance(k, JVal) or not isinstance(k.value, str):
                    self.err("a key must be a string")
                self.ws()
                if not self.t.startswith(":", self.i):
                    self.err("':' missing")
                self.i += 1
                o.items.append((k.value, ks, self.value()))
                self.ws()
                if self.t.startswith(",", self.i):
                    self.i += 1
                elif not self.t.startswith("}", self.i):
                    self.err("',' or '}' missing")
            o.end = self.i
            return o
        if c == "[":
            a = JArr(self.i)
            self.i += 1
            while True:
                self.ws()
                if self.t.startswith("]", self.i):
                    self.i += 1
                    break
                a.items.append(self.value())
                self.ws()
                if self.t.startswith(",", self.i):
                    self.i += 1
                elif not self.t.startswith("]", self.i):
                    self.err("',' or ']' missing")
            a.end = self.i
            return a
        s = self.i
        if c == '"':
            j = s + 1
            while j < len(self.t) and self.t[j] != '"':
                j += 2 if self.t[j] == "\\" else 1
            if j >= len(self.t):
                self.err("a string is not closed")
            self.i = j + 1
            try:
                return JVal(s, self.i, json.loads(self.t[s:self.i]))
            except ValueError:
                self.err("a string can't be read")
        m = re.compile(r"-?\d+(\.\d+)?([eE][-+]?\d+)?|true|false|null").match(self.t, s)
        if not m:
            self.err("unexpected %r" % c)
        self.i = m.end()
        return JVal(s, self.i, json.loads(m.group(0)))


def parse(text):
    p = _Parser(text)
    v = p.value()
    p.ws()
    if p.i != len(text):
        p.err("more after the end")
    return v


class DefsFile:
    def __init__(self, path, rel):
        self.path, self.rel = path, rel
        with open(path, "rb") as f:
            self.text = f.read().decode("utf-8", errors="surrogateescape")
        self.parse()

    def parse(self):
        self.error = ""
        try:
            self.root = parse(self.text)
        except DefsError as e:
            self.root, self.error = None, str(e)

    def entries(self):
        """(type, JObj) for each entry of a list file."""
        if not isinstance(self.root, JArr):
            return []
        out = []
        for e in self.root.items:
            if isinstance(e, JObj) and len(e.items) == 1 and isinstance(e.items[0][2], JObj):
                out.append((e.items[0][0], e.items[0][2]))
        return out

    # -- in-place edits (offsets are into self.text; each edit re-parses) --------
    def set(self, obj, key, value):
        v = obj.get(key)
        text = json.dumps(value)
        if v is not None:
            self.text = self.text[:v.start] + text + self.text[v.end:]
        else:
            # after the last value, so new keys read in the order they were added
            if obj.items:
                at, add = obj.items[-1][2].end, ', "%s": %s' % (key, text)
            else:
                at, add = obj.start + 1, '"%s": %s' % (key, text)
            self.text = self.text[:at] + add + self.text[at:]
        self.parse()

    def remove(self, obj, key):
        for n, (k, ks, v) in enumerate(obj.items):
            if k != key:
                continue
            a, b = ks, v.end
            rest = self.text[b:]
            m = re.match(r"\s*,[ \t]*", rest)
            if m:
                b += m.end()
            elif n:
                # the last key: take the comma before it instead
                pe = obj.items[n - 1][2].end
                a = pe
            self.text = self.text[:a] + self.text[b:]
            self.parse()
            return True
        return False

    def save(self, assets):
        A.keep_original(assets, self.rel)
        with open(self.path, "wb") as f:
            f.write(self.text.encode("utf-8", errors="surrogateescape"))


# -- values -------------------------------------------------------------------------
def colour(v, default=None):
    """[r, g, b, a] from "RRGGBB", "#RRGGBB(AA)" or a list; *default* when unreadable."""
    if isinstance(v, str):
        s = v.strip().lstrip("#")
        if re.fullmatch(r"[0-9a-fA-F]{6}([0-9a-fA-F]{2})?", s):
            c = [int(s[i:i + 2], 16) for i in range(0, len(s), 2)]
            return c + [255] * (4 - len(c))
        return default
    if isinstance(v, list) and len(v) in (3, 4) and all(isinstance(x, (int, float)) for x in v):
        c = [max(0, min(255, int(x))) for x in v]
        return c + [255] * (4 - len(c))
    return default


def colour_out(old, hex_rgb):
    """*hex_rgb* ("#rrggbb") written the way *old* was (list, "#RRGGBB" or "RRGGBB"),
    keeping its transparency."""
    s = hex_rgb.strip().lstrip("#")
    if not re.fullmatch(r"[0-9a-fA-F]{6}", s):
        raise DefsError("not a color: %s" % hex_rgb)
    rgb = [int(s[i:i + 2], 16) for i in (0, 2, 4)]
    if isinstance(old, list):
        return rgb + ([old[3]] if len(old) == 4 else [])
    alpha = ""
    if isinstance(old, str) and len(old.strip().lstrip("#")) == 8:
        alpha = old.strip()[-2:]
    pre = "#" if isinstance(old, str) and old.strip().startswith("#") else ""
    if old is None:
        pre = "#"
    return pre + s.upper() + alpha


def _num(v):
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v)
    if isinstance(v, str):
        try:
            return float(v.strip())
        except ValueError:
            return None
    return None


def length(v, whole):
    """Pixels from an int or "N%" of *whole*; None when absent or unreadable."""
    if isinstance(v, str) and v.strip().endswith("%"):
        n = _num(v.strip()[:-1])
        return None if n is None else n * whole / 100.0
    return _num(v)


def _line(f, ln):
    """(shift, width) of one line as SDL_ttf lays it out: ink left of the first letter's
    start pushes the line right, and the line is as wide as its ink when that's wider."""
    if not ln:
        return 0, 0
    l, _t, r, _b = f.getbbox(ln, anchor="la")
    off = max(0, -l)
    return off, max(f.getlength(ln), r) + off


def place(align, pos, whole, size):
    """The near edge inside a parent *whole* long, for a box *size* long."""
    if isinstance(align, str):
        a = align.strip().lower()
        if a in ("left", "top"):
            return 0.0
        if a in ("center", "centre", "middle"):
            return (whole - size) // 2
        if a in ("right", "bottom"):
            return whole - size
        n = length(a, whole)
        if n is not None and a.endswith("%"):
            return n
    n = length(pos, whole)
    return 0.0 if n is None else n


# -- the screens --------------------------------------------------------------------
class Node:
    """One Container / Rectangle / Text / Image / Video."""

    def __init__(self, kind, fid, parent, df, obj, order):
        self.kind, self.id, self.parent, self.file, self.obj, self.order = kind, fid, parent, df, obj, order
        self.children = []
        self.box = None             # [x, y, w, h] on the screen, after layout
        self.scale = 1.0

    @property
    def own(self):
        return self.obj.plain()


class DefsProject:
    """The apiav screens of one extracted AP card (Hot Wheels, Tank, BBQ)."""

    def __init__(self, assets, game=None):
        self.assets = assets
        self.game = game or A.find_game(assets)
        self.defs = os.path.join(self.game, "assets", "defs") if self.game else ""
        if not self.defs or not os.path.isdir(self.defs):
            raise DefsError("no assets/defs folder in this project folder")
        self.media = os.path.join(self.game, "assets", "screen")
        self._img_cache = {}
        self.load()

    def rel(self, path):
        return os.path.relpath(path, self.assets).replace("\\", "/")

    def root_list(self):
        """The defs files apiav loads, in its order: ``assets/ROOT``'s JSON lines (every
        file under defs/, sorted, when there is no ROOT)."""
        root = os.path.join(self.game, "assets", "ROOT")
        out = []
        if os.path.isfile(root):
            with open(root, "r", encoding="utf-8", errors="replace") as f:
                for ln in f:
                    m = re.match(r"^\s*JSON\s+(\S+)", ln)
                    if m:
                        p = os.path.normpath(os.path.join(self.game, "assets", m.group(1)))
                        if os.path.isfile(p) and p not in out:
                            out.append(p)
            return out
        for d, _, fs in os.walk(self.defs):
            out += [os.path.join(d, f) for f in fs if f.lower().endswith(".json")]
        return sorted(out)

    original = False            # PAD-2298: True for the unedited side of the wipe

    def as_original(self):
        """This project as it came off the card.  Only ever drawn, never saved."""
        self.original = True
        for df in self.files:
            text = A.original_text(self.assets, df.rel)
            if text is not None and text != df.text:
                df.text = text
                df.parse()
        self._img_cache = {}
        self.build()
        return self

    def _file(self, rel):
        """The picture, font or video file *rel* names."""
        p = os.path.join(self.media, *rel.split("/"))
        return staged_originals.pristine_path(self.assets, p) if self.original else p

    def load(self):
        self.files = [DefsFile(p, self.rel(p)) for p in self.root_list()]
        self.build()

    def build(self):
        self.screens = {"main": SCREEN_MAIN}
        self.styles, self.fonts, self.nodes, self.by_id = {}, {}, [], {}
        self.roots = []
        order = 0
        for df in self.files:
            if isinstance(df.root, JObj):
                sc = df.root.get("SCREENS")
                for it in (sc.items if isinstance(sc, JArr) else []):
                    for name, spec in plain(it).items() if isinstance(it, JObj) else []:
                        w, h = _num(spec.get("width")), _num(spec.get("height"))
                        if w and h:
                            self.screens[name] = (int(w), int(h))
                continue
            cur = None
            for idx, (kind, obj) in enumerate(df.entries()):
                a = obj.plain()
                rid = a.get("id") if isinstance(a.get("id"), str) else ""
                if kind == "Style" and rid:
                    self.styles[rid] = a
                    continue
                if kind == "Font" and rid:
                    self.fonts[rid] = a
                    continue
                if kind not in KINDS:
                    continue
                pname = a.get("container") if isinstance(a.get("container"), str) else None
                if pname is not None:
                    parent = self.by_id.get(pname)
                    screen = pname if parent is None and pname in self.screens else None
                else:
                    parent = cur if (kind != "Container" or rid.startswith(".")) else None
                    screen = None
                base = pname if pname is not None else (cur.id if cur else "")
                fid = (base + rid) if rid.startswith(".") else rid
                order += 1
                n = Node(kind, fid, parent, df, obj, order)
                n.idx = idx
                n.screen = screen or (parent.screen if parent else "main")
                if parent is not None:
                    parent.children.append(n)
                else:
                    self.roots.append(n)
                self.nodes.append(n)
                if fid:
                    self.by_id.setdefault(fid, n)
                if kind == "Container":
                    cur = n

    # -- attributes -------------------------------------------------------------
    def attrs(self, n):
        """The node's attributes over its style's (styles can chain)."""
        out, seen, a = {}, set(), n.own
        chain = [a]
        s = a.get("style")
        while isinstance(s, str) and s in self.styles and s not in seen:
            seen.add(s)
            chain.append(self.styles[s])
            s = self.styles[s].get("style")
        for c in reversed(chain):
            out.update({k: v for k, v in c.items() if k != "id"})
        return out

    def from_style(self, n, key):
        return key not in n.own and key in self.attrs(n)

    # -- pages ------------------------------------------------------------------
    def pages(self):
        """Every container that draws something of its own, per file in ROOT order:
        [{"file", "ids": [...]}]."""
        out = []
        for df in self.files:
            ids = [n.id for n in self.nodes if n.file is df and n.kind == "Container" and n.id
                   and any(c.kind in DRAWN for c in n.children)]
            if ids:
                out.append({"file": df.rel, "ids": ids})
        return out

    def broken(self):
        return [(df.rel, df.error) for df in self.files if df.error]

    # -- layout -----------------------------------------------------------------
    def natural(self, n, a):
        """The node's own size when it gives none: a picture's, the words'."""
        if n.kind == "Image":
            im = self.picture(a)
            if im is not None:
                s = _num(a.get("scale")) or 1.0
                return im.size[0] * s, im.size[1] * s
            return None
        if n.kind == "Text":
            f = self.font(a)
            text = self.words(a)
            if not text:
                return 0, 0
            asc, desc = f.getmetrics()
            bw = 2 * int(_num(a.get("borderWidth")) or 0)
            w = max(_line(f, ln)[1] for ln in text.split("\n"))
            return w + bw, (asc + desc) * len(text.split("\n")) + bw
        if n.kind == "Video":
            im = self.frame(a)
            return im.size if im is not None else None
        return None

    def layout(self, n, px, py, pw, ph):
        a = self.attrs(n)
        w, h = length(a.get("width"), pw), length(a.get("height"), ph)
        if w is None or h is None:
            nat = self.natural(n, a) or (pw, ph)
            w = nat[0] if w is None else w
            h = nat[1] if h is None else h
        x = place(a.get("halign"), a.get("x"), pw, w)
        y = place(a.get("valign"), a.get("y"), ph, h)
        n.box = [px + x, py + y, w, h]
        if n.kind == "Container":
            for c in n.children:
                self.layout(c, px + x, py + y, w, h)

    def parent_box(self, n):
        if n.parent is None:
            W, H = self.screens.get(n.screen, SCREEN_MAIN)
            return [0, 0, W, H]
        p = n.parent
        self.layout(p, *self.parent_box(p))
        return p.box

    def page_nodes(self, cid):
        """The container *cid* laid out where it sits on its screen, and what it
        draws: [(node, depth)], in drawing order (lower z first)."""
        top = self.by_id.get(cid)
        if top is None:
            raise DefsError("no screen %s" % cid)
        self.layout(top, *self.parent_box(top))
        out = []

        def walk(n, depth):
            out.append((n, depth))
            kids = [c for c in n.children if c.kind in DRAWN or self.attrs(c).get("enabled") is not False]
            kids.sort(key=lambda c: (_num(self.attrs(c).get("z")) or 0, c.order))
            for c in kids:
                walk(c, depth + 1)
        walk(top, 0)
        return out

    # -- media ------------------------------------------------------------------
    def font(self, a):
        f = self.fonts.get(a.get("font")) or self.fonts.get("default_font") or {}
        size = int(_num(f.get("pointSize")) or 36)
        sc = _num(a.get("scale"))
        if sc:
            size = max(4, int(round(size * sc)))
        p = f.get("pathname")
        path = self._file(p) if isinstance(p, str) else ""
        return A._font(path if path and os.path.isfile(path) else "", size)

    @staticmethod
    def words(a):
        t = a.get("text")
        return t if isinstance(t, str) else ""

    def _open(self, rel):
        from PIL import Image
        p = self._file(rel)
        if p not in self._img_cache:
            try:
                im = Image.open(p)
                im.load()
                self._img_cache[p] = im.convert("RGBA")
            except (OSError, ValueError):
                self._img_cache[p] = None
        return self._img_cache[p]

    def picture(self, a):
        p = a.get("pathname")
        if not isinstance(p, str):
            ps = a.get("pathnames")
            p = ps[0] if isinstance(ps, list) and ps and isinstance(ps[0], str) else None
        return self._open(p) if p else None

    def frame(self, a):
        """A video's first picture (ffmpeg), or None."""
        p = a.get("pathname")
        if not isinstance(p, str):
            return None
        src = self._file(p)
        key = src + "#frame"
        if key in self._img_cache:
            return self._img_cache[key]
        im = None
        if os.path.isfile(src):
            from .audio import find_ffmpeg
            ff = find_ffmpeg()
            if ff:
                try:
                    r = subprocess.run([ff, "-v", "error", "-i", src, "-frames:v", "1", "-f", "image2pipe",
                                        "-vcodec", "png", "-"], capture_output=True, timeout=20,
                                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                    if r.returncode == 0 and r.stdout:
                        import io
                        from PIL import Image
                        im = Image.open(io.BytesIO(r.stdout)).convert("RGBA")
                except (OSError, subprocess.SubprocessError, ValueError):
                    im = None
        self._img_cache[key] = im
        return im

    # -- drawing ----------------------------------------------------------------
    def render(self, cid):
        """The container *cid* drawn on its screen as apiav lays it out (videos as their
        first picture).  Returns (image, [(node, depth)])."""
        from PIL import Image
        items = self.page_nodes(cid)
        W, H = self.screens.get(items[0][0].screen, SCREEN_MAIN)
        img = Image.new("RGBA", (W, H), (0, 0, 0, 255))
        for _n, im, x, y in self.layers(items, (W, H)):
            img.alpha_composite(im, (x, y)) if x >= 0 and y >= 0 else img.paste(im, (x, y), im)
        return img, items

    def render_layers(self, cid):
        """Every item of screen *cid* by itself (PAD-2354): ``(backdrop, [(order, picture,
        (x, y, w, h))], items)``, bottom to top, each cropped to what it shows."""
        from PIL import Image
        from . import scene_layers
        items = self.page_nodes(cid)
        size = self.screens.get(items[0][0].screen, SCREEN_MAIN)
        drawn = ((str(n.order), im.convert("RGBA"), x, y) for n, im, x, y in self.layers(items, size))
        return Image.new("RGB", size, (0, 0, 0)), scene_layers.pack(drawn, size), items

    def layers(self, items, size):
        """Each of *items* (:meth:`page_nodes`) that shows something, bottom to top, as
        ``(node, RGBA picture, x, y)`` on a screen of *size*."""
        from PIL import Image, ImageDraw
        W, H = size
        for n, _ in items:
            a = self.attrs(n)
            x, y, w, h = (int(round(v)) for v in n.box)
            if w <= 0 or h <= 0:
                continue
            if n.kind in ("Rectangle", "Container"):
                fill = colour(a.get("fillColor"))
                if n.kind == "Rectangle" or fill:
                    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
                    d = ImageDraw.Draw(layer)
                    if fill:
                        d.rectangle([x, y, x + w - 1, y + h - 1], fill=tuple(fill))
                    bw = int(_num(a.get("borderWidth")) or 0)
                    bc = colour(a.get("borderColor"))
                    if bw > 0 and bc:
                        for i in range(bw):
                            d.rectangle([x + i, y + i, x + w - 1 - i, y + h - 1 - i], outline=tuple(bc))
                    yield n, layer, 0, 0
            elif n.kind in ("Image", "Video"):
                im = self.picture(a) if n.kind == "Image" else self.frame(a)
                if im is None:
                    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
                    ImageDraw.Draw(layer).rectangle([x, y, x + w - 1, y + h - 1], fill=(40, 40, 56, 255),
                                                    outline=(110, 110, 140, 255))
                    yield n, layer, 0, 0
                    continue
                if im.size != (w, h):
                    im = im.resize((w, h))
                yield n, im, x, y
            elif n.kind == "Text":
                text = self.words(a)
                if not text:
                    continue
                f = self.font(a)
                col = colour(a.get("fillColor")) or colour(a.get("textColor"), TEXT_DEFAULT + [255])
                bw = int(_num(a.get("borderWidth")) or 0)
                bc = colour(a.get("borderColor"))
                asc, desc = f.getmetrics()
                lines = text.split("\n")
                th = (asc + desc) * len(lines)
                vj = str(a.get("vjustify", "top")).lower()
                ty = y + ((h - th) // 2 if vj in ("center", "middle") else (h - th) if vj == "bottom" else 0)
                hj = str(a.get("hjustify", "left")).lower()
                layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
                d = ImageDraw.Draw(layer)
                for i, ln in enumerate(lines):
                    off, lw = _line(f, ln)
                    tx = x + ((w - lw) // 2 if hj in ("center", "middle") else (w - lw) if hj == "right" else 0)
                    kw = {"stroke_width": bw, "stroke_fill": tuple(bc)} if bw > 0 and bc else {}
                    # the outline starts at the box's edge (rig): the letters sit in by its width
                    d.text((tx + bw + off, ty + bw + i * (asc + desc)), ln, font=f, fill=tuple(col), anchor="la", **kw)
                yield n, layer, 0, 0

    # -- what the page may change -------------------------------------------------
    def fixed_reason(self, n):
        """Why the node can't be moved here, or ""."""
        if n.kind == "Container" and n.parent is None and n.screen in self.screens:
            a = self.attrs(n)
            if a.get("width") is None and a.get("height") is None:
                return "It is the whole screen."
        # a style's halign / valign mix with the item's own in ways the rig showed don't
        # follow one rule (own x / y, sizes and colors do win over a style's)
        if any(k in self.attrs_of_style(n) for k in ("halign", "valign")):
            return "Its place comes from a style other items share, so it can't be moved here."
        return ""

    def attrs_of_style(self, n):
        own = n.own
        out = {}
        s, seen = own.get("style"), set()
        while isinstance(s, str) and s in self.styles and s not in seen:
            seen.add(s)
            out = dict(self.styles[s], **out)
            s = self.styles[s].get("style")
        return out

    def resizable(self, n):
        return n.kind not in ("Image", "Video")

    def colours(self, n):
        """{label key: (attribute, [r, g, b, a])} the page offers for the node."""
        a = self.attrs(n)
        out = {}
        if n.kind == "Text":
            key = "fillColor" if colour(a.get("fillColor")) else "textColor"
            out["text"] = (key, colour(a.get(key), TEXT_DEFAULT + [255]))
            if int(_num(a.get("borderWidth")) or 0) > 0:
                out["border"] = ("borderColor", colour(a.get("borderColor"), [0, 0, 0, 255]))
        elif n.kind in ("Rectangle", "Container"):
            if n.kind == "Rectangle" or colour(a.get("fillColor")):
                out["fill"] = ("fillColor", colour(a.get("fillColor"), [0, 0, 0, 255]))
            if int(_num(a.get("borderWidth")) or 0) > 0:
                out["border"] = ("borderColor", colour(a.get("borderColor"), [0, 0, 0, 255]))
        return out

    # -- edits ------------------------------------------------------------------
    def node(self, fid):
        n = self.by_id.get(fid)
        if n is None:
            raise DefsError("nothing called %s" % fid)
        return n

    def _rebuild(self):
        """Re-read the tree after a file's text changed (nodes keep their order)."""
        self.build()

    def set_box(self, n, x, y, w=None, h=None):
        """Put node *n*'s top-left at screen (*x*, *y*), and size it *w* x *h* when given."""
        why = self.fixed_reason(n)
        if why:
            raise DefsError(why)
        px, py, pw, ph = self.parent_box(n)
        df, fid, idx = n.file, n.id, n.idx
        changes = [("x", int(round(x - px))), ("y", int(round(y - py)))]
        if w is not None and h is not None and self.resizable(n):
            self.layout(n, px, py, pw, ph)
            if int(round(w)) != int(round(n.box[2])) or int(round(h)) != int(round(n.box[3])):
                changes += [("width", max(1, int(round(w)))), ("height", max(1, int(round(h))))]
        for k in ("halign", "valign"):
            df.remove(self._obj(df, idx), k)
        for k, v in changes:
            df.set(self._obj(df, idx), k, v)
        df.save(self.assets)
        self._rebuild()
        return fid

    @staticmethod
    def _obj(df, idx):
        """The node's attributes object, found again after an edit re-parsed its file."""
        ents = df.entries()
        if df.error or idx >= len(ents):
            raise DefsError("%s can't be read after the change" % df.rel)
        return ents[idx][1]

    def set_colour(self, n, which, hex_rgb):
        cs = self.colours(n)
        if which not in cs:
            raise DefsError("it has no %s color" % which)
        key = cs[which][0]
        old = n.own.get(key)
        if old is None:
            old = self.attrs(n).get(key)
        n.file.set(n.obj, key, colour_out(old, hex_rgb))
        n.file.save(self.assets)
        self._rebuild()

    # -- undo / revert ----------------------------------------------------------
    def snapshot(self):
        return [(d.path, d.text) for d in self.files]

    def restore(self, snap):
        for path, text in snap:
            d = next((x for x in self.files if x.path == path), None)
            if d is not None and d.text != text:
                d.text = text
                d.parse()
                d.save(self.assets)
        self.build()

    def changed(self):
        return [d.rel for d in self.files if A.original_text(self.assets, d.rel) not in (None, d.text)]

    def revert(self):
        k = 0
        for d in self.files:
            orig = A.original_text(self.assets, d.rel)
            if orig is not None and orig != d.text:
                d.text = orig
                d.parse()
                d.save(self.assets)
                k += 1
        self.build()
        return k
