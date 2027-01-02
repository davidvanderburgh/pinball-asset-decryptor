"""Replace Images tab.

A port of the Tk tab: ``gui/main_window.py`` ``_build_image_tab`` (9209-9431)
and the image methods it wires (9431-10873), the shared Replace-tab helpers it
calls (probe pass 4576, change scan 4806-5140, bulk clear / Replace from
folder 8117-8660, scan buttons + scanning state 21103-21420, the sidecar
writer 11433) and its part of ``apply_manufacturer`` (18270-18291).  What is
ported and what is owed: docs/plans/web_ui_tabs/images.md.

The page gets the slot rows in chunks (``rows_<k>``, :data:`CHUNK` rows each,
index = scan order) and the filtered + sorted order as ``view`` (slot indexes,
and group headers in "Group by scene" mode), so a search keystroke resends a
list of numbers, not 6 000 rows, and a metadata probe resends only the chunks
it touched.  The filter / sort / grouping rules are the Tk tab's own, run here.
"""

import base64
import contextlib
import csv
import hashlib
import logging
import os
import queue as queue_mod
import re
import subprocess
import sys
import threading
import time

from .. import compat, look_switches, see_in_game
from ..colour_save import ColourSaveMixin
from ..shellx_common import open_dialog, reveal_menu_label as picked_menu_label, reveal_picked
from ..sharpen_ui import SharpenMixin
from ..picture_maker_ui import PictureMakerMixin
from ..find_originals import FindOriginalsMixin
from ..live_extract import LiveExtractMixin
from ..cutout import PictureCutoutMixin
from ..dot_clip import DotClipMixin
from ..undo_steps import NONE, SavedSteps, names_of, pick_words, put_entries
from ..picture_index import ContentSearchMixin
from .base import TabService, rpc
from ..testcard_tags import TestTagMixin
from ..list_pick import ListPickMixin
from .pixel_edit import PixelEditMixin

#: the sidecar key of the pictures placed pixel for pixel from the original's origin (the same as
#: plugins.stern.scene_edit.PLACE_KEY, kept here so this module doesn't load the Stern plugin)
PLACE_KEY = "image_place_own"

#: Tk's iid prefix for a "Group by scene" header row; the page's id for one.
GROUP_IID = "::grp::"
CHANGE_SCAN_NOTE = "  ·  still checking…"
NOT_ON_CARD_MARK = "⚠ not on this card"
SOURCES = ("All sources", "File", "Scene texture", "Radium", "Glyph",
           "Boot screen", "Godot")
CHANGE_FILTER_VALUES = ("All", "Changed", "Unchanged")
#: (column, heading, default descending) - Tk's _image_sort_cfg.
# Simon (2026-11-21): one Resolution column became four, short names with his words in their tooltips (the page's
# RES_TIPS): Original, Imported, Current, Written; and Origin (the official card's, or custom).  "Keep size" is
# "Imported size" (the picture keeps its own shape and is written for the screen; off, squeezed into the original's
# pixels).
SORT_CFG = (("#0", "Original Image", False), ("n", "Images", True),
            ("res", "Original", True), ("imp", "Imported", True),
            ("cur", "Current", True), ("wri", "Written", True),
            ("fmt", "Format", False), ("src", "Source", False),
            ("org", "Origin", False), ("mark", "Mark", False), ("keep", "Imported size", True),
            ("color", "Color", True), ("rep", "Replacement", False))
CHUNK = 256
#: pictures side by side in Compare (PAD-463, as the Video tab's PAD-440)
COMPARE_MAX = 4
#: a game's own picture with its color profile attached: Compare's
#: title for its other side (the Video tab's words)
STOCK_COLOURED = "With its color profile"
#: the colour steps the page may ask a picture drawn through (PAD-463)
LOOKS_KEPT = 128
log = logging.getLogger(__name__)
LABEL = "Replace Images"
SCAN_LABEL = "Images"
SAME_TITLE = "Clear replacements identical to the original"

EMPTY_NO_FOLDER = "Set the project folder on the Extract tab, then click Scan."
EMPTY_SCANNING = "Scanning for image files…"
EMPTY_NONE = "No replaceable image found in this folder."
EMPTY_CANCELLED = "Scan canceled — click Scan to try again."

_BLANK_PNG_B64 = (
    "iVBORw0KGgoAAAANSUhEUgAAABAAAAAQCAYAAAAf8/9hAAAAEklEQVR42mNgGAWjYBSM"
    "AggAAAQQAAGvRYgsAAAAAElFTkSuQmCC")

_NAME_RE = re.compile(r"^radimg_(.+)_\d+x\d+_[0-9a-f]{8}\.png$", re.IGNORECASE)


# ---------------------------------------------------------------------------
# pure helpers (Tk static methods, verbatim)
# ---------------------------------------------------------------------------
def source_label(rel_path):
    """Which of the image stores *rel_path* came from (Tk
    ``_image_source_label``): derived purely from the extract layout."""
    parts = rel_path.replace("\\", "/").lower().split("/")
    if parts[:2] == ["images", "boot_screen"] and len(parts) > 2:
        return "Boot screen"
    if parts[:2] == ["images", "godot"] and len(parts) > 2:
        return "Godot"              # PAD-1621: the Godot game's pack
    if "scene_textures" in parts:
        if "glyphs" in parts:
            return "Glyph"
        if os.path.basename(rel_path).lower().startswith("radimg"):
            return "Radium"
        return "Scene texture"
    return "File"


def _godot_label(folder):
    """A Godot picture group's name: its folder in the Godot project without
    the words every one has (``godot/scenes/capture_battle/gfx`` ->
    ``Godot: capture_battle``)."""
    parts = [p for p in folder.split("/")[1:] if p.lower() not in ("gfx",)]
    if parts and parts[0].lower() == "scenes" and len(parts) > 1:
        parts = parts[1:]
    return "Godot: " + "/".join(parts) if parts else "Godot"


def scan_image_groups(assets_path):
    """The "Group by scene" mapping from the Stern extractor's manifests (Tk
    ``_scan_image_groups``): ``(groups, occurrences, every_occurrence)``."""
    groups, occ, where = {}, {}, {}

    def _rows(*parts):
        try:
            with open(os.path.join(assets_path, *parts),
                      encoding="utf-8") as f:
                for line in f:
                    line = line.rstrip("\r\n")
                    if line and not line.startswith("#"):
                        yield line.split("\t")
        except OSError:
            return

    primary = {}
    per_card = {}
    for cols in _rows("images", "scene_textures", "radium_images.txt"):
        if len(cols) < 3:
            continue
        try:
            off = int(cols[2])
        except ValueError:
            continue
        rel = "images/" + cols[0]
        occ[rel] = occ.get(rel, 0) + 1
        primary.setdefault(rel, (cols[1], off))
        per_card.setdefault(cols[1], []).append((off, rel))
    try:
        atlases = set(os.listdir(os.path.join(
            assets_path, "images", "scene_textures", "glyphs")))
        sliced = True
    except OSError:
        atlases, sliced = set(), False
    for cols in _rows("images", "scene_textures", "glyph_images.txt"):
        if len(cols) >= 2:
            atlases.add(os.path.splitext(os.path.basename(cols[1]))[0])
            sliced = True
    labels = {}
    for card, members in per_card.items():
        label = ""
        if sliced:
            for _off, mrel in sorted(members):
                base = os.path.basename(mrel)
                if os.path.splitext(base)[0] in atlases:
                    continue
                m = _NAME_RE.match(base)
                if m:
                    label = m.group(1)
                    break
        id8 = os.path.basename(os.path.dirname(card))[:8] or card
        labels[card] = ("%s · %s" % (label, id8)) if label else id8
    for rel, (card, off) in primary.items():
        groups[rel] = ("rad::" + card, labels[card], off)
    for card, members in per_card.items():
        for off, mrel in members:
            entry = ("rad::" + card, labels[card], off)
            lst = where.setdefault(mrel, [])
            if entry not in lst:
                lst.append(entry)
    for rel, lst in where.items():
        home = groups.get(rel)
        if home in lst:
            lst.remove(home)
            lst.insert(0, home)
    for idx, cols in enumerate(
            _rows("images", "scene_textures", "manifest.txt")):
        if len(cols) < 2:
            continue
        card = cols[1]
        if "/scene.assets/" in card:
            scene = card.rsplit("/scene.assets/", 1)[0]
        else:
            scene = card.rsplit("/", 1)[0] or card
        label = scene.rstrip("/").rsplit("/", 1)[-1][:8] or scene
        groups.setdefault("images/" + cols[0], ("scn::" + scene, label, idx))
    for idx, cols in enumerate(_rows("images", "manifest.txt")):
        if len(cols) < 2:
            continue
        card_dir = cols[1].rsplit("/", 1)[0] if "/" in cols[1] else ""
        folder = card_dir or "(root)"
        label = folder.lstrip("/") or "(root)"
        groups.setdefault("images/" + cols[0], ("dir::" + folder, label, idx))
    # PAD-1621: the Godot game's pictures (Pokemon's pokedex, battles), by the
    # folder of the Godot project they come from
    for idx, cols in enumerate(_rows("images", "godot", "manifest.txt")):
        if len(cols) < 2:
            continue
        folder = cols[0].rsplit("/", 1)[0] if "/" in cols[0] else "godot"
        groups.setdefault("images/" + cols[0], (
            "godot::" + folder, _godot_label(folder), idx))
    return groups, occ, where


_TREES = {"key": None, "trees": {}}
_TREES_LOCK = threading.Lock()


def _trees(assets_path):
    """The project's scene trees, read once per ``scene_tree.json``."""
    from ...plugins.stern import scene_edit
    stamp = scene_edit._trees_stamp(assets_path)
    with _TREES_LOCK:
        if _TREES["key"] != (assets_path, stamp):
            _TREES["key"], _TREES["trees"] = (assets_path, stamp), scene_edit.trees_of(assets_path)
        return _TREES["trees"]


def scene_turns(assets_path, rel, cards):
    """PAD-534 (DragonRR): ``{card: [(degrees clockwise, mirrored), ...]}``, how each scene
    in *cards* turns picture *rel* where it draws it at rest (the Scenes window's still);
    a scene that draws it upright, or not at rest, is left out.  Planet X's bridge pointer
    is a south-pointing picture the game draws turned 48 degrees."""
    from ...plugins.stern import scene_eval
    trees = _trees(assets_path)
    image = rel[len("images/"):] if rel.startswith("images/") else rel
    out = {}
    for card in cards:
        man = trees.get(card)
        if not man:
            continue
        try:
            draws = scene_eval.draw_list(man)
        except Exception:                                # noqa: BLE001
            log.exception("scene turns %s", card)
            continue
        turns = []
        for d in draws:
            if d.get("image") == image and d["kind"] in ("bitmap", "flip"):
                deg, mirrored = scene_eval.turn_of(d["m"])
                if (abs(deg) >= 0.5 or mirrored) and (deg, mirrored) not in turns:
                    turns.append((deg, mirrored))
        if turns:
            out[card] = turns
    return out


def turn_words(deg, mirrored):
    """``"turned 48° clockwise"`` (the Scenes panel's gameTurnText)."""
    a = abs(deg)
    a = int(a) if a == int(a) else a
    turn = ("" if a < 0.5 else "turned upside down" if a == 180 else
            "turned %s° %s" % (a, "clockwise" if deg > 0 else "anticlockwise"))
    if mirrored:
        return "mirrored and " + turn if turn else "mirrored"
    return turn


def compute_key_tails(groups, groups_all):
    """``{group_key(lower): distinguishing tail}`` (Tk
    ``_compute_image_key_tails``)."""
    keys = {g[0] for g in groups.values()}
    for lst in groups_all.values():
        keys.update(g[0] for g in lst)
    by_ns = {}
    for k in keys:
        by_ns.setdefault(k.split("::", 1)[0], []).append(k.lower())
    tails = {}
    for _ns, ks in by_ns.items():
        if len(ks) < 2:
            for k in ks:
                tails[k] = k.split("::", 1)[-1]
            continue
        prefix = os.path.commonprefix(ks)
        cut = prefix.rfind("/") + 1
        for k in ks:
            tails[k] = k[cut:]
    return tails


def search_hits_path(rel_path, query):
    """Tk ``_image_search_hits_path``: a glyph matches on its own file name
    only; a query with a path separator is a deliberate path search."""
    rel = rel_path.replace("\\", "/").lower()
    if "/" in query or "\\" in query:
        return query.replace("\\", "/") in rel
    if "glyphs" in rel.split("/"):
        return query in os.path.basename(rel)
    return query in rel


def slot_search_hit(rel_path, query, group_hit):
    """Tk ``_image_slot_search_hit``."""
    if search_hits_path(rel_path, query):
        return True
    if "glyphs" in rel_path.replace("\\", "/").lower().split("/"):
        return False
    return group_hit()


def reveal_menu_label():
    if sys.platform == "darwin":
        return "Reveal in Finder"
    if sys.platform == "win32":
        return "Show in File Explorer"
    return "Show in File Manager"


def _norm(p):
    return os.path.normcase(os.path.normpath(p or ""))


def _plural(n, word):
    return "%d %s%s" % (n, word, "" if n == 1 else "s")


def same_picture(a, b):
    """Whether pictures *a* and *b* look the same: the same bytes, else the
    same size and the same pixels once both are RGBA (a PNG saved again, an
    RGB copy of an opaque picture).  A fully clear pixel is clear whatever
    color it holds underneath, since nothing of it is drawn (PAD-1016)."""
    try:
        if os.path.getsize(a) == os.path.getsize(b):
            with open(a, "rb") as fa, open(b, "rb") as fb:
                if fa.read() == fb.read():
                    return True
    except OSError:
        return False
    from PIL import Image
    from ...core.image import open_picture
    try:
        with open_picture(a) as ia, open_picture(b) as ib:
            if ia.size != ib.size:
                return False
            ia, ib = ia.convert("RGBA"), ib.convert("RGBA")
    except Exception:                                    # noqa: BLE001
        return False
    if ia.tobytes() == ib.tobytes():
        return True
    da, db = ia.getchannel("A"), ib.getchannel("A")
    if da.tobytes() != db.tobytes():
        return False
    # differ only under clear pixels? blank those on both and look again
    clear = da.point(lambda v: 255 if v == 0 else 0)
    blank = Image.new("RGBA", ia.size, (0, 0, 0, 0))
    ia.paste(blank, (0, 0), clear)
    ib.paste(blank, (0, 0), clear)
    return ia.tobytes() == ib.tobytes()


# ---------------------------------------------------------------------------
class ImagesTab(DotClipMixin, PictureCutoutMixin, LiveExtractMixin, TestTagMixin, ListPickMixin, ColourSaveMixin, FindOriginalsMixin, PixelEditMixin, SharpenMixin,
                PictureMakerMixin, ContentSearchMixin, SavedSteps, TabService):
    _u_label = "Replace Images"       # PAD-2618: Undo / Redo (undo_steps.py)
    _tc_kind = "image"                # PAD-1279: a TEST tick puts the row on the test card

    def _tc_project(self):
        return self._assets_dir()

    def _tc_file(self, rel):
        return self._cs_source(rel)

    ns = "images"
    key = "Replace Images"
    label = "Images"
    group = "Replace"
    icon = "images"
    exports = (
        "pending_image_assignments", "reveal_image_slot",
        "image_search_var", "image_source_filter_var",
        "image_change_filter_var", "image_group_by_scene_var",
        "image_keep_size_var", "image_status_var",
    )
    _orig_kind = "picture"
    _orig_label = LABEL

    def __init__(self, window):
        super().__init__(window)
        self.image_search_var = self.var("search")
        self.image_source_filter_var = self.var("source", value="All sources")
        self.image_change_filter_var = self.var("show", value="All")
        self.image_group_by_scene_var = self.var("grouped", "bool", False)
        self.image_keep_size_var = self.var("keep_size", "bool", False)
        self.image_status_var = self.var("status")
        self._sort = ("#0", False)
        self._slots = []
        self._reveal_after_scan = None
        self._by_rel = {}
        self._idx = {}
        self._assignments = {}
        # recorded picks whose file can't be reached right now, kept in the project (Simon, 2026-12-21)
        self._missing = {}
        self._keep_size = set()
        self._place_own = set()
        self._sh_init()         # PAD-2290: the pictures ticked "Sharpen with AI"
        self._color = {}        # rel -> this picture's own colour switch (PAD-312)
        self._color_all = False  # the Color profile tab's "every replaced picture" box
        # the advanced box (PAD-335): the game's own pictures take a switch too
        self._color_unlocked = False
        self._groups = {}
        self._group_occ = {}
        self._groups_all = {}
        self._key_tails = {}
        self._group_tags = {}
        self._turns = {}        # PAD-534: {(scan dir, rel): scene_turns}
        self._turns_busy = set()
        self._scan_id = 0
        self._frames_busy = False       # the scan's thread is still reading the animations (PAD-2499)
        self._scan_dir = ""
        self._scan_dir_prev = ""
        self._scan_t0 = None
        self._change_scan_id = 0
        self._change_running = False
        self._changed_on_disk = set()
        self._foreign_rels = set()
        self._foreign_twins = {}
        self._foreign_notes = {}
        self._rep_names = {}
        self._rep_names_dir = ""
        self._current_rel = None
        self._current_group = None
        self._preview_ver = 0
        self._open_groups = set()
        self._view_groups = {}
        self._atlas_cache = None
        self._keep_col_cache = None
        self._nchunks = 0
        self._shown = 0
        self._focus_n = 0
        self._running = False
        self._visible_mfr = False
        self._quiet = 0
        #: a file picker of this tab is open (see _pick)
        self._picking = False
        # PAD-463 (DragonRR): the Video tab's color work on pictures: the
        # preview's three switches (remembered as the Video tab's are), each
        # pane's Original / With its color profile, and Compare
        self._lsw = look_switches.initial(window, "images")
        self._pview = {"orig": None, "rep": None}
        self._pview_key = None
        self._looks = {}             # token -> colour steps the page may ask for
        self._looks_lock = threading.Lock()
        self._cmp = []               # Compare's tiles
        self._cmp_ids = 0
        self._cmp_open = False
        self._same_cancel = None
        self._ci_init()                 # PAD-2285: Search by content
        self._u_dir = ""                # PAD-2618: the project folder the undo steps are of
        self._u_init()
        for v in (self.image_search_var, self.image_source_filter_var,
                  self.image_change_filter_var,
                  self.image_group_by_scene_var):
            v.trace_add("write", lambda *_a: self._refresh_image_list())
        self.set(pil_ok=True, note="", scanning=False, view=[], nchunks=0,
                 empty={"text": EMPTY_NO_FOLDER, "busy": False},
                 sort={"key": "#0", "desc": False},
                 cols={"n": False, "keep": False, "color": False},
                 color_unlock={"offered": False, "on": False},
                 can_clear=False, same=None,
                 running=False, preview=self._empty_preview(), dir="",
                 focus=None, total=0, shown=0,
                 reveal_label=reveal_menu_label(), sources=list(SOURCES),
                 shows=list(CHANGE_FILTER_VALUES),
                 widths=self._saved_widths(),
                 look=self._no_look(),
                 compare={"open": False, "max": COMPARE_MAX, "tiles": []})

    # ------------------------------------------------------------------
    # small accessors
    # ------------------------------------------------------------------
    def _assets_dir(self):
        var = getattr(self.window, "write_assets_var", None)
        try:
            return ((var.get() if var is not None else "") or "").strip()
        except Exception:                                # noqa: BLE001
            return ""

    def _is_running(self):
        try:
            return bool(self.window._is_running())
        except Exception:                                # noqa: BLE001
            return self._running

    def _live(self, assets_dir):
        return bool(self._scan_dir) and _norm(self._scan_dir) == _norm(
            assets_dir)

    def _is_current_tab(self):
        return self.store.get("shell", "tab") == self.ns

    # ------------------------------------------------------------------
    # hooks
    # ------------------------------------------------------------------
    def on_manufacturer(self, mfr):
        """Tk apply_manufacturer's "same clean slate for the image tab"."""
        self._cut_end()
        self._visible_mfr = bool(getattr(mfr.capabilities, "replace_image",
                                         False))
        self._mfr_key = getattr(mfr, "key", "") or ""
        self._scan_id += 1
        self._frames_busy = False
        self._change_scan_id += 1
        self._slots = []
        self._by_rel = {}
        self._idx = {}
        self._assignments = {}
        # recorded picks whose file can't be reached right now, kept in the project (Simon, 2026-12-21)
        self._missing = {}
        self._keep_size = set()
        self._place_own = set()
        self._sharp = set()
        self._color = {}
        self._color_all = False
        self._color_unlocked = False
        self._u_forget()
        self._scan_dir = ""
        self._ci.forget()
        self._changed_on_disk = set()
        self._foreign_rels = set()
        self._foreign_twins = {}
        self._open_groups = set()
        self._scan_t0 = None
        self._change_running = False
        self._cmp_reset()
        self._clear_preview()
        try:
            note = mfr.image_note() or ""
        except Exception:                                # noqa: BLE001
            note = ""
        self.set(note=note, scanning=False, dir="",
                 pex=self._pex_available(),
                 # Stern SAM's DMD: shades of one color - no Colors bar,
                 # no scenes to group by
                 shades_only=bool(getattr(mfr.capabilities, "dmd_shades",
                                          False)),
                 # PAD-1612: Fonts… and Group by scene need scene trees
                 # (Stern); JJP's loose pictures have none
                 scenes=bool(getattr(mfr.capabilities, "scenes", False)),
                 empty={"text": EMPTY_NO_FOLDER, "busy": False})
        self._refresh_pillow()
        self._refresh_image_list()

    def on_show(self):
        self._refresh_pillow()
        self._tc_publish()           # PAD-1279: the TEST column
        self._maybe_rescan_image()
        self.restamp()
        self.set(pex=self._pex_available())
        # the Color profile tab's profiles change elsewhere (PAD-463)
        self.publish_look()

    def on_close(self):
        self._cut_quit()
        self._mp_quit()
        super().on_close()

    def on_running(self, running, mode):
        self._running = bool(running)
        self.set(running=bool(running))
        self._update_clear_all()
        self._ci.set_running(running)

    # PAD-2285: Search by content (picture_index.py)
    def _ci_project(self):
        return self._scan_dir if self._slots else ""

    def _ci_files(self):
        # a glyph is one letter of a font: there is nothing to see in it
        return [(s.rel_path, s.abs_path, "image") for s in self._slots
                if source_label(s.rel_path) != "Glyph"]

    def _ci_relist(self):
        if (self.image_search_var.get() or "").strip():
            self._refresh_image_list()

    def _refresh_pillow(self):
        from ...core import image as _image
        self.set(pil_ok=bool(_image.pil_available()))

    def _pex_available(self):
        """"Find in Partition Explorer" needs the Partition Explorer tab
        and a maker whose files core.card_paths can place on the image."""
        if self.mfr is None or not self.mfr.finds_partition_files():
            return False
        if not self.window.tab_visible("Partition Explorer"):
            return False
        return self._pex_jump() is not None

    def _pex_jump(self):
        svc = self.window.service("partitions")
        fn = getattr(svc, "find_in_partition", None)
        return fn if callable(fn) else None

    def _maybe_rescan_image(self):
        mfr = self.mfr
        if mfr is None or not getattr(mfr.capabilities, "replace_image",
                                      False):
            return
        assets_path = self._assets_dir()
        if assets_path and assets_path != self._scan_dir:
            self._scan_image_slots_async()
        elif not assets_path and not self._slots:
            self.set(empty={"text": EMPTY_NO_FOLDER, "busy": False})

    # ------------------------------------------------------------------
    # scanning
    # ------------------------------------------------------------------
    @rpc
    def scan(self):
        self._scan_image_slots_async()
        return True

    def _scan_image_slots_async(self):
        from ...core.image_slots import scan_image_slots
        assets_path = self._assets_dir()
        self._scan_id += 1
        self._frames_busy = False
        scan_id = self._scan_id
        if not assets_path or not os.path.isdir(assets_path):
            self._slots = []
            self._by_rel = {}
            self._idx = {}
            self._groups = {}
            self._group_occ = {}
            self._groups_all = {}
            self._key_tails = {}
            self._set_scanning(False)
            self._refresh_image_list()
            self.set(empty={"text": EMPTY_NO_FOLDER, "busy": False})
            return
        quiet = self._live_take_quiet(scan_id)          # PAD-2280
        if not quiet:
            self._clear_preview()
        mfr = self.mfr

        def _work():
            try:
                roots = mfr.image_slot_dirs(assets_path) if mfr else None
            except Exception:                            # noqa: BLE001
                roots = None
            try:
                exts = mfr.image_slot_exts(assets_path) if mfr else None
            except Exception:                            # noqa: BLE001
                exts = None
            try:
                keep = mfr.slot_keep_dirs(assets_path) if mfr else ()
            except Exception:                           # noqa: BLE001
                keep = ()
            try:
                slots = scan_image_slots(assets_path, roots=roots, exts=exts,
                                         keep_dirs=keep,
                                         probe=False)
            except Exception:                            # noqa: BLE001
                slots = []
            try:
                groups, occ, where = scan_image_groups(assets_path)
            except Exception:                            # noqa: BLE001
                groups, occ, where = {}, {}, {}
            if self._scan_id != scan_id:
                return
            self.ctx.loop.post(self._populate_image_after_scan, slots,
                               scan_id, assets_path, groups, occ, where)
            try:
                if mfr:
                    mfr.animation_frames(assets_path)
            except Exception:                            # noqa: BLE001
                log.exception("animations of %s", assets_path)
            self.ctx.loop.post(self._frames_ready, scan_id)

        self._frames_busy = True
        if not quiet:
            self._set_scanning(True)
        threading.Thread(target=_work, daemon=True,
                         name="images-scan").start()

    def _set_scanning(self, active):
        """Tk _set_tab_scanning: the Scan button turns into Cancel scan, the
        list blanks under a busy indicator, and the scan is logged."""
        if active:
            if self._scan_t0 is not None:
                self.log("%s scan replaced after %.1f s by a newer scan."
                         % (SCAN_LABEL, time.monotonic() - self._scan_t0))
            self._scan_t0 = time.monotonic()
            self.log("%s scan started." % SCAN_LABEL)
            self.set(scanning=True, view=[],
                     empty={"text": EMPTY_SCANNING, "busy": True})
        else:
            if self._scan_t0 is not None:
                self.log("%s scan finished in %.1f s."
                         % (SCAN_LABEL, time.monotonic() - self._scan_t0))
            self._scan_t0 = None
            self.set(scanning=False)

    @rpc
    def cancel_scan(self):
        """Tk _cancel_scan."""
        self._scan_id += 1
        self._frames_busy = False
        if self._scan_t0 is not None:
            self.log("%s scan canceled after %.1f s."
                     % (SCAN_LABEL, time.monotonic() - self._scan_t0))
        self._scan_t0 = None
        self.set(scanning=False, view=[],
                 empty={"text": EMPTY_CANCELLED, "busy": False})
        return True

    def _populate_image_after_scan(self, slots, scan_id, scan_dir,
                                   groups=None, group_occ=None,
                                   group_all=None):
        if self._scan_id != scan_id:
            return
        from ...core import staged_changes
        quiet = self._live_populate(slots, scan_id, scan_dir)
        self._set_scanning(False)
        self._slots = slots
        self._by_rel = {s.rel_path: s for s in slots}
        self._idx = {s.rel_path: i for i, s in enumerate(slots)}
        self._groups = groups or {}
        self._group_occ = group_occ or {}
        self._groups_all = group_all or {}
        self._turns = {}
        self._key_tails = compute_key_tails(self._groups, self._groups_all)
        self._keep_col_cache = None
        self._quiet += 1
        same_project = _norm(scan_dir) == self._u_dir
        try:
            if scan_dir != self._scan_dir:
                staged = self._load_staged_changes(scan_dir)
                self._assignments = staged_changes.live_assignments(
                    staged.get("image"), self._by_rel)
                self._missing = staged_changes.missing_picks(
                    staged.get("image"), self._by_rel)
                self._keep_size = {
                    r for r in (staged.get("image_keep_size") or ())
                    if r in self._assignments or r in self._missing}
                self._place_own = {
                    r for r in (staged.get(PLACE_KEY) or ())
                    if r in self._assignments or r in self._missing}
                self._sharp = {r for r in (staged.get("image_sharpen") or ())
                               if r in self._by_rel}
                self._color_unlocked = bool(
                    staged.get("image_color_unlocked"))
                self._color = {
                    r: bool(v) for r, v in
                    (staged.get("image_color_slots") or {}).items()
                    if r in self._assignments or r in self._missing
                    or self._is_built(r)
                    or (self._color_unlocked and r in self._by_rel)}
                self._color_all = bool(staged.get("color_all_images"))
                self._warn_dropped_assignments(staged.get("image"),
                                               scan_dir)
                self._restore_change_filter(staged)
                self.image_group_by_scene_var.set(
                    bool(staged.get("image_group_by_scene")))
                tags = staged.get("image_group_tags")
                self._group_tags = (
                    {str(k): str(v).strip()[:50] for k, v in tags.items()
                     if str(v).strip()}
                    if isinstance(tags, dict) else {})
                self._seed_group_tags_from_library(scan_dir)
                srcf = staged.get("image_source_filter")
                self.image_source_filter_var.set(
                    srcf if srcf in SOURCES else "All sources")
            else:
                self._assignments = {
                    rel: rep for rel, rep in self._assignments.items()
                    if rel in self._by_rel}
                self._missing = {
                    rel: rep for rel, rep in self._missing.items()
                    if rel in self._by_rel}
                for rel, rep in list(self._missing.items()):    # its drive is back
                    if os.path.isfile(rep):
                        self._assignments.setdefault(rel, rep)
                        del self._missing[rel]
        finally:
            self._quiet -= 1
        folder_changed = scan_dir != self._scan_dir and not quiet
        self._scan_dir = scan_dir
        self._changed_on_disk = set()
        self._foreign_rels = set()
        self._foreign_twins = {}
        if folder_changed:
            self._cut_end()
            self._cmp_reset()
            self._clear_preview()
            self._open_groups = set()
        self.set(dir=scan_dir)
        if same_project:
            self._u_saw()
        else:
            self._u_dir = _norm(scan_dir)
            self._u_reset()
        self._refresh_image_list()
        rel, self._reveal_after_scan = self._reveal_after_scan, None
        if rel in self._by_rel:
            self._reveal(rel)
        elif not (quiet and self._current_rel in self._by_rel):
            self._select_first_row()
        self._start_change_scan()
        listed = getattr(self.window, "picks_listed", None)
        if listed is not None:
            listed()
        self._sh_kick()                     # PAD-2290
        self._ci.kick(self)
        self._probe_image_metadata_async(scan_id)
        self._targets_read()                # the Colors bar's Copy count, asked before this tab had opened

    # ------------------------------------------------------------------
    # metadata probe (Tk _run_probe_pass + _apply_image_meta)
    # ------------------------------------------------------------------
    def _probe_image_metadata_async(self, scan_id):
        from ...core.image import detect_image_info
        pending = [s for s in self._slots if s.info is None]
        if not pending:
            return
        q = queue_mod.SimpleQueue()
        done = threading.Event()
        current = lambda: self._scan_id                   # noqa: E731

        def _coordinator():
            from concurrent.futures import ThreadPoolExecutor, as_completed
            try:
                workers = min(8, (os.cpu_count() or 4))
                with ThreadPoolExecutor(max_workers=workers) as ex:
                    futs = {ex.submit(detect_image_info, s.abs_path): s
                            for s in pending}
                    for fut in as_completed(futs):
                        if current() != scan_id:
                            for f in futs:
                                f.cancel()
                            return
                        try:
                            info = fut.result()
                        except Exception:                # noqa: BLE001
                            info = None
                        q.put((futs[fut].rel_path, info))
            except Exception:                            # noqa: BLE001
                pass
            finally:
                done.set()

        def _drain():
            if current() != scan_id:
                return
            dirty = set()
            for _ in range(500):
                try:
                    rel, info = q.get_nowait()
                except queue_mod.Empty:
                    break
                i = self._apply_image_meta(scan_id, rel, info)
                if i is not None:
                    dirty.add(i // CHUNK)
            if dirty:
                self._publish_chunks(dirty)
            if not (done.is_set() and q.empty()):
                self.ctx.loop.after(100, _drain)

        threading.Thread(target=_coordinator, daemon=True,
                         name="images-probe").start()
        _drain()

    def _apply_image_meta(self, scan_id, rel, info):
        if self._scan_id != scan_id:
            return None
        slot = self._by_rel.get(rel)
        if slot is None:
            return None
        slot.info = info
        slot.probed = True
        return self._idx.get(rel)

    # ------------------------------------------------------------------
    # change-on-disk diff (Tk _start_change_scan and friends)
    # ------------------------------------------------------------------
    def _start_change_scan(self):
        from ...core import checksums, staged_originals
        assets_path = self._assets_dir()
        rels = [s.rel_path for s in self._slots]
        self._change_scan_id += 1
        scan_id = self._change_scan_id
        # (PAD-2280: a running Extract writes these files; it is asked at its end)
        if (not assets_path or not os.path.isdir(assets_path) or not rels
                or self._live_on()):
            self._changed_on_disk = set()
            self._foreign_rels = set()
            self._foreign_twins = {}
            self._mark_change_scan(False)
            return
        self._mark_change_scan(True)
        mfr = getattr(self, "mfr", None)

        def _work():
            from ...core import folder_match
            foreign, twins = set(), {}
            try:
                baseline = checksums.read_baseline_any(assets_path)
                rel_set = set(rels)
                snaps = {r for r in staged_originals.snapshot_rels(assets_path)
                         if r in rel_set}
                # Pictures decoded from a packed file have no baseline entry:
                # only their .orig/ snapshot says they changed (PAD-2158).
                try:
                    decoded = set(mfr.decoded_image_dirs(assets_path)
                                  if mfr else ())
                except Exception:                        # noqa: BLE001
                    decoded = set()
                hashable = [r for r in rels
                            if r.split("/", 1)[0] not in decoded]
                to_hash = [r for r in hashable if r not in snaps]
                changed = snaps | checksums.changed_rels(
                    assets_path, to_hash, baseline=baseline)
                if baseline:
                    foreign, twins = folder_match.foreign_twins(hashable,
                                                                baseline)
            except Exception:                            # noqa: BLE001
                changed = set()

            def _apply():
                if self._change_scan_id != scan_id:
                    return
                self._changed_on_disk = set(changed)
                self._foreign_rels = set(foreign)
                self._foreign_twins = dict(twins)
                self._mark_change_scan(False)
                self._note_foreign_slots(assets_path, foreign, twins)
                self._refresh_image_list()
                if self._current_rel is not None:
                    self._render_preview(self._current_rel)

            self.ctx.loop.post(_apply)

        threading.Thread(target=_work, daemon=True,
                         name="images-changes").start()

    def _mark_change_scan(self, running):
        self._change_running = bool(running)
        text = self.image_status_var.get() or ""
        has = text.endswith(CHANGE_SCAN_NOTE)
        if running and text and not has:
            self.image_status_var.set(text + CHANGE_SCAN_NOTE)
        elif not running and has:
            self.image_status_var.set(text[:-len(CHANGE_SCAN_NOTE)])

    def _change_scan_note(self):
        return CHANGE_SCAN_NOTE if self._change_running else ""

    def _note_foreign_slots(self, assets_path, foreign, twins=None):
        key = _norm(assets_path)
        if self._foreign_notes.get(key) == len(foreign):
            return
        self._foreign_notes[key] = len(foreign)
        if not foreign:
            return
        shown = ", ".join(sorted(foreign)[:3])
        if len(foreign) > 3:
            shown += ", and %d more" % (len(foreign) - 3)
        self.log(
            "%s: %d file(s) in this folder aren't part of this extract (%s). "
            "They are listed here, but nothing on the card matches them so a "
            "build can't use them — usually files copied in from a different "
            "extract, or a mod pack built from a different card (importing "
            "that pack again takes them back out)."
            % (SCAN_LABEL, len(foreign), shown), "warning")
        twins = twins or {}
        if twins:
            rel = sorted(twins)[0]
            self.log(
                "%s: %d of them are named like one of the card's files but "
                "are a different file type (%s where the card has %s), so "
                "they sit beside their slot instead of in it. Keep your files "
                "in a folder of their own and use \"Replace from folder…\": "
                "it matches names whatever the file type."
                % (SCAN_LABEL, len(twins), os.path.basename(rel),
                   os.path.basename(twins[rel])), "warning")

    def _slot_not_on_card(self, rel):
        return rel is not None and rel in self._foreign_rels

    def _slot_changed_on_disk(self, rel):
        if rel in self._changed_on_disk:
            return True
        from ...core import staged_originals
        return staged_originals.snapshot_path(self._scan_dir or None,
                                              rel) is not None

    def _changed_on_disk_cell(self, rel):
        name = self._remembered_rep_name(rel)
        return "✓ changed on disk (%s)" % name if name else "✓ changed on disk"

    def _rep_pane_empty_text(self, rel, default):
        from ...core import staged_originals
        if rel is None or not self._slot_changed_on_disk(rel):
            return default
        if self._slot_not_on_card(rel):
            twin = (self._foreign_twins or {}).get(rel)
            if twin:
                fix = ("keep your files in a folder of their own and use "
                       "\"Replace from folder…\" above, which matches names "
                       "whatever the file type." if twin in self._by_rel else
                       "extract the card again into a fresh folder, keep your "
                       "files in a folder of their own, and use \"Replace "
                       "from folder…\" there, which matches names whatever "
                       "the file type.")
                return ("this file is not part of this extract. The card's "
                        "file is %s and this one is %s: a file dropped into "
                        "the project folder only counts under the card's "
                        "exact name, file type included, so the next build "
                        "cannot use it. Instead, %s"
                        % (os.path.basename(twin), os.path.basename(rel), fix))
            return ("this file is not part of this extract — nothing on the "
                    "card matches its name, so the next build cannot put it "
                    "anywhere. Files copied in from a different extract do "
                    "this (a scene picture's or glyph's name ends in a "
                    "fingerprint of the card it came from, so a copy from "
                    "another card, or from one already built with changes, "
                    "is named differently), and so does a mod pack made from "
                    "an older extract. Use \"Transfer Mods to New Version\" on "
                    "the Mod Pack tab to carry changes over by content instead "
                    "of by name.")
        if staged_originals.snapshot_path(self._scan_dir or None, rel):
            return default
        return ("already changed on disk — the change is on the left, and it "
                "is what the next build puts on the card. No original was "
                "saved for this slot.")

    # ------------------------------------------------------------------
    # the sidecar (Tk _load_staged_changes / _save_staged_changes, image part)
    # ------------------------------------------------------------------
    def _load_staged_changes(self, assets_dir):
        from ...core import staged_changes
        data = staged_changes.load(assets_dir)
        self._rep_names_dir = assets_dir
        self._rep_names = {
            rel: str(name)
            for rel, name in (data.get("replacement_names") or {}).items()
            if isinstance(name, str) and name.strip()}
        return data

    def _is_built(self, rel):
        """The user's own picture an earlier build put in the folder, its pick
        gone (a "changed on disk (name)" row, PAD-345): never the game's own
        picture, so never locked and never rebuilt from .orig/ (Stern's)."""
        return bool(rel and not self._assignments.get(rel)
                    and self._remembered_rep_name(rel))

    def _remembered_rep_name(self, rel):
        if not self._scan_dir or not self._rep_names:
            return ""
        if _norm(self._scan_dir) != _norm(self._rep_names_dir or "\0"):
            return ""
        return self._rep_names.get(rel, "")

    def _pin_own_boxes(self, assets_dir, data):
        """PAD-1301: a Scenes node laid out over a picture kept at its own size keeps that
        picture's box before a new pick takes its place (scene_share.pin_own_boxes)."""
        was, kept = dict(data.get("image") or {}), set(data.get("image_keep_size") or ())
        now, keep = self._assignments, self._keep_size
        changed = [r for r in set(was) | set(now)
                   if was.get(r) != now.get(r) or (r in kept) != (r in keep)]
        if not changed:
            return
        try:
            from ...plugins.stern import scene_share
            scene_share.pin_own_boxes(assets_dir, changed, was, kept)
        except Exception:                            # noqa: BLE001 - the save goes on
            pass

    def _save_staged_changes(self):
        """The image sections of the sidecar (every other tab's sections are
        re-read from the file and written back untouched, so one tab's save
        never wipes another's)."""
        from ...core import history_log, staged_changes
        assets_dir = self._assets_dir()
        if not assets_dir or not os.path.isdir(assets_dir):
            return
        data = staged_changes.load(assets_dir)
        hist = []
        if self._live(assets_dir):
            # Simon (2026-12-21): a pick whose file can't be reached stays recorded
            for rel in [r for r in self._missing if r in self._assignments]:
                del self._missing[rel]
            picks = staged_changes.with_missing(self._assignments, self._missing)
            hist += history_log.diff_assignments(
                "image", data.get("image"), picks)
            self._pin_own_boxes(assets_dir, data)
            data["image"] = picks
            data["image_keep_size"] = sorted(
                r for r in self._keep_size if r in picks)
            place = sorted(r for r in self._place_own if r in picks)
            if place:
                data[PLACE_KEY] = place
            else:
                data.pop(PLACE_KEY, None)
            self._sh_write(data, "image_sharpen", picks,
                           lambda n: self._sh_themed(n))
            slots = {r: v for r, v in self._color.items()
                     if r in picks or self._is_built(r)
                     or (self._color_unlocked and r in self._by_rel)}
            # the themes' switches ("@<n>:<rel>", scene_variants.theme_key) are kept as they are
            slots.update({k: v for k, v in (data.get("image_color_slots") or {}).items()
                          if str(k).startswith("@")})
            if slots:
                data["image_color_slots"] = slots
            else:
                data.pop("image_color_slots", None)
            if self._color_unlocked:
                data["image_color_unlocked"] = True
            else:
                data.pop("image_color_unlocked", None)
            data["image_change_filter"] = self.image_change_filter_var.get()
            data["image_group_by_scene"] = bool(
                self.image_group_by_scene_var.get())
            data["image_group_tags"] = {
                k: v for k, v in self._group_tags.items() if v}
            data["image_source_filter"] = self.image_source_filter_var.get()
            try:
                from ...core import tag_library
                known = {self._group_of(s.rel_path)[0] for s in self._slots}
                known |= set(self._group_tags)
                tag_library.remember(assets_dir, self._group_tags, known)
            except Exception:                            # noqa: BLE001
                pass
            names = dict(data.get("replacement_names") or {})
            for rel, path in self._assignments.items():
                if isinstance(path, str) and path.strip():
                    names[rel] = os.path.basename(path)
            if names:
                data["replacement_names"] = names
        staged_changes.save(assets_dir, data)
        if self._live(assets_dir):
            self._u_saved()                 # PAD-2618
        self._sh_kick()                     # PAD-2290
        history_log.record(assets_dir, [h for h in hist if h])
        cb = self.window.cb.get("on_folder_state_written")
        if cb is not None:
            cb(assets_dir)

    def _warn_dropped_assignments(self, saved, scan_dir):
        from ...core import staged_changes, staged_originals
        kind = "image"
        dropped = staged_changes.dropped_assignments(saved, self._by_rel)
        if not dropped:
            return
        any_pending = False
        for rel, path, why in dropped[:6]:
            alt = staged_changes.same_stem_sibling(path)
            hint = ('\n        (a file named "%s" IS in that folder — same '
                    "name, different extension. If that's this clip "
                    "re-exported, re-pick it.)" % alt) if alt else ""
            if staged_originals.snapshot_path(scan_dir, rel):
                self.log(
                    'Note: "%s" already holds its %s replacement (changed on '
                    'disk) — nothing is lost.  But the source file it was '
                    'made from wasn\'t found (%s), so it can\'t be '
                    're-applied until it\'s re-picked:\n        %s%s'
                    % (rel, kind, why, path, hint), "info")
            elif rel in self._by_rel:
                # Simon (2026-12-21): kept in the project, not dropped
                self.log(
                    'The %s replacement for "%s" is kept, but its file can\'t '
                    'be found (%s):\n        %s%s'
                    % (kind, rel, why, path, hint), "warning")
            else:
                any_pending = True
                self.log(
                    'Saved %s replacement for "%s" wasn\'t restored — %s:\n'
                    '        %s%s' % (kind, rel, why, path, hint), "error")
        if len(dropped) > 6:
            self.log("…and %d more saved %s replacement(s) like this."
                     % (len(dropped) - 6, kind),
                     "error" if any_pending else "info")
        # Once per folder across the Replace tabs (Tk kept one flag on the
        # window for audio, video and images; so does this).
        key = _norm(scan_dir)
        if getattr(self.window, "_relink_hint_for", None) != key:
            self.window._relink_hint_for = key
            self.log(
                'Moved this project (or the files it points at) to another '
                'PC or drive? Project ▾ → "Relink moved files…" searches a '
                'folder you pick and re-points every one of these at once.',
                "info")

    def _restore_change_filter(self, staged):
        # a folder that doesn't say shows everything, whatever the last
        # project was filtered to
        self.image_change_filter_var.set("All")
        val = staged.get("image_change_filter")
        if val in CHANGE_FILTER_VALUES:
            self.image_change_filter_var.set(val)
        elif "image_changed_only" in staged:
            self.image_change_filter_var.set(
                "Changed" if staged["image_changed_only"] else "All")

    def _seed_group_tags_from_library(self, scan_dir):
        try:
            present = {self._group_of(s.rel_path)[0] for s in self._slots}
        except Exception:                                # noqa: BLE001
            return
        try:
            from ...core import staged_changes, tag_library
            seeded = tag_library.seed_tags(scan_dir, present)
            added = False
            for key, name in seeded.items():
                if key not in self._group_tags:
                    self._group_tags[key] = name
                    added = True
            if added:
                data = staged_changes.load(scan_dir)
                merged = dict(data.get("image_group_tags") or {})
                merged.update({k: v for k, v in self._group_tags.items()
                               if v})
                data["image_group_tags"] = merged
                staged_changes.save(scan_dir, data)
        except Exception:                                # noqa: BLE001
            pass

    # ------------------------------------------------------------------
    # grouping + keep size
    # ------------------------------------------------------------------
    def _group_of(self, rel):
        g = self._groups.get(rel)
        if g is not None:
            return g
        folder = os.path.dirname(rel).replace("\\", "/") or "(root)"
        return ("dir::" + folder, folder, 0)

    def _groups_of(self, rel):
        return self._groups_all.get(rel) or [self._group_of(rel)]

    def _group_matches(self, group, query):
        key, label, _order = group
        if (query in label.lower()
                or query in self._group_tags.get(key, "").lower()):
            return True
        k = key.lower()
        if "/" in query or "\\" in query:
            return query.replace("\\", "/") in k
        return query in self._key_tails.get(k, k)

    def _font_atlas_stems(self):
        scan = self._scan_dir or ""
        cache = self._atlas_cache
        if cache and cache[0] == scan:
            return cache[1]
        stems = set()
        tex = os.path.join(scan, "images", "scene_textures")
        try:
            stems.update(os.listdir(os.path.join(tex, "glyphs")))
        except OSError:
            pass
        try:
            with open(os.path.join(tex, "glyph_images.txt"),
                      encoding="utf-8") as f:
                for line in f:
                    cols = line.rstrip("\r\n").split("\t")
                    if len(cols) >= 2 and not line.startswith("#"):
                        stems.add(os.path.splitext(
                            os.path.basename(cols[1]))[0])
        except OSError:
            pass
        self._atlas_cache = (scan, stems)
        return stems

    def _can_keep_size(self, rel):
        if not rel or rel not in self._by_rel:
            return False
        if source_label(rel) != "Radium":
            return False
        stem = os.path.splitext(os.path.basename(rel))[0]
        return stem not in self._font_atlas_stems()

    def _theme_keep(self, rel):
        """``(n, the theme's own picture or None, its Keep size tick)`` with theme *n* (2 and up) picked here, else
        None. Simon (2026-11-20): Keep size per theme - a theme's own picture has its own tick (a picture it has not
        picked is theme 1's, at theme 1's size)."""
        state = getattr(self, "_set_state", None)       # (a test's stand-in borrows the row code alone)
        n, picks, _rows = state() if state is not None else (1, {}, {})
        if n < 2:
            return None
        from ...plugins.stern import scene_variants as SV
        rep = picks.get(rel)
        return n, rep, bool(rep) and SV.keeps_size(self._scan_dir or "", n, rel, picks)

    def _keep_state(self, rel):
        theme = self._theme_keep(rel)
        if theme is not None:
            return theme[2] if theme[1] and self._can_keep_size(rel) else None
        if not (self._assignments.get(rel) and self._can_keep_size(rel)):
            return None
        return rel in self._keep_size

    # -- the chosen-files colour profile (PAD-312) ------------------------
    def _per_file_colour(self):
        """Is the chosen-files profile offered here?  Only where the
        display-wide profile does not correct the files itself (Spike 2)."""
        mfr = self.mfr
        try:
            return bool(mfr is not None and mfr.colour_profile_on_display())
        except Exception:                               # noqa: BLE001
            return False

    # -- themes' colour (Simon: "every single image can be colour profiled", per theme) -------------------------------
    def _theme_of(self, rel):
        """``(n, picture rel, in a scene)`` for *rel* - a plain picture rel (the theme picked now) or a theme key
        ("@<n>:<rel>", the Colours bar's for a theme's picture)."""
        from ...plugins.stern import scene_variants as SV
        n, base = SV.split_theme_key(rel)
        if n == 1:
            n = self._image_set()
        rows = {}
        if n > 1:
            state = getattr(self, "_set_state", None)
            rows = state()[2] if state is not None else {}
            # (Simon, 2026-11-19: the Scenes Colors bar edits the theme Scenes shows, which need not be the one picked
            # here - this tab's rows are read only while it has a theme picked)
            rows = rows or SV.picture_rows(self._scan_dir or "")
        return n, base, bool(rows.get(base))

    def _theme_color_state(self, n, rel):
        """Theme *n*'s switch for scene picture *rel*: its own, else theme 1's."""
        from ...plugins.stern import scene_variants as SV
        try:
            on, _prof = SV.theme_colour(self._scan_dir or "", n, rel)
        except Exception:                               # noqa: BLE001
            return False
        return bool(on)

    def _put_theme_switches(self, switches):
        """Theme keys' switches (``{key: True / False / None}``), one save; returns what each was."""
        from ...core import colour_profile as cp, staged_changes
        folder = self._scan_dir or ""
        if not folder or not switches:
            return {}
        data = staged_changes.load(folder)
        m = dict(data.get(cp.IMAGE_SLOTS_KEY) or {})
        before = {}
        for key, value in switches.items():
            before[key] = m.get(key)
            if value is None:
                m.pop(key, None)
            else:
                m[key] = bool(value)
        if m:
            data[cp.IMAGE_SLOTS_KEY] = m
        else:
            data.pop(cp.IMAGE_SLOTS_KEY, None)
        staged_changes.save(folder, data)
        return before

    def _set_theme_color(self, n, rel, in_scene, value):
        from ...plugins.stern import scene_variants as SV
        if not (in_scene and self._per_file_colour()):
            return False
        self._put_theme_switches({SV.theme_key(n, rel): value})
        self.log("Replace Images: theme %d: %s %s." % (
            n, rel, "has the color profile attached" if value else "has no color profile attached"
            if value is not None else "follows theme 1's color switch again"), "info")
        i = self._idx.get(rel)
        if i is not None:
            self._publish_chunks({i // CHUNK})
        if rel == self._current_rel:
            self._render_preview(rel)
        else:
            self.publish_look()
        self._color_changed()
        return True

    def _color_state(self, rel):
        """``True`` / ``False`` for a replaced picture (its own switch, else
        the tab-wide box) or, behind the advanced unlock, a game picture (its
        own switch only, PAD-335); ``None`` when there is nothing to correct.
        With a theme picked (2 and up): the theme's switch for a picture in a
        scene - every one has one, locked or not - and none for any other."""
        if not (rel and self._per_file_colour()):
            return None
        n, base, in_scene = self._theme_of(rel) if hasattr(self, "_set_state") else (1, rel, False)
        if n > 1:
            return self._theme_color_state(n, base) if in_scene else None
        return self._color_state1(rel)

    def _color_state1(self, rel):
        """:meth:`_color_state` of theme 1, whichever theme is picked."""
        if not (rel and self._per_file_colour()):
            return None
        if not self._assignments.get(rel):
            if not (self._is_built(rel)
                    or (self._color_unlocked and rel in self._by_rel)):
                return None
            return bool(self._color.get(rel))
        own = self._color.get(rel)
        return bool(self._color_all if own is None else own)

    def _color_locked(self, rel):
        """The game's own picture with the advanced box off (PAD-335): no
        switch, shown as a blue lock, the way Scenes and Video show it.
        In a theme (2 and up) a picture in a scene is never locked."""
        if hasattr(self, "_set_state") and rel and self._per_file_colour():
            n, _base, in_scene = self._theme_of(rel)
            if n > 1:
                return not in_scene
        return bool(rel and not self._assignments.get(rel)
                    and not self._color_unlocked
                    and not self._is_built(rel)
                    and self._per_file_colour())

    def _offers_color(self):
        return bool(self._slots) and self._per_file_colour()

    @rpc
    def set_color_unlocked(self, value):
        """The advanced "Unlock the game's own pictures" box (PAD-335): a
        game picture gets a color switch of its own.  Turning it off drops
        those switches and puts back any game picture a build corrected."""
        if not self._per_file_colour():
            return False
        value = bool(value)
        if value == self._color_unlocked:
            return True
        self._color_unlocked = value
        restored = []
        from ...core import colour_profile as cp, staged_changes
        folder = self._assets_dir()
        if value:
            # PAD-525: the switches they had when the box went off come back
            back = 0
            try:
                if folder:
                    data = staged_changes.load(folder)
                    kept = cp.unlock_switches(data)
                    staged_changes.save(folder, data)
                    for r, v in kept.items():
                        if (r in self._by_rel and not self._assignments.get(r)
                                and not self._is_built(r) and r not in self._color):
                            self._color[r] = v
                            back += 1
            except Exception:                           # noqa: BLE001
                log.exception("images unlock: switches back")
            self.log("Replace Images: the game's own pictures are unlocked: "
                     "each one can have the individual files color profile "
                     "baked in when you build%s." % (
                         "; %d have their color switch back" % back
                         if back else ""), "info")
        else:
            stock = [r for r in self._color if not self._assignments.get(r)
                     and not self._is_built(r)]
            kept = {r: self._color.pop(r) for r in stock}
            # the game's own lines of text in Scenes are locked again too (PAD-438); both
            # keep their switches for the next tick (PAD-525)
            try:
                if folder:
                    data = staged_changes.load(folder)
                    cp.lock_switches(data, kept)
                    staged_changes.save(folder, data)
            except Exception:                           # noqa: BLE001
                log.exception("images unlock: switches put aside")
            if not self._is_running():
                restored = self._put_back_originals(
                    self._applied_replacement_rels(stock))
            self.log("Replace Images: the game's own pictures are locked "
                     "again (their color switches come back when it is "
                     "ticked)%s." % (
                         "; %d corrected one(s) have their own colors back "
                         "in the project folder" % len(restored)
                         if restored else ""), "info")
        self._save_staged_changes()
        self._refresh_image_list()
        if self._current_rel:
            self._render_preview(self._current_rel)
        else:
            self.publish_look()
        self._color_changed()
        return True

    def _color_row(self, rel):
        """The preview pane's switch: ``{on, own, all, name}`` or None."""
        on = self._color_state(rel)
        if on is None:
            return None
        from ...core import colour_profile as cp
        n, base, _in = self._theme_of(rel)
        if n > 1:
            from ...plugins.stern import scene_variants as SV
            key = SV.theme_key(n, base)
            try:
                name = SV.theme_colour(self._scan_dir or "", n, base)[1].label()
            except Exception:                           # noqa: BLE001
                name = "color profile"
            own = cp.asset_settings(self._scan_dir or "")["images"].get(key) is not None
            return {"on": on, "own": own, "all": False, "name": name, "stock": False, "theme": n, "key": key}
        try:
            # its own profile (PAD-368), else the project's
            name = cp.file_profile(self._assets_dir() or "", "images",
                                   rel).label()
        except Exception:                               # noqa: BLE001
            name = "color profile"
        row = {"on": on, "own": rel in self._color, "all": self._color_all,
               "name": name, "stock": not self._assignments.get(rel)
               and not self._is_built(rel)}
        if self._is_built(rel):
            row["built"] = True                     # PAD-345: the user's own
        return row

    def color_all_changed(self):
        """The Color profile tab moved its "every replaced picture" box."""
        from ...core import staged_changes
        folder = self._assets_dir()
        was = self._color_all
        self._color_all = bool(folder and staged_changes.peek(folder).get(
            "color_all_images"))
        if self._color_all != was:
            # PAD-464: the Colors bar tells every change, a slider's too; the
            # rows show the switches alone, so only the box moving redraws
            # them (thousands of rows, a tenth of a second a move)
            self._publish_chunks()
        if self._current_rel:
            self._render_preview(self._current_rel)
        else:
            self.publish_look()

    def _color_changed(self):
        """A switch moved here: the Color profile tab's counts, the Write
        tab's pending list and an open Scenes editor follow."""
        for ns, name in (("color", "asset_switches_changed"),
                         ("write", "_maybe_rescan_write_preview"),
                         ("text", "scenes_pictures_changed")):
            try:
                fn = getattr(self.window.service(ns), name, None)
            except Exception:                           # noqa: BLE001
                fn = None
            if fn is not None:
                try:
                    fn()
                except Exception:                       # noqa: BLE001
                    log.exception("images color %s.%s", ns, name)

    @rpc
    def set_color(self, rel, value):
        """This picture's own colour switch (PAD-312): True / False, or
        None to follow the Color profile tab's box again. With a theme picked,
        or a theme key (the Colours bar's), the theme's switch (None: theme 1's
        again)."""
        n, base, in_scene = self._theme_of(rel)
        if n > 1:
            return self._set_theme_color(n, base, in_scene, value)
        if not (rel in self._by_rel and self._per_file_colour()):
            return False
        built = self._is_built(rel)
        stock = not self._assignments.get(rel) and not built
        if stock and not self._color_unlocked:
            return False
        if built and not value:
            # the user's own built picture: its uncorrected copy goes back
            from ...core import colour_profile as cp
            self._color.pop(rel, None)
            back = (not self._is_running()
                    and cp.put_back_uncorrected(self._scan_dir, rel))
            self.log("Replace Images: %s has no color profile attached%s." % (
                rel, " (its uncorrected copy is back in the project folder)"
                if back else ""), "info")
        elif stock and not value:
            # a game picture has no box to follow: off is no switch, and a
            # copy a build already corrected gets its own colors back
            self._color.pop(rel, None)
            back = ([] if self._is_running() else
                    self._put_back_originals(
                        self._applied_replacement_rels([rel])))
            self.log("Replace Images: %s keeps the game's own colors%s." % (
                rel, " (its original is back in the project folder)"
                if back else ""), "info")
        elif value is None:
            self._color.pop(rel, None)
            self.log("Replace Images: %s follows the Color profile tab's "
                     "box again (%s)." % (
                         rel, "color profile attached" if self._color_all
                         else "no color profile attached"), "info")
        else:
            self._color[rel] = bool(value)
            self.log("Replace Images: %s %s." % (
                rel, "has the color profile attached" if value
                else "has no color profile attached"), "info")
        self._save_staged_changes()
        i = self._idx.get(rel)
        if i is not None:
            self._publish_chunks({i // CHUNK})
        if rel == self._current_rel:
            self._render_preview(rel)
        else:
            self.publish_look()
        self._color_changed()
        return True

    def color_targets(self, scope="profiled"):
        """The pictures the Colors bar's Apply to all gives its profile,
        ``{rel: attached}`` (PAD-439).  *scope* (PAD-462): "profiled", the
        pictures with a color profile attached (replaced, built earlier, or a
        game picture unlocked); "all", every picture that is not locked: each
        replaced or built one, and with the game's own pictures unlocked
        every one."""
        if not self._per_file_colour():
            return {}
        out = {}
        n = self._image_set() if hasattr(self, "_set_state") else 1
        themes = getattr(self, "_targets_themes", "this")
        names = (self.window.service("imgsets").get("names") or []) if self.window.service("imgsets") else []
        # the themes asked (Simon, 2026-11-19: "This theme", or "Choose themes" - a list of theme numbers, all ticked
        # = every theme): theme 1's pictures by their own rel, the others' by theme key
        want = (set(range(1, max(1, len(names)) + 1)) if themes == "all"
                else {int(t) for t in themes} if isinstance(themes, (list, tuple, set)) else {n})
        if 1 in want:
            rels = (self._by_rel if scope == "all" else set(self._assignments)
                    | {r for r, v in self._color.items() if v})
            for rel in rels:
                on = self._color_state1(rel) if rel in self._by_rel else None
                if on is not None and (on or scope == "all"):
                    out[rel] = on
        # the themes (Simon: "apply to all in this set ... all, set 1...N"): a theme's every picture in a scene, by its
        # theme key; "all" follows the unlock as theme 1 does (unlocked: every one; else the ones replaced - in theme 1
        # or in the theme - or built)
        themes_n = sorted(t for t in want if 1 < t <= len(names))
        if themes_n:
            from ...plugins.stern import scene_variants as SV
            from ...core import colour_profile as cp, staged_changes
            _n, _picks, rows = self._set_state()
            rows = rows or SV.picture_rows(self._scan_dir or "")
            side = staged_changes.peek(self._scan_dir or "")
            settings = cp.asset_settings(self._scan_dir or "")
            slots = settings["images"]

            def _theme_on(t, rel, picks):       # SV.theme_colour's switch, read once for the whole list
                own = slots.get(SV.theme_key(t, rel))
                if own is not None:
                    return bool(own)
                # (Simon, 2026-11-19: a picture the theme picked is new, so raw - off until switched on)
                return (SV._theme1_switch(self._scan_dir, side, settings, rel)
                        if SV.theme_falls_back(self._scan_dir, t, rel, picks) else False)
            for t in themes_n:
                picks = SV.set_pictures(self._scan_dir or "", t)
                for rel in self._by_rel:
                    if not rows.get(rel):
                        continue
                    if scope == "all" and not (self._color_unlocked or rel in picks
                                               or self._assignments.get(rel) or self._is_built(rel)):
                        continue
                    on = _theme_on(t, rel, picks)
                    if on or scope == "all":
                        out[SV.theme_key(t, rel)] = on
        return out

    def targets_pending(self):
        """Simon (2026-11-19): "0 ASSETS" in the Colors bar's Copy on Scenes and Video until this tab had been
        opened - it knows no pictures until it has scanned the project. True while it has not read the project
        yet; the scan is started here (once), and the Colors bar told when it lands (color.targets_ready)."""
        mfr = self.mfr
        if not (self._per_file_colour() and getattr(mfr.capabilities, "replace_image", False)):
            return False
        path = self._assets_dir()
        if not path or not os.path.isdir(path) or path == self._scan_dir:
            return False
        if self._scan_t0 is None:
            self._scan_image_slots_async()
        return True

    def _targets_read(self):
        fn = getattr(self.window.service("color"), "targets_ready", None)
        if fn is not None:
            try:
                fn()
            except Exception:                           # noqa: BLE001
                log.exception("images color targets_ready")

    # ---- Save with color profile (PAD-604) -----------------------------
    _cs_kind = "images"
    _cs_noun = ("picture", "pictures")

    def _cs_project(self):
        return self._assets_dir()

    def _cs_profiled(self):
        return self.color_targets("profiled")

    def _cs_source(self, rel):
        """The picture *rel*'s profile goes on: the Replacement pane's
        (a pick, or the uncorrected copy of one an earlier build put in),
        else the game's own (its snapshot where a build changed it)."""
        if rel not in self._by_rel:
            return None
        if self._profile_side(rel) == "rep":
            src = self._rep_pane_path(rel)
            return src if isinstance(src, str) else None
        return self._orig_pane_path(rel)[0]

    # -- Undo / Redo (PAD-2618, undo_steps.py) -----------------------------------------------------------------------
    def _u_forget(self):
        """The picks are gone or read anew: no step reaches back over that."""
        self._u_dir = ""
        self._u_reset()

    def _u_rescan(self):
        self._u_forget()
        self._scan_image_slots_async()

    def _u_blocked(self):
        return self._is_running() or bool(self.get("scanning")) or not self._live(self._assets_dir())

    def _u_picks(self):
        return {"assign": dict(self._assignments), "missing": dict(self._missing), "keep": dict.fromkeys(self._keep_size, True),
                "place": dict.fromkeys(self._place_own, True), "sharp": dict.fromkeys(self._sharp, True),
                "color": dict(self._color)}

    def _u_applied(self, rels):
        return self._applied_replacement_rels(rels)

    def _u_name(self, moved):
        said = pick_words(moved)
        if said:
            return said
        for part, one, many in (("missing", "clearing %s", "clearing %d replacements"),
                                ("keep", "Keep size for %s", "Keep size for %d pictures"),
                                ("sharp", "sharpening %s", "sharpening %d pictures"),
                                ("place", "the place of %s", "the place of %d pictures"),
                                ("color", "the color profile switch of %s", "the color profile switches of %d pictures")):
            if moved.get(part):
                return names_of(moved[part], one, many)
        return "the last change"

    def _u_theme(self, n, rels):
        """``{rel: (file, keeps its size, how it is placed)}`` of theme *n*'s own pictures."""
        from ...plugins.stern import scene_variants as SV
        folder = self._scan_dir
        picks = SV.set_pictures(folder, n)
        placed, fitted = SV.placed_pictures(folder, n), SV.fitted_pictures(folder, n)
        return {rel: (picks[rel], bool(SV.keeps_size(folder, n, rel, picks)), True if rel in placed else False if rel in fitted else None)
                if rel in picks else NONE for rel in rels}

    @contextlib.contextmanager
    def _u_theme_step(self, n, rels):
        """A theme's own pictures are kept in the project and not on the tab, so a change to them is noted here."""
        rels = list(rels)
        was = self._u_theme(n, rels)
        yield
        if self._u_busy:
            return
        now = self._u_theme(n, rels)
        moved = {rel: (was[rel], now[rel]) for rel in rels if was[rel] != now[rel]}
        if not moved:
            return
        what = pick_words({"assign": moved})
        if all(NONE not in pair and pair[0][0] == pair[1][0] for pair in moved.values()):
            what = names_of(moved, "Keep size for %s", "Keep size for %d pictures")
        self._u_push({"what": "%s in %s" % (what, self._set_name(n)), "theme": n, "slots": {"theme": moved}, "boxes": {}})

    def _u_put(self, step, side):
        slots = step["slots"]
        if "theme" in step:
            from ...plugins.stern import scene_variants as SV
            n = step["theme"]
            if n > len(SV.set_names(self._scan_dir)):
                return []                               # the theme is gone since
            back = {}
            for rel, pair in slots["theme"].items():
                if pair[side] is NONE:
                    SV.set_picture(self._scan_dir, n, rel, None)
                else:
                    back[rel] = pair[side]
            if back:
                SV.load_pictures(self._scan_dir, n, back)
            if self._image_set() != n:
                self.window.service("imgsets")._use(n)
            self.on_image_set(n)
            return []
        here = self._by_rel.__contains__
        for part, have in (("assign", self._assignments), ("missing", self._missing), ("keep", self._keep_size),
                           ("place", self._place_own), ("sharp", self._sharp)):
            put_entries(have, slots.get(part) or {}, side, here)
        bare = self._u_bare(step, side)
        colors = slots.get("color") or {}
        picked = slots.get("assign") or {}
        put_entries(self._color, {rel: pair for rel, pair in colors.items() if rel in picked}, side, here)
        alone = {rel: None if pair[side] is NONE else pair[side] for rel, pair in colors.items() if rel not in picked}
        if alone:
            self.put_color_switches(alone)
        back = self._put_back_originals(self._applied_replacement_rels(bare)) if bare else []
        self._save_staged_changes()
        self._refresh_image_list()
        rels = {rel for moved in slots.values() for rel in moved}
        if self._current_rel in rels:
            self._render_preview(self._current_rel)
        self._update_clear_all()
        self._color_changed()
        self._sh_publish()
        return back

    def _u_keys(self, step):
        rels = sorted({rel for moved in step["slots"].values() for rel in moved if rel in self._by_rel})
        self.show_changed(rels)
        return rels

    def show_changed(self, keys, _deed=None):
        """*keys*, in the list: the filters that hide them all cleared (an Undo's rows, and what an agent changed, PAD-2671).
        False: none of them is in this project."""
        rels = [k for k in keys if k in self._by_rel]
        if rels and not self._shown_rels().intersection(rels):
            self._show_rel(rels[0])
        return bool(rels) or keys == ["keep_size"]

    def put_color_switches(self, switches):
        """PAD-439: pictures' own switches set at once (``True`` /
        ``False``, ``None`` = follow the box again), one save and one redraw.
        Returns what each was, the same way (Apply to all's Undo).  PAD-462:
        a built or (unlocked) game picture too, which has no box to follow:
        off is no switch, and one a build already corrected gets its own
        colors back, as its palette does it (``set_color``)."""
        from ...core import colour_profile as cp
        from ...plugins.stern import scene_variants as SV
        themed = {k: v for k, v in (switches or {}).items() if SV.split_theme_key(k)[0] > 1}
        before = self._put_theme_switches(themed) if themed else {}
        if themed:
            self._publish_chunks()
            self._color_changed()
        stock, built = [], []
        with self._u_quiet():               # the Colors bar has an Undo of its own
            self._put_plain_switches(switches, before, stock, built)
        return before

    def _put_plain_switches(self, switches, before, stock, built):
        from ...core import colour_profile as cp
        for rel, value in (switches or {}).items():
            if rel not in self._by_rel:
                continue
            if not self._assignments.get(rel):
                is_built = self._is_built(rel)
                if not (is_built or self._color_unlocked):
                    continue
                before[rel] = self._color.get(rel)
                if value:
                    self._color[rel] = True
                elif self._color.pop(rel, None):
                    (built if is_built else stock).append(rel)
                continue
            before[rel] = self._color.get(rel)
            if value is None:
                self._color.pop(rel, None)
            else:
                self._color[rel] = bool(value)
        if not self._is_running():
            for rel in built:
                cp.put_back_uncorrected(self._scan_dir, rel)
            if stock:
                self._put_back_originals(
                    self._applied_replacement_rels(stock))
            if not before:
                self.restamp()
        if before:
            self._save_staged_changes()
            self._publish_chunks()
            if self._current_rel:
                self._render_preview(self._current_rel)
            else:
                self.publish_look()
            self._color_changed()

    # -- the preview through the color profiles (PAD-463, DragonRR) -------
    # The Video tab's players draw through the profiles (PAD-329, PAD-454,
    # PAD-462); the two panes here and Compare's pictures do the same: the
    # preview's three switches (Preview colors), and on each pane Original /
    # With its color profile.  The page asks for each picture by a token
    # naming its colour steps (``look.keys``, a tile's ``key``), and
    # ``thumb`` draws it through them with the picture maths, exactly as
    # Scenes does.  Only the preview changes: nothing is attached or staged.
    def _no_look(self):
        return {"offered": False, "on": False, "sw": dict(self._lsw),
                "parts": None, "keys": {"orig": None, "rep": None},
                "views": {"orig": None, "rep": None}}

    def _own_colours(self):
        """The Scenes gear menu's setting: a picture with no color profile
        attached passes the machine screen by (as on the Video tab)."""
        var = getattr(self.window, "scenes_own_colours_var", None)
        try:
            return False if var is None else bool(var.get())
        except Exception:                               # noqa: BLE001
            return False

    def _look_key(self, steps):
        """The token the page asks ``thumb`` for a picture drawn through
        *steps* with (``None`` for no steps); the steps are kept under it."""
        if not steps:
            return None
        import hashlib
        token = hashlib.sha1("|".join(
            "%s:%s" % (kind, prof.key()) for kind, prof in steps
        ).encode()).hexdigest()[:16]
        with self._looks_lock:
            self._looks.pop(token, None)
            self._looks[token] = list(steps)
            while len(self._looks) > LOOKS_KEPT:
                self._looks.pop(next(iter(self._looks)))
        return token

    def _look_steps(self, token):
        with self._looks_lock:
            return self._looks.get(token) if token else None

    def _profile_side(self, rel):
        """The pane of the file *rel*'s color profile is on: its
        Replacement (a pick, or the user's own picture an earlier build put
        in), else (a game's own picture, unlocked) its Original."""
        if rel and hasattr(self, "_set_state"):
            n, picks, _rows = self._set_state()
            if n > 1 and picks.get(rel):
                return "rep"                            # the theme's own picture
        return "rep" if rel and (self._assignments.get(rel)
                                 or self._is_built(rel)) else "orig"

    def _look_rel(self, folder, rel):
        """The name the preview's colours are looked up by: with a theme picked, the theme's key for a picture in a
        scene where the theme has a profile of its own for it, else theme 1's (what the theme has until then)."""
        if not (rel and hasattr(self, "_set_state")):
            return rel
        n, base, in_scene = self._theme_of(rel)
        if n < 2 or not in_scene:
            return rel
        from ...core import colour_profile as cp
        from ...plugins.stern import scene_variants as SV
        key = SV.theme_key(n, base)
        try:
            return key if cp.own_profile(folder, "images", key) is not None else base
        except Exception:                               # noqa: BLE001
            return base

    def _pane_views(self, folder, rel, switch):
        """Each pane's Original / With its color profile switch, as the Video
        tab's players have it: ``{side: {"plain", "view", "name", "on"} or
        None}``, on a pane with a picture when the picture has a palette.
        The pane of the file the profile is on opens on With its color
        profile while it is attached, and turns to it when the Colors bar
        changes the profile (``profile_shown``).  A game's own picture's
        Replacement pane (the copy a build corrected) has none."""
        key = (rel, switch, self._assignments.get(rel) if rel else None)
        if key != self._pview_key:
            old = self._pview_key
            if old is None or old[0] != rel or not (key[2] and old[2]):
                self._pview["orig"] = None
            self._pview["rep"] = None
            self._pview_key = key
        out = {"orig": None, "rep": None}
        pv = self.get("preview") or {}
        if not rel or switch is None or pv.get("rel") != rel:
            return out
        try:
            from ...core import colour_profile as cp
            prof = cp.asset_resolver(folder)("images", self._look_rel(folder, rel))
        except Exception:                               # noqa: BLE001
            log.exception("images pane views")
            prof = None
        if prof is None:
            return out
        mine = self._profile_side(rel)
        for side in ("orig", "rep"):
            if not pv.get(side) or (side == "rep" and mine == "orig"):
                continue
            out[side] = {
                "plain": (pv.get("hdr_main") or "Original") if side == "orig"
                else "Replacement",
                "name": prof.name or "", "on": bool(switch),
                "view": self._pview[side] or (
                    "profile" if side == mine and switch else "plain")}
        return out

    @staticmethod
    def _pane_sources(switch, views):
        """Which of ``video_look_exact``'s lists each pane draws through, and
        for which Color switch: ``{side: (list, switch)}`` (the Video tab's
        rule)."""
        out = {"orig": ("orig", switch), "rep": ("rep", switch)}
        for side, v in (views or {}).items():
            if not v:
                continue
            if v["view"] == "profile":
                out[side] = ("rep", True)
            elif side == "rep":
                out[side] = ("rep", False)
        return out

    def _look_lists(self, folder, rel, switch):
        from ...core import colour_profile as cp
        sw = self._lsw
        return cp.video_look_exact(
            folder, switch, self._own_colours(), overlay_on=sw["overlay"],
            files_on=sw["files"], screen_on=sw["screen"], rel=self._look_rel(folder, rel),
            kind="images")

    def publish_look(self):
        """What the two panes (and Compare's pictures) are drawn through:
        worked out again whenever a picture loads, a switch moves or a
        profile changes."""
        offered = self._per_file_colour()
        sw = dict(self._lsw)
        look = self._no_look()
        look.update(offered=offered, on=any(sw.values()), sw=sw)
        folder = self._scan_dir
        rel = self._current_rel
        switch = self._color_state(rel) if rel else None
        if offered and folder and os.path.isdir(folder):
            try:
                from ...core import colour_profile as cp
                look["parts"] = cp.preview_parts(folder)
            except Exception:                           # noqa: BLE001
                log.exception("images preview parts")
            look["views"] = self._pane_views(folder, rel, switch)
            if look["on"] and rel:
                try:
                    done = {}
                    for side, (part, on) in self._pane_sources(
                            switch, look["views"]).items():
                        if on not in done:
                            done[on] = self._look_lists(folder, rel, on)
                        look["keys"][side] = self._look_key(done[on][part])
                except Exception:                       # noqa: BLE001
                    log.exception("images preview look")
        if look != self.get("look"):
            self.set(look=look)
        if self._cmp_open:
            self._cmp_sync()

    @rpc
    def set_look_part(self, part, on):
        """One of the preview's three switches: "overlay", "files" or
        "screen".  Only the preview changes."""
        if part not in self._lsw:
            return False
        self._lsw[part] = bool(on)
        look_switches.save(self.window, "images", self._lsw)
        self.publish_look()
        return True

    @rpc
    def set_pane_view(self, side, view):
        """One pane's Original / With its color profile switch.  Only that
        pane changes: nothing is attached or detached."""
        if side not in self._pview or view not in ("plain", "profile"):
            return False
        self._pview[side] = view
        self.publish_look()
        return True

    def profile_shown(self, rels):
        """The Colors bar changed the color profile of *rels*: the picture on
        show, if it is one, is shown with it on the pane of the file it is
        on (the Video tab's PAD-462 rule).  The bar redraws after."""
        rel = self._current_rel
        from ...plugins.stern import scene_variants as SV
        # a theme's picture is named by its theme key ("@<n>:<rel>")
        if not rel or rel not in {SV.split_theme_key(r)[1] for r in (rels or ())}:
            return False
        self._pview[self._profile_side(rel)] = "profile"
        return True

    # -- Compare (PAD-463, DragonRR: the Video tab's PAD-440 for pictures) --
    def _orig_pane_path(self, rel):
        """The Original pane's picture, its title, whether a build changed
        the folder's copy and the snapshot of the game's own picture then."""
        from ...core import staged_originals
        slot = self._by_rel.get(rel) if rel is not None else None
        opath = slot.abs_path if slot else None
        changed = self._slot_changed_on_disk(rel) if rel is not None \
            else False
        snap = None
        if changed:
            snap = staged_originals.snapshot_path(self._scan_dir or None, rel)
            if snap:
                opath = snap
        title = ("Current file (already modified)" if changed and not snap
                 else "Original")
        return opath, title, changed, snap

    def _rep_pane_path(self, rel):
        """The Replacement pane's picture: the pick, else the folder's copy a
        build changed (for the user's own picture an earlier build put in,
        its uncorrected copy where a build corrected it, PAD-345)."""
        state = getattr(self, "_set_state", None)
        n, picks, _rows = state() if state is not None else (1, {}, {})
        if n > 1 and rel is not None:
            return picks.get(rel)                       # a set's own picture, or none (the same as set 1)
        rep = self._assignments.get(rel) if rel is not None else None
        if rep:
            return rep
        _o, _t, changed, snap = self._orig_pane_path(rel)
        slot = self._by_rel.get(rel) if rel is not None else None
        if not (changed and snap and slot):
            return None
        if self._is_built(rel):
            from ...core import colour_profile as cp
            return cp.uncorrected_path(self._scan_dir, rel) or slot.abs_path
        return slot.abs_path

    def _stock_coloured(self, rel):
        """A game's own picture (unlocked) with its color profile attached."""
        return bool(rel and self._profile_side(rel) == "orig"
                    and self._color_state(rel))

    def _cmp_sides(self, rel):
        """What a Compare picture can show of *rel*: ``[[side, label]]``."""
        if self._stock_coloured(rel):
            return [["orig", "Original"], ["rep", STOCK_COLOURED]]
        if self._rep_pane_path(rel):
            return [["orig", "Original"], ["rep", "Replacement"]]
        return [["orig", "Original"]]

    def _cmp_pane(self, rel, side):
        if side == "rep" and not self._stock_coloured(rel):
            path = self._rep_pane_path(rel)
            label = (os.path.basename(self._assignments[rel])
                     if self._assignments.get(rel)
                     else self._remembered_rep_name(rel)
                     or os.path.basename(path or ""))
            return {"path": path or "", "title": "Replacement",
                    "label": label}
        path, title, _c, _s = self._orig_pane_path(rel)
        if side == "rep":
            # a game's own picture with its color profile attached: its
            # other side is its original through the profile
            title = STOCK_COLOURED
        return {"path": path or "", "title": title,
                "label": os.path.basename(path or "")}

    def _cmp_tile(self, tid):
        return next((t for t in self._cmp if t["id"] == tid), None)

    def _cmp_steps(self):
        """Each picture's colour steps: the panes' (publish_look), worked out
        for the tile's own picture and side."""
        look = self.get("look") or {}
        folder = self._scan_dir
        if not (look.get("offered") and look.get("on") and folder
                and os.path.isdir(folder)):
            for t in self._cmp:
                t["key"] = None
            return
        done = {}
        for t in self._cmp:
            rel = t["rel"]
            if rel not in done:
                try:
                    done[rel] = self._look_lists(folder, rel,
                                                 self._color_state(rel))
                except Exception:                       # noqa: BLE001
                    log.exception("images compare look")
                    done[rel] = {}
            t["key"] = self._look_key(done[rel].get(t["side"]))

    def _cmp_publish(self):
        st = {"open": self._cmp_open, "max": COMPARE_MAX, "tiles": [
            {k: t[k] for k in ("id", "rel", "side", "sides", "pane", "key")}
            for t in self._cmp] if self._cmp_open else []}
        if st != self.get("compare"):
            self.set(compare=st)

    def _cmp_sync(self):
        """The list changed (a pick, a clear, a switch, a scan): each picture
        follows its slot, and a slot no longer listed leaves."""
        if not self._cmp_open:
            return
        keep = []
        for t in self._cmp:
            rel = t["rel"]
            if rel not in self._by_rel:
                continue
            sides = self._cmp_sides(rel)
            side = t["side"] if any(k == t["side"] for k, _l in sides) \
                else "orig"
            if len(t["sides"]) == 1 and len(sides) > 1:
                # a profile just attached to a game's own picture (or a
                # replacement just picked) is what it was put up to show
                side = sides[-1][0]
            t.update(sides=sides, side=side, pane=self._cmp_pane(rel, side))
            keep.append(t)
        self._cmp = keep
        if not keep:
            self._cmp_open = False
        self._cmp_steps()
        self._cmp_publish()

    def _cmp_reset(self):
        self._cmp_open = False
        self._cmp = []
        self._cmp_publish()

    @rpc
    def compare_open(self, rels):
        """Compare: the pictures selected, side by side, big, beside the
        Colors bar.  One picture: its Original beside its Replacement.
        Several: each one's Replacement where it has one, else its Original,
        the first COMPARE_MAX of them.  Returns how many it opened with."""
        seen = set()
        rels = [r for r in (rels or []) if r in self._by_rel
                and not (r in seen or seen.add(r))]
        if not rels:
            return 0
        if len(rels) > COMPARE_MAX:
            self.toast("Compare shows %d pictures at a time: the first %d "
                       "selected are in it." % (COMPARE_MAX, COMPARE_MAX))
            rels = rels[:COMPARE_MAX]
        sides = self._cmp_sides(rels[0])
        if len(rels) == 1 and len(sides) > 1:
            want = [(rels[0], "orig"), (rels[0], sides[-1][0])]
        else:
            want = [(r, self._cmp_sides(r)[-1][0]) for r in rels]
        self._cmp = []
        for rel, side in want:
            self._cmp_ids += 1
            self._cmp.append({"id": self._cmp_ids, "rel": rel, "side": side,
                              "sides": self._cmp_sides(rel),
                              "pane": self._cmp_pane(rel, side),
                              "key": None})
        self._cmp_open = True
        self.publish_look()
        return len(self._cmp)

    @rpc
    def compare_close(self):
        if not self._cmp_open:
            return False
        self._cmp_reset()
        return True

    @rpc
    def compare_side(self, tid, side):
        """One picture shows the other side of its slot (Original /
        Replacement)."""
        tile = self._cmp_tile(tid)
        if tile is None or side == tile["side"] or not any(
                k == side for k, _l in tile["sides"]):
            return False
        tile["side"] = side
        tile["pane"] = self._cmp_pane(tile["rel"], side)
        self._cmp_steps()
        self._cmp_publish()
        return True

    @rpc
    def compare_remove(self, tid):
        """A picture's x: it leaves Compare (the last one stays)."""
        tile = self._cmp_tile(tid)
        if tile is None or len(self._cmp) < 2:
            return False
        self._cmp.remove(tile)
        self._cmp_publish()
        return True

    def _offers_keep_size(self):
        cache = self._keep_col_cache
        if cache is None or cache[0] is not self._slots:
            cache = (self._slots, any(self._can_keep_size(s.rel_path)
                                      for s in self._slots))
            self._keep_col_cache = cache
        return cache[1]

    # ------------------------------------------------------------------
    # the list (Tk _refresh_image_list)
    # ------------------------------------------------------------------
    # -- image sets (Simon, 2026-11-18): with set 2 or up picked, a row is that set's -------------------------------
    def _image_set(self):
        """The set picked on the set picker (1 = the project as it is)."""
        svc = self.window.service("imgsets")
        try:
            return svc.current() if svc is not None else 1
        except Exception:                               # noqa: BLE001
            return 1

    def _set_state(self):
        """``(n, {rel: file}, {rel: scene rows})`` for the set picked, read once per list refresh."""
        n = self._image_set()
        cached = getattr(self, "_set_cache", None)
        if cached is not None and cached[0] == n and cached[3] == self._scan_dir:
            return cached[:3]
        from ...plugins.stern import scene_variants as SV
        folder = self._scan_dir or ""
        picks = SV.set_pictures(folder, n) if n > 1 and folder else {}
        rows = SV.picture_rows(folder) if n > 1 and folder else {}
        self._set_cache = (n, picks, rows, self._scan_dir)
        return n, picks, rows

    def _set_row(self, s, n, picks, rows):
        rel = s.rel_path
        rep = picks.get(rel)
        if rep:
            disp, tag = os.path.basename(rep), "assigned"
        elif rows.get(rel):
            disp, tag = "Same as theme 1 · Choose…", ""
        else:
            disp, tag = "Theme 1 only", "foreign"
        res = "…" if (s.info is None and not s.probed) else s.resolution_str()
        return {"r": rel, "s": res, "f": s.format_summary(), "o": source_label(rel), "k": self._keep_state(rel),
                "p": disp, "t": tag, "c": self._color_state(rel), "co": rel in self._color,
                "cl": self._color_locked(rel), "cg": not rep}

    def on_image_set(self, n):
        """The set picker changed set: every row and the preview show that set's pictures."""
        self._set_cache = None
        self._refresh_image_list()
        if self._current_rel:
            self._render_preview(self._current_rel)

    def _set_name(self, n):
        svc = self.window.service("imgsets")
        names = (svc.get("names") or []) if svc else []
        return names[n - 1] if n - 1 < len(names) else "theme %d" % n

    def _set_takes(self, rel, n):
        """Whether theme *n* can have a picture of its own for *rel*; says why when not."""
        if n > 1 and not self._set_state()[2].get(rel):
            compat.messagebox.showinfo(
                "Themes", "%s is not inside a scene, so it cannot differ between themes: the card switches "
                "whole scenes. Pick theme 1 to replace it for every theme." % rel)
            return False
        return True

    def _set_choose(self, rel, n):
        if not self._set_takes(rel, n):
            return None
        path = self._pick(self.window.ask_open, "image_replacement",
                          "Choose theme %d (%s)'s picture for %s" % (n, self._set_name(n), rel), self._image_filetypes())
        return self.assign(rel, path) if path else None

    def _set_assign(self, rel, n, path):
        from ...plugins.stern import scene_variants as SV
        with self._u_theme_step(n, [rel]):
            SV.set_picture(self._scan_dir, n, rel, path)
        self.log("Replace Images: theme %d (%s): %s ← %s" % (n, self._set_name(n), rel, os.path.basename(path)), "info")
        self.on_image_set(n)
        self._focus([rel], rel)
        return rel

    def _set_clear(self, rels, n):
        from ...plugins.stern import scene_variants as SV
        _n, picks, _rows = self._set_state()
        gone = [r for r in rels if r in picks]
        with self._u_theme_step(n, gone):
            for rel in gone:
                SV.set_picture(self._scan_dir, n, rel, None)
        if gone:
            self.log("Replace Images: theme %d: %d picture(s) back to theme 1's." % (n, len(gone)), "info")
            self.on_image_set(n)
        return len(gone)

    # -- the small picture's version (PAD-2282): a cell asks for its picture by address, and a browser shows the copy it
    # holds for an address it knows, so the address changes with the file ------------------------------------------
    def _stamps(self, slots, whole):
        """``{rel: stamp}`` of the picture files of *slots*. *whole*: all of them, read a folder at a time (a stat
        each is a third of a second over Godzilla's 5,800)."""
        from ...core.thumb_cache import stamp
        root, out = self._scan_dir, {}
        if not root:
            return out
        if not whole:
            for s in slots:
                try:
                    out[s.rel_path] = stamp(os.stat(os.path.join(root, s.rel_path)))
                except OSError:
                    pass
            return out
        for folder in {s.rel_path.rpartition("/")[0] for s in slots}:
            try:
                with os.scandir(os.path.join(root, folder)) as entries:
                    for e in entries:
                        try:
                            out[folder + "/" + e.name if folder else e.name] = stamp(e.stat())
                        except OSError:
                            pass
            except OSError:
                pass
        return out

    @rpc
    def restamp(self):
        """Send again the rows whose picture file changed since they were sent: by another program, or by a step here
        that puts pictures back without a new list. Called when the tab opens and when the window is come back to."""
        if not self._slots or self.get("scanning"):
            return 0
        now, sent = self._stamps(self._slots, True), getattr(self, "_stamp_now", None) or {}
        dirty = {i // CHUNK for i, s in enumerate(self._slots) if now.get(s.rel_path, "") != sent.get(s.rel_path, "")}
        if dirty:
            self._publish_chunks(dirty, now)
        return len(dirty)

    def _stamped(self, row):
        row["m"] = (getattr(self, "_stamp_now", None) or {}).get(row["r"], "")
        return row

    def _row(self, s):
        rel = s.rel_path
        state = getattr(self, "_set_state", None)       # (a test's stand-in borrows _row alone)
        n, picks, rows = state() if state is not None else (1, {}, {})
        if n > 1:
            return self._set_row(s, n, picks, rows)
        rep = self._assignments.get(rel)
        is_changed = rel in self._changed_on_disk
        gone = None if rep else self._missing.get(rel)
        if rep:
            disp = os.path.basename(rep)
            tag = "changed" if is_changed else "assigned"
        elif gone:
            from ...core import staged_changes
            disp = "%s %s" % (os.path.basename(gone), staged_changes.MISSING_MARK)
            tag = "missing"
        elif self._slot_not_on_card(rel):
            disp, tag = NOT_ON_CARD_MARK, "foreign"
        elif is_changed:
            disp, tag = self._changed_on_disk_cell(rel), "changed"
        else:
            disp, tag = "Choose…", ""
        res = "…" if (s.info is None and not s.probed) \
            else s.resolution_str()
        row = {"r": rel, "s": res, "f": s.format_summary(),
               "o": source_label(rel), "k": self._keep_state(rel),
               "p": disp, "t": tag, "c": self._color_state(rel),
               "co": rel in self._color, "cl": self._color_locked(rel),
               "cg": not rep}
        if gone:
            row["mt"] = staged_changes.missing_tip(gone)
        row.update(self._res_cells(s))
        if not rep and self._is_built(rel):
            row["cb"] = True        # PAD-463: the user's own, from a build
        return row

    # -- the resolution columns and Origin (Simon, 2026-11-21) -----------------------------------
    def _size_of(self, path):
        """``(w, h)`` of the picture file *path*, or None; remembered while the file is unchanged."""
        if not path:
            return None
        try:
            st = os.stat(path)
        except OSError:
            return None
        cache = self.__dict__.setdefault("_sizes_seen", {})
        key = (path, st.st_mtime_ns, st.st_size)
        if key not in cache:
            try:
                from PIL import Image
                from ...core.image import open_picture
                with open_picture(path) as im:
                    cache[key] = tuple(im.size)
            except Exception:                            # noqa: BLE001
                cache[key] = None
        return cache[key]

    def _orig_size(self, s):
        """The original picture's size: its pristine snapshot's (the card's, as extracted), else the scan's."""
        from ...core import staged_originals
        snap = staged_originals.snapshot_path(self._scan_dir or None, s.rel_path)
        if snap:
            got = self._size_of(snap)
            if got:
                return got
        return (s.info.width, s.info.height) if s.info else None

    def _res_table(self):
        """``{rel: cell}`` of :func:`picture_sizes.columns` for every row, with each pick's Imported size (off: written
        at the original's pixels), and the project's Origin record, worked out once per publish."""
        rows, squeezed = {}, set()
        for s in self._slots:
            rep = self._assignments.get(s.rel_path)
            rows[s.rel_path] = (self._orig_size(s), self._size_of(rep) if rep else None)
            # Imported size off - or a picture that can't change size (a flipbook frame, a font; HEISEI
            # re-check 2026-11-21): either way squeezed into the original's pixels at the Write
            if rep and self._keep_state(s.rel_path) is not True:
                squeezed.add(s.rel_path)
        try:
            from ...plugins.stern import picture_sizes
            cols = picture_sizes.columns(self._scan_dir, rows, squeezed)
        except Exception:                                # noqa: BLE001 - the rows go out without them
            log.exception("resolution columns")
            cols = {}
        for rel, c in cols.items():
            state = self._keep_state(rel) if c.get("i") and not c.get("fixed") else True
            if state is not True:
                c["w"], c["sq"] = c.get("o"), True          # squeezed into the original's pixels
                if state is None:
                    c["sqn"] = True                         # it can't change size at all
        try:
            from ...core import asset_origin
            self._origin_info = asset_origin.origins(self._scan_dir)
        except Exception:                                # noqa: BLE001
            self._origin_info = None
        return cols

    def _res_cells(self, s):
        c = (getattr(self, "_res_now", None) or {}).get(s.rel_path)
        out = {}
        if c:
            def fmt(wh):
                return "%d×%d" % tuple(wh) if wh else ""
            out = {"ro": fmt(c["o"]), "ri": fmt(c["i"]), "rc": fmt(c["c"]), "rw": fmt(c["w"])}
            if c.get("fixed"):
                out["rf"] = True
            if c.get("sq"):
                out["rq"] = True
            if c.get("sqn"):
                out["rqn"] = True
            # orange: PAD writes it smaller than you imported it; amber: the game shows it bigger (may look soft)
            if c["i"] and c["w"] and tuple(c["w"]) != tuple(c["i"]) and not c.get("fixed") and not c.get("sq"):
                out["rd"] = True
            if c["i"] and c["c"] and not c.get("fixed") and (c["c"][0] > c["i"][0] + 1
                                                             or c["c"][1] > c["i"][1] + 1):
                out["rs"] = True
        info = getattr(self, "_origin_info", None)
        if info:
            from ...core import asset_origin
            og = asset_origin.origin_of(info, s.rel_path)
            if og:
                out["og"] = og
        mk = self._mark_of(s.rel_path)
        if mk:
            out["mk"] = mk
        return out

    # -- a list opened from the Retheme map (PAD-2288) -------------------
    PICK_VARS = (("image_search_var", ""), ("image_source_filter_var", "All sources"),
                 ("image_change_filter_var", "All"), ("image_group_by_scene_var", False))

    def _pick_refresh(self):
        self._refresh_image_list()

    def _pick_landed(self):
        self._select_first_row()

    def _publish_chunks(self, which=None, stamps=None):
        """Send the rows (all chunks, or the chunk numbers in *which*); *stamps*: every row's, when just read."""
        n = (len(self._slots) + CHUNK - 1) // CHUNK
        out = {}
        ks = range(n) if which is None else sorted(k for k in which if k < n)
        self._res_now = self._res_table()
        ks = list(ks)
        if stamps is not None:
            self._stamp_now = stamps
        elif which is None:
            self._stamp_now = self._stamps(self._slots, True)
        else:
            some = [s for k in ks for s in self._slots[k * CHUNK:(k + 1) * CHUNK]]
            kept = dict(getattr(self, "_stamp_now", None) or {})
            for s in some:
                kept.pop(s.rel_path, None)
            kept.update(self._stamps(some, False))
            self._stamp_now = kept
        for k in ks:
            out["rows_%d" % k] = [self._stamped(self._row(s)) for s in
                                  self._slots[k * CHUNK:(k + 1) * CHUNK]]
        if which is None:
            for k in range(n, self._nchunks):
                out["rows_%d" % k] = None
            self._nchunks = n
            out["nchunks"] = n
        if out:
            self.set(**out)

    def _change_filter_pred(self):
        mode = self.image_change_filter_var.get()
        if mode not in ("Changed", "Unchanged"):
            return None
        touched = set(self._assignments) | self._changed_on_disk
        want_changed = (mode == "Changed")
        return lambda rel: (rel in touched) == want_changed

    def _refresh_image_list(self):
        if self._quiet or self.get("scanning"):
            # a scan in flight owns the (blanked) list; it refreshes on landing
            return
        if self._pick_gate():
            return
        query = (self.image_search_var.get() or "").strip().lower()
        grouped = bool(self.image_group_by_scene_var.get())
        changed = self._changed_on_disk
        slots = self._slots
        change_ok = self._change_filter_pred()
        if change_ok is not None:
            slots = [s for s in slots if change_ok(s.rel_path)]
        srcf = self.image_source_filter_var.get()
        if srcf and srcf != "All sources":
            slots = [s for s in slots if source_label(s.rel_path) == srcf]
        slots = [s for s in slots if self._pick_ok(s.rel_path)]

        def _matched_group(s):
            for g in self._groups_of(s.rel_path):
                if self._group_matches(g, query):
                    return g
            return None

        def _match(s):
            return slot_search_hit(
                s.rel_path, query, lambda: _matched_group(s) is not None)
        slots, hits, rank = self._ci_order(query, slots, _match)
        col, desc = self._sort
        res_now = self._res_table() if col in ("imp", "cur", "wri", "org") else {}

        def _origin(rel):
            from ...core import asset_origin
            info = getattr(self, "_origin_info", None)
            return (asset_origin.origin_of(info, rel) if info else None) or ""

        def _key(s):
            if col == "res":
                # width first, then height: every 1920-wide row together (PAD-207)
                return ((s.info.width, s.info.height) if s.info else (-1, -1),)
            if col in ("imp", "cur", "wri"):
                c = (res_now.get(s.rel_path) or {}).get({"imp": "i", "cur": "c", "wri": "w"}[col])
                return ((c[0], c[1]) if c else (-1, -1), s.rel_path.lower())
            if col == "org":
                return (_origin(s.rel_path), s.rel_path.lower())
            if col == "fmt":
                return (s.format_summary().lower(), s.rel_path.lower())
            if col == "src":
                return (source_label(s.rel_path), s.rel_path.lower())
            if col == "keep":
                state = self._keep_state(s.rel_path)
                return (0 if state is None else 1 + state,
                        s.rel_path.lower())
            if col == "color":
                state = self._color_state(s.rel_path)
                return (0 if state is None else 1 + state,
                        s.rel_path.lower())
            if col == "rep":
                rep = self._assignments.get(s.rel_path)
                if rep:
                    return (0, os.path.basename(rep).lower())
                return (1, "") if s.rel_path in changed else (2, "")
            return (s.rel_path.lower(),)

        view = []
        view_groups = {}
        if grouped:
            disp = {}
            for s in slots:
                g = _matched_group(s) if query else None
                disp[s.rel_path] = g or self._group_of(s.rel_path)
            by_grp = {}
            for s in slots:
                key, label, _order = disp[s.rel_path]
                by_grp.setdefault(key, (label, []))[1].append(s)

            def _disp(k):
                return self._group_tags.get(k) or by_grp[k][0]
            if col == "n":
                group_order = sorted(
                    by_grp, key=lambda k: (len(by_grp[k][1]),
                                           _disp(k).lower(), k),
                    reverse=desc)
            elif rank:                  # the group with the best match first
                group_order = sorted(
                    by_grp, key=lambda k: (min(rank(s)[0] for s in by_grp[k][1]),
                                           _disp(k).lower(), k))
            else:
                group_order = sorted(by_grp,
                                     key=lambda k: (_disp(k).lower(), k))
            for key in group_order:
                members = by_grp[key][1]
                if rank:
                    members.sort(key=rank)
                elif col in ("#0", "n"):
                    members.sort(
                        key=lambda s: (disp[s.rel_path][2],
                                       s.rel_path.lower()),
                        reverse=desc if col == "#0" else False)
                else:
                    members.sort(key=_key, reverse=desc)
                n = len(members)
                is_open = key in self._open_groups
                view.append({"g": key, "l": _disp(key), "n": n,
                             "c": "%d image%s" % (n, "" if n == 1 else "s"),
                             "o": is_open})
                view_groups[key] = [s.rel_path for s in members]
                if is_open:
                    view.extend(self._idx[s.rel_path] for s in members)
        else:
            slots = sorted(slots, key=rank or _key, reverse=desc)
            view = [self._idx[s.rel_path] for s in slots]
        self._view_groups = view_groups
        self._shown = len(slots)

        total = len(self._slots)
        changed_total = len(set(self._assignments) | changed)
        if total == 0:
            self.image_status_var.set("")
            text = EMPTY_NONE if self._scan_dir else EMPTY_NO_FOLDER
            empty = {"text": text, "busy": False}
        else:
            shown = len(slots)
            extra = self._ci_shown(slots, hits) if hits else \
                "  (%d shown)" % shown if shown != total else ""
            self.image_status_var.set(
                "%d images, %d changed%s" % (total, changed_total, extra)
                + self._change_scan_note())
            empty = None
        self._publish_chunks()
        self.set(view=view, total=total, shown=len(slots),
                 changed=changed_total,
                 sort={"key": "" if rank else col, "desc": bool(desc)},
                 cols={"n": grouped, "keep": self._offers_keep_size(),
                       "color": self._offers_color()},
                 color_unlock={"offered": self._per_file_colour(),
                               "on": self._color_unlocked},
                 empty=empty)
        self._update_clear_all()
        self._cmp_sync()

    def _select_first_row(self):
        view = self.get("view") or []
        if not view:
            return
        first = view[0]
        iid = (GROUP_IID + first["g"]) if isinstance(first, dict) \
            else self._slots[first].rel_path
        self._focus([iid], iid)
        self.select(iid)

    def _focus(self, ids, cur):
        """Tell the page which rows to select (and scroll to)."""
        self._focus_n += 1
        self.set(focus={"ids": list(ids), "id": cur, "n": self._focus_n})

    # ------------------------------------------------------------------
    # the page's list controls
    # ------------------------------------------------------------------
    @rpc
    def sort(self, col):
        """Tk _sort_click: toggle the direction on the active column, else
        switch to *col* at its default direction."""
        default = dict((c, d) for c, _t, d in SORT_CFG).get(col)
        if default is None:
            return False
        cur = self._sort
        if self._ci_click(col, (self.image_search_var.get() or "").strip().lower()):
            cur = None
        self._sort = (col, not cur[1]) if cur and cur[0] == col \
            else (col, default)
        self._refresh_image_list()
        return True

    @rpc
    def set_source(self, value):
        if value not in SOURCES:
            return False
        self.image_source_filter_var.set(value)
        self._save_staged_changes()
        return True

    @rpc
    def set_show(self, value):
        if value not in CHANGE_FILTER_VALUES:
            return False
        self.image_change_filter_var.set(value)
        self._save_staged_changes()
        return True

    @rpc
    def set_grouped(self, value):
        self.image_group_by_scene_var.set(bool(value))
        self._save_staged_changes()
        return True

    @rpc
    def toggle_group(self, key, is_open=None):
        want = (key not in self._open_groups) if is_open is None \
            else bool(is_open)
        if want:
            self._open_groups.add(key)
        else:
            self._open_groups.discard(key)
        self._refresh_image_list()
        return want

    # ------------------------------------------------------------------
    # selection + preview
    # ------------------------------------------------------------------
    @staticmethod
    def _empty_preview():
        return {"rel": None, "group": None, "hdr": "Original",
                "hdr_main": "Original", "hdr_note": "", "scenes": "", "orig": "",
                "rep": "", "rep_name": "", "empty": "", "keep": None,
                "color": None, "has_pick": False, "clearable": False,
                "ver": 0}

    def _clear_preview(self):
        self._current_rel = None
        self._current_group = None
        self._preview_ver += 1
        p = self._empty_preview()
        p["ver"] = self._preview_ver
        self.image_keep_size_var.set(False)
        self.set(preview=p)
        self.publish_look()

    @rpc
    def select(self, iid):
        """Tk _image_on_tree_select."""
        if not iid:
            return False
        if iid.startswith(GROUP_IID):
            key = iid[len(GROUP_IID):]
            kids = self._view_groups.get(key) or []
            slot = self._by_rel.get(kids[0]) if kids else None
            self._current_rel = None
            self._current_group = key
            self._preview_ver += 1
            p = self._empty_preview()
            p.update(group=key, orig=slot.abs_path if slot else "",
                     ver=self._preview_ver)
            self.set(preview=p)
            self.publish_look()
            return True
        if iid not in self._by_rel:
            return False
        self._current_group = None
        if iid == self._current_rel:
            return True
        self._current_rel = iid
        self._render_preview(iid)
        return True

    def _render_preview(self, rel):
        """Tk _image_render_preview.  PAD-463: the user's own picture an
        earlier build corrected shows its uncorrected copy (what its color
        profile is drawn through), and the panes' colours follow."""
        slot = self._by_rel.get(rel) if rel is not None else None
        rep = self._assignments.get(rel) if rel is not None else None
        opath, hdr_main, _changed, _snap = self._orig_pane_path(rel)
        note = ""
        n_occ = self._group_occ.get(rel, 0) if rel is not None else 0
        if n_occ > 1:
            note = ("shared by %d scenes (replacing it changes all of them)"
                    % n_occ)
        hdr = hdr_main + (("  ·  " + note) if note else "")
        scenes = self._scene_note(rel) if slot else ""
        rep_file = self._rep_pane_path(rel)
        shown_rep = self._shown_rep(rel, rep_file)
        empty = (self._rep_pane_empty_text(
            rel, "(no replacement assigned — double-click the row to pick "
                 "one)") if slot else "")
        self._preview_ver += 1
        self.set(preview={
            "rel": rel, "group": None, "hdr": hdr, "hdr_main": hdr_main,
            "hdr_note": note, "scenes": scenes, "orig": opath or "",
            "rep": shown_rep or "",
            "rep_name": (os.path.basename(rep_file) + ("" if shown_rep == rep_file else " (sharpened)")
                         if rep_file else ""),
            "empty": empty, "keep": self._keep_row(rel),
            "anim": self._anim_row(rel) if slot else None,
            "color": self._color_row(rel),
            "has_pick": bool(rep),
            "pixel": self._pixel_offered(rel) if slot else False,
            "make": self._mp_offered(rel),
            "cutout": self._cut_offered(rel),                 # PAD-2462
            "clearable": bool(self._replacement_targets([rel]))
            if slot else False,
            "ver": self._preview_ver})
        self.publish_look()
        self._sh_publish()

    def _shown_rep(self, rel, rep_file):
        """The file the Replacement pane draws for *rep_file*: its sharpened copy, where there is one (PAD-2290)."""
        return self._sh_shown(rel, rep_file) if rep_file and rep_file == self._sh_pick(rel) else rep_file

    # -- PAD-2290: "Sharpen with AI" (webui/sharpen_ui.py) -----------------
    _sh_word = "picture"

    def _sh_save(self):
        self._save_staged_changes()

    def _sh_refresh(self, rel):
        self._render_preview(rel)

    def _sh_current(self):
        return self._current_rel

    def _sh_themed(self, n):
        from ...plugins.stern import scene_variants as SV
        return SV.set_pictures(self._scan_dir or "", n)

    def _sh_pick(self, rel):
        n, picks, _rows = self._set_state()
        return picks.get(rel) if n > 1 else self._assignments.get(rel)

    def _sh_how(self, rel):
        return None

    def _sh_make_job(self, rel, pick):
        from ...core import sharpen, staged_originals
        from ...core.image import detect_image_info
        stock = (staged_originals.snapshot_path(self._scan_dir, rel)
                 or self._by_rel[rel].abs_path)
        job = sharpen.picture_job(self._scan_dir, pick, detect_image_info(stock))
        return ((job, sharpen._picture_size(pick), job.target) if job is not None
                else (None, None, None))

    def _sh_kept(self, rel):
        """Its Imported size is on (the theme's own picture's, with a theme picked)."""
        theme = self._theme_keep(rel)
        return bool(theme[2] if theme is not None else rel in self._keep_size)

    def _sh_blocked(self, rel):
        return ("Imported size is on, so this picture is not made bigger."
                if rel in self._sharp and self._sh_kept(rel) else "")

    def _sh_words(self, rel, on, job, mine, slot):
        out = super()._sh_words(rel, on, job, mine, slot)
        if not on and self._sh_kept(rel):
            out["text"] = ("Your picture is %d×%d and the original is %d×%d. Ticking this turns Imported "
                           "size off, so it fills the original's place." % (tuple(mine) + tuple(slot)))
        return out

    def _sh_ticked(self, rels):
        n = self._image_set()
        if n < 2:
            self._keep_size -= set(rels)
            return
        from ...plugins.stern import scene_variants as SV
        kept = [rel for rel in rels if self._sh_kept(rel)]
        with self._u_theme_step(n, kept):
            for rel in kept:
                SV.set_keep_size(self._scan_dir, n, rel, False)
        self._set_cache = None

    def _scene_note(self, rel):
        """PAD-534 (DragonRR): which scene(s) the picture is in, and how the game turns it
        there ("In scene unnamed_instance_0 · 34856963, where the game draws it turned 48° clockwise").
        The turns are worked out off the loop the first time a picture is shown."""
        homes = [g for g in self._groups_of(rel) if g[0].startswith("rad::")]
        if not homes:
            return ""
        key = (self._scan_dir, rel)
        turns = self._turns.get(key)
        if turns is None and key not in self._turns_busy:
            self._turns_busy.add(key)
            path, cards = self._scan_dir, [g[0][5:] for g in homes]
            scan_id = self._scan_id

            def _work():
                try:
                    got = scene_turns(path, rel, cards)
                except Exception:                        # noqa: BLE001
                    log.exception("scene turns %s", rel)
                    got = {}
                self.ctx.loop.post(_landed, got)

            def _landed(got):
                self._turns_busy.discard(key)
                if self._scan_id == scan_id:    # a rescan may have new scene trees
                    self._turns[key] = got
                if self._current_rel == rel and self._scan_dir == key[0]:
                    self._render_preview(rel)
            threading.Thread(target=_work, daemon=True, name="images-turns").start()
        turns = turns or {}

        def _name(g):
            words = self._group_tags.get(g[0]) or g[1]
            how = "; ".join(turn_words(*t) for t in turns.get(g[0][5:], ()))
            return (words, how)
        named = [_name(g) for g in homes]
        if len(named) == 1:
            words, how = named[0]
            return "In scene %s%s" % (
                words, ", where the game draws it %s" % how if how else "")
        shown = ", ".join("%s (%s)" % (w, h) if h else w for w, h in named[:4])
        more = " and %d more" % (len(named) - 4) if len(named) > 4 else ""
        return "In %d scenes: %s%s" % (len(named), shown, more)

    def _frame_of(self, rel):
        """PAD-2211: the animation frame (:class:`flipbooks.Frame`) picture *rel* is, or None."""
        if not rel or not self._scan_dir or self._frames_busy or not self.mfr:
            return None
        try:
            return self.mfr.animation_frames(self._scan_dir).get(rel)
        except Exception:                                # noqa: BLE001
            log.exception("animation frames of %s", rel)
            return None

    def _anim_row(self, rel):
        """``{text, also, count, plays}`` for a picture that is one frame of an animation (Franken Pinball, PAD-2211: one
        frame of the owlbear's hit, on screen for 1/15 of a second, "still never shows"), or None."""
        fr = self._frame_of(rel)
        if fr is None:
            return None
        from ...core import flipbooks
        return {"text": flipbooks.frame_words(fr), "also": flipbooks.also_words(fr), "count": fr.count, "plays": bool(fr.play),
                "clip": self._dc_offered(rel)}

    def _frames_ready(self, scan_id):
        """The project's animations are known (the scan's thread read them, PAD-2499): say it of the open picture."""
        if self._scan_id != scan_id:
            return
        self._frames_busy = False
        if self._frame_of(self._current_rel) is not None:
            self._render_preview(self._current_rel)

    @rpc
    def anim_play(self, rel):
        """What Play steps through for the animation picture *rel* is in, or None: ``pics`` (each picture's
        original, its replacement or "", and its place in ``area``) and ``steps`` ``[[picture, ms], ...]``."""
        from ...core import flipbooks
        from ...core.image import open_picture
        fr = self._frame_of(rel)
        if fr is None or not fr.play:
            return None

        def _file(path):
            try:
                return [path, str(os.stat(path).st_mtime_ns)] if path else None
            except OSError:
                return None
        files, sizes = {}, {}
        for r in fr.rels:
            if r not in self._by_rel:
                continue
            orig = self._orig_pane_path(r)[0] or self._by_rel[r].abs_path
            try:
                with open_picture(orig) as im:
                    sizes[r] = im.size
            except Exception:                            # noqa: BLE001
                continue
            files[r] = (_file(orig), _file(self._shown_rep(r, self._rep_pane_path(r))))
        if not files:
            return None
        boxes = fr.boxes or flipbooks.centred_boxes(sizes)
        x0, y0 = (min(boxes[r][i] for r in files) for i in (0, 1))
        x1, y1 = (max(boxes[r][i] + boxes[r][i + 2] for r in files) for i in (0, 1))
        index = {r: i for i, r in enumerate(files)}
        return {"loop": bool(fr.loop), "area": [x1 - x0, y1 - y0],
                "pics": [{"orig": o, "rep": p, "box": [boxes[r][0] - x0, boxes[r][1] - y0, boxes[r][2], boxes[r][3]]}
                         for r, (o, p) in files.items()],
                "steps": [[index[r], round(s * 1000.0, 3)] for r, s in fr.play if r in index]}

    def _keep_row(self, rel):
        """Tk _image_refresh_keep_row: ``{on, text}`` or None (hidden). With theme 2 or later picked: that theme's own
        picture and tick (none for a picture it has not picked)."""
        theme = self._theme_keep(rel) if rel else None
        rep = (theme[1] if theme is not None else self._assignments.get(rel)) if rel else None
        if not rep or not self._can_keep_size(rel):
            return None
        slot = self._by_rel[rel]
        from ...core import staged_originals
        orig_path = (staged_originals.snapshot_path(self._scan_dir or None,
                                                    rel)
                     or slot.abs_path)
        try:
            from PIL import Image
            from ...core.image import open_picture
            with open_picture(orig_path) as im:
                orig = im.size
            with open_picture(rep) as im:
                new = im.size
        except Exception:                                # noqa: BLE001
            return None
        keep = theme[2] if theme is not None else rel in self._keep_size
        self.image_keep_size_var.set(keep)
        return {"on": keep, "text": self._size_words(rel, orig, new, keep, theme)}

    def _size_words(self, rel, orig, new, keep, theme=None):
        """What the Write does with a pick's size, in numbers (Simon, 2026-11-21: "Your image/video is nnnn x nnnn.
        The original image size is nnnn x nnnn. PAD will limit your image to nnnn x nnnn ...")."""
        if new == orig:
            return "Same size as the original (%d×%d)." % orig
        mine = "Your picture is %d×%d; the original is %d×%d. " % (new + orig)
        if not keep:
            shape = ""
            if abs(new[0] / float(new[1]) - orig[0] / float(orig[1])) > 0.02:
                shape = " Its shape is not the original's, so it will look squashed: tick Imported size to keep its shape."
            return mine + "Imported size is off, so it will be squeezed into the original's pixels." + shape
        cell = None
        try:
            from ...plugins.stern import picture_sizes
            cell = picture_sizes.columns(self._scan_dir, {rel: (orig, new)}).get(rel)
        except Exception:                                # noqa: BLE001
            cell = None
        where = " in theme %d" % theme[0] if theme is not None else ""
        if not cell or not cell.get("c"):
            return (mine + "PAD can't work out how big the game shows it%s (its scene can't be read), so it will be "
                    "written at no more than twice the original." % where)
        shown, written = tuple(cell["c"]), tuple(cell["w"] or new)
        # PAD-2211: a kept 2400x1350 pick for a 356x384 frame drawn at 1.25 from the screen's middle is mostly
        # off the glass, and nothing said so
        off = ""
        try:
            from ...plugins.stern import flipbooks
            off = flipbooks.off_screen_words(flipbooks.drawn_box(self._scan_dir, rel, written))
        except Exception:                                # noqa: BLE001
            off = ""
        if off:
            return mine + off
        if shown[0] > new[0] + 1 or shown[1] > new[1] + 1:
            return (mine + "With your layout as it is now, the game shows it up to %d×%d%s, so the game enlarges it "
                    "and it may look soft. A picture of at least %d×%d will look its sharpest." % (shown + (where,) + shown))
        if written != tuple(new):
            return (mine + "With your layout as it is now, the game shows it at most %d×%d%s: PAD will write it at "
                    "%d×%d, smoothed - the sharpest it can look on this screen. Your file stays full size in the "
                    "project, so you can still scale it up on the Scenes tab." % (shown + (where,) + written))
        return (mine + "With your layout as it is now, the game shows it at its own size%s (placed full size where "
                "the original was): PAD writes it as it is. Make it smaller or bigger on the Scenes tab." % where)

    @rpc(loop=False)
    def thumb(self, path, w=320, h=214, look=None):
        """A preview picture as a data: URL (the Tk panes' own helper,
        core.image.thumbnail_png), or "" when it cannot be read.  *look*
        (PAD-463): a token of ``look.keys`` / a Compare picture's ``key``:
        the picture is drawn through those colour steps."""
        from ...core.image import thumbnail_png
        try:
            w = max(16, min(2400, int(w)))
            h = max(16, min(2400, int(h)))
        except (TypeError, ValueError):
            w, h = 320, 214
        steps = self._look_steps(look)
        fn = None
        if steps:
            from ...core import colour_profile as cp

            def fn(rgb):
                return cp.run_steps(steps, rgb)
        png = thumbnail_png(path, w, h, fn) if path else None
        if not png:
            return ""
        return "data:image/png;base64," + base64.b64encode(png).decode()

    # ------------------------------------------------------------------
    # assigning
    # ------------------------------------------------------------------
    @staticmethod
    def _image_filetypes():
        from ...core.image import REPLACEMENT_EXTS
        spec = " ".join("*%s" % e for e in REPLACEMENT_EXTS)
        return [("Image files", spec), ("All files", "*.*")]

    def _pick(self, ask, *args, **kw):
        """Run one of the window's pickers (``ask_open`` / ``ask_folder`` /
        ``ask_save``), or answer "cancelled" when one of this tab's pickers is
        already open.  Tk's pickers were modal and took the grab, so a
        double-click could only ever open one.  Here the loop keeps turning
        under an open picker, so the second click of a double-click (and the
        row's double-click after it) arrive while the first is still up."""
        if self._picking:
            return None
        self._picking = True
        try:
            return ask(*args, **kw)
        finally:
            self._picking = False

    @rpc
    def choose(self, rel):
        """Tk _image_assign_rel: pick the replacement for one slot."""
        if not rel or rel not in self._by_rel:
            if rel is None:
                compat.messagebox.showinfo("No Slot Selected",
                                           "Select an image to assign.")
            return None
        n = self._image_set()
        if n > 1:
            return self._set_choose(rel, n)
        path = self._pick(
            self.window.ask_open, "image_replacement",
            "Choose a replacement for %s" % rel, self._image_filetypes())
        return self.assign(rel, path) if path else None

    def assign(self, rel, path):
        """Make the picture *path* the replacement of *rel*, for the theme
        picked."""
        n = self._image_set()
        if n > 1:
            return self._set_assign(rel, n, path)
        self._assignments[rel] = path
        self._keep_grown([rel])
        self._save_staged_changes()
        self.log("Replace Images: %s ← %s" % (rel, os.path.basename(path)),
                 "info")
        self._refresh_image_list()
        if rel == self._current_rel:
            self._render_preview(rel)
        self._focus([rel], rel)
        return rel

    def _keep_grown(self, rels):
        """Simon (2026-11-21): "when artwork is loaded we should assume the user knows what they are
        doing - so ... we located their full sized artwork at the same origin point but leave them
        full size": a new pick of a scene picture keeps its own size (Best for the screen) and is
        placed pixel for pixel from the original's origin (scene_edit.PLACE_KEY); the Write sizes it
        for the screen (radium_grow.shown_scale).  Unticking Keep size still squeezes it into the
        original's pixels.

        A new pick for a picture an earlier build kept at its own size
        starts with Keep size ticked: the project's file is no longer the
        size of its pristine .orig/ copy.  Unticked, the next build squeezed
        the user's grown picture back to the game's size (DragonRR, PAD-351:
        Battle Select's grid picked again went back to 444x740)."""
        from ...core import staged_originals
        from PIL import Image
        from ...core.image import open_picture
        kept = []
        for rel in rels:
            if self._can_keep_size(rel) and self._assignments.get(rel):
                self._keep_size.add(rel)
                self._sharp.discard(rel)        # PAD-2290: it is not made bigger
                self._place_own.add(rel)
                continue
            if rel in self._keep_size or not self._can_keep_size(rel):
                continue
            snap = staged_originals.snapshot_path(self._scan_dir or None, rel)
            if not snap:
                continue
            try:
                with open_picture(snap) as im:
                    orig = im.size
                with open_picture(self._by_rel[rel].abs_path) as im:
                    now = im.size
            except Exception:                            # noqa: BLE001
                continue
            if now != orig:
                self._keep_size.add(rel)
                kept.append(rel)
        if kept:
            self.log("Replace Images: %d picture(s) an earlier build kept at "
                     "their own size keep their new pick's own size too "
                     "(Keep size ticked): %s" % (len(kept), ", ".join(
                         os.path.basename(r) for r in kept[:4])
                         + (" ..." if len(kept) > 4 else "")), "info")
        return kept

    @rpc
    def set_keep(self, rel, value):
        """Tk _image_set_keep_size. With theme 2 or later picked: that theme's own picture's tick."""
        if not self._can_keep_size(rel):
            return False
        theme = self._theme_keep(rel)
        if theme is not None:
            from ...plugins.stern import scene_variants as SV
            n, rep, _was = theme
            if not rep:
                return False
            with self._u_theme_step(n, [rel]):
                SV.set_keep_size(self._scan_dir, n, rel, bool(value))
            self.log("Replace Images: theme %d: %s %s." % (
                n, rel, "keeps its picture's own size" if value
                else "scales its picture to the original size"), "info")
            self.on_image_set(n)                        # the rows and the preview, as a pick does
            return True
        if value:
            self._keep_size.add(rel)
            self._sharp.discard(rel)            # PAD-2290: it is not made bigger
        else:
            self._keep_size.discard(rel)
        self.log("Replace Images: %s %s." % (
            rel, "keeps its replacement's own size" if value
            else "scales its replacement to the original size"), "info")
        self._save_staged_changes()
        i = self._idx.get(rel)
        if i is not None:
            self._publish_chunks({i // CHUNK})
        if rel == self._current_rel:
            self._render_preview(rel)
        return True

    # ------------------------------------------------------------------
    # clearing (Tk 8117-8386)
    # ------------------------------------------------------------------
    def _applied_replacement_rels(self, rels=None):
        from ...core import staged_originals
        snaps = staged_originals.snapshot_rels(self._scan_dir or None)
        if rels is None:
            return sorted(rel for rel in snaps if rel in self._by_rel)
        return [rel for rel in dict.fromkeys(rels)
                if rel in snaps and rel in self._by_rel]

    def _replacement_targets(self, rels=None):
        assigns = self._assignments
        if rels is None:
            rels = (list(assigns) + list(self._missing)
                    + self._applied_replacement_rels())
        applied = set(self._applied_replacement_rels(rels))
        return [rel for rel in dict.fromkeys(rels)
                if assigns.get(rel) or rel in applied or rel in self._missing]

    def _put_back_originals(self, rels):
        from ...core import history_log, staged_changes, staged_originals
        scan_dir = self._scan_dir or None
        done = [rel for rel in rels if staged_originals.revert(scan_dir, rel)]
        if not done:
            return []
        self._changed_on_disk.difference_update(done)
        data = staged_changes.load(scan_dir)
        names = data.get("replacement_names") or {}
        if any(rel in names for rel in done):
            for rel in done:
                names.pop(rel, None)
            data["replacement_names"] = names
            staged_changes.save(scan_dir, data)
        from ...core import colour_profile as cp
        for rel in done:
            self._rep_names.pop(rel, None)
            # back to the game's own picture: a built one's switch and kept
            # uncorrected copy go with it (PAD-345)
            self._color.pop(rel, None)
            cp.discard_uncorrected(scan_dir, rel)
        history_log.record(scan_dir, [
            "%s  %s  put back to the extract's original (its replacement "
            "was cleared)" % ("image", rel) for rel in done])
        return done

    def _clear_replacement_picks(self, rels, reselect=True):
        assigns = self._assignments
        rels = list(dict.fromkeys(rels))
        picks = [rel for rel in rels if rel in assigns or rel in self._missing]
        applied = ([] if self._is_running()
                   else self._applied_replacement_rels(rels))
        if not picks and not applied:
            return 0
        for rel in picks:
            assigns.pop(rel, None)
            self._missing.pop(rel, None)
            self._color.pop(rel, None)
        restored = self._put_back_originals(applied)
        self._save_staged_changes()
        gone = list(dict.fromkeys(picks + restored))
        if len(gone) == 1:
            msg = "%s: cleared replacement for %s" % (LABEL, gone[0])
            if restored:
                msg += (" and put the card's original file back in the "
                        "project folder")
        else:
            msg = ("%s: cleared %d replacements (the folder's history log "
                   "names each one)" % (LABEL, len(gone)))
            if restored:
                msg += ("; %d of them had already been applied to the "
                        "project folder and have the card's original file "
                        "back" % len(restored))
        self.log(msg, "info")
        stuck = [rel for rel in applied if rel not in restored]
        if stuck:
            self.log(
                "%s: could not put the card's original file back in %s — is "
                "it open in another program? Clear it again once it is "
                "closed." % (LABEL, ", ".join(stuck[:3])
                             + (" and %d more" % (len(stuck) - 3)
                                if len(stuck) > 3 else "")), "warning")
        self._refresh_image_list()
        cur = self._current_rel
        if cur is not None and cur in set(gone):
            self._render_preview(cur)
        if reselect:
            shown = self._shown_rels()
            alive = [rel for rel in gone if rel in shown]
            if alive:
                self._focus(alive, alive[0])
        self._update_clear_all()
        return len(gone)

    def _shown_rels(self):
        out = set()
        for e in self.get("view") or []:
            if not isinstance(e, dict):
                out.add(self._slots[e].rel_path)
        return out

    def _clear_confirm_text(self, targets, question):
        applied = len(self._applied_replacement_rels(targets))
        if not applied:
            return ("%s\n\nThis only drops the picks: none of your own files "
                    "are touched." % question)
        one = applied == 1
        return ("%s\n\n%d of these %s already applied to the project folder "
                "(by a build, or by Start on the Emulate tab), and %s back "
                "to the card's original file. None of your own files are "
                "touched."
                % (question, applied, "is" if one else "are",
                   "it goes" if one else "they go"))

    @rpc
    def clear_one(self, rel):
        """The row menu's / preview's "Clear replacement" (one slot)."""
        if rel not in self._by_rel:
            return 0
        n = self._image_set()
        if n > 1:
            return self._set_clear([rel], n)
        return self._clear_replacement_picks([rel])

    @rpc
    def clear_selected(self, rels):
        """Tk _clear_selected_replacements: the whole selection."""
        rels = [r for r in (rels or []) if r in self._by_rel]
        n = self._image_set()
        if n > 1:
            return self._set_clear(rels, n)
        targets = self._replacement_targets(rels)
        if len(targets) > 1 and not compat.messagebox.askyesno(
                "Clear replacements",
                self._clear_confirm_text(
                    targets, "Clear the replacements for these %d "
                             "slots?" % len(targets))):
            return 0
        return self._clear_replacement_picks(rels)

    @rpc
    def clear_all(self):
        """Tk _clear_all_replacements (the Clear replacements… button)."""
        if self._is_running():
            return 0
        targets = self._replacement_targets()
        n = len(targets)
        if not n:
            compat.messagebox.showinfo(
                "Clear replacements",
                "Nothing is picked on this tab, so there is nothing to "
                "clear.")
            return 0
        if not compat.messagebox.askyesno(
                "Clear replacements",
                self._clear_confirm_text(
                    targets, "Clear all %d replacement%s on this tab?"
                             % (n, "" if n == 1 else "s"))):
            return 0
        return self._clear_replacement_picks(targets, reselect=False)

    @rpc
    def clear_same(self):
        """More menu: "Clear replacements identical to the original…"
        (PAD-1016, DoomWalrus666).  Each pick (or picture a build already put
        in) is compared with the game's own picture off the loop, pixel for
        pixel, and the same ones are cleared together."""
        if self._is_running() or self._same_cancel is not None:
            return False
        pairs = []
        for rel in self._replacement_targets():
            rep = self._rep_pane_path(rel)
            orig = self._orig_pane_path(rel)[0]
            if not (rep and orig):
                continue
            pairs.append((rel, rep, orig, bool(self._color_state(rel))))
        if not pairs:
            compat.messagebox.showinfo(
                SAME_TITLE, "Nothing is picked on this tab, so there is "
                "nothing to compare.")
            return False
        stop = threading.Event()
        self._same_cancel = stop
        self.set(same={"text": "Comparing %d replacement%s with the "
                               "originals…" % (len(pairs),
                                               "" if len(pairs) == 1 else "s"),
                       "pct": 0})
        scan_dir = self._scan_dir

        def run():
            same = []
            for i, (rel, rep, orig, col) in enumerate(pairs):
                if stop.is_set():
                    break
                try:
                    if same_picture(rep, orig):
                        same.append((rel, col))
                except Exception:                        # noqa: BLE001
                    log.exception("compare %s", rel)
                self.ctx.loop.post(self._same_progress, stop, i + 1,
                                   len(pairs))
            self.ctx.loop.post(self._same_done, stop, scan_dir, len(pairs),
                               same)

        threading.Thread(target=run, daemon=True,
                         name="images-same").start()
        return True

    def _same_progress(self, stop, done, total):
        if self._same_cancel is not stop or stop.is_set():
            return
        self.set(same={"text": "Comparing replacements with the originals: "
                               "%d of %d" % (done, total),
                       "pct": int(100 * done / total) if total else 100})

    @rpc
    def clear_same_cancel(self):
        stop = self._same_cancel
        if stop is None:
            return False
        stop.set()
        return True

    def _same_done(self, stop, scan_dir, total, same):
        if self._same_cancel is stop:
            self._same_cancel = None
        self.set(same=None)
        self._update_clear_all()
        if stop.is_set() or scan_dir != self._scan_dir:
            return 0
        # still picked as compared (a pick changed meanwhile is left alone)
        live = set(self._replacement_targets())
        targets = [rel for rel, _col in same if rel in live]
        if not targets:
            compat.messagebox.showinfo(
                SAME_TITLE, "None of the %d replacement%s on this tab is the "
                "same picture as the original it replaces."
                % (total, "" if total == 1 else "s"))
            return 0
        n = len(targets)
        question = ("%d of the %d replacement%s on this tab %s the same "
                    "picture as the original, pixel for pixel. Clear %s?"
                    % (n, total, "" if total == 1 else "s",
                       "is" if n == 1 else "are", "it" if n == 1 else "them"))
        # cleared whatever "Correct its colors" says (DoomWalrus666 asked):
        # the slot gets the game's own picture back, uncorrected, as shipped
        k = sum(1 for rel, col in same if col and rel in live)
        if k:
            who = (("It has" if n == 1 else "All of them have") if k == n
                   else "%d of them %s" % (k, "has" if k == 1 else "have"))
            question += ("\n\n%s “Correct its colors for the machine” on: "
                         "clearing puts the game's own picture back as it "
                         "shipped, without that correction." % who)
        if not compat.messagebox.askyesno(
                SAME_TITLE, self._clear_confirm_text(targets, question)):
            return 0
        return self._clear_replacement_picks(targets, reselect=False)

    def _update_clear_all(self):
        live = (not self._is_running()
                and bool(self._replacement_targets()))
        self.set(can_clear=live)

    # ------------------------------------------------------------------
    # Replace animation… (PAD-2211)
    # ------------------------------------------------------------------
    @rpc
    def from_animation(self, rel):
        """Put a folder of numbered pictures into every frame of the animation picture *rel* is in, in play order
        (names sorted so frame2 comes before frame10), each fitted into its frame keeping its shape."""
        from ...core import flipbooks
        from ...core.image import REPLACEMENT_EXTS, open_picture
        if self._is_running():
            return 0
        fr = self._frame_of(rel)
        if fr is None:
            return 0
        title = "Replace animation"
        folder = self._pick(self.window.ask_folder, "image_replacement",
                            "Choose a folder with the %d pictures of %s" % (fr.count, fr.name))
        if not folder:
            return 0
        folder = os.path.normpath(folder)
        exts = tuple(e.lower() for e in REPLACEMENT_EXTS)
        try:
            names = [n for n in os.listdir(folder) if not n.startswith(".")
                     and os.path.splitext(n)[1].lower() in exts
                     and os.path.isfile(os.path.join(folder, n))]
        except OSError:
            names = []
        names.sort(key=flipbooks.natural_key)
        if not names:
            compat.messagebox.showinfo(
                title, "There are no pictures in that folder. Put the animation's frames in a folder of their own, "
                       "numbered in play order (like hit01.png, hit02.png).")
            return 0
        rels = [r for r in fr.rels if r in self._by_rel]
        use = names[:len(rels)]
        lines = ["Put the %d pictures from\n%s\ninto the animation %s, in name order: %s first, %s last?"
                 % (len(use), folder, fr.name, use[0], use[-1]),
                 "Each one is fitted into its frame keeping its shape, with see-through edges where it does not "
                 "fill it."]
        if len(names) > len(rels):
            lines.append("The animation has %d pictures, so the last %d file(s) are not used. The log names them."
                         % (len(rels), len(names) - len(rels)))
        elif len(names) < len(rels):
            lines.append("The animation has %d pictures, so the last %d keep the game's own picture."
                         % (len(rels), len(rels) - len(names)))
        already = [r for r in rels[:len(use)] if self._assignments.get(r)]
        if already:
            lines.append("%d of those frames already have a replacement picked. It is swapped for the new one."
                         % len(already))
        if not compat.messagebox.askyesno(title, "\n\n".join(lines)):
            return 0
        sizes = {}
        for r in rels:
            with open_picture(self._by_rel[r].abs_path) as im:
                sizes[r] = im.size
        # two animations can have one name ("default"): the first picture's path tells their folders apart
        safe = "%s-%s" % (re.sub(r"[^A-Za-z0-9_.-]+", "_", fr.name).strip(".") or "animation",
                          hashlib.md5(fr.rels[0].encode("utf-8")).hexdigest()[:6])
        out_dir = os.path.join(self._scan_dir, ".animation_picks", safe)
        try:
            fitted = flipbooks.fit_frames([os.path.join(folder, n) for n in use],
                                          fr._replace(rels=tuple(rels)), sizes, out_dir)
        except Exception as exc:                         # noqa: BLE001
            log.exception("Replace animation %s", fr.name)
            compat.messagebox.showerror(title, "PAD could not fit those pictures into the animation: %s" % exc)
            return 0
        for r, path in fitted.items():
            self._assignments[r] = path
            self._keep_size.discard(r)
            self._place_own.discard(r)
        self._save_staged_changes()
        self.log("Replace Images: animation %s: %d of its %d pictures replaced from %s (%s to %s), each fitted "
                 "into its frame." % (fr.name, len(fitted), len(rels), folder, use[0], use[-1]), "info")
        if len(names) > len(rels):
            self.log("Replace Images: animation %s has %d pictures, so these files were not used: %s"
                     % (fr.name, len(rels), self._folder_match_list(names[len(rels):])), "warning")
        elif len(names) < len(rels):
            self.log("Replace Images: animation %s: only %d files, so its last %d pictures stay the game's own."
                     % (fr.name, len(names), len(rels) - len(names)), "warning")
        self._refresh_image_list()
        if self._current_rel in fitted:
            self._render_preview(self._current_rel)
        self._focus(list(fitted), rel if rel in fitted else next(iter(fitted)))
        return len(fitted)

    # ------------------------------------------------------------------
    # Replace from folder… (Tk _replace_from_folder, kind "image")
    # ------------------------------------------------------------------
    @staticmethod
    def _folder_match_list(names, cap=10):
        shown = ", ".join(names[:cap])
        if len(names) > cap:
            shown += ", and %d more" % (len(names) - cap)
        return shown

    @rpc
    def from_folder(self):
        from ...core import folder_match
        from ...core.image import REPLACEMENT_EXTS
        if self._is_running():
            return 0
        slot_rels = [rel for rel in self._by_rel
                     if rel not in self._foreign_rels]
        if not slot_rels:
            compat.messagebox.showinfo(
                "Replace from folder",
                "There are no slots on this tab to match files to yet. Set "
                "the project folder on the Extract tab and Scan first.")
            return 0
        folder = self._pick(
            self.window.ask_folder, "image_replacement",
            "Choose a folder of replacement files")
        if not folder:
            return 0
        folder = os.path.normpath(folder)
        project = self._assets_dir()
        if project:
            a = os.path.normcase(os.path.abspath(folder))
            b = os.path.normcase(os.path.abspath(project))
            if a == b or a.startswith(b.rstrip(os.sep) + os.sep) \
                    or b.startswith(a.rstrip(os.sep) + os.sep):
                compat.messagebox.showwarning(
                    "Replace from folder",
                    "That folder is part of the project folder, and the "
                    "files in the project folder are the card's own. Keep "
                    "your replacement files in a folder of their own, "
                    "outside the project, and choose that one.")
                return 0
        found = folder_match.match_folder(folder, slot_rels, REPLACEMENT_EXTS)
        pairs = found["pairs"]
        fingerprinted = [f for f in found["unmatched"]
                         if folder_match.FINGERPRINT_RE.search(f)]
        fingerprint_note = (
            "\n\nScene pictures and font glyphs are named with a fingerprint "
            "of the card they were extracted from (the 8 letters and digits "
            "at the end, like _bba78124), so the same picture from a "
            "different card, or from a card that was already built with "
            "changes, has a different name. To carry those over, use "
            "\"Transfer Mods to New Version\" on the Mod Pack tab with that "
            "extract's whole folder as the old extract."
            if fingerprinted else "")
        if not pairs:
            compat.messagebox.showinfo(
                "Replace from folder",
                "None of the %d file(s) in that folder is named like a slot "
                "on this tab. Files pair by name: the file type and capital "
                "letters don't matter, and subfolders are fine.%s"
                % (found["files"], fingerprint_note))
            return 0
        assigns = self._assignments
        n = len(pairs)
        lines = ["Use %d file(s) from\n%s\nas replacements, each for the slot "
                 "with its name?" % (n, folder)]
        if found["retyped"]:
            slot = found["retyped"][0]
            lines.append(
                "%d of them are a different file type from their slot (%s "
                "for %s). That's fine: each is converted to suit its slot, "
                "like any other pick."
                % (len(found["retyped"]), os.path.basename(pairs[slot]),
                   os.path.basename(slot)))
        already = [rel for rel in pairs if assigns.get(rel)]
        if already:
            lines.append("%d of those slots already have a replacement "
                         "picked; it is swapped for the file from this "
                         "folder." % len(already))
        left = (len(found["unmatched"]) + len(found["ambiguous"])
                + len(found["duplicates"]))
        if left:
            lines.append("%d file(s) in the folder are left out; the log "
                         "names them." % left)
        if not compat.messagebox.askyesno(
                "Replace from folder", "\n\n".join(lines) + fingerprint_note):
            return 0
        assigns.update(pairs)
        self._keep_grown(list(pairs))
        self._save_staged_changes()
        self.log(
            "%s: picked %d replacement(s) by name from %s%s."
            % (LABEL, n, folder,
               (" (%d of a different file type, converted to suit their "
                "slot)" % len(found["retyped"])) if found["retyped"] else ""),
            "info")
        if found["unmatched"]:
            self.log("%s: %d file(s) named like no slot on this tab: %s"
                     % (LABEL, len(found["unmatched"]),
                        self._folder_match_list(found["unmatched"])),
                     "warning")
        if found["ambiguous"]:
            self.log(
                "%s: %d file(s) named like more than one slot, so left out "
                "(put each in a subfolder named like its slot's to say "
                "which): %s"
                % (LABEL, len(found["ambiguous"]),
                   self._folder_match_list(found["ambiguous"])), "warning")
        if found["duplicates"]:
            self.log(
                "%s: %d file(s) left out because another file in the folder "
                "has the same name: %s"
                % (LABEL, len(found["duplicates"]),
                   self._folder_match_list(found["duplicates"])), "warning")
        if fingerprinted:
            self.log(
                "%s: %d of the left-out files are scene pictures or glyphs "
                "named for a different card's contents; \"Transfer Mods to "
                "New Version\" carries those over by content."
                % (LABEL, len(fingerprinted)), "warning")
        self._refresh_image_list()
        if self._current_rel in set(pairs):
            self._render_preview(self._current_rel)
        self._update_clear_all()
        return n

    # ------------------------------------------------------------------
    # Find originals… (webui/find_originals.py, PAD-443)
    # ------------------------------------------------------------------
    def _orig_picks(self):
        return {rel: rep for rel, rep in self._assignments.items()
                if rep and rel in self._by_rel}

    def _orig_changed(self):
        return {rel for rel in self._changed_on_disk
                if rel in self._by_rel and rel not in self._foreign_rels}

    def _orig_slot_path(self, rel):
        slot = self._by_rel.get(rel)
        return slot.abs_path if slot is not None else ""

    def _orig_project(self):
        assets = self._assets_dir()
        return assets if assets and self._live(assets) else ""

    def _orig_busy(self):
        return self._is_running()

    def _orig_keep_size(self, rel):
        return rel in self._keep_size

    def _orig_use(self, pairs):
        changed = sum(1 for rel, path in pairs.items()
                      if self._assignments.get(rel) != path)
        self._assignments.update(pairs)
        self._keep_grown(list(pairs))
        self._save_staged_changes()
        self._refresh_image_list()
        if self._current_rel in pairs:
            self._render_preview(self._current_rel)
        self._update_clear_all()
        return changed

    # ------------------------------------------------------------------
    # Save settings to a file / Load settings from a file (PAD-300)
    # ------------------------------------------------------------------
    def _settings_dir(self):
        folder = self._assets_dir()
        if self._scan_dir and folder and _norm(self._scan_dir) == _norm(folder):
            return self._scan_dir
        return ""

    @rpc
    def settings_save(self):
        """More > Save settings to a file...: this tab's picks and options
        (not the files) in one small file.  Returns its path, or None."""
        from .. import tab_settings_ui
        folder = self._settings_dir()
        return tab_settings_ui.save_media(self, "images", folder, bool(folder),
                                          self._save_staged_changes)

    @rpc
    def settings_load(self, path=None):
        """More > Load settings from a file...: merge a saved settings file
        into this project and re-scan."""
        from .. import tab_settings_ui
        return tab_settings_ui.load_media(
            self, "images", self._settings_dir(), set(self._by_rel),
            self._is_running(), self._save_staged_changes, self._u_rescan, path)

    # ------------------------------------------------------------------
    # Export CSV (the Audio / Video tabs' export, for this table)
    # ------------------------------------------------------------------
    @rpc
    def export_csv(self):
        if not self._slots:
            compat.messagebox.showinfo(
                "Export CSV",
                "Scan an assets folder first — the image table is empty.")
            return ""
        path = self._pick(
            self.window.ask_save, "image_csv", "Save image table as CSV",
            initialfile="image_slots.csv",
            filetypes=[("CSV files", "*.csv"), ("All files", "*.*")],
            defaultextension=".csv")
        if not path:
            return ""
        try:
            with open(path, "w", newline="", encoding="utf-8-sig") as f:
                w = csv.writer(f)
                w.writerow(["Original Image", "Resolution", "Format",
                            "Source", "Replacement", "Changed On Disk",
                            "Keep Size", "Color Profile"])
                for s in sorted(self._slots, key=lambda q: q.rel_path):
                    rel = s.rel_path
                    keep = self._keep_state(rel)
                    w.writerow([
                        rel, s.resolution_str(), s.format_summary(),
                        source_label(rel), self._assignments.get(rel, ""),
                        "yes" if rel in self._changed_on_disk else "",
                        "yes" if keep else "",
                        "yes" if self._color_state(rel) else "",
                    ])
        except OSError as e:
            compat.messagebox.showerror("Export CSV",
                                        "Couldn't write the CSV:\n%s" % e)
            return ""
        self.log("Image table exported: %d slot(s) → %s"
                 % (len(self._slots), os.path.normpath(path)), "success")
        return path

    # ------------------------------------------------------------------
    # the right-click menus (built here so their rules are the Tk tab's)
    # ------------------------------------------------------------------
    @rpc
    def menu(self, iid, sel=None):
        """The context menu for row *iid* with *sel* selected, as
        ``[{label, act, disabled, sep}]``; the page shows it and sends the
        chosen ``act`` back to :meth:`act`."""
        sel = [s for s in (sel or []) if s]
        items = []
        if iid in sel and len(sel) >= 2:
            rows = [rel for rel in sel if rel in self._by_rel]
            picked = self._replacement_targets(rows)
            items.append({"label": "%d slot%s selected"
                          % (len(rows), "" if len(rows) == 1 else "s"),
                          "disabled": True})
            items.append({"sep": True})
            if picked:
                items.append({
                    "label": "Clear %d replacement%s in this selection"
                             % (len(picked), "" if len(picked) == 1 else "s"),
                    "act": "clear_sel"})
            else:
                items.append({"label": "No replacements in this selection",
                              "disabled": True})
            able = sum(1 for rel in rows if self._mp_offered(rel))
            if able > 1:                                # PAD-2666
                items.append({"label": "Repaint %d pictures…" % able, "act": "repaint_sel"})
            sharp = self._sh_menu(rows)
            if sharp:
                items.append({"label": sharp["label"],
                              "act": "sharp_on" if sharp["on"] else "sharp_off"})
            if self._per_file_colour():
                items.append({"sep": True})
                items.append({"label": self._cs_menu_label(len(rows)),
                              "act": "csave"})
            return items
        if iid.startswith(GROUP_IID):
            key = iid[len(GROUP_IID):]
            kids = self._view_groups.get(key) or []
            n = len(kids)
            plural = "" if n == 1 else "s"
            items.append({"label": "Assign replacement to all %d image%s…"
                          % (n, plural), "act": "group_assign"})
            items.append({"label": "Blank all %d image%s (transparent)…"
                          % (n, plural), "act": "group_blank"})
            able = sum(1 for rel in kids if self._mp_offered(rel))
            if able > 1:                                # PAD-2666
                items.append({"label": "Repaint all %d pictures…" % able, "act": "group_repaint"})
            if self._replacement_targets(kids):
                items.append({"sep": True})
                items.append({"label": "Clear replacements in group",
                              "act": "group_clear"})
            items.append({"sep": True})
            items.append({"label": "Rename group…", "act": "group_rename"})
            return items
        if iid not in self._by_rel:
            return []
        items.append({"label": "Choose replacement…", "act": "choose"})
        if self._mp_offered(iid):
            items.append({"label": "Make a picture…", "act": "make"})
            items.append({"label": "Repaint…", "act": "repaint"})
        fr = self._frame_of(iid)
        if fr is not None:
            items.append({"label": "Replace animation (%d pictures)…" % fr.count, "act": "animation"})
        if self._pixel_offered(iid):
            items.append({"label": "Edit pixels…", "act": "pixel_edit"})
        if self._cut_offered(iid):
            items.append({"label": "Cut out the subject…", "act": "cutout"})
        sharp = self._sh_menu([iid])
        if sharp:
            items.append({"label": sharp["label"],
                          "act": "sharp_on" if sharp["on"] else "sharp_off"})
        if self._replacement_targets([iid]):
            items.append({"sep": True})
            items.append({"label": "Clear replacement", "act": "clear_one"})
        state = self._color_state(iid)
        if state is not None:
            items.append({"sep": True})
            items.append({"label": "Attach the color profile"
                          if not state else "Detach the color profile",
                          "act": "color_off" if state else "color_on"})
            if iid in self._color and self._assignments.get(iid):
                items.append({"label": "Colors: follow the Color profile "
                              "tab's box again", "act": "color_box"})
        see = see_in_game.menu_entry(self.window)
        if see:                                      # PAD-2289
            items += [{"sep": True}, {"label": see["label"], "title": see["tip"], "act": "see_game"}]
        src = source_label(iid)
        if src in ("Glyph", "Radium", "Scene texture"):
            items.append({"sep": True})
            if src == "Glyph":
                items.append({"label": "Open in Fonts window…",
                              "act": "fonts"})
            items.append({"label": "Show scene contents…", "act": "scenes"})
        items.append({"sep": True})
        if self._per_file_colour():
            items.append({"label": self._cs_menu_label(1), "act": "csave"})
        items.append({"label": "Open in default app", "act": "open_orig"})
        if self._open_target(iid, "rep"):
            items.append({"label": "Open replacement in default app",
                          "act": "open_rep"})
        items.append({"label": reveal_menu_label(), "act": "reveal"})
        if self._assignments.get(iid):                    # PAD-2430: the picked file, not the game's own
            items.append({"label": picked_menu_label("replacement"), "act": "show_rep"})
            items.append({"label": "File locations…", "act": "locations"})
        if self._pex_available():
            items.append({"label": "Find in Partition Explorer",
                          "act": "pex"})
        return items

    @rpc
    def act(self, action, iid, sel=None):
        """Run a menu entry from :meth:`menu`."""
        if action == "choose":
            return self.choose(iid)
        if action == "make":                        # PAD-2463
            return self.mp_open(iid)
        if action == "repaint":                     # PAD-2666
            return self.rp_open(iid)
        if action == "repaint_sel":
            return self.rp_open_many(sel or [])
        if action == "animation":
            return self.from_animation(iid)
        if action == "see_game":                     # PAD-2289
            return see_in_game.go(self.window, "image", iid, self._scan_dir,
                                  bool(self._assignments.get(iid)) or self._slot_changed_on_disk(iid))
        if action == "pixel_edit":
            # PAD-1547: the page opens the Edit pixels window on it
            return {"pixel": iid} if self._pixel_offered(iid) else None
        if action == "cutout":
            return self.cutout_open(iid)
        if action == "csave":
            rows = [r for r in (sel or []) if r in self._by_rel]
            return self.colour_save(rows if iid in rows and len(rows) >= 2
                                    else [iid])
        if action in ("color_on", "color_off", "color_box"):
            return self.set_color(iid, {"color_on": True, "color_off": False,
                                        "color_box": None}[action])
        if action in ("sharp_on", "sharp_off"):
            rows = sel if iid in (sel or []) and len(sel) >= 2 else [iid]
            return self.set_sharpen(rows, action == "sharp_on")
        if action == "clear_one":
            return self.clear_one(iid)
        if action == "clear_sel":
            return self.clear_selected(sel or [])
        if action == "reveal":
            slot = self._by_rel.get(iid)
            if slot is not None:
                self._reveal_in_file_manager(slot.abs_path)
            return True
        if action == "show_rep":
            return reveal_picked(self.ctx, self._assignments.get(iid))
        if action == "locations":
            open_dialog(self.ctx, "project_files", slot=iid)
            return True
        if action in ("open_orig", "open_rep"):
            path = self._open_target(iid, action[5:])
            if path is None:
                return False
            from ..shellx_common import open_in_default_app_or_warn
            return open_in_default_app_or_warn(path)
        if action == "pex":
            fn = self._pex_jump()
            if fn is not None:
                fn("image", iid, self._scan_dir)
            return True
        if action == "fonts":
            return self.open_fonts(iid)
        if action == "scenes":
            return self.open_scenes(iid)
        if not iid.startswith(GROUP_IID):
            return None
        key = iid[len(GROUP_IID):]
        kids = list(self._view_groups.get(key) or [])
        if action == "group_assign":
            return self._group_assign(iid, kids)
        if action == "group_blank":
            return self._group_blank(iid, kids)
        if action == "group_repaint":
            return self.rp_open_many(kids)
        if action == "group_clear":
            return self._group_apply(iid, kids, None)
        if action == "group_rename":
            return self.rename_info(key)
        return None

    # ------------------------------------------------------------------
    # group bulk actions (Tk 10473-10600)
    # ------------------------------------------------------------------
    def _group_generic(self, key):
        generic = next((label for gkey, label, _o in self._groups.values()
                        if gkey == key), "")
        if not generic and key.startswith("dir::"):
            generic = key[len("dir::"):]
        return generic

    @rpc
    def rename_info(self, key):
        generic = self._group_generic(key)
        return {"key": key, "title": "Rename Group",
                "prompt": "Display name for this group\n"
                          "(blank restores \"%s\"):"
                          % (generic or "the original name"),
                "initial": self._group_tags.get(key, generic)}

    @rpc
    def rename_group(self, key, name):
        """Tk _image_group_rename, after the page's prompt (None = the
        prompt was cancelled)."""
        if name is None:
            return False
        generic = self._group_generic(key)
        name = " ".join(str(name).split())[:50]
        if not name or name == generic:
            self._group_tags.pop(key, None)
        else:
            self._group_tags[key] = name
        self._save_staged_changes()
        self._refresh_image_list()
        self._focus([GROUP_IID + key], GROUP_IID + key)
        return True

    def _group_apply(self, group_iid, rels, rep_path):
        rels = [rel for rel in rels if rel in self._by_rel]
        if rep_path is None:
            if not self._clear_replacement_picks(rels, reselect=False):
                return 0
        else:
            if not rels:
                return 0
            for rel in rels:
                self._assignments[rel] = rep_path
            self._keep_grown(rels)
            self._save_staged_changes()
            self.log("Replace Images: assigned %s to %d slot(s) in group"
                     % (os.path.basename(rep_path), len(rels)), "info")
            self._refresh_image_list()
            if self._current_rel in set(rels):
                self._render_preview(self._current_rel)
        self._focus([group_iid], group_iid)
        return len(rels)

    def _group_assign(self, group_iid, rels):
        if not rels:
            return 0
        path = self._pick(
            self.window.ask_open, "image_replacement",
            "Choose a replacement for %d images" % len(rels),
            self._image_filetypes())
        if not path:
            return 0
        return self._group_apply(group_iid, rels, path)

    def _group_blank(self, group_iid, rels):
        if not rels:
            return 0
        n = len(rels)
        if not compat.messagebox.askyesno(
                "Blank Images",
                "Assign a transparent image to all %d image%s in this "
                "group?\n\nThey'll render as fully transparent once you "
                "build the update on the Write tab (and can be cleared "
                "again from this menu until then)."
                % (n, "" if n == 1 else "s")):
            return 0
        blank = self._ensure_blank_image()
        if not blank:
            compat.messagebox.showerror(
                "Blank Images",
                "Couldn't create the transparent placeholder image in the "
                "assets folder — check the folder is writable.")
            return 0
        return self._group_apply(group_iid, rels, blank)

    def _ensure_blank_image(self):
        assets = self._scan_dir or self._assets_dir()
        if not assets or not os.path.isdir(assets):
            return ""
        path = os.path.join(assets, ".blank.png")
        if os.path.isfile(path):
            return path
        try:
            with open(path, "wb") as f:
                f.write(base64.b64decode(_BLANK_PNG_B64))
        except OSError:
            return ""
        return path

    # ------------------------------------------------------------------
    # Fonts / Scenes windows, reveal
    # ------------------------------------------------------------------
    def _assets_dir_or_warn(self, noun):
        assets = self._assets_dir()
        if not assets or not os.path.isdir(assets):
            compat.messagebox.showinfo(
                noun, "Pick your extracted project folder first (Extract "
                      "tab) — the %s window works on an extracted Stern "
                      "Spike 2 card." % noun)
            return None
        return assets

    @rpc
    def open_fonts(self, rel=None):
        """Tk _open_font_studio: the Fonts window (the Text tab's service
        draws it over any tab), on the font owning glyph row *rel*."""
        assets = self._assets_dir_or_warn("Fonts")
        if assets is None:
            return False
        return bool(self.window.open_font_studio(assets, preselect_rel=rel))

    @rpc
    def open_scenes(self, rel=None):
        """Tk _open_scene_browser: the Scenes window, on the scene holding
        image row *rel* (a glyph finds its atlas's scene)."""
        assets = self._assets_dir_or_warn("Scenes")
        if assets is None:
            return False
        return bool(self.window.open_scene_browser(assets,
                                                   preselect_rel=rel))

    def _open_target(self, rel, which):
        """The file "Open in default app" hands the OS (PAD-208): the
        slot's own file, or its assigned replacement when that is a file."""
        slot = self._by_rel.get(rel)
        if slot is None:
            return None
        if which == "orig":
            return slot.abs_path
        rep = self._assignments.get(rel)
        return rep if isinstance(rep, str) and os.path.isfile(rep) else None

    def _reveal_in_file_manager(self, path):
        if not path:
            return
        path = os.path.abspath(path)
        folder = path if os.path.isdir(path) else os.path.dirname(path)
        try:
            if sys.platform == "win32":
                if os.path.isfile(path):
                    subprocess.Popen(
                        'explorer /select,"%s"' % os.path.normpath(path))
                else:
                    os.startfile(folder)                 # noqa: S606
            elif sys.platform == "darwin":
                subprocess.Popen(
                    ["open", "-R", path] if os.path.isfile(path)
                    else ["open", folder])
            else:
                from ...core import desktop
                ok, err = desktop.open_path(folder)
                if not ok:
                    raise RuntimeError(err)
        except Exception as e:                           # noqa: BLE001
            compat.messagebox.showwarning(
                "Couldn't open file manager",
                "Couldn't reveal this file:\n%s\n\n%s" % (path, e))

    def reveal_image_slot(self, rel):
        """Scene Browser: show one image slot here (clearing any filter that
        would hide it)."""
        self.window.select_tab(self.ns)
        if rel not in self._by_rel:
            # a first visit starts the scan: land on it once the list is in (PAD-287)
            self._reveal_after_scan = rel if self._scan_t0 is not None else None
            return
        self._reveal(rel)

    def _reveal(self, rel):
        self._pick_reveal(rel)
        self._show_rel(rel)
        self._focus([rel], rel)

    def _show_rel(self, rel):
        """Clear the filters and open the scene group that hide *rel*."""
        if rel not in self._shown_rels():
            self._quiet += 1
            try:
                self.image_search_var.set("")
                self.image_source_filter_var.set("All sources")
                self.image_change_filter_var.set("All")
            finally:
                self._quiet -= 1
            if self.image_group_by_scene_var.get():
                self._open_groups.add(self._group_of(rel)[0])
            self._refresh_image_list()
        if self.image_group_by_scene_var.get() and \
                rel not in self._shown_rels():
            for key, kids in self._view_groups.items():
                if rel in kids:
                    self._open_groups.add(key)
                    break
            self._refresh_image_list()
        self.select(rel)

    # ------------------------------------------------------------------
    # what the run logic reads, and the cross-tab fan-outs
    # ------------------------------------------------------------------
    def pending_image_assignments(self, assets_dir):
        mfr = self.mfr
        if mfr is None or not getattr(mfr.capabilities, "replace_image",
                                      False):
            return None
        if not assets_dir:
            return None
        if _norm(assets_dir) != _norm(self._scan_dir or ""):
            return None
        assignments = {rel: rep for rel, rep in self._assignments.items()
                       if rep and rel in self._by_rel}
        if not assignments:
            return None
        return (dict(self._by_rel), assignments,
                frozenset(r for r in self._keep_size if r in assignments),
                frozenset(r for r in set(self._sharp) if r in assignments))

    def invalidate_asset_scans(self, rescan_visible=True):
        if rescan_visible and self._live_invalidate():      # PAD-2280
            return
        if self._scan_dir:
            self._scan_dir_prev = self._scan_dir
        self._scan_dir = ""
        if rescan_visible and self._is_current_tab() and self._visible_mfr:
            self._scan_image_slots_async()

    def reload_assets_tabs(self):
        self.invalidate_asset_scans(rescan_visible=False)
        self.window._relink_hint_for = None
        if getattr(self, "_visible", False):
            self._scan_image_slots_async()

    def forget_reset(self, assets_dir, kinds):
        """PAD-569 Reset…: forget the picks (and color switches) it resets, so a later save
        of this tab cannot write them back over the sidecar the reset just cleared."""
        if "images" in kinds:
            self._assignments = {}
            self._missing = {}
            self._keep_size = set()
            self._place_own = set()
            self._sharp = set()
        if "colours" in kinds:
            self._color = {}
            self._color_unlocked = False
        self._u_forget()

    def refresh_after_revert(self):
        # Also run after Emulate's Start wrote the picks over the folder's
        # files (window.folder_staged, PAD-209).  Either way the files that
        # were or now are changed hold different pictures than the Resolution
        # column was probed from, so probe those again.
        from ...core import staged_originals
        moved = set(self._changed_on_disk) | staged_originals.snapshot_rels(
            self._scan_dir or None)
        self._changed_on_disk = set()
        self._foreign_rels = set()
        for rel in moved:
            slot = self._by_rel.get(rel)
            if slot is not None:
                slot.info = None
                slot.probed = False
        self._refresh_image_list()
        if self._slots:
            self._start_change_scan()
            self._probe_image_metadata_async(self._scan_id)
        if self._current_rel is not None:
            self._render_preview(self._current_rel)

    def clear_replace_assignments(self, assets_dir):
        """The image part of Tk clear_replace_assignments: drop every pick and
        wipe the sidecar (keeping only what Revert all keeps).  Idempotent,
        so the other Replace tabs doing the same wipe is harmless."""
        from ...core import staged_changes
        self._assignments = {}
        self._missing = {}
        self._u_forget()
        kept = {}
        try:
            from ...plugins.stern import stock_modes
            kept = stock_modes.kept_by_revert_all(
                staged_changes.load(assets_dir))
        except Exception:                                # noqa: BLE001
            kept = {}
        staged_changes.save(assets_dir, kept)

    def replacement_folder_mismatches(self, assets_dir):
        if not assets_dir:
            return []
        live = [rel for rel, rep in (self._assignments or {}).items()
                if rep and rel in self._by_rel]
        if not live:
            return []
        scanned = self._scan_dir or self._scan_dir_prev or ""
        if _norm(scanned) != _norm(assets_dir):
            return [("image", len(live), scanned or "(unknown)")]
        return []

    # ------------------------------------------------------------------
    # column widths the user drags (Tk _persist_tree_columns): kept in
    # settings.json, and a dragged column stops fitting its content
    # ------------------------------------------------------------------
    #: A key of its own: Tk's "image" widths are Tk pixels for another font
    #: and a table without the thumbnail column (the Audio port's rule).
    _WIDTHS_KEY = "image_web"
    _WIDTH_COLS = ("th", "#0", "n", "res", "imp", "cur", "wri", "fmt", "src", "org", "mark", "keep", "color",
                   "rep")

    def _all_widths(self):
        s = getattr(self.app, "_settings", None) if self.app else None
        widths = (s or {}).get("column_widths")
        if not isinstance(widths, dict):
            widths = dict(self.window.cb.get("initial_column_widths") or {})
        return widths

    def _saved_widths(self):
        try:
            got = self._all_widths().get(self._WIDTHS_KEY) or {}
        except Exception:                                # noqa: BLE001
            got = {}
        if not isinstance(got, dict):
            return {}
        return {k: int(v) for k, v in got.items()
                if k in self._WIDTH_COLS and not isinstance(v, bool)
                and isinstance(v, (int, float)) and v > 0}

    @rpc
    def save_widths(self, widths):
        """The columns the user just dragged, ``{col: px}``.  Like Tk's
        _save_tree_columns only those are added to the saved set; the others
        keep fitting their content."""
        changed = {str(k): int(v) for k, v in (widths or {}).items()
                   if str(k) in self._WIDTH_COLS
                   and not isinstance(v, bool)
                   and isinstance(v, (int, float)) and 20 <= v <= 4000}
        if not changed:
            return False
        tuned = self._saved_widths()
        tuned.update(changed)
        allw = dict(self._all_widths())
        allw[self._WIDTHS_KEY] = tuned
        self.set(widths=tuned)
        cb = self.window.cb.get("on_column_widths_change")
        if cb is not None:
            cb(allw)
        return True

    # ------------------------------------------------------------------
    # PAD-2280: the list while the Extract still runs (live_extract.py).
    # The pictures are all there when the tab opens: none is waited for.
    # ------------------------------------------------------------------
    LIVE_KIND = "images"
    LIVE_SHOWS_WAITING = False

    def _live_path(self):
        return self._assets_dir()

    def _live_scan(self):
        self._scan_image_slots_async()

    def _live_pick(self, rel):
        return self._assignments.get(rel)


TAB = ImagesTab
