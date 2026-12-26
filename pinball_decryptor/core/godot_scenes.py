"""Godot scene layout: the Scenes tab for games made with Godot (PAD-2160).

Barrels of Fun, Spooky's Looney Tunes and Stern Spike 3 Pokemon are Godot 4
games.  The Extract tab's "Godot project" box recovers each game pack into
``<assets>/godot_project/`` (PAD-2090, PAD-2125): scenes as text ``.tscn``,
pictures as PNG, fonts as TTF.  Write already compiles a changed scene back
into the pack.  This module reads one of those scenes, works out where each
item lands on the screen, draws a preview of it, and changes what the Scenes
tab offers: where an item sits, its size, its colour, whether it shows.

An edit rewrites only the lines of the properties it changes; everything else
in the file stays byte for byte as GDRE wrote it, so a scene the stock Godot
editor also opens keeps every other change made there.

What it does not do, on purpose:

* Scripts often move items when the game runs (a badge is centred where the
  script puts it).  The preview shows the scene as saved, as the Godot editor
  does.
* Items inside a container (a VBoxContainer, CenterContainer and the like)
  are placed by the container when the game runs, whatever the file says.
  They are shown where Godot puts them (Scene._arrange follows its rules) but
  cannot be moved on their own; the container itself moves and resizes.
  Pokemon's Pokedex grid is built that way; BoF and Looney Tunes use none.

Other makers, and why they have no such editor (PAD-2160 survey): JJP and
Pinball Brothers draw their screens in compiled code; Pedretti's layout is
compiled into its ``pp`` program; Dutch Pinball's screens are Python code and
encoded clips; Spooky's Unity titles keep scenes in Unity's binary asset
files.  American Pinball keeps its loading bar and text styles in
``config/asset_list.yaml``, and its newer titles' screens in
``assets/defs/*.json``; see core/ap_screens.py and core/ap_defs.py.
"""

import math
import os
import re
import shutil
import subprocess

from . import staged_originals

PROJECT_DIR = "godot_project"
ORIGINAL_DIR = os.path.join(".pad", "original")

# --------------------------------------------------------------------------
# node kinds
# --------------------------------------------------------------------------

CONTROL_TYPES = {
    "Control", "TextureRect", "ColorRect", "Label", "RichTextLabel", "Panel",
    "PanelContainer", "NinePatchRect", "VideoStreamPlayer", "Button",
    "TextureButton", "LineEdit", "TextEdit", "ProgressBar", "TextureProgressBar",
    "ReferenceRect", "SubViewportContainer", "MarginContainer", "CenterContainer",
    "VBoxContainer", "HBoxContainer", "GridContainer", "AspectRatioContainer",
    "ScrollContainer", "Container", "HSeparator", "VSeparator",
}
# containers that place their children themselves (Godot's own rules, redone in
# Scene._arrange): a child's offsets in the file mean nothing while it is in one
BOX_TYPES = {"VBoxContainer": True, "HBoxContainer": False, "BoxContainer": None}
FIT_TYPES = {"CenterContainer", "MarginContainer", "PanelContainer", "ScrollContainer"}
SIZE_FILL, SIZE_EXPAND, SIZE_SHRINK_CENTER, SIZE_SHRINK_END = 1, 2, 4, 8

NODE2D_TYPES = {
    "Node2D", "Sprite2D", "AnimatedSprite2D", "Marker2D", "Path2D", "PathFollow2D",
    "Line2D", "Polygon2D", "GPUParticles2D", "CPUParticles2D", "Camera2D",
    "RemoteTransform2D", "Area2D", "CollisionShape2D", "PointLight2D",
    "Skeleton2D", "Bone2D", "BackBufferCopy", "Parallax2D", "ParallaxLayer",
}
# no place on the screen of their own (and nothing under them is drawn by them)
NON_CANVAS = {"AnimationPlayer", "Timer", "AudioStreamPlayer", "AudioStreamPlayer2D",
              "Node", "SubViewport", "HTTPRequest", "ResourcePreloader"}

_NODE_TYPE = re.compile(rb'^\[node [^\]\n]*?type="([A-Za-z0-9_]+)"', re.M)
_SILENT = {t.encode() for t in NON_CANVAS} | {b"AnimationTree", b"Tween"}

# the item's own colour, where it has one: (property, label) by type
_TEXT_TYPES = ("Label", "RichTextLabel")

# --------------------------------------------------------------------------
# reading the text format
# --------------------------------------------------------------------------

_KEY_RE = re.compile(r'^([A-Za-z_][\w/:.]*) = ')


class SceneError(Exception):
    """A scene this module cannot read or change; the message is for the user."""


def _value_end(text, i):
    """Index just past the value that starts at *text[i]*, which may run over
    several lines (strings, arrays, dictionaries)."""
    depth = 0
    in_str = False
    n = len(text)
    while i < n:
        ch = text[i]
        if in_str:
            if ch == "\\":
                i += 2
                continue
            if ch == '"':
                in_str = False
        elif ch == '"':
            in_str = True
        elif ch in "([{":
            depth += 1
        elif ch in ")]}":
            depth -= 1
        elif ch == "\n" and depth <= 0:
            return i
        i += 1
    return n


class Section:
    """One ``[header]`` block: its header text and its properties, each with
    the span of the file it was read from."""

    __slots__ = ("header", "start", "end", "props", "tag", "attrs")

    def __init__(self, header, start, end):
        self.header = header
        self.start = start                    # offset of the header's "["
        self.end = end                        # offset just past the block
        self.props = {}                       # key -> (raw value, start, end)
        m = re.match(r'\[(\w+)', header)
        self.tag = m.group(1) if m else ""
        self.attrs = _header_attrs(header)


def _header_attrs(header):
    out = {}
    for m in re.finditer(r'(\w+)=("(?:[^"\\]|\\.)*"|[^ \]]+(?:\([^)]*\))?)', header):
        out[m.group(1)] = m.group(2)
    return out


def parse_sections(text):
    """``[Section]`` of a text scene or resource, in file order."""
    out = []
    i = 0
    n = len(text)
    cur = None
    while i < n:
        j = text.find("\n", i)
        if j < 0:
            j = n
        line = text[i:j]
        if line.startswith("[") and line.rstrip().endswith("]"):
            if cur is not None:
                cur.end = i
            cur = Section(line.rstrip(), i, n)
            out.append(cur)
            i = j + 1
            continue
        m = _KEY_RE.match(line)
        if m and cur is not None:
            vstart = i + m.end()
            vend = _value_end(text, vstart)
            cur.props[m.group(1)] = (text[vstart:vend].rstrip("\r"), i, vend)
            i = vend + 1
            continue
        i = j + 1
    return out


# --------------------------------------------------------------------------
# values
# --------------------------------------------------------------------------

def _nums(raw):
    inner = raw[raw.index("(") + 1:raw.rindex(")")]
    return [float(x) for x in inner.split(",") if x.strip()]


def parse_value(raw):
    """A Godot text value as Python: float, bool, tuple for Vector2 / Color /
    Rect2, ``("ext", id)`` / ``("sub", id)``, str, or the raw text."""
    raw = (raw or "").strip()
    if raw in ("true", "false"):
        return raw == "true"
    if re.match(r'^-?\d+(\.\d*)?([eE][-+]?\d+)?$', raw):
        return float(raw)
    if raw in ("inf", "-inf", "nan"):
        return float(raw)
    m = re.match(r'^(Vector2i?|Color|Rect2i?|Vector3)\(', raw)
    if m and raw.endswith(")"):
        try:
            return tuple(_nums(raw))
        except ValueError:
            return raw
    m = re.match(r'^(ExtResource|SubResource)\("([^"]*)"\)$', raw)
    if m:
        return ("ext" if m.group(1) == "ExtResource" else "sub", m.group(2))
    if raw.startswith('&"') and raw.endswith('"'):
        raw = raw[1:]
    if raw.startswith('"') and raw.endswith('"') and len(raw) >= 2:
        return _unquote(raw[1:-1])
    return raw


def _unquote(s):
    out = []
    i = 0
    while i < len(s):
        ch = s[i]
        if ch == "\\" and i + 1 < len(s):
            nxt = s[i + 1]
            out.append({"n": "\n", "t": "\t", '"': '"', "\\": "\\"}.get(nxt, nxt))
            i += 2
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def _fnum(v, scalar):
    v = float(v)
    if math.isfinite(v) and v == int(v) and abs(v) < 1e15:
        return "%d.0" % v if scalar else "%d" % v
    s = "%.8g" % v
    if scalar and "." not in s and "e" not in s:
        s += ".0"
    return s


def fmt_float(v):
    return _fnum(v, True)


def fmt_vec2(v):
    return "Vector2(%s, %s)" % (_fnum(v[0], False), _fnum(v[1], False))


def fmt_color(c):
    c = list(c) + [1.0] * (4 - len(c))
    return "Color(%s)" % ", ".join(_fnum(max(0.0, x), False) for x in c[:4])


# --------------------------------------------------------------------------
# 2D affine transforms (a, b, c, d, e, f): x' = a x + c y + e, y' = b x + d y + f
# --------------------------------------------------------------------------

IDENT = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)


def mul(m, n):
    """m * n (apply n first)."""
    a, b, c, d, e, f = m
    a2, b2, c2, d2, e2, f2 = n
    return (a * a2 + c * b2, b * a2 + d * b2, a * c2 + c * d2, b * c2 + d * d2,
            a * e2 + c * f2 + e, b * e2 + d * f2 + f)


def translate(x, y):
    return (1.0, 0.0, 0.0, 1.0, float(x), float(y))


def rotate(r):
    cs, sn = math.cos(r), math.sin(r)
    return (cs, sn, -sn, cs, 0.0, 0.0)


def scale(sx, sy):
    return (float(sx), 0.0, 0.0, float(sy), 0.0, 0.0)


def apply(m, x, y):
    a, b, c, d, e, f = m
    return a * x + c * y + e, b * x + d * y + f


def invert(m):
    a, b, c, d, e, f = m
    det = a * d - b * c
    if abs(det) < 1e-12:
        return None
    ia, ib, ic, id_ = d / det, -b / det, -c / det, a / det
    return (ia, ib, ic, id_, -(ia * e + ic * f), -(ib * e + id_ * f))


def _axis_aligned(m):
    return abs(m[1]) < 1e-9 and abs(m[2]) < 1e-9


# --------------------------------------------------------------------------
# the scene
# --------------------------------------------------------------------------

class Node:
    __slots__ = ("name", "type", "parent", "path", "section", "kind", "xform",
                 "size", "visible", "drawn", "box", "modulate", "depth", "why_fixed",
                 "tex_size")

    def __init__(self, section):
        a = section.attrs
        self.section = section
        self.name = parse_value(a.get("name", '""'))
        self.type = parse_value(a.get("type", '""')) or ""
        p = a.get("parent")
        self.parent = parse_value(p) if p is not None else None
        if self.parent is None:
            self.path = "."
        elif self.parent == ".":
            self.path = self.name
        else:
            self.path = self.parent + "/" + self.name
        self.kind = "other"
        self.xform = IDENT
        self.size = (0.0, 0.0)
        self.visible = True
        self.drawn = True
        self.box = None
        self.modulate = (1.0, 1.0, 1.0, 1.0)
        self.depth = 0
        self.why_fixed = ""
        self.tex_size = None

    def prop(self, key, default=None):
        got = self.section.props.get(key)
        return parse_value(got[0]) if got else default


def viewport_size(project):
    """The game's screen size from ``project.godot`` (1280 x 720 when unsaid)."""
    w, h = 1280.0, 720.0
    path = os.path.join(project, "project.godot")
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            text = f.read()
    except OSError:
        return w, h
    mw = re.search(r'^window/size/viewport_width=(\d+)', text, re.M)
    mh = re.search(r'^window/size/viewport_height=(\d+)', text, re.M)
    return (float(mw.group(1)) if mw else w), (float(mh.group(1)) if mh else h)


class Scene:
    """One ``.tscn`` of a recovered Godot project, laid out."""

    def __init__(self, project, rel, text=None):
        self.project = project
        self.rel = rel.replace("\\", "/")
        self.path = os.path.join(project, *self.rel.split("/"))
        if text is None:
            with open(self.path, encoding="utf-8", newline="") as f:
                text = f.read()
        self.text = text
        self.viewport = viewport_size(project)
        self._parse()

    # -- parse + layout ----------------------------------------------------
    def _parse(self):
        secs = parse_sections(self.text)
        if not secs or secs[0].tag != "gd_scene":
            raise SceneError("%s is not a Godot text scene." % self.rel)
        self.ext = {}
        self.sub = {}
        self.nodes = []
        for s in secs:
            if s.tag == "ext_resource":
                rid = parse_value(s.attrs.get("id", '""'))
                self.ext[rid] = (parse_value(s.attrs.get("type", '""')),
                                 parse_value(s.attrs.get("path", '""')))
            elif s.tag == "sub_resource":
                self.sub[parse_value(s.attrs.get("id", '""'))] = s
            elif s.tag == "node":
                self.nodes.append(Node(s))
        self.by_path = {n.path: n for n in self.nodes}
        self._layout()

    def res_path(self, res):
        """Local file of ``res://`` path *res* inside the project (or None)."""
        if not isinstance(res, str) or not res.startswith("res://"):
            return None
        p = os.path.join(self.project, *res[len("res://"):].split("/"))
        return p if os.path.isfile(p) else None

    def resource(self, ref):
        """``("ext", path)`` / ``("sub", Section)`` / None for a reference value."""
        if not (isinstance(ref, tuple) and len(ref) == 2 and ref[0] in ("ext", "sub")):
            return None
        if ref[0] == "ext":
            got = self.ext.get(ref[1])
            return ("ext", got[1], got[0]) if got else None
        s = self.sub.get(ref[1])
        return ("sub", s, parse_value(s.attrs.get("type", '""'))) if s else None

    def _layout(self):
        vw, vh = self.viewport
        self.kids = {}
        for n in self.nodes:
            if n.parent is not None:
                self.kids.setdefault(n.parent, []).append(n)
        self._placed = {}           # path -> (x, y, w, h) given by its container
        self._min = {}
        self._mcache = getattr(self, "_mcache", {})
        for n in self.nodes:
            parent = self.by_path.get(n.parent) if n.parent is not None else None
            n.depth = 0 if parent is None else parent.depth + 1
            pxf = parent.xform if parent is not None else IDENT
            pmod = parent.modulate if parent is not None else (1.0, 1.0, 1.0, 1.0)
            pvis = parent.drawn if parent is not None else True
            t = n.type
            if _controlish(n):
                n.kind = "control"
            elif t in NODE2D_TYPES:
                n.kind = "node2d"
            elif t == "CanvasLayer":
                n.kind = "layer"
            else:
                n.kind = "other"
            if n.kind == "control":
                psize = parent.size if parent is not None and parent.kind == "control" else (vw, vh)
                n.xform, n.size = self._control_local(n, psize)
                n.xform = mul(pxf, n.xform)
                if n.type in BOX_TYPES or n.type in FIT_TYPES:
                    mw, mh = self.min_size(n)
                    n.size = (max(n.size[0], mw), max(n.size[1], mh))
                    self._arrange(n)
                if parent is not None and parent.kind == "control" and \
                        parent.type.endswith("Container") and parent.type != "SubViewportContainer":
                    n.why_fixed = ("The box around it (%s) lines it up with the items next to it. "
                                   "Move or resize that box instead." % parent.name)
            elif n.kind == "node2d":
                pos = n.prop("position", (0.0, 0.0))
                rot = n.prop("rotation", 0.0) or 0.0
                sc = n.prop("scale", (1.0, 1.0))
                n.xform = mul(pxf, mul(translate(*pos[:2]), mul(rotate(rot), scale(*sc[:2]))))
            elif n.kind == "layer":
                off = n.prop("offset", (0.0, 0.0))
                n.xform = translate(*off[:2])
            else:
                n.xform = pxf
            n.visible = n.prop("visible", True) is not False
            n.drawn = pvis and n.visible
            m = n.prop("modulate", (1.0, 1.0, 1.0, 1.0))
            n.modulate = tuple(pmod[i] * (list(m) + [1.0] * 4)[i] for i in range(4))
            n.box = self._box(n)

    def _control_local(self, n, psize):
        pw, ph = psize
        placed = self._placed.get(n.path)
        al = n.prop("anchor_left", 0.0) or 0.0
        at = n.prop("anchor_top", 0.0) or 0.0
        ar = n.prop("anchor_right", 0.0) or 0.0
        ab = n.prop("anchor_bottom", 0.0) or 0.0
        has_off = any(k in n.section.props for k in
                      ("offset_left", "offset_top", "offset_right", "offset_bottom"))
        if placed is not None:
            x, y, w, h = placed
        elif not has_off and ("position" in n.section.props or "size" in n.section.props):
            x, y = n.prop("position", (0.0, 0.0))[:2]
            w, h = n.prop("size", (0.0, 0.0))[:2]
        else:
            ol = n.prop("offset_left", 0.0) or 0.0
            ot = n.prop("offset_top", 0.0) or 0.0
            orr = n.prop("offset_right", 0.0) or 0.0
            ob = n.prop("offset_bottom", 0.0) or 0.0
            x, y = al * pw + ol, at * ph + ot
            w, h = ar * pw + orr - x, ab * ph + ob - y
        # a TextureRect that keeps its picture's size is never smaller than the picture
        if n.type == "TextureRect" and not n.prop("expand_mode", 0):
            ts = self._tex_size(n.prop("texture"))
            if ts:
                w, h = max(w, ts[0]), max(h, ts[1])
        w, h = max(w, 0.0), max(h, 0.0)
        sc = n.prop("scale", (1.0, 1.0))
        rot = n.prop("rotation", 0.0) or 0.0
        piv = n.prop("pivot_offset", (0.0, 0.0))
        local = mul(translate(x, y), mul(translate(*piv[:2]),
                    mul(rotate(rot), mul(scale(*sc[:2]), translate(-piv[0], -piv[1])))))
        return local, (w, h)

    # -- containers ----------------------------------------------------------
    def _flow(self, n):
        """The children a container lines up: shown UI items, in order."""
        return [c for c in self.kids.get(n.path, ())
                if _controlish(c) and c.prop("visible", True) is not False
                and c.prop("top_level", False) is not True]

    def min_size(self, n):
        """Godot's smallest size for UI item *n* (w, h): its custom minimum,
        its text or picture, or for a container what its children need."""
        got = self._min.get(n.path)
        if got is not None:
            return got
        self._min[n.path] = (0.0, 0.0)          # guards a loop in a broken file
        t = n.type
        w = h = 0.0
        if t in ("Label", "Button") or (t == "RichTextLabel" and n.prop("fit_content", False) is True):
            w, h = self._text_extent(n)
            if t == "RichTextLabel" or int(n.prop("autowrap_mode", 0) or 0) \
                    or n.prop("clip_text", False) is True or int(n.prop("text_overrun_behavior", 0) or 0):
                w = 0.0
            if t == "Button":
                w, h = w + 8.0, h + 8.0
        elif t == "TextureRect" and not n.prop("expand_mode", 0):
            w, h = self._tex_size(n.prop("texture")) or (0.0, 0.0)
        elif t == "VSeparator":
            w = float(n.prop("theme_override_constants/separation", 4) or 0)
        elif t == "HSeparator":
            h = float(n.prop("theme_override_constants/separation", 4) or 0)
        elif t in BOX_TYPES:
            vert = self._vertical(n)
            kids = [self.min_size(c) for c in self._flow(n)]
            sep = float(n.prop("theme_override_constants/separation", 4) or 0)
            along = sum(k[1 if vert else 0] for k in kids) + sep * max(len(kids) - 1, 0)
            across = max([k[0 if vert else 1] for k in kids] or [0.0])
            w, h = (across, along) if vert else (along, across)
        elif t in FIT_TYPES:
            ml, mt, mr, mb = self._margins(n)
            kids = [self.min_size(c) for c in self._flow(n)]
            w = max([k[0] for k in kids] or [0.0]) + ml + mr
            h = max([k[1] for k in kids] or [0.0]) + mt + mb
            if t == "ScrollContainer":
                w = h = 0.0
        cm = n.prop("custom_minimum_size", (0.0, 0.0)) or (0.0, 0.0)
        got = (max(float(cm[0]), w), max(float(cm[1]), h))
        self._min[n.path] = got
        return got

    def _vertical(self, n):
        v = BOX_TYPES.get(n.type)
        return bool(n.prop("vertical", False)) if v is None else v

    def _margins(self, n):
        if n.type != "MarginContainer":
            return (0.0, 0.0, 0.0, 0.0)
        return tuple(float(n.prop("theme_override_constants/margin_" + k, 0) or 0)
                     for k in ("left", "top", "right", "bottom"))

    def _arrange(self, n):
        """Place *n*'s children the way the container does when the game runs."""
        W, H = n.size
        kids = self._flow(n)
        if not kids:
            return
        if n.type in BOX_TYPES:
            vert = self._vertical(n)
            ax = 1 if vert else 0
            sep = float(n.prop("theme_override_constants/separation", 4) or 0)
            mins = [self.min_size(c) for c in kids]
            avail = (H if vert else W)
            extra = max(avail - sum(m[ax] for m in mins) - sep * (len(kids) - 1), 0.0)
            along_key = "size_flags_vertical" if vert else "size_flags_horizontal"
            cross_key = "size_flags_horizontal" if vert else "size_flags_vertical"
            length = [m[ax] for m in mins]
            # Godot shares the room among the items that expand by their stretch
            # ratio; one whose share is under its minimum keeps the minimum
            grow = [i for i, c in enumerate(kids) if int(c.prop(along_key, SIZE_FILL) or 0) & SIZE_EXPAND]
            pool = extra + sum(length[i] for i in grow)
            ratio = {i: float(kids[i].prop("size_flags_stretch_ratio", 1.0) or 1.0) for i in grow}
            while grow:
                total = sum(ratio[i] for i in grow) or 1.0
                small = [i for i in grow if pool * ratio[i] / total < length[i]]
                if not small:
                    for i in grow:
                        length[i] = pool * ratio[i] / total
                    break
                for i in small:
                    pool -= length[i]
                    grow.remove(i)
            pos = 0.0
            if not any(int(c.prop(along_key, SIZE_FILL) or 0) & SIZE_EXPAND for c in kids):
                align = int(n.prop("alignment", 0) or 0)
                pos = extra / 2.0 if align == 1 else extra if align == 2 else 0.0
            cross = W if vert else H
            for c, m, ln in zip(kids, mins, length):
                cs, co = _fit_axis(int(c.prop(cross_key, SIZE_FILL) or 0), cross, m[1 - ax])
                self._placed[c.path] = (co, pos, cs, ln) if vert else (pos, co, ln, cs)
                pos += ln + sep
        else:
            ml, mt, mr, mb = self._margins(n)
            aw, ah = max(W - ml - mr, 0.0), max(H - mt - mb, 0.0)
            for c in kids:
                mw, mh = self.min_size(c)
                if n.type == "CenterContainer":
                    self._placed[c.path] = ((W - mw) / 2.0, (H - mh) / 2.0, mw, mh)
                    continue
                w, x = _fit_axis(int(c.prop("size_flags_horizontal", SIZE_FILL) or 0), aw, mw)
                h, y = _fit_axis(int(c.prop("size_flags_vertical", SIZE_FILL) or 0), ah, mh)
                self._placed[c.path] = (ml + x, mt + y, w, h)

    # -- text ----------------------------------------------------------------
    def text_style(self, n):
        """(text, size, colour, outline size, outline colour, h align, v align)
        of a Label, RichTextLabel or Button, as the game draws it."""
        text = n.prop("text", "")
        text = text if isinstance(text, str) else ""
        align_h = int(n.prop("horizontal_alignment", 1 if n.type == "Button" else 0) or 0)
        align_v = int(n.prop("vertical_alignment", 0) or 0)
        if n.type == "RichTextLabel":
            if "[center]" in text:
                align_h = 1
            elif "[right]" in text:
                align_h = 2
            text = re.sub(r'\[/?[^\]]*\]', "", text)
        if n.prop("uppercase", False) is True:
            text = text.upper()
        ls = self.resource(n.prop("label_settings")) if n.type == "Label" else None
        lsp = (lambda k, d: parse_value(ls[1].props[k][0]) if k in ls[1].props else d) \
            if ls and ls[0] == "sub" else (lambda k, d: d)
        if n.type == "RichTextLabel":
            size = int(n.prop("theme_override_font_sizes/normal_font_size", 16) or 16)
            colour = n.prop("theme_override_colors/default_color", _DEFAULT_FONT_COLOUR)
            osz = int(n.prop("theme_override_constants/outline_size", 0) or 0)
            ocol = n.prop("theme_override_colors/font_outline_color", (0.0, 0.0, 0.0, 1.0))
        else:
            size = int(lsp("font_size", n.prop("theme_override_font_sizes/font_size", 16)) or 16)
            colour = lsp("font_color", n.prop("theme_override_colors/font_color", _DEFAULT_FONT_COLOUR))
            osz = int(lsp("outline_size", n.prop("theme_override_constants/outline_size", 0)) or 0)
            ocol = lsp("outline_color", n.prop("theme_override_colors/font_outline_color",
                                               (0.0, 0.0, 0.0, 1.0)))
        return text, max(size, 1), colour, osz, ocol, align_h, align_v

    def font_for(self, n, size, cache):
        """The Pillow font *n* draws with at *size* (the game's own when it can
        be read, else Pillow's)."""
        from PIL import ImageFont
        ref = n.prop("theme_override_fonts/normal_font") if n.type == "RichTextLabel" else \
            n.prop("theme_override_fonts/font")
        ls = self.resource(n.prop("label_settings")) if n.type == "Label" else None
        if ls and ls[0] == "sub" and "font" in ls[1].props:
            ref = parse_value(ls[1].props["font"][0])
        got = self.resource(ref)
        path = self.res_path(got[1]) if got and got[0] == "ext" else None
        key = ("font", path, _stamp(path), size)
        if key in cache:
            return cache[key]
        font = None
        if path:
            try:
                font = ImageFont.truetype(_ttf_for(path, cache), size)
            except Exception:                            # noqa: BLE001
                font = None
        if font is None:
            try:
                font = ImageFont.load_default(size)
            except TypeError:
                font = ImageFont.load_default()
        cache[key] = font
        return font

    def _text_extent(self, n):
        text, size, _c, _o, _oc, _h, _v = self.text_style(n)
        try:
            font = self.font_for(n, size, self._mcache)
            asc, desc = font.getmetrics()
            lines = text.split("\n")
            w = max(font.getlength(ln) for ln in lines)
        except Exception:                                # noqa: BLE001
            return (0.0, float(size) * 1.25)
        return (float(w), float((asc + desc) * len(lines)))

    def _tex_size(self, ref):
        got = self.resource(ref)
        if not got or got[0] != "ext":
            return None
        p = self.res_path(got[1])
        if not p:
            return None
        return _image_size(p)

    def item_rect(self, n):
        """The node's own drawn rectangle, in its local space (x, y, w, h) or None."""
        if n.kind == "control":
            return (0.0, 0.0) + tuple(n.size)
        if n.type in ("Sprite2D", "AnimatedSprite2D"):
            ts = self._sprite_size(n)
            if not ts:
                return None
            w, h = ts
            off = n.prop("offset", (0.0, 0.0))
            x, y = off[0], off[1]
            if n.prop("centered", True) is not False:
                x, y = x - w / 2.0, y - h / 2.0
            return (x, y, w, h)
        return None

    def _sprite_size(self, n):
        if n.tex_size is None:
            img = self.sprite_texture(n)
            n.tex_size = _image_size(img) if img else ()
            if n.tex_size and n.type == "Sprite2D":
                hf = int(n.prop("hframes", 1) or 1)
                vf = int(n.prop("vframes", 1) or 1)
                n.tex_size = (n.tex_size[0] / max(hf, 1), n.tex_size[1] / max(vf, 1))
        return n.tex_size or None

    def sprite_texture(self, n):
        """Local file of the picture a Sprite2D / AnimatedSprite2D shows first."""
        if n.type == "Sprite2D":
            got = self.resource(n.prop("texture"))
            return self.res_path(got[1]) if got and got[0] == "ext" else None
        got = self.resource(n.prop("sprite_frames"))
        if not got:
            return None
        anim = n.prop("animation", "default") or "default"
        if got[0] == "ext":
            p = self.res_path(got[1])
            if not p:
                return None
            try:
                with open(p, encoding="utf-8", errors="replace") as f:
                    text = f.read()
            except OSError:
                return None
            return _first_frame(text, anim, lambda rid: self._tres_ext(text, rid))
        s = got[1]
        text = self.text[s.start:s.end]
        return _first_frame(text, anim, lambda rid: self.res_path(
            (self.ext.get(rid) or (None, None))[1]))

    def _tres_ext(self, text, rid):
        for s in parse_sections(text):
            if s.tag == "ext_resource" and parse_value(s.attrs.get("id", '""')) == rid:
                return self.res_path(parse_value(s.attrs.get("path", '""')))
        return None

    def _box(self, n):
        r = self.item_rect(n)
        if r is None:
            return None
        x, y, w, h = r
        pts = [apply(n.xform, px, py) for px, py in
               ((x, y), (x + w, y), (x + w, y + h), (x, y + h))]
        xs = [p[0] for p in pts]
        ys = [p[1] for p in pts]
        return (min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys))

    def bounds(self):
        """The part of the plane the preview covers: every item that is drawn,
        and the scene's origin (scripts often place a scene by its origin);
        the screen when nothing is drawn.  At most three screens each way."""
        vw, vh = self.viewport
        boxes = [n.box for n in self.nodes if n.box and n.drawn and n.box[2] >= 1 and n.box[3] >= 1]
        if not boxes:
            return (0, 0, int(vw), int(vh))
        x0, y0, x1, y1 = 0.0, 0.0, 0.0, 0.0
        for bx, by, bw, bh in boxes:
            x0, y0 = min(x0, bx), min(y0, by)
            x1, y1 = max(x1, bx + bw), max(y1, by + bh)
        x0, y0 = max(x0, -vw), max(y0, -vh)
        x1, y1 = min(x1, 2 * vw), min(y1, 2 * vh)
        return (math.floor(x0), math.floor(y0), max(1, math.ceil(x1 - x0)), max(1, math.ceil(y1 - y0)))

    # -- what each node offers ---------------------------------------------
    def colour_of(self, n):
        """``(property, Color tuple, where)`` of the item's own colour, or None.
        *where* is ``"node"`` or the id of the LabelSettings it comes from."""
        if n.type == "ColorRect":
            return ("color", n.prop("color", (1.0, 1.0, 1.0, 1.0)), "node")
        if n.type == "Label":
            ls = self.resource(n.prop("label_settings"))
            if ls and ls[0] == "sub":
                v = ls[1].props.get("font_color")
                return ("font_color", parse_value(v[0]) if v else (1.0, 1.0, 1.0, 1.0),
                        parse_value(ls[1].attrs.get("id", '""')))
            return ("theme_override_colors/font_color",
                    n.prop("theme_override_colors/font_color", (1.0, 1.0, 1.0, 1.0)), "node")
        if n.type == "RichTextLabel":
            return ("theme_override_colors/default_color",
                    n.prop("theme_override_colors/default_color", (1.0, 1.0, 1.0, 1.0)), "node")
        return None

    def info(self, n):
        """What the page lists for node *n*."""
        own = self.colour_of(n)
        shared = 0
        if own and own[2] != "node":
            shared = sum(1 for m in self.nodes if m.type == "Label" and
                         m.prop("label_settings") == ("sub", own[2]))
        text = n.prop("text") if n.type in _TEXT_TYPES else None
        movable = n.kind in ("control", "node2d") and not n.why_fixed
        rotated = not _axis_aligned(n.xform)
        return {
            "path": n.path, "name": n.name, "type": n.type or "Node", "depth": n.depth,
            "box": [round(v, 2) for v in n.box] if n.box else None,
            "visible": n.visible, "shown": n.drawn,
            "movable": movable,
            "resizable": movable and bool(n.box) and not rotated,
            "fixed": n.why_fixed,
            "rotated": rotated,
            "colour": _hex(own[1]) if own else "",
            "colour_alpha": round(float((list(own[1]) + [1, 1, 1, 1])[3]), 3) if own else 1.0,
            "colour_shared": shared,
            "tint": _hex(n.prop("modulate", (1.0, 1.0, 1.0, 1.0))),
            "text": text if isinstance(text, str) else "",
            "picture": self._picture_rel(n),
        }

    def _picture_rel(self, n):
        p = None
        if n.type in ("TextureRect", "NinePatchRect"):
            got = self.resource(n.prop("texture"))
            p = got[1] if got and got[0] == "ext" else None
        elif n.type in ("Sprite2D", "AnimatedSprite2D"):
            f = self.sprite_texture(n)
            if f:
                p = "res://" + os.path.relpath(f, self.project).replace(os.sep, "/")
        elif n.type == "VideoStreamPlayer":
            got = self.resource(n.prop("stream"))
            p = got[1] if got and got[0] == "ext" else None
        return p[len("res://"):] if isinstance(p, str) and p.startswith("res://") else ""

    # -- edits --------------------------------------------------------------
    def set_props(self, section, changes):
        """Rewrite *section*'s properties: ``{key: raw text or None}`` (None
        drops the line, so Godot uses its default).  Returns the new text; the
        scene is read again from it."""
        text = self.text
        edits = []                     # (start, end, replacement)
        add = []
        for key, raw in changes.items():
            got = section.props.get(key)
            if got:
                _v, s, e = got
                if raw is None:
                    e2 = e + 1 if text[e:e + 1] == "\n" else e
                    edits.append((s, e2, ""))
                else:
                    edits.append((s, e, "%s = %s" % (key, raw)))
            elif raw is not None:
                add.append("%s = %s" % (key, raw))
        if add:
            # after the section's last property (or its header)
            last = max([e for _v, _s, e in section.props.values()] or
                       [section.start + len(section.header)])
            edits.append((last, last, "\n" + "\n".join(add)))
        for s, e, rep in sorted(edits, key=lambda t: t[0], reverse=True):
            text = text[:s] + rep + text[e:]
        self.text = text
        self._parse()
        return text

    def node(self, path):
        n = self.by_path.get(path)
        if n is None:
            raise SceneError("There is no item %s in this scene any more." % path)
        return n

    def move(self, path, dx, dy):
        """Move the item by (*dx*, *dy*) screen pixels."""
        n = self.node(path)
        if n.why_fixed:
            raise SceneError(n.why_fixed)
        parent = self.by_path.get(n.parent) if n.parent is not None else None
        pinv = invert(parent.xform if parent is not None and n.kind != "layer" else IDENT)
        if pinv is None:
            raise SceneError("Its parent is scaled to nothing, so it cannot be moved.")
        lx = pinv[0] * dx + pinv[2] * dy
        ly = pinv[1] * dx + pinv[3] * dy
        if n.kind == "control":
            if "offset_left" not in n.section.props and "position" in n.section.props:
                x, y = n.prop("position", (0.0, 0.0))[:2]
                return self.set_props(n.section, {"position": fmt_vec2((x + lx, y + ly))})
            ch = {}
            for k, d in (("offset_left", lx), ("offset_right", lx),
                         ("offset_top", ly), ("offset_bottom", ly)):
                if d:           # a value that does not change keeps its line (or its absence)
                    ch[k] = fmt_float((n.prop(k, 0.0) or 0.0) + d)
            return self.set_props(n.section, ch) if ch else None
        if n.kind == "node2d":
            x, y = n.prop("position", (0.0, 0.0))[:2]
            return self.set_props(n.section, {"position": fmt_vec2((x + lx, y + ly))})
        raise SceneError("A %s has no place on the screen to move." % (n.type or "node"))

    def set_box(self, path, x, y, w, h):
        """Put the item's screen box at (*x*, *y*) with size *w* x *h* (screen
        pixels).  A UI item gets a new size; a 2D picture is scaled."""
        n = self.node(path)
        if n.why_fixed:
            raise SceneError(n.why_fixed)
        if not n.box:
            raise SceneError("It draws nothing, so it has no box to change.")
        bx, by, bw, bh = n.box
        w, h = max(float(w), 1.0), max(float(h), 1.0)
        if abs(w - bw) > 0.01 or abs(h - bh) > 0.01:
            if not _axis_aligned(n.xform):
                raise SceneError("It is turned, so it can be moved but not resized here.")
            sx_g, sy_g = n.xform[0], n.xform[3]
            if n.kind == "control":
                dw = (w - bw) / sx_g if sx_g else 0.0
                dh = (h - bh) / sy_g if sy_g else 0.0
                if "offset_right" not in n.section.props and "size" in n.section.props:
                    sw, sh = n.prop("size", (0.0, 0.0))[:2]
                    self.set_props(n.section, {"size": fmt_vec2((sw + dw, sh + dh))})
                else:
                    self.set_props(n.section, {
                        "offset_right": fmt_float((n.prop("offset_right", 0.0) or 0.0) + dw),
                        "offset_bottom": fmt_float((n.prop("offset_bottom", 0.0) or 0.0) + dh)})
                if n.type == "TextureRect" and not n.prop("expand_mode", 0):
                    ts = self._tex_size(n.prop("texture"))
                    if ts and (w / abs(sx_g or 1) < ts[0] - 0.5 or h / abs(sy_g or 1) < ts[1] - 0.5):
                        # smaller than its picture: let the picture shrink with it
                        self.set_props(self.node(path).section, {"expand_mode": "1"})
            else:
                sc = n.prop("scale", (1.0, 1.0))
                self.set_props(n.section, {"scale": fmt_vec2(
                    (sc[0] * (w / bw if bw else 1.0), sc[1] * (h / bh if bh else 1.0)))})
            n = self.node(path)
        nbx, nby = n.box[0], n.box[1]
        if abs(x - nbx) > 0.01 or abs(y - nby) > 0.01:
            self.move(path, x - nbx, y - nby)
        return self.text

    def set_colour(self, path, hex_rgb, alpha=None):
        """Give the item's own colour (a ColorRect's fill, a line of text's
        colour) the value *hex_rgb* (``#rrggbb``)."""
        n = self.node(path)
        own = self.colour_of(n)
        if own is None:
            raise SceneError("A %s has no color of its own; use Tint instead." % (n.type or "node"))
        key, cur, where = own
        a = (list(cur) + [1.0] * 4)[3] if alpha is None else float(alpha)
        val = fmt_color(_rgb(hex_rgb) + (a,))
        if where == "node":
            return self.set_props(n.section, {key: val})
        return self.set_props(self.sub[where], {key: val})

    def set_tint(self, path, hex_rgb, alpha=None):
        """The item's ``modulate``: its colours and its children's multiplied
        by *hex_rgb*; white takes the line out again."""
        n = self.node(path)
        cur = n.prop("modulate", (1.0, 1.0, 1.0, 1.0))
        a = (list(cur) + [1.0] * 4)[3] if alpha is None else float(alpha)
        rgb = _rgb(hex_rgb)
        if rgb == (1.0, 1.0, 1.0) and a >= 0.9999:
            return self.set_props(n.section, {"modulate": None})
        return self.set_props(n.section, {"modulate": fmt_color(rgb + (a,))})

    def set_visible(self, path, on):
        n = self.node(path)
        return self.set_props(n.section, {"visible": None if on else "false"})

    def set_text(self, path, value):
        n = self.node(path)
        if n.type not in _TEXT_TYPES:
            raise SceneError("Only a line of text has words to change.")
        return self.set_props(n.section, {"text": '"%s"' % value.replace("\\", "\\\\").replace('"', '\\"')})

    def save(self):
        """Write the scene back. Through a temporary file, so a half-written
        scene is never left behind and a hard-linked copy of the project
        keeps its own file."""
        tmp = self.path + ".pad-tmp"
        with open(tmp, "w", encoding="utf-8", newline="") as f:
            f.write(self.text)
        os.replace(tmp, self.path)

    # -- preview ------------------------------------------------------------
    def render(self, cache=None, highlight=None, area=None):
        """The scene drawn as saved: a Pillow RGBA image of *area*
        (``(x, y, w, h)``; :meth:`bounds` when not given)."""
        return Renderer(self, cache if cache is not None else {}).draw(area)

    def render_layers(self, cache=None, area=None):
        """Every item of the scene by itself (PAD-2354), drawn as :meth:`render` draws it:
        ``(backdrop, [(path, picture, (x, y, w, h))])``, bottom to top, each cropped to what
        it shows; the places count from the corner of *area*."""
        from PIL import Image
        from . import scene_layers
        bx, by, bw, bh = area or self.bounds()
        size = (max(bw, 1), max(bh, 1))
        drawn = Renderer(self, cache if cache is not None else {}).layers((bx, by), size)
        return (Image.new("RGB", size, (0, 0, 0)),
                scene_layers.pack(((n.path, img, x, y) for n, img, x, y in drawn), size))


class OriginalScene(Scene):
    """The scene as it came off the card, for the wipe (PAD-2298): the
    recovered text, and the pictures, fonts and videos the project replaced
    read from their kept copies.  Only ever drawn, never saved."""

    def __init__(self, project, rel, assets):
        self.assets = assets
        super().__init__(project, rel, original_text(project, rel.replace("\\", "/")))

    def res_path(self, res):
        p = super().res_path(res)
        if p is None:
            return None
        kept = os.path.join(self.project, ORIGINAL_DIR, *res[len("res://"):].split("/"))
        return kept if os.path.isfile(kept) else staged_originals.pristine_path(self.assets, p)

    def save(self):
        raise SceneError("The original scene is only for looking at.")


def union(a, b):
    """The smallest ``(x, y, w, h)`` that holds both."""
    x, y = min(a[0], b[0]), min(a[1], b[1])
    return (x, y, max(a[0] + a[2], b[0] + b[2]) - x, max(a[1] + a[3], b[1] + b[3]) - y)


# --------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------

def _stamp(path):
    """A picture replaced on the Images tab keeps its path; this tells the two apart."""
    try:
        st = os.stat(path) if path else None
    except OSError:
        st = None
    return (st.st_mtime_ns, st.st_size) if st else None


def _rgb(hex_rgb):
    h = (hex_rgb or "#ffffff").lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    if not re.match(r'^[0-9a-fA-F]{6}$', h):
        raise SceneError("%s is not a color." % hex_rgb)
    return tuple(int(h[i:i + 2], 16) / 255.0 for i in (0, 2, 4))


def _hex(c):
    if not isinstance(c, tuple) or len(c) < 3:
        return "#ffffff"
    return "#%02x%02x%02x" % tuple(max(0, min(255, int(round(float(v) * 255)))) for v in c[:3])


_SIZE_CACHE = {}


def _image_size(path):
    try:
        key = (path, os.path.getmtime(path))
    except OSError:
        return None
    got = _SIZE_CACHE.get(key)
    if got is None:
        try:
            from PIL import Image
            with Image.open(path) as im:
                got = im.size
        except Exception:                                # noqa: BLE001
            got = ()
        _SIZE_CACHE[key] = got
    return got or None


def _dict_blocks(text):
    """The ``{...}`` items of the list *text* starts in, each whole with what is inside it."""
    out, depth, start = [], 0, 0
    for m in re.finditer(r'"(?:[^"\\]|\\.)*"|[\[\]{}]', text):
        c = m.group(0)
        if c in "{[":
            if depth == 0:
                start = m.start()
            depth += 1
        elif c in "}]":
            depth -= 1
            if depth < 0:
                break
            if depth == 0 and c == "}":
                out.append(text[start:m.end()])
    return out


def _first_frame(text, anim, resolve):
    """The first frame's picture of animation *anim* in a SpriteFrames body."""
    m = re.search(r'animations\s*=\s*\[', text)
    if not m:
        return None
    blocks = _dict_blocks(text[m.end():])
    named = [b for b in blocks if (re.search(r'"name":\s*&?"([^"]*)"', b) or [None, None])[1] == anim]
    for b in named[:1] + blocks:
        for r in re.finditer(r'"texture":\s*ExtResource\("([^"]+)"\)', b):
            got = resolve(r.group(1))
            if got:
                return got
    return None


def find_projects(assets_dir):
    """``[project folder]`` of the project's recovered Godot projects."""
    from ..plugins.stern import spike3_godot_project as gp
    return [p for p, _card, _engine in gp.find_projects(assets_dir)]


def list_scenes(project):
    """``[{rel, nodes, changed}]`` of every text scene in *project*, the main
    scene first, then by path."""
    out = []
    orig = os.path.join(project, ORIGINAL_DIR)
    main = main_uid = ""
    try:
        with open(os.path.join(project, "project.godot"), encoding="utf-8",
                  errors="replace") as f:
            m = re.search(r'^run/main_scene="(res|uid)://([^"]+)"', f.read(), re.M)
            if m and m.group(1) == "res":
                main = m.group(2)
            elif m:
                main_uid = "uid://" + m.group(2)
    except OSError:
        pass
    for root, dirs, files in os.walk(project):
        dirs[:] = sorted(d for d in dirs if not d.startswith("."))
        for fn in sorted(files):
            if not fn.endswith(".tscn"):
                continue
            path = os.path.join(root, fn)
            rel = os.path.relpath(path, project).replace(os.sep, "/")
            base = os.path.join(orig, *rel.split("/"))
            try:
                with open(path, "rb") as f:
                    data = f.read()
            except OSError:
                continue
            changed = False
            if os.path.isfile(base):
                try:
                    with open(base, "rb") as f:
                        changed = f.read() != data
                except OSError:
                    pass
            types = set(_NODE_TYPE.findall(data))
            if not types or types <= _SILENT:
                continue        # only sound, timers and the like: nothing to draw
            if main_uid and not main:
                head = data[:300]
                if ('uid="%s"' % main_uid).encode() in head:
                    main = rel
            out.append({"rel": rel, "nodes": data.count(b"\n[node "),
                        "changed": changed, "main": rel == main})
    out.sort(key=lambda r: (not r["main"], r["rel"]))
    return out


def original_text(project, rel):
    """The scene as Extract recovered it (or None)."""
    p = os.path.join(project, ORIGINAL_DIR, *rel.split("/"))
    try:
        with open(p, encoding="utf-8", newline="") as f:
            return f.read()
    except OSError:
        return None


# --------------------------------------------------------------------------
# drawing
# --------------------------------------------------------------------------

_DEFAULT_FONT_COLOUR = (1.0, 1.0, 1.0, 1.0)


class Renderer:
    def __init__(self, scene, cache):
        self.s = scene
        self.cache = cache

    def draw(self, area=None):
        from PIL import Image
        bx, by, bw, bh = area or self.s.bounds()
        size = (max(bw, 1), max(bh, 1))
        canvas = Image.new("RGBA", size, (0, 0, 0, 255))
        for _n, img, px, py in self.layers((bx, by), size):
            layer = Image.new("RGBA", size, (0, 0, 0, 0))
            layer.paste(img, (px, py))
            canvas.alpha_composite(layer)
        return canvas

    def layers(self, origin, size):
        """Each item drawn, bottom to top, as ``(node, RGBA picture, x, y)`` on a picture of
        *size* whose top-left corner is at *origin*."""
        self.origin = origin
        self.size = size
        for n in self.s.nodes:
            if not n.drawn:
                continue
            try:
                got = self._node(n)
            except Exception:                            # noqa: BLE001
                continue            # one item it can't draw never loses the rest
            if got is not None:
                yield (n,) + got

    # one item: drawn in its own space, then placed
    def _node(self, n):
        r = self.s.item_rect(n)
        if r is None:
            return
        x, y, w, h = r
        if w < 1 or h < 1:
            return
        iw, ih = int(math.ceil(w)), int(math.ceil(h))
        if iw * ih > 40_000_000:
            return
        img = self._item(n, iw, ih)
        if img is None:
            return
        mod = n.modulate
        sm = n.prop("self_modulate", (1.0, 1.0, 1.0, 1.0))
        tint = tuple(mod[i] * (list(sm) + [1.0] * 4)[i] for i in range(4))
        if any(abs(v - 1.0) > 1e-4 for v in tint):
            img = _multiply(img, tint)
        return self._placed(img, mul(n.xform, translate(x, y)), w, h)

    def _placed(self, img, m, w, h):
        """*img* where it lands on the picture: ``(picture, x, y)``, None when it is off it."""
        from PIL import Image
        ox, oy = self.origin
        m = mul(translate(-ox, -oy), m)
        sx = w / img.size[0]
        sy = h / img.size[1]
        m = mul(m, scale(sx, sy))
        if _axis_aligned(m) and m[0] > 0 and m[3] > 0:
            tw = max(1, int(round(img.size[0] * m[0])))
            th = max(1, int(round(img.size[1] * m[3])))
            px, py = int(round(m[4])), int(round(m[5]))
            if px >= self.size[0] or py >= self.size[1] or px + tw <= 0 or py + th <= 0:
                return None
            if (tw, th) != img.size:
                img = img.resize((tw, th), Image.BILINEAR)
            return img, px, py
        inv = invert(m)
        if inv is None:
            return None
        out = img.transform(self.size, Image.AFFINE,
                            (inv[0], inv[2], inv[4], inv[1], inv[3], inv[5]),
                            resample=Image.BILINEAR)
        return out, 0, 0

    def _texture(self, path):
        from PIL import Image
        if not path:
            return None
        key = ("tex", path, _stamp(path))
        if key not in self.cache:
            try:
                with Image.open(path) as im:
                    self.cache[key] = im.convert("RGBA")
            except Exception:                            # noqa: BLE001
                self.cache[key] = None
        return self.cache[key]

    def _item(self, n, w, h):
        from PIL import Image
        t = n.type
        s = self.s
        if t == "ColorRect":
            c = n.prop("color", (1.0, 1.0, 1.0, 1.0))
            return Image.new("RGBA", (w, h), _rgba8(c))
        if t in ("TextureRect", "NinePatchRect", "TextureButton"):
            key = "texture" if t != "TextureButton" else "texture_normal"
            got = s.resource(n.prop(key))
            tex = self._texture(s.res_path(got[1]) if got and got[0] == "ext" else None)
            if tex is None:
                return None
            return _stretch(tex, w, h, int(n.prop("stretch_mode", 0) or 0) if t == "TextureRect" else 0,
                            n.prop("flip_h", False) is True, n.prop("flip_v", False) is True)
        if t in ("Sprite2D", "AnimatedSprite2D"):
            tex = self._texture(s.sprite_texture(n))
            if tex is None:
                return None
            if t == "Sprite2D":
                hf = max(int(n.prop("hframes", 1) or 1), 1)
                vf = max(int(n.prop("vframes", 1) or 1), 1)
                fr = int(n.prop("frame", 0) or 0)
                cw, chh = tex.size[0] // hf, tex.size[1] // vf
                if hf > 1 or vf > 1:
                    cx, cy = (fr % hf) * cw, (fr // hf) * chh
                    tex = tex.crop((cx, cy, cx + cw, cy + chh))
            if n.prop("flip_h", False) is True:
                tex = tex.transpose(Image.FLIP_LEFT_RIGHT)
            if n.prop("flip_v", False) is True:
                tex = tex.transpose(Image.FLIP_TOP_BOTTOM)
            return tex
        if t == "VideoStreamPlayer":
            got = s.resource(n.prop("stream"))
            frame = self._video_frame(s.res_path(got[1]) if got and got[0] == "ext" else None)
            if frame is None:
                return Image.new("RGBA", (w, h), (24, 24, 32, 255))
            return frame.resize((w, h), Image.BILINEAR)
        if t == "Panel":
            return Image.new("RGBA", (w, h), _panel_colour(s, n))
        if t in _TEXT_TYPES:
            return self._text(n, w, h)
        return None

    def _video_frame(self, path):
        from PIL import Image
        if not path:
            return None
        key = ("vid", path, _stamp(path))
        if key in self.cache:
            return self.cache[key]
        self.cache[key] = None
        try:
            from . import audio
            ff = audio.find_ffmpeg()
        except Exception:                                # noqa: BLE001
            ff = shutil.which("ffmpeg")
        if not ff:
            return None
        try:
            from .. import compat
            kw = compat.no_window_kwargs() if hasattr(compat, "no_window_kwargs") else {}
        except Exception:                                # noqa: BLE001
            kw = {}
        try:
            out = subprocess.run([ff, "-v", "quiet", "-i", path, "-frames:v", "1",
                                  "-f", "image2pipe", "-vcodec", "png", "-"],
                                 capture_output=True, timeout=20, **kw).stdout
            import io
            self.cache[key] = Image.open(io.BytesIO(out)).convert("RGBA") if out else None
        except Exception:                                # noqa: BLE001
            self.cache[key] = None
        return self.cache[key]

    def _font(self, n, size):
        return self.s.font_for(n, size, self.cache)

    def _text(self, n, w, h):
        from PIL import Image, ImageDraw
        text, size, colour, osz, ocol, align_h, align_v = self.s.text_style(n)
        if not text.strip():
            return None
        font = self._font(n, max(size, 1))
        img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        lines = text.split("\n")
        if int(n.prop("autowrap_mode", 0) or 0):
            lines = [ln for raw in lines for ln in _wrap(d, raw, font, w)]
        try:
            asc, desc = font.getmetrics()
        except Exception:                                # noqa: BLE001
            asc, desc = size, size // 4
        lh = asc + desc
        total = lh * len(lines)
        y0 = 0 if align_v == 0 else (h - total) / 2.0 if align_v == 1 else h - total
        for i, ln in enumerate(lines):
            tw = d.textlength(ln, font=font)
            x0 = 0 if align_h == 0 else (w - tw) / 2.0 if align_h == 1 else w - tw
            d.text((x0, y0 + i * lh), ln, font=font, fill=_rgba8(colour),
                   stroke_width=max(osz // 2, 0), stroke_fill=_rgba8(ocol) if osz else None)
        return img


def _controlish(n):
    """Whether node *n* is a UI item (a Control) rather than a 2D one."""
    t = n.type
    if t in CONTROL_TYPES or t.endswith("Container") or t.endswith("Separator"):
        return True
    if t in NODE2D_TYPES or t in NON_CANVAS:
        return False
    return "layout_mode" in n.section.props or any(k.startswith("offset_") for k in n.section.props)


def _fit_axis(flags, room, need):
    """(size, offset) of an item across *room* by its size flags: fill it, or
    keep its minimum *need* at the start, the centre or the end."""
    if flags & SIZE_FILL:
        return room, 0.0
    if flags & SIZE_SHRINK_CENTER:
        return need, (room - need) / 2.0
    if flags & SIZE_SHRINK_END:
        return need, room - need
    return need, 0.0


def _wrap(d, text, font, width):
    out, cur = [], ""
    for word in text.split(" "):
        trial = word if not cur else cur + " " + word
        if cur and d.textlength(trial, font=font) > width:
            out.append(cur)
            cur = word
        else:
            cur = trial
    out.append(cur)
    return out


def _ttf_for(path, cache):
    """A font file Pillow can open: WOFF2 is unpacked to TTF when fontTools is
    there (Pillow's FreeType reads TTF, OTF and WOFF)."""
    if not path.lower().endswith(".woff2"):
        return path
    key = ("woff2", path, _stamp(path))
    if key in cache:
        return cache[key]
    import io
    try:
        from fontTools.ttLib import TTFont
        f = TTFont(path)
        f.flavor = None
        buf = io.BytesIO()
        f.save(buf)
        buf.seek(0)
        cache[key] = buf
    except Exception:                                    # noqa: BLE001
        cache[key] = path
    return cache[key]


def _rgba8(c):
    c = (list(c) if isinstance(c, tuple) else [1.0, 1.0, 1.0]) + [1.0] * 4
    return tuple(max(0, min(255, int(round(float(v) * 255)))) for v in c[:4])


def _panel_colour(scene, n):
    ref = n.prop("theme_override_styles/panel")
    got = scene.resource(ref)
    if got and got[0] == "sub" and "bg_color" in got[1].props:
        return _rgba8(parse_value(got[1].props["bg_color"][0]))
    if got and got[0] == "sub" and got[2] == "StyleBoxEmpty":
        return (0, 0, 0, 0)
    return (26, 26, 26, 153)          # Godot's default panel: 0.1 grey at 60 %


def _multiply(img, tint):
    from PIL import Image
    r, g, b, a = img.split()
    bands = []
    for band, k in zip((r, g, b, a), tint):
        k = max(0.0, min(float(k), 4.0))
        bands.append(band.point(lambda v, k=k: min(255, int(v * k))))
    return Image.merge("RGBA", bands)


def _stretch(tex, w, h, mode, flip_h, flip_v):
    from PIL import Image
    if flip_h:
        tex = tex.transpose(Image.FLIP_LEFT_RIGHT)
    if flip_v:
        tex = tex.transpose(Image.FLIP_TOP_BOTTOM)
    tw, th = tex.size
    if mode == 0 or tw == 0 or th == 0:                # scale
        return tex.resize((w, h), Image.BILINEAR) if (tw, th) != (w, h) else tex
    out = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    if mode == 1:                                      # tile
        for yy in range(0, h, th):
            for xx in range(0, w, tw):
                out.paste(tex, (xx, yy))
        return out
    if mode in (2, 3):                                 # keep / keep centred
        at = (0, 0) if mode == 2 else ((w - tw) // 2, (h - th) // 2)
        out.paste(tex, at)
        return out
    k = min(w / tw, h / th) if mode in (4, 5) else max(w / tw, h / th)
    nw, nh = max(1, int(round(tw * k))), max(1, int(round(th * k)))
    t2 = tex.resize((nw, nh), Image.BILINEAR)
    at = (0, 0) if mode == 4 else ((w - nw) // 2, (h - nh) // 2)
    out.paste(t2, at)
    return out
