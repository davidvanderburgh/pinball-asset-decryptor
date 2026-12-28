"""Two extracted projects compared by what they show (Project > Compare projects).

Simon (2026-12-22): "I think having a function in PAD to compare two extracted images would be
very useful ... we would need to compare everything from check box selections.  We would need to
have a report facility".  Pictures and scenes so far; the rest follow.

The Compare tab (:mod:`.folder_compare`) lists the files whose BYTES differ.  Between two built
cards, or two versions of a game, that is nearly every file: a Write saves each picture again and
an extract names a picture after its bytes.  So here

* a picture is paired by where the card keeps it (:func:`.mod_transfer._image_rel_remap`), then by
  the part of a scene that draws it, and the two are compared by eye: their pixels, small;
* a scene is paired by its path and its parts by their id, and a part is compared by what it draws
  on the screen: a 632 pixel picture at 100% and a 416 pixel one at 152% are the same size;
* a theme is paired by its name, and compared by what it shows in its own way: its scenes, fonts,
  video look, videos and music mode (Simon, 2026-12-23: "we should have a facility to compare and
  merge themes too");
* with a project of the stock game beside each, a difference also says who made it: this project,
  the other one, both, or the maker between two versions of the game.

Nothing is ever written into either folder: the edits a scene already shows are worked out
without keeping the finding (:func:`_edits_to_draw`), which the Scenes tab does keep.
"""
import base64
import html
import io
import math
import os
import re
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

from . import mod_transfer as MT
from . import staged_originals
from . import theme_dates
from .project_layout import STERN

#: what a comparison can take in, in the order the window lists them: ``(key, label, ready)``
KINDS = (("pictures", "Pictures", True), ("scenes", "Scenes", True), ("themes", "Themes", True), ("text", "Text", True),
         ("video", "Videos", True), ("audio", "Audio and music modes", True),
         ("service", "Service menu and options", True), ("modes", "Modes", True))

#: the parts only a Stern project holds.
#: parity: only Stern's Extract writes the scene lists these read; the Godot and Unity games keep scenes
#: in formats of their own, and the other makers' modes are kept per game in the app, not per project
STERN_KINDS = ("scenes", "themes", "modes")

#: who made a difference -> the words for it
WHO = {"here": "Project A", "there": "Project B", "both": "Both projects",
       "game": "The game's maker", "": ""}

THREADS = 8
#: the longest side two pictures are compared at
EYE = 256
#: how far apart (0-255, over the pixels either picture covers) reads as another picture: a card's
#: own picture format and a re-save stay under both
MEAN_OFF, FAR_OFF, FAR_SHARE = 9.0, 48, 0.04
#: and how much of a picture can be another tint: a lit button on a dark, gray desk is little of it
TINT_OFF, TINT_SHARE, TINT_FAINT = 24, 0.002, 2.0
#: shapes this alike (correlation of brightness) with other colours are a recolour
ALIKE = 0.80
#: a place or a size is another one past this many pixels, or this share of the part's size
PIXELS, SHARE = 1.0, 0.004


class CompareError(Exception):
    """Why two folders cannot be compared, in the user's words."""


class Cancelled(Exception):
    pass


# ------------------------------------------------------------------ one project
class Side:
    """One project folder as a comparison reads it.  *as_extracted*: as it came off its card,
    whatever was edited in it since (a stock project is a reference, not a mod).  *folder* can be the
    project as one of its themes shows it (``scene_edit.ThemeDir``); *trees* its scenes, read already;
    *maker* whose project it is, where nothing in the folder says."""

    def __init__(self, folder, as_extracted=False, trees=None, maker=""):
        from ..plugins.stern import scene_edit, scene_render
        from .project_layout import Layout
        self.folder = scene_edit.theme_dir(os.path.normpath(folder), getattr(folder, "theme", 1))
        self.as_extracted = as_extracted
        self.layout = Layout(self.folder, maker)
        self.trees = scene_edit.trees_of(self.folder) if trees is None else trees
        self.edits = {} if as_extracted else scene_edit.load_shown(self.folder)
        self.sizes = scene_render.picture_sizes(self.folder)
        if as_extracted:
            self.picks = {}
            mine = None if self.layout.listed else set(self.layout.files("image"))
            for key in staged_originals.snapshot_rels(self.folder):
                rel = self.layout.rel(key.replace("\\", "/"))
                if rel is not None and (mine is None or rel in mine):
                    self.picks[rel] = {"path": staged_originals.snapshot_path(self.folder, key), "keep": True}
        else:
            self.picks = scene_render.pending_pictures(self.folder, prefix=self.layout.prefix) or {}
        self._man, self._size, self._ink, self._fonts, self._line_fonts = {}, {}, {}, None, None
        self._texts = None

    @property
    def name(self):
        """The folder's name with the one above it: every extract is called much the same."""
        up, last = os.path.split(self.folder)
        up = os.path.basename(up)
        return "%s / %s" % (up, last) if up else last

    # -- pictures
    def file(self, rel):
        p = self.picks.get(rel) or {}
        return p.get("path") or self.layout.path(rel)

    def raw(self, rel):
        """Whether the card's own file is what shows: no pick and no colour on it."""
        p = self.picks.get(rel) or {}
        return p.get("colour") is None

    def image(self, rel):
        """The picture as the card shows it: the pick, its size and its colour profile."""
        if not self.layout.listed:
            return self._plain_image(rel)
        from ..plugins.stern import scene_render
        return scene_render._picture(self.folder, rel, {}, self.picks, self.sizes)

    def _plain_image(self, rel):
        """:meth:`image` where a game reads its pictures as ordinary files."""
        from PIL import Image

        from .image import open_picture
        p = self.picks.get(rel) or {}
        try:
            with open_picture(self.file(rel)) as im:
                img = im.convert("RGBA")
        except Exception:                                # noqa: BLE001
            return None
        if p.get("colour") is not None:
            img = p["colour"].apply_image(img).convert("RGBA")
        want = self.place_size(rel) if p.get("path") and not p.get("keep") else None
        if want and tuple(img.size) != tuple(want):
            img = img.resize(tuple(want), Image.LANCZOS)
        return Image.frombytes("RGBA", img.size, img.convert("RGBa").tobytes())     # as _on_gray takes them

    def size(self, rel):
        if rel not in self._size:
            self._size[rel] = self._measure(self.file(rel))
        return self._size[rel]

    def _measure(self, path):
        from .image import open_picture
        try:
            with open_picture(path) as im:
                return tuple(im.size)
        except Exception:                                # noqa: BLE001
            return None

    def place_size(self, rel):
        """The size a build fits a replacement of picture *rel* to."""
        return self.sizes.get(rel) if self.layout.listed else self._measure(self.layout.path(rel))

    def ink(self, font, art):
        """The color the letters of *font* have on the whole, (red, green, blue), in a line drawn with *art* (its
        own copy of the font: the profile and color baked into it), None for the font as it is."""
        key = (font, repr(art))
        if key not in self._ink:
            import numpy as np
            from PIL import Image
            from ..plugins.stern import scene_render
            rel, own, got = "scene_textures/%s.png" % font, scene_render._own_art(art), None
            try:
                im = self.image(rel) if own is None else Image.open(self.file(rel))
                if im is not None:
                    px = np.asarray(im.convert("RGBA"), dtype=np.float32)
                    if own is not None:
                        px = px.copy()
                        px[..., :3] = np.clip(px[..., :3] * np.asarray((own[1] or (1, 1, 1))[:3], np.float32), 0, 255)
                        px = np.asarray(own[0].apply_image(Image.fromarray(px.astype(np.uint8))).convert("RGBA"),
                                        dtype=np.float32)
                    px = px[px[..., 3] > 128][:, :3]
                    got = tuple(float(v) for v in px.mean(axis=0)) if len(px) else None
            except Exception:                            # noqa: BLE001 - not to be read: cannot tell
                got = None
            self._ink[key] = got
        return self._ink[key]

    # -- scenes
    def scene(self, card, profiled=True):
        """*card*'s scene with this project's edits on it, or None.  *profiled* False: its lines
        before the colour profiles switched on for them."""
        if (card, profiled) not in self._man:
            man = self.trees.get(card)
            if isinstance(man, dict) and man.get("root"):
                from ..plugins.stern import scene_edit
                ops = self.edits.get(card)
                if ops:
                    man = scene_edit.apply_manifest(man, _edits_to_draw(self.folder, card, man, ops))[0]
                if not self.as_extracted:
                    if not ops:
                        import copy
                        man = copy.deepcopy(man)         # mark_own writes on it
                    man = scene_edit.mark_own_of(man, self.folder, card) or man
                    man = self._line_colors(man, card, ops or (), profiled)
            else:
                man = None
            self._man[card, profiled] = man
        return self._man[card, profiled]

    def _line_colors(self, man, card, ops, profiled=True):
        """*man* with the colours its lines are given in PAD: the Text tab's, the Font bar's and a
        colour profile's, which the Scenes tab and a Write put on the same way."""
        from ..plugins.stern import scene_edit, text_colour
        picks = self.text_looks(card)[0]
        if self._line_fonts is None:
            self._line_fonts = (text_colour.fonts_by_key(self.folder), text_colour.load_record(self.folder))
        lines, _written = text_colour.line_ops(self.folder, card, man, ops, fonts=self._line_fonts[0],
                                               record=self._line_fonts[1], bake=profiled)
        for o in man["objects"].values():
            if o and o.get("kind") == "Text" and not o.get("styled") and picks.get(o.get("text")):
                o["rgba"] = [c / 255.0 for c in picks[o["text"]][:3]] + list(o.get("rgba") or (1, 1, 1, 1))[3:]
        return scene_edit.apply_manifest(man, lines)[0] if lines else man

    def words(self, card):
        """``{line: its replacement}`` from the Text tab, for *card*'s scene."""
        if self._texts is None:
            from . import text_manifest
            self._texts = {}
            if not self.as_extracted:
                for row in text_manifest.load(self.folder):
                    rep = row.get("replacement")
                    if rep and rep != row.get("original"):
                        self._texts.setdefault(row.get("path"), {})[row.get("original")] = rep
        return self._texts.get(card) or {}

    def text_looks(self, card):
        """The Text tab's own colours and places of *card*'s lines."""
        if self.as_extracted:
            return {}, {}
        from ..plugins.stern import text_colors, text_layout
        out = []
        for fn in (text_colors.colors_for, text_layout.layout_for):
            try:
                out.append(fn(self.folder, card) or {})
            except Exception:                            # noqa: BLE001
                out.append({})
        return tuple(out)

    def draw_scene(self, card, frame=None):
        """The scene at *frame* (its resting frame) as a picture, or None."""
        from ..plugins.stern import fontrender, scene_eval, scene_render
        man = self.scene(card)
        if man is None:
            return None
        if self._fonts is None:
            self._fonts = fontrender.load_fonts(self.folder)
        return scene_render.render_tree(
            self.folder, man, frame or scene_eval.default_frame(self.trees[card]),
            fonts=self._fonts, background="Black", colors=self.text_looks(card)[0],
            text_edits=self.words(card), pictures=self.picks, sizes=self.sizes, cache={})


def _edits_to_draw(folder, card, man, ops):
    """``scene_edit.to_apply`` that keeps nothing in the project: *ops* less the leading ones the
    scene, read off a card built with them, already shows."""
    from ..plugins.stern import scene_edit as SE
    data = SE._carried_load(SE._whose(folder, card))
    base = SE._Base.of_manifest(man)
    rec = data["carried"].get(card)
    if rec is not None and SE._same_base(base, rec):
        return SE._pending(ops, rec.get("ops") or [])
    return list(ops)[SE.shown_count(base, ops, data["states"].get(card)):]


# ------------------------------------------------------------------ which folders
def _title(folder):
    from .project_layout import Layout
    return Layout(folder).title()


def game_of(folder):
    """The game a project is of, its model too where the maker's files say which (Stern's)."""
    from .project_layout import Layout
    layout = Layout(folder)
    return MT._game_folder(folder) if layout.listed else layout.title()


def _refuse_other_games(a, b):
    """Raises when the layouts *a* and *b* are of two games."""
    from . import project_layout as PL
    if a.maker != b.maker:
        raise CompareError("These are two different games: one is a %s project and the other a %s project. Only "
                           "projects of the same game can be compared." % (PL.maker_name(a.maker), PL.maker_name(b.maker)))
    x, y = a.title(), b.title()
    if x and y:
        if x != y:
            raise CompareError("These are two different games (%s and %s). Only projects of the same "
                               "game can be compared." % (x.replace("_", " "), y.replace("_", " ")))
    elif not a.listed and not (a.pack or b.pack) and PL.shared(a, b) < PL.SHARED_LEAST:
        raise CompareError("These look like two different games: they have almost no files in common. Only "
                           "projects of the same game can be compared.")


def check(here, there):
    """Raises :class:`CompareError` when the two cannot be compared."""
    for f in (here, there):
        if not f or not os.path.isdir(f):
            raise CompareError("This folder is not there:\n%s" % (f or "(none picked)"))
    if os.path.normcase(os.path.realpath(here)) == os.path.normcase(os.path.realpath(there)):
        raise CompareError("Both are the same folder. Pick another project to compare with.")
    from .project_layout import of_pair
    pair = of_pair(here, there)
    for p in pair:
        if not p.comparable():
            raise CompareError("PAD found nothing to compare in this folder. Pick a project folder "
                               "made by Extract.\n%s" % p.folder)
    _refuse_other_games(*pair)
    return pair


def version_of(folder):
    """The game version a project was extracted from (``"1.16.0"``), or ``""``."""
    from .extract_source import read_extract_source
    from .project_layout import Layout
    try:
        ver = str((read_extract_source(folder) or {}).get("card_version") or "")
    except Exception:                                    # noqa: BLE001
        ver = ""
    return ver or Layout(folder).version()


def same_game(a, b):
    """Whether two projects are of the same model and game version, so one reference does for both."""
    ver = version_of(a)
    return bool(ver) and ver == version_of(b) and game_of(a) == game_of(b)


def reference_note(ref, here, there, side):
    """What to warn of a reference picked for project *side* (``"A"`` / ``"B"``), or ``""``.  Only a
    warning (Simon, 2026-12-22): "a user who REALLY knows what they are doing might have a special
    use for this"."""
    if not ref or not os.path.isdir(ref):
        return "This folder is not there." if ref else ""

    def real(f):
        return os.path.normcase(os.path.realpath(f)) if f else ""
    for name, f in (("A", here), ("B", there)):
        if real(ref) == real(f):
            return "This is project (%s) itself. A reference should be an untouched extraction of the original game." % name
    own = here if side == "A" else there
    if not own:
        return ""
    a, b = version_of(ref), version_of(own)
    if a and b and a != b:
        return "This reference is game version %s, but project (%s) is %s." % (a, side, b)
    a, b = game_of(ref), game_of(own)
    if a and b and a != b:
        return "This reference is for another model of the game (%s), but project (%s) is %s." % (a, side, b)
    return ""


def find_stock(folder, candidates):
    """The first of *candidates* extracted from the maker's own card of the game and version
    *folder* is of, or ``""``."""
    from .extract_source import read_extract_source
    want = (game_of(folder), version_of(folder))
    if not all(want):
        return ""
    for c in candidates:
        try:
            src = read_extract_source(c) or {}
            if (((src.get("stock") or {}).get("status")) == "official"
                    and str(src.get("card_version") or "") == want[1]
                    and game_of(c) == want[0]):
                return c
        except Exception:                                # noqa: BLE001
            continue
    return ""


# ------------------------------------------------------------------ pictures
def _small(img):
    import numpy as np
    from PIL import Image
    return lambda size: np.asarray(img.convert("RGBA").resize(size, Image.BOX), dtype=np.float32)


def _tinted(x, y, cover):
    """Whether two pictures of the same brightness (*x*, *y* as :func:`_small` has them) are not the same
    color: a part of one is, or one is gray and the other faintly colored all over."""
    import numpy as np
    seen = np.minimum(x[..., 3], y[..., 3])[..., None] / 255.0
    cx, cy = ((v[..., :3] - v[..., :3].mean(axis=2, keepdims=True)) * seen for v in (x, y))
    if float((np.abs(cx - cy).max(axis=2)[cover] > TINT_OFF).mean()) > TINT_SHARE:
        return True
    low, high = sorted(float(np.abs(c).max(axis=2)[cover].mean()) for c in (cx, cy))
    return high >= TINT_FAINT and low < high / 2


def look_apart(a, b):
    """``(how, far)``: *how* two pictures differ to the eye - ``""`` not at all, ``"colors"`` the
    same picture in other colours, ``"picture"`` another one - and how far, for sorting."""
    import numpy as np
    w, h = min(a.width, b.width), min(a.height, b.height)
    k = min(1.0, EYE / max(w, h, 1))
    size = (max(1, round(w * k)), max(1, round(h * k)))
    x, y = _small(a)(size), _small(b)(size)
    cover = np.maximum(x[..., 3], y[..., 3]) > 8
    if not cover.any():
        return "", 0.0
    off = np.abs(x - y).max(axis=2)[cover]
    mean = float(off.mean())
    if mean <= MEAN_OFF and float((off > FAR_OFF).mean()) <= FAR_SHARE:
        return ("colors" if _tinted(x, y, cover) else ""), mean
    lum = np.array([0.299, 0.587, 0.114], dtype=np.float32)
    p, q = (x[..., :3] @ lum)[cover], (y[..., :3] @ lum)[cover]
    shape = float((np.abs(x[..., 3] - y[..., 3])[cover] > FAR_OFF).mean())
    sp, sq = float(p.std()), float(q.std())
    if sp < 4 and sq < 4:                                # one flat colour each
        alike = 1.0
    elif sp < 1 or sq < 1:
        alike = 0.0
    else:
        alike = float(((p - p.mean()) * (q - q.mean())).mean() / (sp * sq))
    return ("colors" if alike >= ALIKE and shape <= 0.05 else "picture"), mean


def _apart(sa, ra, sb, rb):
    """:func:`look_apart` of picture *ra* of *sa* and *rb* of *sb*; None when one is unreadable."""
    try:
        if sa.raw(ra) and sb.raw(rb):
            pa, pb = sa.file(ra), sb.file(rb)
            if os.path.getsize(pa) == os.path.getsize(pb):
                with open(pa, "rb") as f, open(pb, "rb") as g:
                    if f.read() == g.read():
                        return "", 0.0
        a, b = sa.image(ra), sb.image(rb)
        return look_apart(a, b) if a is not None and b is not None else None
    except Exception:                                    # noqa: BLE001 - an odd file is said, not raised
        return None


def _drawers(side):
    """``{(card, node, frame): picture}`` of every scene as extracted, and the other way round
    ``{picture: [card, ...]}``."""
    from ..plugins.stern.scene_share import manifest_drawers
    at, used = {}, {}
    for card, man in side.trees.items():
        for rel, where in manifest_drawers(man).items():
            used.setdefault(rel, []).append(card)
            for w in where:
                at[(card,) + tuple(w)] = rel
    return at, used


def _pairs(sa, sb, to_there):
    """``{picture of sa: [picture of sb, ...]}``, letters included."""
    if not sa.layout.listed:                             # no list of where the game keeps it: the same file
        return {rel: [rel] for rel in _loose(sa) & _loose(sb)}
    remap, claimed = MT._image_rel_remap(sa.folder, sb.folder, to_there)
    out = {s[7:]: [t[7:] for t in ts] for s, ts in remap.items() if s.startswith("images/")}
    at_a, _ = _drawers(sa)
    at_b, _ = _drawers(sb)
    for key, rel in at_a.items():                        # a scene with parts added: by its own parts
        if rel in out:
            continue
        other = at_b.get((to_there(key[0]),) + key[1:])
        if other:
            out.setdefault(rel, []).append(other)
    here, there = _loose(sa), _loose(sb)
    for rel in here:
        if rel not in out and "images/" + rel not in claimed:
            t = to_there(rel)
            if t in there:
                out[rel] = [t]
    out.update(_letter_pairs(sa, sb, to_there))
    return {k: list(dict.fromkeys(v)) for k, v in out.items()}


def _letter_pairs(sa, sb, to_there):
    """The letters of the fonts the same lines of text are drawn in, by their characters: ``{letter of
    sa: [letter of sb]}``.  A font whose letters were all recoloured is another file with nothing in
    common, but its lines still say which one it is."""
    seen = {}
    for card, man in sa.trees.items():
        other = (sb.trees.get(to_there(card)) or {}).get("objects") or {}
        for oid, o in (man.get("objects") or {}).items():
            q = other.get(oid) or {}
            if o and o.get("kind") == q.get("kind") == "Text" and o.get("font") and q.get("font"):
                seen.setdefault(o["font"], Counter())[q["font"]] += 1
    out = {}
    here, there = _font_letters(sa.folder), _font_letters(sb.folder)
    for font, fonts in seen.items():
        twin = there.get(fonts.most_common(1)[0][0]) or {}
        for ch, rel in (here.get(font) or {}).items():
            if ch in twin:
                out[rel] = [twin[ch]]
    return out


def _font_letters(folder):
    """``{font: {character: its picture}}``: a font's letters can lie on several sheets."""
    from ..plugins.stern import fontrender
    out = {}
    for f in fontrender.load_fonts(folder):
        for ch, g in f["glyphs"].items():
            rel = g["rel"].replace("\\", "/")
            out.setdefault(f["key"], {}).setdefault(ch, rel[7:] if rel.startswith("images/") else rel)
    return out


def _loose(side):
    """Every picture file of a project (rel), letters aside: on Stern those under ``images/``."""
    from .image import REPLACEMENT_EXTS
    if not side.layout.listed:
        return set(side.layout.files("image"))
    root = os.path.join(side.folder, "images")
    out = set()
    for d, dirs, files in os.walk(root):
        dirs[:] = [x for x in dirs if x != "glyphs" and not x.startswith(".")]
        for f in files:
            if f.lower().endswith(tuple(REPLACEMENT_EXTS)):
                out.add(os.path.relpath(os.path.join(d, f), root).replace("\\", "/"))
    return out


_GLYPH = re.compile(r"^(.*/)?glyphs/([^/]+)/[^/]+$")


def _font_of(rel):
    m = _GLYPH.match(rel)
    return m.group(2) if m else None


def _letter_sheets(folder):
    """The pictures holding a font's letters: the same font can lay them out another way, so its
    letters are compared one by one and the sheet is not."""
    root = os.path.join(folder, "images", "scene_textures", "glyphs")
    try:
        return {"scene_textures/%s.png" % d for d in os.listdir(root)}
    except OSError:
        return set()


def _who(here, there):
    """Who made a difference: *here* / *there*, whether each side is unlike its stock (None: not
    known, and then nobody is named)."""
    if here is None or there is None:
        return ""
    return {(True, False): "here", (False, True): "there", (True, True): "both",
            (False, False): "game"}[(here, there)]


def _refs(ref_a, ref_b):
    """``((stock, exact), (stock, exact))``: with one stock project only, it is asked about the
    other side too.  A part the same as in ANY stock version is not that side's change; one that is
    not could be the maker's own, between the versions, so that says nothing (*exact* False)."""
    return (ref_a or ref_b, ref_a is not None), (ref_b or ref_a, ref_b is not None)


def _whos(whos):
    """Who made the differences of a row, of who made each: one name when it is all one's."""
    whos = set(whos) - {"game"} or set(whos)            # the maker's part of it is not the news
    if len(whos) == 1:
        return whos.pop()
    return "" if "" in whos else "both"


class _Meter:
    def __init__(self, progress, cancel):
        self.progress, self.cancel = progress, cancel

    def step(self, i, n, words):
        if self.cancel and self.cancel():
            raise Cancelled()
        if self.progress:
            self.progress(i, max(1, n), words)

    def map(self, fn, jobs, words):
        jobs = list(jobs)
        out = []
        with ThreadPoolExecutor(THREADS) as ex:
            futures = [ex.submit(fn, j) for j in jobs]
            try:
                for i, f in enumerate(futures):
                    out.append(f.result())
                    if i % 20 == 0:
                        self.step(i, len(jobs), "%s: %d of %d" % (words, i, len(jobs)))
            except BaseException:
                for f in futures:
                    f.cancel()
                raise
        return out


#: Simon (2026-12-28): the ticks of a picture picked on the Images tab, by that tab's own words
PICTURE_TICKS = (("image_keep_size", "Imported size"), ("image_place_own", "Placed full size"), ("image_sharpen", "Sharpen with AI"))


def picture_ticks(sa, a, sb, b):
    """``[(tick, on in (A), on in (B))]`` of what a picture picked in both projects is ticked for in one alone, where it
    changes what a Write does."""
    sides = ((sa, a), (sb, b))
    if any(s.as_extracted or (s.picks.get(r) or {}).get("stock") or not (s.picks.get(r) or {}).get("path") for s, r in sides) \
            or _font_of(a):
        return []
    from . import staged_changes
    got = []
    for s, rel in sides:
        data = staged_changes.peek(str(s.folder)) or {}
        keep, placed, sharp = (s.layout.key(rel) in (data.get(k) or ()) for k, _n in PICTURE_TICKS)
        keep = keep and s.size(rel) != s.place_size(rel)
        got.append((keep, keep and placed, sharp and not keep and s.size(rel) != s.place_size(rel)))
    return [(name, x, y) for (_k, name), x, y in zip(PICTURE_TICKS, *got) if x != y]


def compare_pictures(sa, sb, ref_a=None, ref_b=None, label_of=None, meter=None, only=None):
    """``{"rows": [...], "same": n, "unread": n}``.  A row is ``{"id", "a", "b", "name", "what",
    "who", "far", "size_a", "size_b", "scenes"}`` (*a* / *b* None: only in the other), a font's
    ``"letters": [(a, b), ...]`` too.  *only*: the pictures of *sb* to look at (a pack has no others)."""
    meter = meter or _Meter(None, None)
    label_of = label_of or _short
    to_there = MT._model_remap(sa.folder, sb.folder)
    meter.step(0, 1, "Pairing the pictures")
    pairs = _pairs(sa, sb, to_there)
    sheets_a, sheets_b = _letter_sheets(sa.folder), _letter_sheets(sb.folder)
    _at, used = _drawers(sa)
    _at, used_b = _drawers(sb)
    jobs = [(a, b) for a, bs in pairs.items() if a not in sheets_a for b in bs if only is None or b in only]
    got = dict(zip(jobs, meter.map(lambda j: _apart(sa, j[0], sb, j[1]), jobs, "Comparing pictures")))
    off = {j: r for j, r in got.items() if r and r[0]}
    ticks = {j: t for j, r in got.items() if r and not r[0] for t in [picture_ticks(sa, j[0], sb, j[1])] if t}

    (ref_a, exact_a), (ref_b, exact_b) = _refs(ref_a, ref_b)

    def unlike_stock(side, ref, exact, rels, words):
        """``{rel: whether it is unlike its stock picture}`` where that is known."""
        if ref is None or not rels:
            return {}
        p = _pairs(side, ref, MT._model_remap(side.folder, ref.folder))
        added = {r: True for r in rels if not p.get(r)} if exact else {}      # the stock game has no such picture
        rels = [r for r in dict.fromkeys(rels) if p.get(r)]
        res = meter.map(lambda r: _apart(side, r, ref, p[r][0]), rels, words)
        return dict(added, **{r: bool(x[0]) for r, x in zip(rels, res) if x is not None and (exact or not x[0])})

    was_a = unlike_stock(sa, ref_a, exact_a, [a for a, _b in off], "Checking (A) against its reference")
    was_b = unlike_stock(sb, ref_b, exact_b, [b for _a, b in off], "Checking (B) against its reference")
    rows, fonts = [], {}
    for (a, b), (how, far) in off.items():
        who = _who(was_a.get(a), was_b.get(b))
        font = _font_of(a)
        if font:
            fonts.setdefault((font, _font_of(b) or font), []).append((a, b, far, who))
            continue
        rows.append({"a": a, "b": b, "name": os.path.basename(a), "what": how, "who": who,
                     "far": far, "size_a": sa.size(a), "size_b": sb.size(b),
                     "scenes": [label_of(c) for c in used.get(a, ())]})
    for (a, b), t in ticks.items():                      # the same picture, which a Write treats otherwise
        rows.append({"a": a, "b": b, "name": os.path.basename(a), "what": "ticks", "who": "both", "far": 0.0, "ticks": t,
                     "size_a": sa.size(a), "size_b": sb.size(b), "scenes": [label_of(c) for c in used.get(a, ())]})
    for (fa, fb), ls in fonts.items():
        whos = {x[3] for x in ls}
        rows.append({"a": ls[0][0], "b": ls[0][1], "name": _font_name(fa), "what": "font",
                     "who": _whos(whos),
                     "far": max(x[2] for x in ls), "size_a": None, "size_b": None,
                     "letters": [(x[0], x[1]) for x in ls],
                     "scenes": [label_of(c) for c in used.get("scene_textures/%s.png" % fa, ())]})
    paired_b = {b for bs in pairs.values() for b in bs}
    for side, ref, exact, seen, sheets, by, key, own in (
            (sa, ref_a, exact_a, pairs, sheets_a, used, "a", "here"),
            (sb, ref_b, exact_b, paired_b, sheets_b, used_b, "b", "there")):
        alone = sorted(_loose(side) - set(seen) - sheets) if only is None else sorted(
            only - set(seen)) if key == "b" else []
        stock = _pairs(side, ref, MT._model_remap(side.folder, ref.folder)) if ref and alone else {}
        for rel in alone:
            who = "" if ref is None else "game" if stock.get(rel) else own if exact else ""
            rows.append({"a": rel if key == "a" else None, "b": rel if key == "b" else None,
                         "name": os.path.basename(rel), "what": "only_" + key, "who": who, "far": 0.0,
                         "size_a": side.size(rel) if key == "a" else None,
                         "size_b": side.size(rel) if key == "b" else None,
                         "scenes": [label_of(c) for c in by.get(rel, ())]})
    order = {"picture": 0, "colors": 1, "ticks": 2, "only_a": 3, "only_b": 4, "font": 5}
    # what shows most on the screen first: how far apart, times how big
    rows.sort(key=lambda r: (order[r["what"]], -r["far"] * math.prod(r["size_a"] or (1, 1)), r["name"]))
    for i, r in enumerate(rows):
        r["id"] = "p%d" % i
    return {"rows": rows, "same": sum(1 for r in got.values() if r and not r[0]) - len(ticks),
            "unread": sum(1 for r in got.values() if r is None)}


def _font_name(folder):
    m = re.match(r"^radimg_(.*?)_?(\d+x\d+)_[0-9a-f]{8}$", folder)
    return "Font " + (m.group(1) if m and m.group(1) else folder)


def _short(card):
    return card.rsplit("/", 2)[-2][:8] if card.count("/") >= 2 else card


# ------------------------------------------------------------------ scenes
def _mul(m, k):
    """The affine *k* and then *m* (each ``a b c d x y``)."""
    a, b, c, d, x, y = m
    e, f, g, h, u, v = k
    return (a * e + c * f, b * e + d * f, a * g + c * h, b * g + d * h, a * u + c * v + x, b * u + d * v + y)


def _changes(steps):
    """A track less the keys that repeat the one before: each holds until the next."""
    out = []
    for step in steps:
        if not out or not _near(list(step[1:]), list(out[-1][1:]), 1e-4):
            out.append(step)
    return out


def _tints(steps):
    """A colour track, or [] for one that changes nothing: a part without one looks the same."""
    same = all(all(abs(v - 1.0) < 0.005 for v in mul) and all(abs(v) < 0.005 for v in add) for _f, mul, add in steps)
    return [] if same else steps


def loop_of(man, n):
    """The loop of pictures the part *n* plays (``scene_edit.anim_loop``: an added picture animated in
    PAD), or None.  A card built with one holds it as a group of its pictures, each shown in turn."""
    if n.get("loop"):
        return n["loop"]
    objs = [man["objects"].get(str(oid)) or {} for _s, oid in n["comps"]]
    if len(objs) != 1 or objs[0].get("kind") != "Sprite" or not n.get("name"):
        return None
    from ..plugins.stern import scene_edit as SE
    kids, frames, pics = objs[0].get("kids") or (), int(objs[0].get("frames") or 0), []
    for i, k in enumerate(kids):
        pic = SE._look_pic(man, k)
        if not pic or k.get("name") != "%s_%d" % (n["name"], i + 1) or any(
                [round(float(v), 4) for v in m[:6]] != [1, 0, 0, 1, 0, 0] for _f, m in k.get("tr") or ()):
            return None
        pics.append({"image": pic[0], "w": pic[1], "h": pic[2]})
    if not pics or frames < 1:
        return None
    first = [[int(f), int(v)] for f, v in kids[0].get("kf") or ()]
    every = next((f - 1 for f, v in first if not v), frames)
    alpha = [round(float(m[3]), 4) for _f, m, _a in kids[0].get("col") or ()] or None
    loop = {"frames": frames, "every": every, "count": len(pics), "alpha": alpha, "images": pics}
    if every < 1 or (alpha and len(alpha) != frames):
        return None
    for (kf, _col), k in zip(SE._loop_children(loop), kids):
        if [[int(f), int(v)] for f, v in k.get("kf") or ()] != kf:
            return None
    return loop


def _frames(man, n):
    """The pictures the part *n* draws besides a plain one: an animation's, frame by frame, or the
    one its shape is filled with."""
    loop = loop_of(man, n)
    if loop:
        return [im["image"] for im in loop["images"]]
    out = []
    for _s, oid in n["comps"]:
        o = man["objects"].get(str(oid)) or {}
        if o.get("kind") == "StreamingFlipbook":
            out += [fr.get("image") if isinstance(fr, dict) else None for fr in o.get("seq") or ()]
        elif o.get("kind") == "Shape" and o.get("fill") is not None:
            out.append((man["objects"].get(str(o["fill"])) or {}).get("image"))
    return out


def _part(side, man, n, parent):
    """What the part *n* of a scene shows, in screen terms."""
    from ..plugins.stern import scene_edit as SE
    objs = [man["objects"].get(str(oid)) or {} for _s, oid in n["comps"]]
    texts = [o for o in objs if o.get("kind") == "Text"]
    loop = loop_of(man, n)
    pic = SE._look_pic(man, n)
    if loop and not pic:                                 # placed and named as the picture it was made from
        kid = objs[0]["kids"][0]
        pic, objs = SE._look_pic(man, kid), [man["objects"].get(str(kid["comps"][0][1])) or {}]
    fit, box = None, None
    if pic:
        rel, w, h = pic
        size = side.size(rel)
        p = side.picks.get(rel) or {}
        if size:
            want = side.sizes.get(rel)
            px, fit = SE._drawn_map(size, want, bool(p.get("path")) and not side.as_extracted,
                                    bool(p.get("keep")), w, h, bool(n.get("own")), n.get("own_box"))
            # a texture is padded to a multiple of 4: the bitmap says how much of it is picture
            slot = not p.get("path") or tuple(px) == tuple(want or ())
            box = (w, h) if slot and fit == (1.0, 0.0, 0.0, 1.0, 0.0, 0.0) else px
        else:
            box = (w, h)
    track = []
    for f, m in n.get("tr") or ():
        m = tuple(float(v) for v in m[:6])
        track.append((int(f), _mul(m, fit) if fit else m))
    videos = sorted({c for o in objs if o.get("kind") == "Video" for c in o.get("clips") or ()})
    return {"id": int(n["id"]), "name": n.get("name") or "", "parent": parent, "track": track, "box": box,
            "show": _changes([(int(f), int(v)) for f, v in n.get("kf") or ()]),
            "color": ([[round(float(v), 2) for v in o.get("rgba") or ()] for o in texts],
                      _tints(_changes(SE._col_fp(n.get("col"))) if n.get("col") else []),
                      [o.get("art") for o in texts]),
            "inks": [(side, o.get("font"), o.get("art")) for o in texts],
            "words": [str(o.get("text") or "") for o in texts],
            "text_box": [[float(v) for v in o.get("rect") or ()] for o in texts],
            "font": [(re.sub(r"_[0-9a-f]{8}$", "", str(o.get("font") or "")), o.get("font_px")) for o in texts],
            "lines": [(o.get("align"), o.get("valign"), o.get("line"), tuple(o.get("spacing") or ()), o.get("fit"))
                      for o in texts],
            "videos": videos, "kinds": sorted(str(o.get("kind")) for o in objs),
            "rel": pic[0] if pic else None, "frames": _frames(man, n),
            "loop": (loop["every"], loop["alpha"]) if loop else None}


def _parts(side, card):
    """``({id: part}, {parent id: [child id, ...]})`` of *card*'s scene, or None."""
    from ..plugins.stern import scene_edit as SE
    man = side.scene(card)
    if man is None:
        return None
    parts, kids = {}, {}
    words = side.words(card)
    inside = set()                                       # the pictures of a loop are the loop's
    for n, parent, _i in SE._look_walk(man):
        if n["id"] in inside:
            continue
        if not n.get("loop") and loop_of(man, n):
            inside.update(k["id"] for k in man["objects"][str(n["comps"][0][1])]["kids"])
        p = _part(side, man, n, parent)
        p["words"] = [words.get(t, t) for t in p["words"]]
        parts[p["id"]] = p
        kids.setdefault(parent, []).append(p["id"])
    return parts, kids


def _call(part):
    """What to call a part: its words, else its name, else what it is."""
    words = " ".join(w.replace("\\n", " ").replace("\n", " ") for w in part["words"]).strip()
    if words:
        return "Text \"%s\"" % (words if len(words) <= 40 else words[:39] + "…")
    name = part["name"]
    if name and not re.match(r"^unnamed_instance_\d+$", name):
        return name
    kind = {"Bitmap": "Picture", "Sprite": "Group", "Shape": "Shape", "Video": "Video",
            "StreamingFlipbook": "Animation"}.get((part["kinds"] or [""])[0], "Part")
    return "%s %d" % (kind, part["id"])


def _measure(m, box):
    """``(x, y, width, height, angle)`` of a part at the affine *m*: a picture's middle and size on
    the screen, else the part's own origin and its scale in percent."""
    a, b, c, d, x, y = m
    sx, sy = math.hypot(a, b), math.hypot(c, d)
    turn = math.degrees(math.atan2(b, a))
    if not box:
        return x, y, sx * 100.0, sy * 100.0, turn
    w, h = box
    return (a * w / 2 + c * h / 2 + x, b * w / 2 + d * h / 2 + y, sx * w, sy * h, turn)


def _n(v):
    v = round(float(v), 1)
    return "%d" % v if v == int(v) else "%.1f" % v


def _same_grid(a, b):
    """Two pictures' sizes, the smaller of each side for both where only the padding of a texture (to a
    multiple of 4, see-through) is between them: a picked file has it, the game's bitmap leaves it out."""
    if a and b and all(-(-int(x) // 4) == -(-int(y) // 4) for x, y in zip(a, b)):
        a = b = tuple(min(x, y) for x, y in zip(a, b))
    return a, b


def _place(p, q):
    """``[(part key, words), ...]`` of where and how big two parts are."""
    fp, fq = [f for f, _m in p["track"]], [f for f, _m in q["track"]]
    if fp != fq:
        return [("motion", "It moves at other times")] if fp and fq else []
    picture = bool(p["box"] and q["box"])
    worst = {}
    box_p, box_q = _same_grid(p["box"], q["box"]) if picture else (None, None)
    for (_f, m), (_g, k) in zip(p["track"], q["track"]):
        u = _measure(m, box_p)
        v = _measure(k, box_q)
        size_ok = max(PIXELS, SHARE * max(u[2], v[2], u[3], v[3])) if picture else 1.0
        moved = math.hypot(u[0] - v[0], u[1] - v[1])
        sized = max(abs(u[2] - v[2]), abs(u[3] - v[3]))
        turned = abs((u[4] - v[4] + 180) % 360 - 180)
        for key, by, ok in (("place", moved, size_ok), ("size", sized, size_ok), ("turn", turned, 0.5)):
            if by > ok and by > worst.get(key, (0,))[0]:
                worst[key] = (by, u, v)
    unit = "" if picture else "%"
    out = []
    if "place" in worst:
        _by, u, v = worst["place"]
        out.append(("place", "Place %s, %s in A; %s, %s in B" % tuple(_n(z) for z in u[:2] + v[:2])))
    if "size" in worst:
        _by, u, v = worst["size"]
        out.append(("size", "Size %s%s x %s%s in A; %s%s x %s%s in B"
                    % (_n(u[2]), unit, _n(u[3]), unit, _n(v[2]), unit, _n(v[3]), unit)))
    if "turn" in worst:
        _by, u, v = worst["turn"]
        out.append(("turn", "Turned %s° in A; %s° in B" % (_n(u[4]), _n(v[4]))))
    return out


def _near(a, b, by):
    if isinstance(a, (list, tuple)) and isinstance(b, (list, tuple)):
        return len(a) == len(b) and all(_near(x, y, by) for x, y in zip(a, b))
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return abs(a - b) <= by
    return a == b


def _hex(rgba):
    return "#%02X%02X%02X" % tuple(max(0, min(255, round(float(v) * 255))) for v in rgba[:3])


def _quoted(words):
    return ", ".join("\"%s\"" % w.replace("\n", " ") for w in words) or "nothing"


def _same_ink(p, q):
    """Whether two lines that differ only in what is baked into their own copy of the font come out alike: black
    and white over colored letters is what a font whose letters are gray already shows."""
    if not (_near(p["color"][:2], q["color"][:2], 0.011) and len(p["inks"]) == len(q["inks"])):
        return False
    for (sa, fa, ta), (sb, fb, tb) in zip(p["inks"], q["inks"]):
        if not _near(ta, tb, 0.011):
            x, y = sa.ink(fa, ta), sb.ink(fb, tb)
            if x is None or y is None or not _near(x, y, 4.0):
                return False
    return True


def scene_parts_apart(a, b, inks=False):
    """``{(part id, key): {"part", "key", "text"}}`` of two scenes read by :func:`_parts`.  *inks*: a
    line's own copy of its font counts by how its letters come out (:func:`_same_ink`)."""
    (pa, ka), (pb, kb) = a, b
    out = {}

    def add(part, key, text):
        out[(part["id"], key)] = {"part": _call(part), "key": key, "text": text}

    def twin(i):
        # an added part's number is only the next free one: the same number can be another part
        p, q = pa.get(i), pb.get(i)
        return bool(p and q and p["name"] == q["name"] and p["kinds"] == q["kinds"])
    both = {i for i in pa if twin(i)}
    for i, p in pa.items():
        if i not in both:
            add(p, "only", "Only in A")
    for i, q in pb.items():
        if i not in both:
            key = "only" if i not in pa else "only_b"
            add(q, key, "Only in B")
    for i in both:
        p, q = pa[i], pb[i]
        for key, text in _place(p, q):
            add(p, key, text)
        if p["show"] != q["show"]:
            add(p, "show", "Shown or hidden at other times")
        if not _near(p["color"], q["color"], 0.011) and not (inks and _same_ink(p, q)):
            ca, cb = p["color"][0], q["color"][0]
            if len(ca) == len(cb) == 1 and ca != cb and len(ca[0]) >= 3 and len(cb[0]) >= 3:
                add(p, "color", "Color %s in A; %s in B" % (_hex(ca[0]), _hex(cb[0])))
            else:
                add(p, "color", "Another color or fade")
        if p["words"] != q["words"]:
            add(p, "words", "Says %s in A; %s in B" % (_quoted(p["words"]), _quoted(q["words"])))
        if not _near(p["text_box"], q["text_box"], PIXELS):
            add(p, "text_box", "Another text box")
        if p["font"] != q["font"] or not _near(p["lines"], q["lines"], 0.05):
            add(p, "font", "Another font, letter size or line spacing")
        if p["videos"] != q["videos"]:
            add(p, "videos", "Plays other videos")
        if len(p["frames"]) != len(q["frames"]) or p["loop"] != q["loop"]:
            add(p, "loop", "Another animation: %d frame%s in A; %d in B" % (
                len(p["frames"]), "" if len(p["frames"]) == 1 else "s", len(q["frames"])))
        if p["parent"] != q["parent"]:
            add(p, "group", "In another group")
    for parent, ids in ka.items():                       # the order among the parts both have
        mine = [i for i in ids if i in both]
        theirs = {i: k for k, i in enumerate(kb.get(parent, ()))}
        mine = [i for i in mine if i in theirs]
        kept = {k for k, _j in MT._longest_monotone([(k, theirs[i]) for k, i in enumerate(mine)])}
        moved = [i for k, i in enumerate(mine) if k not in kept]
        if moved:
            # said of the group: which of two swapped parts moved depends on the side asked, so a
            # part's own entry would not match the one against the stock scene
            names = list(dict.fromkeys(_call(pa[i]) for i in moved))
            out[(parent or 0, "order")] = {
                "part": _call(pa[parent]) if parent in pa else "The scene", "key": "order",
                "text": "Draws its parts in another order: %s%s" % (
                    ", ".join(names[:4]), " and %d more" % (len(names) - 4) if len(names) > 4 else "")}
    return out


def both_parts(sa, a, sb, b):
    """:func:`_parts` of scene *a* of *sa* and *b* of *sb*, or None when one of them has no such
    scene.  A part PAD added has whatever number was free in its own project, so one that only (B)
    has goes by (A)'s number for the part of the same name in the same group."""
    pa, pb = _parts(sa, a), _parts(sb, b)
    if pa is None or pb is None:
        return None
    (pa, ka), (pb, kb) = pa, pb
    kind = lambda p, parent: (parent, p["name"], tuple(p["kinds"]))                       # noqa: E731
    twin = {i for i, p in pa.items() if i in pb and kind(p, 0) == kind(pb[i], 0)}
    spare, ids = {}, {}
    for i, p in pa.items():
        if i not in twin and p["name"]:
            spare.setdefault(kind(p, p["parent"]), []).append(i)
    if spare:
        want = {}
        for i, q in pb.items():                          # a group before what is in it
            if i not in twin and q["name"]:
                want.setdefault(kind(q, ids.get(q["parent"], q["parent"])), []).append(i)
                mine = spare.get(kind(q, ids.get(q["parent"], q["parent"])), ())
                at = len(want[kind(q, ids.get(q["parent"], q["parent"]))]) - 1
                if at < len(mine):
                    ids[i] = mine[at]
        taken = set(ids.values())
        for i in pb:                                     # the number given away: its owner gets a free one
            if i in taken and i not in ids:
                ids[i] = -1 - i
        pb = {ids.get(i, i): dict(q, id=ids.get(i, i), parent=ids.get(q["parent"], q["parent"]))
              for i, q in pb.items()}
        kb = {ids.get(k, k): [ids.get(i, i) for i in v] for k, v in kb.items()}
    return (pa, ka), (pb, kb)


def scene_apart(sa, a, sb, b, inks=False):
    """:func:`scene_parts_apart` of scene *a* of *sa* and *b* of *sb*, and the pictures of their
    animations and filled shapes, judged by eye.  None when one of them has no such scene."""
    got = both_parts(sa, a, sb, b)
    if got is None:
        return None
    pa, pb = got
    out = scene_parts_apart(pa, pb, inks)
    seen = {}
    for i, p in pa[0].items():
        q = pb[0].get(i)
        if not p["frames"] or q is None or q["name"] != p["name"] or len(q["frames"]) != len(p["frames"]):
            continue
        n = 0
        for pair in zip(p["frames"], q["frames"]):
            if None in pair:
                n += pair[0] != pair[1]
                continue
            if pair not in seen:
                off = _apart(sa, pair[0], sb, pair[1])
                seen[pair] = off is None or bool(off[0])
            n += seen[pair]
        if n:
            out[(i, "frames")] = {"part": _call(p), "key": "frames", "text": (
                "Filled with another picture" if "Shape" in p["kinds"] else
                "Other pictures in %d of its %d animation frames" % (n, len(p["frames"])))}
    return out


def compare_scenes(sa, sb, ref_a=None, ref_b=None, label_of=None, meter=None, only=None):
    """``{"rows": [...], "same": n}``: a row is a scene, ``{"id", "a", "b", "name", "who",
    "details": [{"part", "key", "text", "who", "n": parts alike}, ...]}``.  *only*: the scenes of *sb* to look at."""
    meter = meter or _Meter(None, None)
    label_of = label_of or _short
    to_there = MT._model_remap(sa.folder, sb.folder)
    (ref_a, exact_a), (ref_b, exact_b) = _refs(ref_a, ref_b)
    rows, same = [], 0
    seen = set()
    cards = [c for c, m in sa.trees.items() if isinstance(m, dict) and m.get("root") and (only is None or to_there(c) in only)]

    def unlike_stock(side, ref, card):
        if ref is None:
            return None
        off = scene_apart(side, card, ref, MT._model_remap(side.folder, ref.folder)(card))
        return None if off is None else set(off)

    for i, card in enumerate(cards):
        if i % 10 == 0:
            meter.step(i, len(cards), "Comparing scenes: %d of %d" % (i, len(cards)))
        other = to_there(card)
        seen.add(other)
        off = scene_apart(sa, card, sb, other)
        if off is None:
            rows.append({"a": card, "b": None, "name": label_of(card), "who": "", "details": [
                {"part": "The scene", "key": "only", "text": "Only in A", "who": "", "n": 1}]})
            continue
        ta, tb = sa.text_looks(card)[1], sb.text_looks(other)[1]       # their colours are in the parts
        if ta != tb:
            off[(-1, "text_tab")] = {"part": "The Text tab", "key": "text_tab",
                                     "text": "Other place or size edits on this scene's lines"}
        if not off:
            same += 1
            continue
        was_a, was_b = unlike_stock(sa, ref_a, card), unlike_stock(sb, ref_b, other)
        details = []
        for k, d in sorted(off.items(), key=lambda z: (z[0][0], z[0][1])):
            if k[0] == -1:
                who = _who(bool(ta), bool(tb))
            else:
                key = (k[0], "only") if k[1] == "only_b" else k
                who = _who(*(None if was is None or (key in was and not exact) else key in was
                             for was, exact in ((was_a, exact_a), (was_b, exact_b))))
            # five lines of a score table recoloured the same way are one line of the list
            twin = next((x for x in details if (x["part"], x["text"], x["who"]) == (d["part"], d["text"], who)), None)
            if twin:
                twin["n"] += 1
            else:
                details.append(dict(d, who=who, n=1))
        whos = {d["who"] for d in details}
        rows.append({"a": card, "b": other, "name": label_of(card), "details": details,
                     "who": _whos(whos)})
    for card, m in sb.trees.items():
        if card not in seen and isinstance(m, dict) and m.get("root") and (only is None or card in only):
            rows.append({"a": None, "b": card, "name": label_of(card), "who": "", "details": [
                {"part": "The scene", "key": "only", "text": "Only in B", "who": "", "n": 1}]})
    rows.sort(key=lambda r: (-len(r["details"]), r["name"]))
    for i, r in enumerate(rows):
        r["id"] = "s%d" % i
    return {"rows": rows, "same": same}


# ------------------------------------------------------------------ the themes
def own_cards(side, n):
    """The scenes theme *n* (2 and up) of the project *side* shows in its own way."""
    from . import staged_changes
    from ..plugins.stern import scene_share, scene_variants as SV
    folder = str(side.folder)
    pics = set(SV.set_pictures(folder, n)) | SV.theme_colour_rels(staged_changes.load(folder) or {}).get(n, set())
    out = set(SV.scene_edits(folder, n)) | {rel.rpartition("#")[0] for rel in SV.scene_looks(folder, n)}
    if pics:
        out |= {card for card, man in side.trees.items() if card not in out and pics & {
            "images/" + r for r in scene_share.manifest_pictures(man) | art_of(side, card)}}
    return {c for c in out if (side.trees.get(c) or {}).get("root")}


def art_of(side, card):
    """The pictures the colored letters of a scene's lines are cut from."""
    from ..plugins.stern import text_colour
    fonts, out = text_colour.fonts_by_key(side.folder), set()
    for key in {o.get("font") for o in (side.trees.get(card) or {}).get("objects", {}).values()
                if o and o.get("kind") == "Text"}:
        if fonts.get(key or "") is not None:
            out.update(text_colour.font_pictures(side.folder, fonts[key]))
    return out


def theme_twins(here, there):
    """``{theme of (B): the theme of (A) of the same name, else 0}``; theme 1 is each project itself."""
    from ..plugins.stern import scene_variants as SV
    mine = [x.strip().lower() for x in SV.set_names(str(here))]
    return {n: 1 if n == 1 else next((m for m, x in enumerate(mine, 1) if m > 1 and x == name.strip().lower()), 0)
            for n, name in enumerate(SV.set_names(str(there)), 1)}


def _look(folder, n):
    """Theme *n*'s video look as ``(profile dict or None, its name)``."""
    from . import colour_profile as cp
    from ..plugins.stern import scene_variants as SV
    prof = SV.video_look(folder, n) if n else None
    if prof is None:
        return None, ""
    raw = cp._profile_dict(prof)
    return {k: v for k, v in raw.items() if k != "name"}, str(raw.get("name") or "")


def _music(folder, n):
    """The name of the music mode theme *n* picks, "" for none."""
    from ..plugins.stern import scene_variants as SV
    m = SV.music_of(folder, n) if n else 0
    names = SV.music_modes(folder) if m else ()
    return "" if not m else str(names[m - 1]).strip() if m <= len(names) else "Mode %d" % m


def _same_file(a, b):
    try:
        if os.path.normcase(a) == os.path.normcase(b):
            return True
        if os.path.getsize(a) != os.path.getsize(b):
            return False
        with open(a, "rb") as f, open(b, "rb") as g:
            while True:
                x, y = f.read(1 << 20), g.read(1 << 20)
                if x != y:
                    return False
                if not x:
                    return True
    except OSError:
        return False


def _same_layout(a, b):
    """Whether two sheets of a font have their letters in the same places."""
    import numpy as np
    if a is None or b is None or a.size != b.size:
        return False
    x, y = (np.asarray(im.convert("RGBA"), dtype=np.float32)[..., 3] for im in (a, b))
    return float((np.abs(x - y) > FAR_OFF).mean()) <= 0.02


def compare_themes(sa, sb, side_of, label_of=None, meter=None, twins=None, only=None):
    """``{"rows": [...], "same": n, "twins": {theme of B: theme of A or 0}}``.  A row is one thing a theme
    shows in its own way: ``{"id", "a", "b", "kind": "scene" | "font" | "look" | "clip" | "music" | "dates" | "whole",
    "n": the theme in B (0: only in A), "m": in A (0: none, and it is compared with theme 1), "theme": its
    name, "name", "details", "sheets": a font's pictures in A, "say": [in A, in B] in words, "no": why it cannot be merged}``.
    *side_of* ``("a" | "b", theme) -> Side``.  *only*: the ``(theme, kind, name)`` of *sb* to look at."""
    from ..plugins.stern import scene_variants as SV
    meter = meter or _Meter(None, None)
    label_of = label_of or _short
    here, there = str(sa.folder), str(sb.folder)
    names_a, names_b = SV.set_names(here), SV.set_names(there)
    twins = {n: m if m <= len(names_a) else 0
             for n, m in {**theme_twins(here, there), **(twins or {})}.items() if n <= len(names_b)}
    to_there = MT._model_remap(here, there)
    cards = {to_there(c): c for c, m in sa.trees.items() if isinstance(m, dict) and m.get("root")}
    sheets = {}
    for x, ys in (_letter_pairs(sa, sb, to_there) if len(names_b) > 1 else {}).items():
        if _font_of(x) and _font_of(ys[0]):
            sheets["scene_textures/%s.png" % _font_of(x)] = "scene_textures/%s.png" % _font_of(ys[0])
    rows, same = [], 0

    def wanted(n, kind, b):
        return only is None or (n, kind, b) in only

    def add(n, m, kind, key, name, text="", details=None, say=None, no=""):
        rows.append({"a": key[0], "b": key[1], "kind": kind, "n": n, "m": m, "who": "", "name": name, "no": no,
                     "theme": names_b[n - 1] if n else names_a[m - 1], "say": say,
                     "details": details or [{"part": name, "key": kind, "text": text, "who": "", "n": 1}]})

    for n, m in sorted(twins.items()):
        first = len(rows)
        if n > 1:
            ta, tb = side_of("a", m or 1), side_of("b", n)
            theirs, mine = own_cards(sb, n), own_cards(sa, m) if m else set()
            todo = [(cards[c], c) for c in sb.trees if c in cards and (c in theirs or cards[c] in mine) and wanted(n, "scene", c)]
            for i, (a, b) in enumerate(todo):
                meter.step(i, len(todo), "Comparing theme %s: %d of %d" % (names_b[n - 1], i, len(todo)))
                off = scene_apart(ta, a, tb, b, inks=True) or {}
                # the words of a line are every theme's: they are in the scene's own row
                off = [d for k, d in sorted(off.items(), key=lambda z: (z[0][0], z[0][1])) if d["key"] != "words"]
                if not off:
                    same += 1
                    continue
                details = []
                for d in off:
                    twin = next((x for x in details if (x["part"], x["text"]) == (d["part"], d["text"])), None)
                    if twin:
                        twin["n"] += 1
                    else:
                        details.append(dict(d, who="", n=1))
                add(n, m, "scene", (a, b), label_of(a), details=details)
            own = {r[7:] for r in _theme_rels(there, n)} | ({r[7:] for r in _theme_rels(here, m)} if m else set())
            fonts = {}
            for x, y in sorted(sheets.items()):
                if x not in own and y not in own or not wanted(n, "font", y):
                    continue
                off = _apart(ta, x, tb, y)
                if off is not None and not off[0]:
                    same += 1
                    continue
                fonts.setdefault((y, _font_name(os.path.basename(y)[:-4])), []).append(
                    (x, off, _same_layout(ta.image(x), tb.image(y))))
            for (y, name), got in fonts.items():         # a font a card has many copies of is one row
                fit = [x for x, _off, ok in got if ok]
                text = "Other colors" if all(off and off[0] == "colors" for _x, off, _ok in got) else "Other letters"
                add(n, m, "font", (fit[0] if fit else got[0][0], y), name,
                    text + (", %d copies of the font" % len(got) if len(got) > 1 else ""),
                    no="" if fit else "This font's letters are in other places in Project A.")
                rows[-1]["sheets"] = fit
            clips_a, clips_b = SV.set_clips(here, m) if m else {}, SV.set_clips(there, n)
            for rel in sorted(set(clips_a) | set(clips_b)):
                if not wanted(n, "clip", rel):
                    continue
                x, y = clips_a.get(rel), clips_b.get(rel)
                if x and y and _same_file(x, y):
                    same += 1
                    continue
                stem = os.path.splitext(os.path.basename(rel))[0]
                add(n, m, "clip", (rel, rel), "Video " + stem, "Plays another video",
                    say=["Plays " + os.path.basename(p) if p else "The same video as theme 1" for p in (x, y)],
                    no="" if not y or os.path.isfile(y) and os.path.isfile(os.path.join(here, *rel.split("/"))) else
                    "Its file is missing: %s" % y if not os.path.isfile(y) else "Project A has no such video.")
        look_a, look_b = _look(here, m), _look(there, n)
        if look_a[0] != look_b[0] and wanted(n, "look", "look"):
            add(n, m, "look", ("look", "look"), "Video look", "Another color profile over the videos",
                say=["Off" if p is None else name or "Its own color profile" for p, name in (look_a, look_b)])
        play_a, play_b = _music(here, m), _music(there, n)
        if play_a.lower() != play_b.lower() and wanted(n, "music", "music"):
            have = [x.strip().lower() for x in SV.music_modes(here)]
            add(n, m, "music", ("music", "music"), "Music mode", "Plays another music mode",
                say=[x or "None of its own" for x in (play_a, play_b)],
                no="" if not play_b or play_b.lower() in have else
                "Project A has no music mode called %s. Make it first, then compare again." % play_b)
        dates = [SV.dates_of(folder, x) if x and x > 1 else None for folder, x in ((here, m), (there, n))]
        if dates[0] != dates[1] and wanted(n, "dates", "dates"):       # PAD-2550
            add(n, m, "dates", ("dates", "dates"), "Dates", "Shows by itself on other dates",
                say=["Every year, " + theme_dates.text(d) if d else "Only when it is picked" for d in dates])
        if n > 1 and not m and len(rows) == first and wanted(n, "whole", "theme"):
            add(n, 0, "whole", ("theme", "theme"), "The theme itself", "Only in B. It looks like theme 1 of Project A.",
                say=["Not in this project", names_b[n - 1]])
    for m in range(2, len(names_a) + 1):
        if m not in twins.values() and only is None:
            add(0, m, "whole", ("theme", None), "The theme itself", "Only in A",
                say=[names_a[m - 1], "Not in this project"])
    for i, r in enumerate(rows):
        r["id"] = "t%d" % i
    return {"rows": rows, "same": same, "twins": twins}


def _theme_rels(folder, n):
    """The pictures theme *n* picks or colors."""
    from . import staged_changes
    from ..plugins.stern import scene_variants as SV
    return set(SV.set_pictures(folder, n)) | SV.theme_colour_rels(staged_changes.load(folder) or {}).get(n, set())


# ------------------------------------------------------------------ the whole comparison
class Comparison:
    """The result, which can still draw what its rows are about."""

    def __init__(self, here, there, stock_here="", stock_there="", kinds=("pictures", "scenes", "themes"), label_of=None,
                 progress=None, cancel=None, fits=None):
        from . import project_pack, project_parts
        maker = check(here, there)[0].maker
        for f in (stock_here, stock_there):
            if f:
                check_stock(f, here)
        meter = _Meter(progress, cancel)
        meter.step(0, 1, "Reading the projects")
        # an opened pack holds only what it was made of
        self.only = project_pack.only_of(there)
        self.kinds = [k for k, _l, ready in KINDS if ready and k in kinds and (self.only is None or self.only.get(k))
                      and (maker == STERN or k not in STERN_KINDS)]
        if not self.kinds:
            raise CompareError("Tick at least one thing to compare.")
        self.a, self.b = Side(here, maker=maker), Side(there, maker=maker)
        self.versions = (version_of(here), version_of(there))
        # one stock project does for both when the two are of the same version and model
        if same_game(here, there):
            stock_here, stock_there = stock_here or stock_there, stock_there or stock_here
        self.stock = (stock_here, stock_there)
        ref_a = Side(stock_here, True, maker=maker) if stock_here else None
        ref_b = (ref_a if stock_there == stock_here else Side(stock_there, True, maker=maker)) if stock_there else None
        self.pictures = self.scenes = self.themes = None
        self.label_of, self._sides, self.fits, self.more = label_of, {}, fits, {}
        if "pictures" in self.kinds:
            self.pictures = compare_pictures(self.a, self.b, ref_a, ref_b, label_of, meter, self.only_in("pictures"))
        if "scenes" in self.kinds:
            self.scenes = compare_scenes(self.a, self.b, ref_a, ref_b, label_of, meter, self.only_in("scenes"))
        if "themes" in self.kinds:
            self.themes = compare_themes(self.a, self.b, self.side_of, label_of, meter, only=self.only_in("themes"))
        self.more = self.other_parts([k for k in self.kinds if k in project_parts.KEYS], meter)

    def other_parts(self, kinds, meter):
        """The parts of :mod:`.project_parts` among *kinds*, compared: ``{part: result}``."""
        from . import project_parts
        if not kinds:
            return {}
        pair = project_parts.Pair(self.a.folder, self.b.folder, *self.stock, maker=self.a.layout.maker)
        return {k: project_parts.compare(k, pair, meter, self.only_in(k), self.label_of, self.fits) for k in kinds}

    def only_in(self, part):
        """What of *part* the pack (B) holds, None for a whole project."""
        return None if self.only is None else self.only.get(part) or set()

    def results(self):
        """``[(part, its title, its result)]`` of what was compared."""
        got = {"pictures": self.pictures, "scenes": self.scenes, "themes": self.themes, **self.more}
        return [(k, label, got[k]) for k, label, _r in KINDS if got.get(k)]

    def side_of(self, side, n):
        """The project *side* (``"a"`` / ``"b"``) as its theme *n* shows it."""
        one = self.a if side == "a" else self.b
        if n < 2:
            return one
        if (side, n) not in self._sides:
            from ..plugins.stern import scene_edit
            self._sides[side, n] = Side(scene_edit.theme_dir(one.folder, n), trees=one.trees,
                                          maker=one.layout.maker)
        return self._sides[side, n]

    def row(self, rid):
        for _key, _title, part in self.results():
            for r in part["rows"]:
                if r["id"] == rid:
                    return r
        return None

    def draw(self, rid, side, w=640, h=480):
        """Row *rid* as the project *side* (``"a"`` / ``"b"``) has it: a PIL picture on gray no
        bigger than *w* x *h*, or None when that project has none."""
        r = self.row(rid)
        s = self.a if side == "a" else self.b
        if r is None or not r.get(side) or r["id"][:1] not in "pst":
            return None
        if rid.startswith("t"):
            s = self.side_of(side, (r["m"] if side == "a" else r["n"]) or 1)
            img = s.draw_scene(r[side]) if r["kind"] == "scene" else s.image(r[side]) if r["kind"] == "font" else None
        elif rid.startswith("s"):
            img = s.draw_scene(r[side])
        elif r.get("letters"):
            img = _letters(s, [x[0 if side == "a" else 1] for x in r["letters"]])
        else:
            img = s.image(r[side])
        return None if img is None else _on_gray(img, w, h)


def check_stock(folder, here):
    from . import project_layout as PL
    ref, own = PL.of_pair(folder, here)
    if not ref.comparable():
        raise CompareError("PAD found nothing to compare in the reference folder. Pick a project folder made by "
                           "Extract, or leave it empty.\n%s" % folder)
    a, b = ref.title(), own.title()
    if a and b and a != b:
        raise CompareError("The reference is of another game (%s).\n%s" % (a.replace("_", " "), folder))
    if ref.maker != own.maker or (not own.listed and not (a and b) and PL.shared(ref, own) < PL.SHARED_LEAST):
        raise CompareError("The reference is of another game.\n%s" % folder)


def _on_gray(img, w, h):
    """A premultiplied card picture over mid gray, where a black and a clear part both show."""
    from PIL import Image
    img = img.copy()
    img.thumbnail((w, h), Image.LANCZOS)
    if img.mode != "RGBA":
        return img.convert("RGB")
    import numpy as np
    x = np.asarray(img, dtype=np.float32)
    out = x[..., :3] + 96.0 * (1.0 - x[..., 3:4] / 255.0)
    return Image.fromarray(np.clip(out, 0, 255).astype(np.uint8), "RGB")


def _letters(side, rels, cell=48, across=8, most=48):
    """A sheet of a font's letters."""
    from PIL import Image
    rels = rels[:most]
    sheet = Image.new("RGBA", (across * cell, cell * ((len(rels) + across - 1) // across)), (0, 0, 0, 0))
    for i, rel in enumerate(rels):
        img = side.image(rel)
        if img is None:
            continue
        img = img.convert("RGBA")
        img.thumbnail((cell - 6, cell - 6), Image.LANCZOS)
        sheet.paste(img, ((i % across) * cell + (cell - img.width) // 2, (i // across) * cell + (cell - img.height) // 2))
    return sheet


#: said of the entries of a part that no entry of the other project could be paired with
LONE = "%d could not be matched between the two projects, and are not in the list."

#: a picture row's ``what`` -> its words
WHAT = {"picture": "Another picture", "colors": "Other colors", "only_a": "Only in A",
        "only_b": "Only in B", "font": "Font letters"}


def what_words(row):
    if row["what"] == "font":
        n = len(row["letters"])
        return "%d letter%s" % (n, "" if n == 1 else "s")
    if row["what"] == "ticks":
        return ". ".join("%s: %s in A, %s in B" % (name, "on" if x else "off", "on" if y else "off") for name, x, y in row["ticks"])
    words = WHAT[row["what"]]
    if row["size_a"] and row["size_b"] and row["size_a"] != row["size_b"]:
        words += ", other size"
    return words


def data_url(img, kind="JPEG"):
    buf = io.BytesIO()
    img.save(buf, kind, **({"quality": 82} if kind == "JPEG" else {}))
    return "data:image/%s;base64,%s" % (kind.lower(), base64.b64encode(buf.getvalue()).decode())


_CSS = """body{font:15px/1.5 system-ui,Segoe UI,sans-serif;margin:32px auto;max-width:1080px;padding:0 20px;color:#1d2330;background:#fff}
h1{font-size:26px;margin:0 0 12px}h2{font-size:20px;margin:36px 0 8px}h3{font-size:15px;margin:0}
table{border-collapse:collapse}th{text-align:left;padding:2px 16px 2px 0;font-weight:600;vertical-align:top}
.item{border-top:1px solid #d5dae3;padding:12px 0;break-inside:avoid}.item p{margin:2px 0 8px;color:#566074}
.pair{display:grid;grid-template-columns:1fr 1fr;gap:14px}.pair figure{margin:0}.pair img{max-width:100%;max-height:260px;border:1px solid #d5dae3}
figcaption{font-size:13px;color:#566074}ul{margin:4px 0 8px;padding-left:20px}"""


def write_report(cmp, path, ids=None, progress=None, cancel=None):
    """The comparison as one web page at *path*, its pictures inside it; *ids*: only those rows."""
    meter = _Meter(progress, cancel)
    esc = html.escape
    out = ["<!DOCTYPE html><html lang=\"en\"><head><meta charset=\"utf-8\"><title>Project comparison</title>"
           "<style>%s</style></head><body><h1>Project comparison</h1><table>" % _CSS]
    # names, not whole paths: a report gets passed on
    for word, side, ver in (("Project A", cmp.a, cmp.versions[0]), ("Project B", cmp.b, cmp.versions[1])):
        out.append("<tr><th>%s</th><td>%s%s</td></tr>" % (word, esc(side.name), " (game version %s)" % esc(ver) if ver else ""))
    out.append("</table>")
    parts = cmp.results()
    rows = {k: [r for r in p["rows"] if ids is None or r["id"] in ids] for k, _t, p in parts}
    total = sum(len(v) for v in rows.values())
    done = 0
    for key, title, part in parts:
        out.append("<h2>%s: %d different, %d the same</h2>" % (title, len(part["rows"]), part["same"]))
        if len(rows[key]) != len(part["rows"]):
            out.append("<p>This report lists %d of them.</p>" % len(rows[key]))
        if part.get("unread"):
            out.append("<p>%d could not be read.</p>" % part["unread"])
        if part.get("lone"):
            out.append("<p>%s</p>" % LONE % part["lone"])
        for r in rows[key]:
            meter.step(done, total, "Writing the report: %d of %d" % (done, total))
            done += 1
            out.append("<section class=\"item\"><h3>%s</h3>" % esc(
                "%s: %s" % (r["theme"], r["name"]) if key == "themes" else r["name"]))
            who = "Changed by: %s" % WHO[r["who"]] if r["who"] else ""
            if key == "pictures":
                bits = [what_words(r), who, "Scenes: " + ", ".join(r["scenes"]) if r["scenes"] else ""]
                out.append("<p>%s</p>" % esc(". ".join(b for b in bits if b)))
            else:
                out.append("<ul>%s</ul>" % "".join(
                    "<li><b>%s</b>%s: %s%s</li>" % (esc(d["part"]), " (%d alike)" % d["n"] if d["n"] > 1 else "", esc(d["text"]),
                                                  " (%s)" % esc(WHO[d["who"]]) if d["who"] else "")
                    for d in r["details"]))
            if r.get("say"):
                out.append("<p>Project A: %s. Project B: %s.</p></section>" % tuple(esc(x) for x in r["say"]))
                continue
            out.append("<div class=\"pair\">")
            for word, side in (("Project A", "a"), ("Project B", "b")):
                try:
                    img = cmp.draw(r["id"], side, 480, 260)
                except Exception:                        # noqa: BLE001 - the words still say it
                    img = None
                size = r.get("size_" + side)
                out.append("<figure>%s<figcaption>%s%s</figcaption></figure>" % (
                    "<img alt=\"\" src=\"%s\">" % data_url(img) if img is not None else "",
                    word, " (%d x %d)" % tuple(size) if size else "" if img is not None else ": none"))
            out.append("</div></section>")
    out.append("</body></html>")
    tmp = path + ".part"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            f.write("\n".join(out))
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)
    return total
