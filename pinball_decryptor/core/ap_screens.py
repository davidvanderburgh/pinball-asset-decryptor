"""American Pinball screens on the Scenes tab (PAD-2160): the loading screen
and the text styles every AP title keeps in its asset lists.

Every AP game (Houdini, Legends of Valhalla, Oktoberfest, Hot Wheels, Galactic
Tank Force, BBQ) runs on American Pinball's build of SkeletonGame.  Its
asset list, ``<game>/config/asset_list.yaml`` plus the files its
``AssetListFiles`` names, holds two things a screen shows:

* ``UserInterface:``, the loading screen shown while the game starts: a
  splash picture stretched over the screen and a progress bar
  (``progress_bar:`` x_center / y_center / width / height as parts of the
  screen, ``border`` and ``fill`` colours).
* ``Fonts: FontStyles:``, the named text styles the game's screens draw their
  text in: ``interior_color`` (the fill), ``line_color`` and ``line_width``
  (the outline).

Where things are drawn on the other screens is not in these files.  On
Houdini, Legends of Valhalla and Oktoberfest the game's Python code places
every layer.  The apiav titles (Hot Wheels, Tank, BBQ) draw everything through
AP's own player, ``apiav``, from ``<game>/assets/defs/*.json``: the loading
screen above never shows on them (the player's window covers the screen from
the start, seen on the rig with Tank), and they have no FontStyles.
:attr:`ApProject.apiav` marks them; their screens are edited by
:mod:`.ap_defs` instead.

How the loading screen is drawn was read from the framework's
``procgame/assetmanager.pyc`` of each title (PAD-2160) and matched on the
emulator rig:

* bar: width = width x screen width, height = height x screen height, centred
  on (x_center, y_center) x the screen.  The outline is drawn in ``border``,
  the fill inside it, 2 pixels in, in ``fill``.
* a "VERSION: <config/version.txt>" line in Impact 36, white, centred 50
  pixels above the bottom (Tank's framework has none).
* Legends of Valhalla's framework is a hand-tuned copy: its bar top is fixed at
  pixel 666 and its fill at most 1129 pixels wide, whatever y_center says
  (:func:`bar_is_pinned`), and its version line is gold at (550, 575).
* ``text:`` (y_center, color) places a "Loading ..." line drawn with no font
  named; it never shows on the emulator (LoV, Oktoberfest), so the editor
  leaves it alone rather than offer a change nobody would see.

The defaults are the framework's own.  Edits rewrite only the value text on its
line (or add the missing key under its block); the first edit of a file keeps
its untouched copy in ``<assets>/.pad/ap_original/`` for Revert (AP Write
leaves ``.pad`` out of the card).  The YAML reader here reads only the block
style these files use (no PyYAML in the app).
"""

import os
import re
import shutil
import struct

from . import staged_originals

ORIGINAL_DIR = os.path.join(".pad", "ap_original")
ASSET_LIST = "config/asset_list.yaml"
SCREEN = (1366, 768)

BAR_DEFAULTS = {"x_center": 0.5, "y_center": 0.25, "width": 0.8, "height": 0.15,
                "border": [120, 120, 120, 255], "fill": [255, 84, 84, 255]}
STYLE_DEFAULTS = {"interior_color": [255, 255, 255], "line_width": 0, "line_color": [0, 0, 0]}
PINNED_BAR_Y = 666
PINNED_BAR_FILL = 1129


class ApError(Exception):
    pass


# -- a small YAML reader that keeps where each value is ---------------------------
class _Tok:
    __slots__ = ("line", "col", "end")

    def __init__(self, line, col, end):
        self.line, self.col, self.end = line, col, end


class Scalar:
    def __init__(self, line, start, end, text):
        self.line, self.start, self.end, self.text = line, start, end, text

    @property
    def value(self):
        return scalar(self.text)


class Flow:
    """``[1, 2, 3]`` on one line."""

    def __init__(self, line, start, end, text):
        self.line, self.start, self.end, self.text = line, start, end, text
        inner = text.strip()[1:-1].strip()
        self.items = [scalar(p) for p in inner.split(",")] if inner else []


class Map:
    def __init__(self, indent, first):
        self.indent, self.first, self.last = indent, first, first
        self.entries = {}              # key -> (key line, node or None)

    def node(self, key):
        e = self.entries.get(key)
        return e[1] if e else None


class Seq:
    def __init__(self, indent, first):
        self.indent, self.first, self.last = indent, first, first
        self.items = []


_KEY = re.compile(r"""^("[^"]*"|'[^']*'|[^\s#'"\[\]{},:-][^:#]*?|-[^\s:#][^:#]*?)\s*:(?=\s|$)""")


def scalar(text):
    t = text.strip()
    if len(t) >= 2 and t[0] == t[-1] and t[0] in "'\"":
        return t[1:-1]
    low = t.lower()
    if low in ("true", "yes", "on"):
        return True
    if low in ("false", "no", "off"):
        return False
    if low in ("null", "~", ""):
        return None
    try:
        return int(t)
    except ValueError:
        pass
    try:
        return float(t)
    except ValueError:
        return t


def _content_end(line):
    """Where the line's content ends: before a ``#`` comment outside quotes."""
    q = None
    for i, ch in enumerate(line):
        if q:
            if ch == q:
                q = None
        elif ch in "'\"":
            q = ch
        elif ch == "#" and (i == 0 or line[i - 1] in " \t"):
            return len(line[:i].rstrip())
    return len(line.rstrip())


class YamlDoc:
    """One YAML file as lines, with the block structure read from them."""

    def __init__(self, path):
        self.path = path
        with open(path, "rb") as f:
            raw = f.read()
        self.text = raw.decode("utf-8", errors="surrogateescape")
        self.parse()

    # lines without their endings; edits keep each line's own ending
    def _split(self):
        self.lines, self.ends = [], []
        for ln in self.text.splitlines(keepends=True):
            body = ln.rstrip("\r\n")
            self.lines.append(body)
            self.ends.append(ln[len(body):])
        self.eol = next((e for e in self.ends if e), "\n")

    def _join(self):
        self.text = "".join(l + e for l, e in zip(self.lines, self.ends))

    def parse(self):
        self._split()
        toks = []
        for i, ln in enumerate(self.lines):
            end = _content_end(ln)
            body = ln[:end]
            if not body.strip() or "\t" in body[:len(body) - len(body.lstrip())]:
                continue
            col = len(body) - len(body.lstrip(" "))
            if body.lstrip().startswith(("---", "...", "%")):
                continue
            toks.append(_Tok(i, col, end))
        self._toks = toks
        self.root = Map(0, 0)
        if toks:
            node, _i = self._block(0, toks[0].col)
            if isinstance(node, Map):
                self.root = node

    def _dash(self, t):
        ln = self.lines[t.line]
        return ln[t.col] == "-" and (t.col + 1 == t.end or ln[t.col + 1] == " ")

    def _block(self, i, indent):
        if self._dash(self._toks[i]):
            return self._seq(i, indent)
        return self._map(i, indent)

    def _value(self, line, s, e):
        text = self.lines[line][s:e].rstrip()
        e = s + len(text)
        if text.startswith("[") and text.endswith("]"):
            return Flow(line, s, e, text)
        return Scalar(line, s, e, text)

    def _map(self, i, indent):
        toks, n = self._toks, len(self._toks)
        m = Map(indent, toks[i].line)
        while i < n and toks[i].col == indent and not self._dash(toks[i]):
            t = toks[i]
            ln = self.lines[t.line]
            mt = _KEY.match(ln[t.col:t.end])
            if not mt:
                break
            key = scalar(mt.group(1))
            vcol = t.col + mt.end()
            while vcol < t.end and ln[vcol] == " ":
                vcol += 1
            i += 1
            if vcol < t.end:
                node = self._value(t.line, vcol, t.end)
            elif i < n and toks[i].col > indent:
                node, i = self._block(i, toks[i].col)
            elif i < n and toks[i].col == indent and self._dash(toks[i]):
                node, i = self._seq(i, indent)
            else:
                node = None
            m.entries[str(key)] = (t.line, node)
            m.last = toks[i - 1].line
        return m, i

    def _seq(self, i, indent):
        toks, n = self._toks, len(self._toks)
        q = Seq(indent, toks[i].line)
        while i < n and toks[i].col == indent and self._dash(toks[i]):
            t = toks[i]
            ln = self.lines[t.line]
            after = t.col + 1
            while after < t.end and ln[after] == " ":
                after += 1
            if after >= t.end:
                i += 1
                if i < n and toks[i].col > indent:
                    node, i = self._block(i, toks[i].col)
                else:
                    node = None
            elif _KEY.match(ln[after:t.end]):
                toks[i] = _Tok(t.line, after, t.end)
                node, i = self._map(i, after)
            else:
                node = self._value(t.line, after, t.end)
                i += 1
            q.items.append(node)
            q.last = toks[i - 1].line
        return q, i

    # -- finding --------------------------------------------------------------
    def find(self, key, node=False):
        """The first map (depth first) that has *key*."""
        node = self.root if node is False else node
        if isinstance(node, Map):
            if key in node.entries:
                return node
            kids = [e[1] for e in node.entries.values()]
        elif isinstance(node, Seq):
            kids = node.items
        else:
            return None
        for k in kids:
            hit = self.find(key, k)
            if hit is not None:
                return hit
        return None

    # -- editing --------------------------------------------------------------
    def _replace(self, line, start, end, text):
        ln = self.lines[line]
        self.lines[line] = ln[:start] + text + ln[end:]

    def _insert(self, at, new_lines):
        self.lines[at:at] = new_lines
        self.ends[at:at] = [self.eol] * len(new_lines)
        if at > 0 and not self.ends[at - 1]:
            self.ends[at - 1] = self.eol

    def put(self, path, value):
        """Set ``path`` (keys from the top) to *value* (a number, bool, str or a
        list of numbers), in place where it is, or added under its block."""
        self._put(list(path), value)
        self._join()
        self.parse()

    def _put(self, path, value):
        node = self.root
        for depth, key in enumerate(path):
            if not isinstance(node, Map):
                raise ApError("%s is not a block" % ".".join(path[:depth]))
            ent = node.entries.get(key)
            if ent is None:
                # add the rest of the path under this block, after its last line
                at = node.last + 1 if node.entries else node.first
                self._insert(at, _chain(path[depth:], value, node.indent))
                return
            line, child = ent
            if depth == len(path) - 1:
                self._set_node(line, key, child, value)
                return
            if child is None:
                ind = len(self.lines[line]) - len(self.lines[line].lstrip(" "))
                self._insert(line + 1, _chain(path[depth + 1:], value, ind + 4))
                return
            node = child

    def _set_node(self, key_line, key, node, value):
        if isinstance(value, (list, tuple)):
            nums = [_num(v) for v in value]
            # a colour picked as r, g, b keeps the alpha the file gives it
            old = node.items if isinstance(node, (Flow, Seq)) else []
            if len(old) == len(nums) + 1:
                last = old[-1]
                last = last.text if isinstance(last, Scalar) else _num(last) if last is not None else None
                if last is not None:
                    nums.append(last)
            if isinstance(node, Flow):
                sep = ", " if ", " in node.text else ","
                self._replace(node.line, node.start, node.end, "[" + sep.join(nums) + "]")
                return
            if isinstance(node, Seq) and len(node.items) == len(nums) and \
                    all(isinstance(it, Scalar) for it in node.items):
                for it, v in zip(node.items, nums):
                    self._replace(it.line, it.start, it.end, v)
                return
            text = "[" + ", ".join(nums) + "]"
        else:
            text = _num(value)
        if isinstance(node, Scalar):
            self._replace(node.line, node.start, node.end, text)
            return
        # no value on the key line (or a block list of another length): the value
        # goes on the key line and the old block lines go
        ln = self.lines[key_line]
        end = _content_end(ln)
        self.lines[key_line] = ln[:end].rstrip() + " " + text + ln[end:]
        if node is not None:
            first, last = (node.first, node.last)
            del self.lines[first:last + 1]
            del self.ends[first:last + 1]

    def save(self, assets=None, rel=None):
        if assets and rel:
            keep_original(assets, rel)
        with open(self.path, "wb") as f:
            f.write(self.text.encode("utf-8", errors="surrogateescape"))


def _num(v):
    if isinstance(v, bool):
        return "True" if v else "False"
    if isinstance(v, float):
        s = ("%.4f" % v).rstrip("0")
        return s + "0" if s.endswith(".") else s
    if isinstance(v, int):
        return str(v)
    s = str(v)
    return "'%s'" % s if (not s or s != s.strip() or ":" in s or "#" in s) else s


def _chain(keys, value, indent):
    out = []
    for i, k in enumerate(keys):
        pad = " " * (indent + 4 * i)
        if i == len(keys) - 1:
            v = "[" + ", ".join(_num(x) for x in value) + "]" if isinstance(value, (list, tuple)) \
                else _num(value)
            out.append("%s%s: %s" % (pad, k, v))
        else:
            out.append("%s%s:" % (pad, k))
    return out


def _colour(node, default):
    vals = None
    if isinstance(node, Flow):
        vals = node.items
    elif isinstance(node, Seq):
        vals = [it.value if isinstance(it, Scalar) else None for it in node.items]
    if not vals or len(vals) < 3 or not all(isinstance(v, (int, float)) for v in vals):
        return list(default)
    return [max(0, min(255, int(v))) for v in vals]


def _plain(node, default):
    v = node.value if isinstance(node, Scalar) else None
    if isinstance(default, float) and isinstance(v, (int, float)) and not isinstance(v, bool):
        return float(v)
    if isinstance(default, int) and isinstance(v, (int, float)) and not isinstance(v, bool):
        return int(v)
    return default


# -- the project ---------------------------------------------------------------------
def find_game(assets):
    """The game folder of an extracted AP card: the folder with
    ``config/asset_list.yaml``.  Tank keeps one at the top as well as in
    ``tank/``; the game runs from ``tank/``, so a sub-folder's wins."""
    if not assets or not os.path.isdir(assets):
        return ""
    subs = []
    try:
        names = sorted(os.listdir(assets))
    except OSError:
        return ""
    for n in names:
        d = os.path.join(assets, n)
        if n.startswith(".") or not os.path.isdir(d):
            continue
        if os.path.isfile(os.path.join(d, *ASSET_LIST.split("/"))):
            subs.append(d)
    if subs:
        return subs[0]
    return assets if os.path.isfile(os.path.join(assets, *ASSET_LIST.split("/"))) else ""


def keep_original(assets, rel):
    """Copy *rel* (relative to *assets*) to the untouched-copy folder, once."""
    dst = os.path.join(assets, ORIGINAL_DIR, *rel.split("/"))
    if os.path.exists(dst):
        return
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    shutil.copyfile(os.path.join(assets, *rel.split("/")), dst)


def original_text(assets, rel):
    p = os.path.join(assets, ORIGINAL_DIR, *rel.split("/"))
    if not os.path.isfile(p):
        return None
    with open(p, "rb") as f:
        return f.read().decode("utf-8", errors="surrogateescape")


def bar_is_pinned(game):
    """True for a framework that draws the bar at a fixed height (Legends of
    Valhalla's: its assetmanager carries the constants 666 and 1129 as Python 2
    marshal ints)."""
    for d in (game, os.path.dirname(game)):
        p = os.path.join(d, "procgame", "assetmanager.pyc")
        if os.path.isfile(p):
            with open(p, "rb") as f:
                data = f.read()
            return (b"i" + struct.pack("<i", PINNED_BAR_Y) in data
                    and b"i" + struct.pack("<i", PINNED_BAR_FILL) in data)
    return False


class ApProject:
    """The loading screen and text styles of one extracted AP card."""

    def __init__(self, assets):
        self.assets = assets
        self.game = find_game(assets)
        if not self.game:
            raise ApError("no config/asset_list.yaml in this project folder")
        self.load()

    def rel(self, path):
        return os.path.relpath(path, self.assets).replace("\\", "/")

    original = False            # PAD-2298: True for the unedited side of the wipe

    def as_original(self):
        """This project as it came off the card.  Only ever drawn, never saved."""
        self.original = True
        for doc in self.docs:
            text = original_text(self.assets, self.rel(doc.path))
            if text is not None and text != doc.text:
                doc.text = text
                doc.parse()
        return self

    def _file(self, path):
        """The picture or font file to read for *path*."""
        return staged_originals.pristine_path(self.assets, path) if self.original else path

    def load(self):
        main = os.path.join(self.game, *ASSET_LIST.split("/"))
        self.docs = [YamlDoc(main)]
        extra = self.docs[0].root.node("AssetListFiles")
        for it in (extra.items if isinstance(extra, Seq) else []):
            if isinstance(it, Scalar) and isinstance(it.value, str):
                p = os.path.join(self.game, *it.value.split("/"))
                if os.path.isfile(p):
                    self.docs.append(YamlDoc(p))
        self.pinned = bar_is_pinned(self.game)
        self.apiav = os.path.isdir(os.path.join(self.game, "assets", "defs"))
        self.screen = self._screen()

    def _config(self):
        p = os.path.join(self.game, "config.yaml")
        if not os.path.isfile(p):
            return {}
        out = {}
        with open(p, "r", encoding="utf-8", errors="replace") as f:
            for ln in f:
                m = re.match(r"^(dmd_path|dmd_dots_w|dmd_dots_h)\s*:\s*(\S+)", ln)
                if m:
                    out[m.group(1)] = scalar(m.group(2))
        return out

    def _screen(self):
        c = self._config()
        w, h = c.get("dmd_dots_w"), c.get("dmd_dots_h")
        if isinstance(w, int) and isinstance(h, int) and w > 0 and h > 0:
            return (w, h)
        return SCREEN

    def image_dir(self):
        c = self._config().get("dmd_path")
        cands = [c] if isinstance(c, str) else []
        cands += ["assets/dmd", "assets/screen"]
        for d in cands:
            p = os.path.normpath(os.path.join(self.game, d))
            if os.path.isdir(p):
                return p
        return ""

    def font_dirs(self):
        d = self.image_dir()
        return [x for x in (os.path.join(d, "fonts"), d) if d and os.path.isdir(x)]

    # -- loading screen -------------------------------------------------------
    def _ui(self):
        for doc in self.docs:
            if "UserInterface" in doc.root.entries:
                return doc, doc.root.node("UserInterface")
        return self.docs[0], None

    def loading(self):
        doc, ui = self._ui()
        ui = ui if isinstance(ui, Map) else Map(0, 0)
        bar = ui.node("progress_bar")
        bar = bar if isinstance(bar, Map) else Map(0, 0)
        out = {"file": self.rel(doc.path), "pinned": self.pinned, "screen": list(self.screen)}
        for k, d in BAR_DEFAULTS.items():
            out["bar_" + k] = _colour(bar.node(k), d) if isinstance(d, list) else _plain(bar.node(k), d)
        sp = ui.node("splash_screen")
        out["splash"] = sp.value if isinstance(sp, Scalar) and isinstance(sp.value, str) else ""
        return out

    LOADING_KEYS = {
        "bar_x_center": ("progress_bar", "x_center"), "bar_y_center": ("progress_bar", "y_center"),
        "bar_width": ("progress_bar", "width"), "bar_height": ("progress_bar", "height"),
        "bar_border": ("progress_bar", "border"), "bar_fill": ("progress_bar", "fill"),
    }

    def set_loading(self, **values):
        doc, ui = self._ui()
        if ui is None and "UserInterface" not in doc.root.entries:
            raise ApError("this game has no loading screen settings")
        for k, v in values.items():
            if k not in self.LOADING_KEYS:
                raise ApError("unknown loading screen setting %s" % k)
            v = _clean(k, v)
            doc.put(("UserInterface",) + self.LOADING_KEYS[k], v)
        doc.save(self.assets, self.rel(doc.path))

    def bar_rect(self, ld=None):
        ld = ld or self.loading()
        W, H = ld["screen"]
        w = int(ld["bar_width"] * W)
        h = int(ld["bar_height"] * H)
        # The game keeps w and h as whole numbers and halves them with
        # Python 2's "/", which rounds down (measured on the rig: 342, not 341).
        x = int(W * ld["bar_x_center"] - w // 2)
        y = PINNED_BAR_Y if ld["pinned"] else int(H * ld["bar_y_center"] - h // 2)
        return (x, y, w, h)

    # -- text styles ----------------------------------------------------------
    def _styles_seq(self):
        for doc in self.docs:
            m = doc.find("FontStyles")
            if m is not None and isinstance(m.node("FontStyles"), Seq):
                return doc, m.node("FontStyles")
        return None, None

    def styles(self):
        doc, seq = self._styles_seq()
        out = []
        for i, it in enumerate(seq.items if seq else []):
            if not isinstance(it, Map) or not isinstance(it.node("key"), Scalar):
                continue
            out.append({
                "key": str(it.node("key").value), "index": i, "file": self.rel(doc.path),
                "interior_color": _colour(it.node("interior_color"), STYLE_DEFAULTS["interior_color"]),
                "line_color": _colour(it.node("line_color"), STYLE_DEFAULTS["line_color"]),
                "line_width": _plain(it.node("line_width"), STYLE_DEFAULTS["line_width"]),
            })
        return out

    def set_style(self, key, **values):
        doc, seq = self._styles_seq()
        if seq is None:
            raise ApError("this game has no text styles")
        for k, v in values.items():
            if k not in STYLE_DEFAULTS:
                raise ApError("unknown text style setting %s" % k)
            _d, seq = self._styles_seq()
            item = next((it for it in seq.items if isinstance(it, Map)
                         and isinstance(it.node("key"), Scalar) and str(it.node("key").value) == key), None)
            if item is None:
                raise ApError("no text style %s" % key)
            doc._put_in(item, k, _clean(k, v))
        doc.save(self.assets, self.rel(doc.path))

    def fonts(self):
        out = []
        dirs = self.font_dirs()
        for doc in self.docs:
            m = doc.find("HDFonts")
            seq = m.node("HDFonts") if m is not None else None
            for it in (seq.items if isinstance(seq, Seq) else []):
                if not isinstance(it, Map):
                    continue
                f = it.node("file")
                k = it.node("key")
                fn = str(f.value) if isinstance(f, Scalar) else ""
                path = next((os.path.join(d, fn) for d in dirs if fn and os.path.isfile(os.path.join(d, fn))), "")
                out.append({"key": str(k.value) if isinstance(k, Scalar) else "", "file": fn, "path": path,
                            "size": _plain(it.node("size"), 0)})
        return out

    # -- undo / revert ----------------------------------------------------------
    def snapshot(self):
        return [(d.path, d.text) for d in self.docs]

    def restore(self, snap):
        for path, text in snap:
            doc = next((d for d in self.docs if d.path == path), None)
            if doc is not None and doc.text != text:
                doc.text = text
                doc.parse()
                doc.save()

    def changed(self):
        return [self.rel(d.path) for d in self.docs
                if original_text(self.assets, self.rel(d.path)) not in (None, d.text)]

    def revert(self):
        n = 0
        for d in self.docs:
            orig = original_text(self.assets, self.rel(d.path))
            if orig is not None and orig != d.text:
                d.text = orig
                d.parse()
                d.save()
                n += 1
        return n

    # -- pictures ---------------------------------------------------------------
    def render_loading(self, part=0.37):
        """The loading screen as the game draws it, *part* of the way through."""
        from PIL import Image, ImageDraw
        ld = self.loading()
        W, H = ld["screen"]
        img = Image.new("RGB", (W, H), (0, 0, 0))
        sp = os.path.join(self.image_dir(), *ld["splash"].split("/")) if ld["splash"] else ""
        if sp and os.path.isfile(sp):
            try:
                with Image.open(self._file(sp)) as s:
                    img.paste(s.convert("RGB").resize((W, H)), (0, 0))
            except OSError:
                pass
        d = ImageDraw.Draw(img)
        x, y, w, h = self.bar_rect(ld)
        if w > 0 and h > 0:
            d.rectangle((x, y, x + w - 1, y + h - 1), outline=tuple(ld["bar_border"][:3]))
            fw = int(part * (PINNED_BAR_FILL if ld["pinned"] else w)) - (0 if ld["pinned"] else 4)
            if fw > 0 and h > 4:
                d.rectangle((x + 2, y + 2, x + 2 + fw - 1, y + 2 + h - 4 - 1), fill=tuple(ld["bar_fill"][:3]))
        ver = self.version_line()
        if ver:
            text, colour, at = ver
            font = _font(self.impact(), 36)
            if at is None:
                l, t, r, b = d.textbbox((0, 0), text, font=font)
                at = ((W - (r - l)) // 2, H - 50 - (b - t))
            d.text(at, text, fill=colour, font=font)
        return img

    def impact(self):
        for d in self.font_dirs():
            for n in sorted(os.listdir(d)):
                if n.lower() == "impact.ttf":
                    return self._file(os.path.join(d, n))
        return None

    def version_line(self):
        """(text, colour, top-left or None for centred) of the loader's
        version line, or None when the framework draws none."""
        am = None
        for d in (self.game, os.path.dirname(self.game)):
            p = os.path.join(d, "procgame", "assetmanager.pyc")
            if os.path.isfile(p):
                am = p
                break
        if am is None:
            return None
        with open(am, "rb") as f:
            if b"VERSION: " not in f.read():
                return None
        v = ""
        p = os.path.join(self.game, "config", "version.txt")
        if os.path.isfile(p):
            with open(p, "r", encoding="utf-8", errors="replace") as f:
                v = (f.readline() or "").strip()
        if self.pinned:
            return ("VERSION: " + v, (207, 158, 0), (550, 575))
        return ("VERSION: " + v, (255, 255, 255), None)

    def render_style(self, key, text=None, font_key=None, size=72):
        from PIL import Image, ImageDraw
        st = next((s for s in self.styles() if s["key"] == key), None)
        if st is None:
            raise ApError("no text style %s" % key)
        fonts = [f for f in self.fonts() if f["path"]]
        f = next((x for x in fonts if x["key"] == font_key), fonts[0] if fonts else None)
        font = _font(f["path"] if f else None, size)
        text = text or key
        lw = max(0, int(st["line_width"]))
        probe = ImageDraw.Draw(Image.new("RGB", (1, 1)))
        l, t, r, b = probe.textbbox((0, 0), text, font=font, stroke_width=lw)
        img = Image.new("RGB", (max(1, r - l + 24), max(1, b - t + 24)), (24, 24, 24))
        ImageDraw.Draw(img).text((12 - l, 12 - t), text, font=font, fill=tuple(st["interior_color"][:3]),
                                 stroke_width=lw, stroke_fill=tuple(st["line_color"][:3]))
        return img


def _put_in(self, item, key, value):
    """Set *key* of map *item* (a FontStyles entry) in place, or add it."""
    ent = item.entries.get(key)
    if ent is None:
        self._insert(item.last + 1, _chain([key], value, item.indent))
    else:
        self._set_node(ent[0], key, ent[1], value)
    self._join()
    self.parse()


YamlDoc._put_in = _put_in


def _clean(key, v):
    if key.endswith(("color", "border", "fill")):
        if isinstance(v, str):
            v = v.lstrip("#")
            if not re.fullmatch(r"[0-9a-fA-F]{6}", v):
                raise ApError("not a color: %s" % v)
            v = [int(v[i:i + 2], 16) for i in (0, 2, 4)]
        v = [max(0, min(255, int(x))) for x in v]
        if len(v) not in (3, 4):
            raise ApError("a color is 3 or 4 numbers")
        return v
    if key == "line_width":
        return max(0, min(40, int(v)))
    v = float(v)
    if not 0.0 <= v <= 1.0:
        raise ApError("%s is a part of the screen, 0 to 1" % key)
    return round(v, 4)


_FONTS = {}


def _font(path, size):
    from PIL import ImageFont
    k = (path, size)
    if k not in _FONTS:
        f = None
        for p in ([path] if path else []) + ["DejaVuSans.ttf", "arial.ttf"]:
            try:
                f = ImageFont.truetype(p, size)
                break
            except OSError:
                continue
        if f is None:
            # neither font is on a Mac: Pillow's own font at the asked size,
            # not its 10 px one, which a style's outline covers whole
            try:
                f = ImageFont.load_default(size)
            except TypeError:                           # Pillow < 10.1
                f = ImageFont.load_default()
        _FONTS[k] = f
    return _FONTS[k]
