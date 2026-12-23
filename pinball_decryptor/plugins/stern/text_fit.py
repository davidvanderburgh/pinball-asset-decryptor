"""PAD-2336 Does a line of other words fit where the game draws it?

Measured with the scene's own font, box and flags, by the rules of :mod:`.scene_render`.  Stern's own words often reach
past the box they are declared in, so a line may be as wide and as tall as the box or as the words it replaces,
whichever is more.
"""

import re

from . import fontrender, scene_render
from ...core.text_manifest import escape_cell
from ...core.translate import spread

#: the answers of :meth:`Fitter.check`, best first
FITS, SHRINK, MAYBE, LETTERS, LONG = "", "shrink", "maybe", "letters", "long"
#: the smallest a line is made, percent of its size
SMALLEST = 60
#: a line in no box we know may be this much longer than the original's
LONGER = 1.1

_CODE = re.compile(r"%P\d+(?:/[^/%]*)*/%|%[-+ #0,']*\d*(?:\.\d+)?(?:hh|h|ll|l|z|j|t)?([a-zA-Z])")


def _filled(text):
    """*text* with something the width of what the game puts in it."""
    return _CODE.sub(lambda m: "" if m.group(1) is None else "WWWWWW" if m.group(1) in "sc" else "88", text)


class Fitter:
    """Measures lines for one extracted project."""

    def __init__(self, assets_dir):
        self._fonts = {f["key"]: f for f in fontrender.load_fonts(assets_dir)}
        self._draws = {}
        self._scenes = scene_render.load_layouts(assets_dir)
        #: words the game program may also find a text box by: they stay English there
        self.names = scene_render.box_names(assets_dir)
        for path, layout in self._scenes.items():
            for d in (layout or {}).get("texts") or ():
                if d.get("text"):
                    self._draws.setdefault((path, escape_cell(d["text"])), {})[self._same(d)] = d
        # the layout is one moment of a scene: a box it leaves out is measured as the whole scene has it
        seen = set(self._draws)
        for path, d in scene_render.tree_texts(assets_dir):
            key = (path, escape_cell(d["text"]))
            if path in self._scenes and key not in seen:
                self._draws.setdefault(key, {})[self._same(d)] = d
        self._draws = {k: list(v.values()) for k, v in self._draws.items()}

    @staticmethod
    def _same(d):
        """Draws that measure alike (one a key frame) are measured once."""
        L, T, R, B = (list(d.get("rect") or ()) + [0, 0, 0, 0])[:4]
        return (d["text"], round(R - L, 1), round(B - T, 1), d.get("font"), d.get("font_px"), bool(d.get("fit")),
                tuple(d.get("flags") or ()), d.get("line"), tuple(d.get("spacing") or ()))

    def drawn(self, path, original):
        """False when scene *path* is known and draws no such line: a name its nodes go by, not words to read."""
        return path not in self._scenes or (path, original) in self._draws

    def boxes(self, path, original):
        """The text boxes that hold *original* in scene *path*."""
        return self._draws.get((path, original), [])

    def _size(self, d, font, text, width):
        """``(width, height)`` of *text* in box *d*, wrapped at *width* where the box wraps."""
        measure = scene_render._measure(font, scene_render.ink_maker(font, d), scene_render.letter_spacing(d))
        line_h = float(d.get("line") or 0) or float(font.get("ascent", 0) + font.get("descent", 0))
        L, T, R, B = (list(d.get("rect") or ()) + [0, 0, 0, 0])[:4]
        multiline, wrap = scene_render._text_modes(d, B - T, line_h)
        lines = scene_render.text_lines(text if multiline else text.replace("\n", " "), width, wrap, measure)
        step = line_h + float((list(d.get("spacing") or ()) + [0])[0] or 0)
        return max(measure(s) for s in lines), (len(lines) - 1) * step + line_h

    def _percent(self, d, words):
        """How big *words* can be drawn in box *d*, in percent of its size, or None when its font lacks a letter."""
        font = fontrender.font_at_size(self._fonts.get(d.get("font") or ""), d.get("font_px") or 0)
        if not font or not font.get("glyphs"):
            return 0
        glyphs = font["glyphs"]
        have = set(d["text"])
        if any(ord(c) not in glyphs and c not in have for c in words if not c.isspace()):
            return None
        L, T, R, B = (list(d.get("rect") or ()) + [0, 0, 0, 0])[:4]
        was_w, was_h = self._size(d, font, _filled(d["text"]), R - L)
        most_w, most_h = max(R - L, was_w), max(B - T, was_h)
        for pct in range(100, SMALLEST - 1, -5):
            w, h = self._size(d, font, words, most_w * 100.0 / pct)
            if w * pct <= most_w * 100.0 + 0.5 and h * pct <= most_h * 100.0 + 0.5:
                return pct
        return 0

    def _in_boxes(self, boxes, words):
        """``(answer, percent)`` for *words* in every one of *boxes*."""
        size, shrunk = 100, False
        for d in boxes:
            pct = self._percent(d, words)
            if pct is None:
                return LETTERS, 100
            if not pct:
                return LONG, 100
            if d.get("fit"):                            # ScaleToBounds: the game does it by itself
                shrunk = shrunk or pct < 100
            else:
                size = min(size, pct)
        return (SHRINK if size < 100 or shrunk else FITS), size

    def check(self, path, original, words, stand_ins=()):
        r"""How *words* go where the game shows *original*: ``{"words", "state", "size"}``, *words* with the line breaks
        (``\n``) that suit the box.  *stand_ins* are the ``(scene path, original)`` of the boxes the game fills with a
        line of its program.  Words that hold a break already are the user's own, and keep them."""
        own = "\\n" in words
        boxes = self.boxes(path, original)
        scene = bool(boxes)
        for p, o in () if scene else stand_ins:
            boxes = boxes + self.boxes(p, o)
        flat = words.replace("\\n", "\n")
        if not boxes:
            longest = max(len(s) for s in _filled(original.replace("\\n", "\n")).split("\n"))
            state = FITS if max(len(s) for s in _filled(flat).split("\n")) <= max(longest * LONGER, longest + 1) else MAYBE
            return {"words": words, "state": state, "size": 100}
        tries = [flat]
        if scene and not own:
            n = max(d["text"].count("\n") for d in boxes) + 1
            if n > 1:
                tries = ["\n".join(spread(flat, k)) for k in range(n, 0, -1)]
        best = None
        for t in tries:
            state, size = self._in_boxes(boxes, _filled(t))
            if not scene and size < 100:                # only a scene's own line can be made smaller
                state, size = LONG, 100
            got = {"words": t.replace("\n", "\\n"), "state": state, "size": size}
            order = ((FITS, SHRINK, LETTERS, LONG).index(state), -size)
            if best is None or order < best[0]:
                best = (order, got)
        return best[1]
