"""Partitions tab (Tk: "Partition Explorer", ``MainWindow._build_partition_tab``
and its ``_pex_*`` methods).

Open a maker's disk image, backup or update file without mounting it, pick one
of its partitions, walk the file tree lazily, preview a file in
place (text, or a picture of an image/font with its real size), find a file by
path substring, extract one file / one folder / a partition / every partition,
and (the one WRITE, on images that allow it) replace a file with one of your
own.  Which files open, and how, is the maker's:
``Manufacturer.partition_images`` and ``open_partition_image`` (PAD-2426).

A partition in a backup has to be unpacked before it can be browsed
(``PartitionImage.ready`` / ``prepare``): that runs on a worker with a Cancel.

The tree lives here, not in the page: ``rows`` is the flattened list of the
visible nodes (depth, open state, the Tk columns Size / Type / Changed), and
every expand / filter / reveal rebuilds it.  All reads go through the maker's
``core.partition_image.PartitionImage``; the replace journal is ``core.card_edits``.  Worker threads never touch the store: they
fill a plain dict that a loop timer polls (the Tk tab's after()-poll shape).
"""

import os
import shutil
import tempfile
import threading

from .. import compat
from .base import TabService, rpc
from ...core import pad_temp
from ...core.registry import PartitionImages

#: Tk module constants (gui/main_window.py _PEX_*): the preview's file types
#: and the byte cap for the image/font render read.
IMAGE_EXTS = (".png", ".jpg", ".jpeg", ".gif", ".bmp", ".tga", ".webp")
FONT_EXTS = (".ttf", ".otf")
RENDER_CAP = 12 << 20

SHOW_CHOICES = ("All", "Changed", "Unchanged")

SHOW_TIP = ("Changed = the files you have replaced on this card image with "
            "PAD (it remembers them per image, so they are still marked next "
            "session).\nUnchanged = the rest of the tree with those files "
            "left out.")

INTRO = ("Shows the partitions and files inside the file you open. Preview "
         "pictures, fonts and text, and extract any file, folder or "
         "partition to disk. Browsing never changes the file you opened.\n"
         "A partition in a backup is unpacked to a temporary folder first. "
         "That can take minutes and several GB of free space. The folder is "
         "deleted when you open another file or close the app.\n"
         "Where files can be replaced, right-click one and pick Replace "
         "with. A file of another size needs WSL2 on Windows. Changed marks "
         "the files you replaced here with PAD.")

#: a partition bigger than this is unpacked when it is asked for, not just
#: because the file was opened
AUTO_UNPACK = 2 << 30

BTN_LABELS = {"sel": "Extract Selected", "part": "Extract Whole Partition",
              "all": "Extract All Partitions"}


class _Cancelled(Exception):
    """Extract cancelled: raised inside the worker's progress callbacks so
    the ext4 walk unwinds at its next tick (Tk ``_PexCancelled``)."""


def _clear_leftovers():
    """Delete what a PAD that was killed had unpacked from a backup."""
    try:
        from ...core.clonezilla_image import clear_leftovers
        clear_leftovers()
    except Exception:                            # noqa: BLE001
        pass


def human(n):
    """Tk ``MainWindow._pex_human``: ``0 B`` / ``1.5 KB`` / ``6.0 GB``."""
    size = float(n)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if size < 1024 or unit == "TB":
            return ("%d %s" % (int(size), unit) if unit == "B"
                    else "%.1f %s" % (size, unit))
        size /= 1024.0
    return ""                                   # pragma: no cover


def map_pieces(parts):
    """The partitions as the map draws them (PAD-2556): ``[{"value": the key
    in *parts*, "part": Partition, "size", "kids"}]`` in the order they lie on
    the disk.  *parts* is ``{key: Partition}``.  An extended partition is left
    out when the ones inside it are listed, a partition that is in a file on
    another one goes into that one's *kids*, and disk space nobody uses is a
    piece without a partition (over 1% of the disk)."""
    logical = [p for p in parts.values() if p.index >= 4 and p.host < 0]

    def holds(p):
        return p.kind == "extended" and any(
            p.offset <= q.offset < p.offset + p.size for q in logical)

    def piece(value, p):
        return {"value": value, "part": p, "size": p.size,
                "kids": [piece(v, q) for v, q in parts.items()
                         if q.host == p.index]}

    known = {p.index for p in parts.values()}
    top = [piece(v, p) for v, p in parts.items()
           if p.host not in known and not holds(p) and p.size > 0]
    # a backup knows how large its partitions are, not where they lay
    if len({t["part"].offset for t in top}) < len(top) or not top:
        return top
    top.sort(key=lambda t: t["part"].offset)
    whole = max(t["part"].offset + t["size"] for t in top)
    out, at = [], 0
    for t in top:
        gap = t["part"].offset - at
        if gap > whole / 100:
            out.append({"value": "", "part": None, "size": gap, "kids": []})
        out.append(t)
        at = max(at, t["part"].offset + t["size"])
    return out


def decode_preview(data):
    """Tk ``_pex_decode_preview``: text, or the binary placeholder when more
    than 2% of the first 4 KB are non-printables."""
    sample = data[:4096]
    nonprint = sum(1 for b in sample if b < 9 or 13 < b < 32)
    if sample and nonprint > len(sample) * 0.02:
        return "(binary file — %d bytes; extract it to view)" % len(data)
    return data.decode("utf-8", "replace")


def _have_pil():
    try:
        import PIL  # noqa: F401
        return True
    except Exception:                           # noqa: BLE001
        return False


#: how many blocks the map draws at once, and how many inside each of them
MAP_BLOCKS = 40
MAP_KIDS = 24


class PartitionsTab(TabService):
    ns = "partitions"
    key = "Partition Explorer"
    label = "Partitions"
    group = "Inspect"
    icon = "partitions"
    exports = ("partition_image_var", "partition_part_var",
               "partition_show_var", "partition_search_var",
               "_asset_find_in_partition", "find_in_partition")

    def __init__(self, window):
        super().__init__(window)
        self.partition_image_var = self.var("image")
        self.partition_part_var = self.var("part")
        self.partition_show_var = self.var("show", value="All")
        self.partition_search_var = self.var("search")
        self._card = None               # the open CardImage (browse handle)
        self._image_path = None
        self._part_index = None
        self._part_labels = {}          # label -> Partition (insertion order)
        self._nodes = {}                # path -> node dict
        self._children = {}             # dir path ("" = root) -> [paths]
        self._dirs = set()
        self._populated = set()
        self._open = set()
        self._marks = {}                # on-card path -> "replaced <date>"
        self._sel = None
        self._busy = False
        self._busy_kind = None
        self._cancel = None
        self._search_cache = None       # ((image, part), [paths])
        self._search_state = ("", -1)
        self._preview_seq = 0
        self._preview_dir = None
        self._preview_file = None
        self._props_seq = 0
        self._box = (330, 250)          # the page's preview box, in px
        self._maker = None              # the maker the open image belongs to
        self._forget = False            # drop the image once the worker ends
        self._map_seq = 0               # the sizing the map waits for
        self._map_stop = None           # stops that sizing
        self._map_sizes = None          # CardImage.folder_sizes of the part
        self._map_want = ""             # folder to zoom to once it is measured
        self._map_pick = ""             # to pick in the tree once it landed
        self._map_same = False          # reopened by us: nothing to show off
        self._map_card = 0              # counts the cards the map opened
        threading.Thread(target=_clear_leftovers, daemon=True,
                         name="pad-pex-leftovers").start()
        self.set(intro=INTRO, show_tip=SHOW_TIP, show_choices=list(SHOW_CHOICES),
                 parts=[], rows=[], sel=None, sel_dir=False, status="",
                 preview=None, busy=None, busy_btn=None, cancelling=False,
                 can_find=False, can_part=False, can_all=False, props=None,
                 images=self._images(), read_only="", unpack="",
                 history=[], have_pil=_have_pil(), widths=None, map=None)

    # ------------------------------------------------------------------
    # hooks
    # ------------------------------------------------------------------
    def on_manufacturer(self, mfr):
        key = getattr(mfr, "key", None)
        if self._maker is not None and key != self._maker:
            # the next maker can't read this image, nor should it show it
            if self._busy:
                self._forget = True
                if self._cancel is not None:
                    self._cancel.set()
            else:
                self._forget_image()
        self.set(images=self._images())
        self._push_history()

    def _spec(self):
        return getattr(self.mfr, "partition_images", None) or PartitionImages()

    def _images(self):
        """The maker's words for the page."""
        spec = self._spec()
        return {"field": spec.field, "hint": spec.hint, "sub": spec.sub,
                "noun": spec.noun}

    def _forget_image(self):
        self._forget = False
        shown, self._image_path = self._image_path, None
        self._maker = None
        self._close_card()
        self._part_labels = {}
        self.partition_part_var.set("")
        self.set(parts=[], status="", map=None)
        # a project switch may already have put its own image in the box
        if shown and os.path.normcase(os.path.normpath(
                (self.partition_image_var.get() or "").strip() or ".")) == \
                os.path.normcase(os.path.normpath(shown)):
            self.partition_image_var.set("")

    def _open_card(self, path):
        return self.mfr.open_partition_image(path)

    def _part(self):
        """The partition on screen, or None."""
        return next((p for p in self._part_labels.values()
                     if p.index == self._part_index), None)

    def on_show(self):
        self._push_history()
        self._default_from_extract()
        self._follow_image()

    def _follow_image(self):
        """Open the image the Card Image box names when it is not the one
        on screen: a project switch puts that project's image in the box
        (app.PROJECT_FIELDS), and the tree must not go on showing the last
        project's partitions under it."""
        if self._busy:
            return
        path = (self.partition_image_var.get() or "").strip()
        if not path or not os.path.isfile(path):
            return
        shown = self._image_path or ""
        if shown and os.path.normcase(os.path.normpath(shown)) == \
                os.path.normcase(os.path.normpath(path)):
            return
        self._open_file(quiet=True)

    def on_close(self):
        if self._cancel is not None:
            self._cancel.set()
        self._close_card()
        if self._preview_dir:
            shutil.rmtree(self._preview_dir, ignore_errors=True)
            self._preview_dir = None

    def _push_history(self):
        self.set(history=self.window.path_history("partition_image"))

    # ------------------------------------------------------------------
    # open + partitions
    # ------------------------------------------------------------------
    def _default_from_extract(self):
        """A blank Card Image defaults to the Extract tab's input image and
        opens it (Tk ``_pex_default_from_extract``); never overrides a path
        the user already put here."""
        if self._busy or (self.partition_image_var.get() or "").strip():
            return
        var = getattr(self.window, "extract_input_var", None)
        src = ((var.get() if var is not None else "") or "").strip()
        if (src and src.lower().endswith(tuple(self._spec().extensions))
                and os.path.isfile(src)):
            self.partition_image_var.set(os.path.normpath(src))
            if not self._open_file(quiet=True):
                self.partition_image_var.set("")

    @rpc
    def browse(self):
        spec = self._spec()
        cur = (self.partition_image_var.get() or "").strip()
        path = self.window.ask_open(
            "partition_image", "Select a %s" % spec.noun,
            [(spec.label, " ".join("*" + e for e in spec.extensions)),
             ("All files", "*.*")],
            initialdir=(os.path.dirname(cur) if cur else None))
        if path:
            self.partition_image_var.set(os.path.normpath(path))
            self.open_image()
        return path

    @rpc
    def open_image(self, path=None):
        """Open the image at the current path (or *path*) and fill the
        partition list, selecting the main partition, or the first one it
        can browse."""
        return self._open_file(path)

    def _open_file(self, path=None, quiet=False):
        """*quiet*: nobody asked for this file by name (it came from the
        Extract tab or the project), so what is wrong with it goes on the
        status line, not in a dialog."""
        def _say(box, title, text, short):
            if quiet:
                self.set(status=short)
            else:
                box(title, text)

        if self._busy:
            if self._busy_kind == "prepare":
                compat.messagebox.showinfo(
                    "Unpacking in progress",
                    "A partition is still being unpacked. Cancel it before "
                    "opening another image.")
                return False
            compat.messagebox.showinfo(
                "Extract in progress",
                "An extract is still running — cancel it before opening "
                "another image.")
            return False
        if path is not None:
            self.partition_image_var.set(path)
        path = (self.partition_image_var.get() or "").strip()
        if not path:
            return False
        try:
            from ...core.admin import resolve_mapped_drive
            fixed = resolve_mapped_drive(path)
        except Exception:                        # noqa: BLE001
            fixed = path
        if fixed != path:
            path = fixed
            self.partition_image_var.set(path)
        if not os.path.isfile(path):
            self.log("Could not open %s: file not found." % path, "error")
            _say(compat.messagebox.showerror, "File not found",
                 "No file at:\n\n%s" % path, "No file at %s" % path)
            return False
        self._close_card()
        try:
            card = self._open_card(path)
        except Exception as e:                   # noqa: BLE001
            self.set(map=None)
            self.log("Could not open %s: %s" % (path, e), "error")
            _say(compat.messagebox.showerror,
                 "Not a %s" % self._spec().noun,
                 "Couldn't open this file:\n\n%s\n\n%s" % (path, e), str(e))
            return False
        self._card = card
        self._image_path = path
        self._maker = getattr(self.mfr, "key", None)
        cb = self.window.cb.get("on_partition_image_opened")
        if cb is not None:
            cb(path)
        self._push_history()
        parts = card.partitions()
        self._part_labels = {}
        for p in parts:
            label = "%s — %s (%s)%s" % (
                p.device, p.label, human(p.size),
                "" if p.browsable else " — not browsable")
            self._part_labels[label] = p
        self.set(parts=[{"value": lbl, "label": lbl,
                         "browsable": bool(p.browsable)}
                        for lbl, p in self._part_labels.items()])
        self._map_open()
        # the maker's main partition (the game's), else the first one
        can = [(lbl, p) for lbl, p in self._part_labels.items() if p.browsable]
        first = next((lbl for lbl, p in can if p.main),
                     can[0][0] if can else None)
        self.log("Opened %s — %d partition%s."
                 % (path, len(parts), "" if len(parts) == 1 else "s"), "info")
        if first:
            self.partition_part_var.set(first)
            self._on_partition_select(auto=True)
        else:
            labels = list(self._part_labels)
            self.partition_part_var.set(labels[0] if labels else "")
            self._clear_tree()
            locked = getattr(card, "spike3_locked", "")
            if locked:
                # PAD-1586: a Spike 3 card with no key to unlock it
                self.log("This Spike 3 card's partitions are encrypted: %s."
                         % locked, "warning")
                text = ("This is a Spike 3 card and its partitions are "
                        "encrypted: %s." % locked)
                _say(compat.messagebox.showwarning, "Encrypted card", text,
                     text)
                return True
            text = ("This file has no partitions." if not parts else
                    "None of the partitions in this file can be browsed.")
            self.log(text, "warning")
            _say(compat.messagebox.showwarning, "Nothing to browse", text,
                 text)
        return True

    @rpc
    def select_partition(self, label):
        if self._busy:
            # Mid-extract the buttons are Cancel / waiting: snap back.
            cur = next((lbl for lbl, p in self._part_labels.items()
                        if p.index == self._part_index), None)
            if cur:
                self.partition_part_var.set(cur)
            return False
        self.partition_part_var.set(label)
        zoomed = bool((self.get("map") or {}).get("level"))
        self._on_partition_select()
        if zoomed:
            self._map_zoom_when_sized()
        return True

    @rpc
    def unpack(self):
        """Unpack the picked partition (the button in the empty tree)."""
        if self._busy:
            return False
        self._on_partition_select()
        return True

    def _on_partition_select(self, auto=False):
        """Show the picked partition.  *auto*: the file was just opened and
        this is its first partition, which nobody asked to unpack yet."""
        p = self._part_labels.get(self.partition_part_var.get())
        if p is None or self._card is None:
            return
        self._part_index = None
        self._clear_tree()
        self._map_reset()
        if not p.browsable:
            self.set(status="This partition can't be browsed.",
                     can_all=self._any_browsable())
            return
        self.set(status="")
        if not self._card.ready(p.index):
            if auto and self._card.unpack_size(p.index) > AUTO_UNPACK:
                self._offer_unpack(p)
            else:
                self._run_prepare(p)
            return
        self._show_partition(p)

    def _any_browsable(self):
        return any(q.browsable for q in self._part_labels.values())

    def _offer_unpack(self, p, status=""):
        size = self._card.unpack_size(p.index)
        self.set(unpack="Unpack %s (%s)" % (p.device, human(size)) if size
                 else "Open %s" % p.device,
                 status=status, can_all=self._any_browsable())

    def _run_prepare(self, p):
        """Unpack partition *p* on a worker, then show it."""
        self._busy = True
        self._busy_kind = "prepare"
        self._cancel = cancel = threading.Event()
        card = self._card
        state = {"note": "", "done": False, "error": None}
        text = "Reading %s…" % p.device

        def _progress(done, total):
            state["note"] = ("  %d%%" % (100 * done // total) if total else "")

        def _work():
            try:
                card.prepare(p.index, _progress, cancel.is_set)
            except Exception as e:               # noqa: BLE001
                state["error"] = str(e) or type(e).__name__
            state["done"] = True

        def _tick():
            if not state["done"]:
                self.set(busy={"kind": "prepare",
                               "text": text + state["note"]})
                self.ctx.loop.after(90, _tick)
                return
            self._busy = False
            self._busy_kind = self._cancel = None
            self.set(busy=None, cancelling=False)
            if self._forget:
                self._forget_image()
            elif self._card is not card:
                pass
            elif cancel.is_set() and not card.ready(p.index):
                self._offer_unpack(p, "Canceled.")
            elif state["error"]:
                msg = "Could not read %s: %s" % (p.device, state["error"])
                self.log(msg, "error")
                self._offer_unpack(p, msg)
            else:
                self._show_partition(p)

        self.set(busy={"kind": "prepare", "text": text}, busy_btn=None,
                 cancelling=False)
        self.log("Reading %s of %s…"
                 % (p.device, os.path.basename(self._image_path or "")),
                 "info")
        threading.Thread(target=_work, daemon=True,
                         name="pad-pex-prepare").start()
        _tick()

    def _show_partition(self, p):
        self._part_index = p.index
        self.set(read_only=p.read_only or "")
        self._enable_part_actions()
        self._refresh_marks()
        if self.partition_show_var.get() == "Changed":
            self._fill_changed_only()
        else:
            self._populate_dir("", "/")
        self._publish()
        self._map_measure(p)

    def _enable_part_actions(self):
        self.set(can_part=self._part_index is not None,
                 can_find=self._part_index is not None,
                 can_all=self._any_browsable())

    # ------------------------------------------------------------------
    # the tree
    # ------------------------------------------------------------------
    def _populate_dir(self, parent, path):
        """Load *path*'s children under *parent* ("" = the root).  Honours
        Show: Unchanged by leaving replaced files out as folders load."""
        hide_changed = self.partition_show_var.get() == "Unchanged"
        try:
            entries = self._card.list_dir(self._part_index, path)
        except Exception as e:                   # noqa: BLE001
            self.log("Could not list %s: %s" % (path, e), "error")
            self.set(status="Error: %s" % e)
            return
        kids = []
        for e in entries:
            if e.is_dir:
                self._nodes[e.path] = {"name": e.name, "dir": True,
                                       "size": "", "type": "folder",
                                       "changed": ""}
                self._dirs.add(e.path)
            else:
                mark = self._marks.get(e.path, "")
                if mark and hide_changed:
                    continue
                typ = ("symlink → " + (e.link_target or "?")
                       if e.is_symlink else "file")
                self._nodes[e.path] = {"name": e.name, "dir": False,
                                       "size": human(e.size), "type": typ,
                                       "changed": mark}
            kids.append(e.path)
        self._children[parent] = kids
        self._populated.add(parent)

    def _refresh_marks(self):
        from ...core import card_edits
        marks = {}
        if self._image_path and self._part_index is not None:
            try:
                for p, e in card_edits.replaced(
                        self._image_path, self._part_index).items():
                    when = str(e.get("when") or "")[:10]
                    marks[p] = ("replaced %s" % when) if when else "replaced"
            except Exception:                    # noqa: BLE001
                marks = {}
        self._marks = marks

    def _fill_changed_only(self):
        """Just the files replaced on this image, under their own folders,
        fully expanded, built from the journal (Tk ``_pex_fill_changed_only``)."""
        paths = sorted(self._marks)
        if not paths:
            self.set(status="Nothing replaced on this partition yet — Show: "
                            "Changed lists the files you replace here.")
            return
        made = set()
        missing = 0
        for p in paths:
            names = [n for n in p.strip("/").split("/") if n]
            if not names:
                continue
            fs = ""
            for name in names[:-1]:
                parent, fs = fs, fs + "/" + name
                if fs not in made:
                    self._nodes[fs] = {"name": name, "dir": True, "size": "",
                                       "type": "folder", "changed": ""}
                    self._children.setdefault(parent, []).append(fs)
                    self._children.setdefault(fs, [])
                    made.add(fs)
                    self._dirs.add(fs)
                    self._populated.add(fs)
                    self._open.add(fs)
            try:
                size = human(self._card.file_size(self._part_index, p))
                typ = "file"
            except Exception:                    # noqa: BLE001
                size, typ = "", "not on the card now"
                missing += 1
            self._nodes[p] = {"name": names[-1], "dir": False, "size": size,
                              "type": typ, "changed": self._marks[p]}
            self._children.setdefault(p.rsplit("/", 1)[0], []).append(p)
        self._populated.add("")
        self.set(status="%d file%s replaced on this partition%s."
                        % (len(paths), "" if len(paths) == 1 else "s",
                           " (%d no longer on the card)" % missing
                           if missing else ""))

    def _flatten(self):
        rows = []

        def walk(parent, depth):
            for path in self._children.get(parent, ()):
                n = self._nodes.get(path)
                if n is None:
                    continue
                is_open = n["dir"] and path in self._open
                rows.append({"id": path, "name": n["name"], "depth": depth,
                             "dir": n["dir"], "open": is_open,
                             "size": n["size"], "type": n["type"],
                             "changed": n["changed"]})
                if is_open:
                    walk(path, depth + 1)
        walk("", 0)
        return rows

    def _publish(self):
        self.set(rows=self._flatten())

    def _clear_tree(self):
        self._nodes = {}
        self._children = {}
        self._dirs = set()
        self._populated = set()
        self._open = set()
        self._sel = None
        self._preview_seq += 1              # drop any in-flight render
        self._search_cache = None
        self._search_state = ("", -1)
        self.set(rows=[], sel=None, sel_dir=False, preview=None,
                 read_only="", unpack="",
                 can_part=False, can_find=False, can_all=False)

    @rpc
    def toggle(self, path, open_=None):
        """Expand / collapse a folder row; a folder loads on first open."""
        if path not in self._dirs:
            return False
        want = (path not in self._open) if open_ is None else bool(open_)
        if want:
            if path not in self._populated:
                self._populate_dir(path, path)
            self._open.add(path)
        else:
            self._open.discard(path)
        self._publish()
        return True

    @rpc
    def set_show(self, value):
        if value not in SHOW_CHOICES:
            return False
        self.partition_show_var.set(value)
        self._apply_show()
        return True

    def _apply_show(self):
        """Rebuild the tree for the Show filter (All / Changed / Unchanged).

        Tk refused this while busy because its rebuild re-enabled the extract
        buttons; here the page greys those from ``busy`` itself, and an
        extract runs on its own card handle, so the tree stays a live view
        mid-extract.  A Replace still waits: the image is re-opened (with the
        Show choice) the moment it ends."""
        if self._busy_kind == "replace" or self._card is None:
            return
        part = self._part_index
        if part is None:
            return
        self._refresh_marks()
        self._clear_tree()
        self._part_index = part
        self._enable_part_actions()
        self.set(status="")
        if self.partition_show_var.get() == "Changed":
            self._fill_changed_only()
        else:
            self._populate_dir("", "/")
        self._publish()

    # ------------------------------------------------------------------
    # selection + preview
    # ------------------------------------------------------------------
    @rpc
    def select(self, path, box_w=0, box_h=0):
        if path not in self._nodes:
            return False
        if box_w and box_h:
            self._box = (box_w, box_h)
        else:
            box_w, box_h = self._box
        self._sel = path
        is_dir = path in self._dirs
        self.set(sel=path, sel_dir=is_dir)
        if is_dir:
            self._set_preview("")
            return True
        self._preview_seq += 1
        ext = os.path.splitext(path)[1].lower()
        if self.get("have_pil") and ext in (IMAGE_EXTS + FONT_EXTS):
            self._render_preview(path, ext, self._preview_seq,
                                 box_w, box_h)
            return True
        try:
            data = self._card.preview(self._part_index, path)
        except Exception as e:                   # noqa: BLE001
            self._set_preview("(error: %s)" % e)
            return True
        if data is None:
            self._set_preview(
                "(binary or too large to preview — extract it to view)")
        else:
            self._set_preview(decode_preview(data))
        return True

    def _set_preview(self, text):
        self.set(preview={"kind": "text", "text": text, "caption": ""}
                 if text else None)

    def _render_preview(self, path, ext, seq, box_w, box_h):
        from ...core import image as image_mod
        card, part = self._card, self._part_index
        self._set_preview("(reading %s…)" % os.path.basename(path))
        w = max(80, int(box_w or 330) - 10)
        h = max(80, int(box_h or 250) - 10)
        is_font = ext in FONT_EXTS

        def _work():
            png = caption = err = None
            try:
                data = card.preview(part, path, cap=RENDER_CAP)
            except Exception as e:               # noqa: BLE001
                data = None
                err = "(error: %s)" % e
            if data is None and err is None:
                err = ("(too big to preview here — over %s; extract it to "
                       "view)" % human(RENDER_CAP))
            elif data is not None:
                if is_font:
                    png = image_mod.font_sample_png(data, w, h)
                    caption = "%s · %s" % (ext.lstrip(".").upper(),
                                           human(len(data)))
                    if png is None:
                        err = "(not a font Pillow can read)"
                else:
                    png = image_mod.thumbnail_png_bytes(data, w, h)
                    info = image_mod.detect_image_info_bytes(data, path)
                    if info is not None:
                        caption = "%s · %d × %d · %s" % (
                            info.fmt or ext.lstrip(".").upper(), info.width,
                            info.height, human(len(data)))
                    if png is None:
                        err = "(not an image Pillow can read)"
            try:
                self.ctx.loop.post(self._preview_done, seq, png, caption, err)
            except Exception:                    # noqa: BLE001
                pass

        threading.Thread(target=_work, daemon=True,
                         name="pad-pex-preview").start()

    def _preview_done(self, seq, png, caption, err):
        if seq != self._preview_seq:
            return                              # a later selection won
        if png is None:
            self._set_preview(err or "(nothing to preview)")
            return
        try:
            if not self._preview_dir:
                self._preview_dir = pad_temp.mkdtemp(prefix="pad_pex_")
            out = os.path.join(self._preview_dir, "preview_%d.png" % seq)
            with open(out, "wb") as f:
                f.write(png)
        except OSError:
            self._set_preview("(could not draw this preview)")
            return
        old = self._preview_file
        self._preview_file = out
        if old and old != out:
            try:
                os.remove(old)
            except OSError:
                pass
        self.set(preview={"kind": "image", "src": out,
                          "caption": caption or ""})

    # ------------------------------------------------------------------
    # find
    # ------------------------------------------------------------------
    def _partition_paths(self, part_index):
        """Sorted absolute file paths in *part_index*, walked once per
        image+partition and cached (Find Next and Find in Partition share it)."""
        key = (self._image_path, part_index)
        cache = self._search_cache
        if cache and cache[0] == key:
            return cache[1]
        paths = []
        try:
            reader = self._card.reader(part_index)
            for rel, _ino, _node in reader.iter_regular_files(max_depth=64,
                                                              min_size=0):
                paths.append("/" + rel.strip("/"))
        except Exception:                        # noqa: BLE001
            pass
        paths.sort()
        self._search_cache = (key, paths)
        return paths

    @rpc
    def find_next(self, query=None):
        """Find Next (Tk ``_pex_find_next``).  Works mid-extract, as the Tk
        button did: the walk and the reveal use the browse handle, the
        extract its own."""
        if query is not None:
            self.partition_search_var.set(query)
        if self._card is None or self._part_index is None:
            return False
        raw = (self.partition_search_var.get() or "").strip()
        q = raw.lower()
        if not q:
            return False
        self._unfilter_for_reveal()
        paths = self._partition_paths(self._part_index)
        last_q, last_i = self._search_state
        start = last_i + 1 if last_q == q else 0
        order = list(range(start, len(paths))) + list(range(0, start))
        for i in order:
            if q in paths[i].lower():
                self._search_state = (q, i)
                self._reveal(paths[i])
                self.set(status="")
                return paths[i]
        self._search_state = (q, -1)
        self.set(status="No file path contains “%s”." % raw)
        return False

    def _unfilter_for_reveal(self):
        if self.partition_show_var.get() != "All":
            self.partition_show_var.set("All")
            self._apply_show()

    def _reveal(self, path):
        """Expand the lazy tree down to *path* and select it."""
        names = [p for p in path.strip("/").split("/") if p]
        fs = ""
        for name in names[:-1]:
            fs = fs + "/" + name
            if fs not in self._dirs:
                break
            if fs not in self._populated:
                self._populate_dir(fs, fs)
            self._open.add(fs)
        self._publish()
        if path in self._nodes:
            self.select(path)

    # ------------------------------------------------------------------
    # the map (PAD-2556): the card to scale, then a partition's folders
    # ------------------------------------------------------------------
    def _map_set(self, **kw):
        cur = self.get("map")
        if cur:
            self.set(map=dict(cur, **kw))

    def _map_open(self):
        """The whole card, for the file that was just opened."""
        pieces = map_pieces(self._part_labels)
        whole = sum(t["size"] for t in pieces)

        def show(t, of):
            p = t["part"]
            share = 100.0 * t["size"] / of if of else 0
            d = {"value": t["value"], "size": t["size"],
                 "size_text": human(t["size"]),
                 "share": "%d%%" % round(share) if share >= 1
                 else "less than 1%"}
            if p is None:
                return dict(d, name="Unused space", kind="", why="gap",
                            browsable=False, kids=[])
            return dict(d, name=p.device, kind=p.label,
                        browsable=bool(p.browsable),
                        why="" if p.browsable else "kind",
                        kids=[show(k, p.size) for k in t["kids"]])

        if not self._map_same:
            self._map_card += 1
        level = (self.get("map") or {}).get("level")
        self.set(map={"card": self._map_card, "whole": human(whole),
                      "parts": [show(t, whole) for t in pieces],
                      "level": level if self._map_same else None,
                      "sizing": "", "note": ""}
                 if pieces else None)

    def _map_reset(self):
        """Back to the whole card, with no partition measured.  After a
        replace the same partition stays on the map, to be measured again."""
        level = (self.get("map") or {}).get("level")
        if not (self._map_same and level
                and level["part"] == self.partition_part_var.get()):
            level = None
        self._map_seq += 1
        if self._map_stop is not None:
            self._map_stop.set()
        self._map_stop = self._map_sizes = None
        self._map_want = level["path"] if level else ""
        self._map_pick = ""
        self._map_set(level=level, sizing="", note="")

    def _map_measure(self, p):
        """Add up partition *p*'s folders on a worker.  It reads through a
        handle of its own, as an extract does, so the tree stays quick."""
        if not self.get("map"):
            return
        seq, stop = self._map_seq, threading.Event()
        self._map_stop = stop
        path, opener = self._image_path, self.mfr.open_partition_image
        loop = self.ctx.loop

        def _work():
            sizes, error = None, ""
            try:
                with opener(path) as card:
                    if not card.ready(p.index):
                        card.prepare(p.index, None, stop.is_set)
                    sizes = card.folder_sizes(p.index, stop.is_set)
            except Exception as e:               # noqa: BLE001
                error = str(e) or type(e).__name__
            if not stop.is_set():
                loop.post(self._map_measured, seq, p, sizes, error)

        self._map_set(sizing=p.device)
        threading.Thread(target=_work, daemon=True,
                         name="pad-pex-sizes").start()

    def _map_measured(self, seq, p, sizes, error):
        if seq != self._map_seq:
            return                      # another partition or card by now
        self._map_stop = None
        self._map_sizes = sizes
        self._map_set(sizing="", note="Could not read the folder sizes of "
                      "%s: %s" % (p.device, error) if error else "")
        if error:
            self.log("Could not read the folder sizes of %s: %s"
                     % (p.device, error), "warning")
        want, self._map_want = self._map_want, ""
        if want and sizes:
            self._map_go(want if want in sizes else "/")

    def _map_zoom_when_sized(self):
        """Zoom into the partition on screen, now or when it is measured."""
        if self._map_sizes:
            self._map_go("/")
        elif self._busy_kind == "prepare" or self._map_stop is not None:
            self._map_want = "/"

    def _map_go(self, path):
        d = self._map_sizes[path]
        p = self._part()

        def block(kid):
            name, at, is_dir, size, files = kid
            return {"name": name, "path": at, "dir": is_dir, "size": size,
                    "size_text": human(size), "files": files}

        def inside(at):
            kids = [k for k in self._map_sizes[at]["kids"] if k[3]]
            return [block(k) for k in kids[:MAP_KIDS]]

        kids = [k for k in d["kids"] if k[3]]
        blocks = [block(k) for k in kids[:MAP_BLOCKS]]
        for b in blocks:
            b["kids"] = inside(b["path"]) if b["dir"] else []
        rest = kids[MAP_BLOCKS:]
        crumbs = [{"name": p.device, "path": "/"}]
        at = ""
        for name in [n for n in path.split("/") if n]:
            at += "/" + name
            crumbs.append({"name": name, "path": at})
        self._map_set(level={
            "part": self.partition_part_var.get(), "path": path,
            "crumbs": crumbs, "size_text": human(d["size"]),
            "files": d["files"], "blocks": blocks,
            "more": {"n": len(rest), "size": sum(k[3] for k in rest),
                     "size_text": human(sum(k[3] for k in rest))}
            if rest else None})

    @rpc
    def map_open(self, value):
        """A click on a partition of the map: pick it and zoom into it."""
        p = self._part_labels.get(value)
        if p is None or not p.browsable:
            return False
        if p.index != self._part_index:
            if self._busy:
                return False
            self.select_partition(value)
        self._map_zoom_when_sized()
        return True

    @rpc
    def map_zoom(self, path=""):
        """Show folder *path* on the map ("" = the whole card).  The tree
        follows when the page says the map is there (:meth:`map_landed`), so
        its rows aren't drawn while the map moves.  A file is only picked."""
        self._map_pick = ""
        if not path:
            self._map_want = ""
            self._map_set(level=None)
            return True
        if not self._map_sizes:
            return False
        if path in self._map_sizes:
            self._map_go(path)
            self._map_pick = path if path != "/" else ""
        else:
            self._map_reveal(path)
        return True

    @rpc
    def map_landed(self, path):
        """The map shows *path*: open it in the tree too, once."""
        if not path or path != self._map_pick:
            return False
        self._map_pick = ""
        self._map_reveal(path)
        return True

    def _map_reveal(self, path):
        self._unfilter_for_reveal()
        self._reveal(path)
        if path in self._dirs:
            self.toggle(path, True)

    # ---- Find in Partition Explorer (from a Replace tab) ---------------
    def find_in_partition(self, kind, rel, assets_dir=None):
        """Jump from a Replace-tab row to the file it came from on the card
        (Tk ``_asset_find_in_partition``).  *kind* is "audio" / "video" /
        "image"; *assets_dir* the Replace tab's scanned folder (defaults to
        the window's ``_<kind>_scan_dir`` when a tab provides one)."""
        from ...core import card_paths
        if assets_dir is None:
            attr = {"audio": "_audio_scan_dir", "video": "_video_scan_dir"}\
                .get(kind, "_image_scan_dir")
            try:
                assets_dir = getattr(self.window, attr, "") or ""
            except Exception:                    # noqa: BLE001
                assets_dir = ""
        want_basename = None
        if kind == "video":
            target, note = card_paths.video_card_path(assets_dir, rel)
        elif kind == "image":
            target, note = card_paths.image_card_path(assets_dir, rel)
        else:
            want_basename, note = card_paths.audio_card_hint(rel)
            target = None
            if want_basename is None:
                compat.messagebox.showinfo("Find in Partition Explorer", note)
                return False
        if kind in ("video", "image") and target is None:
            compat.messagebox.showinfo("Find in Partition Explorer", note)
            return False

        self.window.select_tab(self.ns)
        if self._card is None:
            self._default_from_extract()
        if self._card is None:
            compat.messagebox.showinfo(
                "Find in Partition Explorer",
                "Pick the card image these assets were extracted from "
                "(the Card Image box at the top of this tab), then try "
                "again.")
            return False

        order = [p.index for p in self._part_labels.values() if p.browsable]
        if self._part_index in order:
            order.remove(self._part_index)
            order.insert(0, self._part_index)
        hit = hit_part = None
        for idx in order:
            paths = self._partition_paths(idx)
            if target is not None:
                if target in paths:
                    hit, hit_part = target, idx
                    break
            else:
                match = next((p for p in paths
                              if os.path.basename(p) == want_basename), None)
                if match:
                    hit, hit_part = match, idx
                    break
        if hit is None:
            missing = target or want_basename
            self.log("Find in Partition: %s isn't on %s."
                     % (missing, os.path.basename(self._image_path or "")),
                     "warning")
            compat.messagebox.showinfo(
                "Find in Partition Explorer",
                "Couldn't find\n\n%s\n\non %s.\n\nThe open card image may be "
                "a different game or firmware than these assets were "
                "extracted from." % (missing, os.path.basename(
                    self._image_path or "this image")))
            return False
        if hit_part != self._part_index:
            label = next((lbl for lbl, p in self._part_labels.items()
                          if p.index == hit_part), None)
            if label:
                self.partition_part_var.set(label)
                self._on_partition_select()
        self._unfilter_for_reveal()
        self._reveal(hit)
        self.set(status=note or "")
        self.log("Find in Partition: %s → %s%s"
                 % (rel, hit, ("  (%s)" % note) if note else ""), "info")
        return hit

    _asset_find_in_partition = find_in_partition

    # ------------------------------------------------------------------
    # context menu: properties / copy path
    # ------------------------------------------------------------------
    def _replace_history(self, card_path):
        from ...core import card_edits
        out = []
        part = self._part_index
        for e in card_edits.edits_for(self._image_path):
            if e.get("path") != card_path:
                continue
            if (part is not None and e.get("partition") is not None
                    and e.get("partition") != part):
                continue
            old, new = e.get("old_size"), e.get("new_size")
            sizes = ""
            if isinstance(old, int) and isinstance(new, int):
                sizes = " (%s → %s)" % (human(old), human(new))
            out.append({"when": "%s%s" % (e.get("when") or "?", sizes),
                        "source": e.get("source") or ""})
        return out

    @rpc
    def properties(self, path):
        """Properties… (Tk ``_pex_show_properties``): name, kind, size,
        partition, on-card path, mounted path and the replace history.  A
        folder's size is computed on a worker; the box opens when it lands."""
        node = self._nodes.get(path)
        if node is None:
            return False
        shown = self._part()
        dev = shown.device if shown is not None else "?"
        is_dir = path in self._dirs
        kind = "Folder" if is_dir else (node.get("type") or "File")
        name = os.path.basename(path) or path

        def _show(size_line):
            rows = [["Name:", name], ["Kind:", kind]]
            if size_line:
                rows.append(["Size:", size_line])
            rows += [["Partition:", dev], ["Path:", path],
                     ["Mounted at:", "<mount point>%s" % path]]
            self.set(props={"title": "Properties — %s" % name, "rows": rows,
                            "replaced": self._replace_history(path),
                            "path": path})

        if not is_dir:
            _show(node.get("size") or "")
            return True
        card, part = self._card, self._part_index
        self._props_seq += 1
        seq = self._props_seq
        self.set(status="Sizing %s…" % name)

        def _work():
            try:
                n, b = card.dir_stats(part, path)
                line = "%s in %d file%s" % (human(b), n, "" if n == 1 else "s")
            except Exception as e:               # noqa: BLE001
                line = "(unavailable: %s)" % e

            def _done():
                if seq != self._props_seq:
                    return
                self.set(status="")
                _show(line)
            try:
                self.ctx.loop.post(_done)
            except Exception:                    # noqa: BLE001
                pass

        threading.Thread(target=_work, daemon=True,
                         name="pad-pex-sizing").start()
        return True

    @rpc
    def set_widths(self, widths):
        """Column widths the user dragged (every ttk.Treeview header resized
        its column).  Kept for the session, as Tk did for this tree: it
        never saved them under column_widths."""
        clean = {str(k): int(v) for k, v in (widths or {}).items()
                 if k in ("name", "size", "type")
                 and isinstance(v, (int, float)) and 20 <= v <= 4000}
        self.set(widths=clean or None)
        return bool(clean)

    @rpc
    def close_props(self):
        self.set(props=None)
        return True

    @rpc
    def copy_path(self, path):
        root = getattr(self.app, "root", None)
        if root is not None:
            root.clipboard_clear()
            root.clipboard_append(path)
        return path

    # ------------------------------------------------------------------
    # extract
    # ------------------------------------------------------------------
    @rpc
    def extract_selected(self, path=None):
        if self._busy or self._card is None:
            return False
        if path is not None and path in self._nodes:
            self.select(path)
        sel = self._sel
        if not sel:
            return False
        if sel in self._dirs:
            out_dir = self.window.ask_folder(
                "pex_extract",
                "Choose a folder to extract this directory into")
            if out_dir:
                self._run_extract("dir", sel, out_dir, "sel")
                return True
        else:
            out = self.window.ask_save(
                "pex_extract", "Extract file as…",
                initialfile=(os.path.basename(sel) or "file"))
            if out:
                self._run_extract("file", sel, out, "sel")
                return True
        return False

    @rpc
    def extract_partition(self):
        part = self._part()
        if self._busy or part is None:
            return False
        out_dir = self.window.ask_folder(
            "pex_extract", "Choose a folder to extract the whole partition into")
        if out_dir:
            self._run_extract("dir", "/", out_dir, "part",
                              top_name=part.device)
            return True
        return False

    @rpc
    def extract_all(self):
        if self._busy or self._card is None:
            return False
        parts = sorted((p for p in self._part_labels.values() if p.browsable),
                       key=lambda p: p.index)
        if not parts:
            return False
        out_dir = self.window.ask_folder(
            "pex_extract", "Choose a folder to extract all partitions into")
        if out_dir:
            self._run_extract("all", parts, out_dir, "all")
            return True
        return False

    def do_extract(self, kind, path, dest, part=None, image_path=None,
                   tree_prog=None, file_prog=None, chunk_prog=None,
                   top_name=None, unpack_prog=None, cancel=None,
                   opener=None):
        """Synchronous extract over a FRESH card handle (Tk
        ``_pex_do_extract``); runs on the worker, never touches the store."""
        opener = opener or self._open_card
        part = self._part_index if part is None else part
        image_path = image_path or self._image_path
        if kind == "all":
            nf = nb = 0
            for p in path:
                # a handle each, so what one partition was unpacked to is
                # deleted before the next one needs the space
                with opener(image_path) as c:
                    c.prepare(p.index, unpack_prog, cancel)
                    f_, b_ = c.extract_tree(
                        p.index, "/", dest, progress=tree_prog,
                        chunk_progress=chunk_prog, top_name=p.device)
                nf += f_
                nb += b_
            return ("Extracted %d partition%s — %d file%s (%s) to %s." % (
                len(path), "" if len(path) == 1 else "s",
                nf, "" if nf == 1 else "s", human(nb),
                os.path.normpath(dest)))
        with opener(image_path) as c:
            c.prepare(part, unpack_prog, cancel)
            if kind == "file":
                n = c.extract_file(part, path, dest, progress=file_prog)
                return "Extracted %s (%s)." % (os.path.basename(dest),
                                               human(n))
            nf, nb = c.extract_tree(part, path, dest, progress=tree_prog,
                                    chunk_progress=chunk_prog,
                                    top_name=top_name)
            shown = os.path.normpath(
                os.path.join(dest, top_name) if top_name else dest)
            return "Extracted %d file%s (%s) to %s." % (
                nf, "" if nf == 1 else "s", human(nb), shown)

    def _run_extract(self, kind, path, dest, btn, top_name=None):
        """Extract on a worker with a live Cancel (Tk ``_pex_run_extract``)."""
        self._busy = True
        self._busy_kind = "extract"
        cancel = threading.Event()
        self._cancel = cancel
        part = self._part_index
        image_path = self._image_path
        opener = self.mfr.open_partition_image
        shown = self._part()
        state = {"note": "", "done": None}

        def _unpack_prog(done, total):
            state["note"] = ("reading the backup, %d%%" % (100 * done // total)
                             if total else "")

        def _check():
            if cancel.is_set():
                raise _Cancelled()

        def _tree_prog(nf, nb, _rel):
            _check()
            state["note"] = "%d file%s (%s)" % (nf, "" if nf == 1 else "s",
                                               human(nb))

        def _file_prog(written, size):
            _check()
            state["note"] = "%s / %s" % (human(written), human(size))

        def _work():
            try:
                msg = self.do_extract(
                    kind, path, dest, part, image_path,
                    tree_prog=_tree_prog, file_prog=_file_prog,
                    chunk_prog=lambda _w, _s: _check(), top_name=top_name,
                    unpack_prog=_unpack_prog, cancel=cancel.is_set,
                    opener=opener)
            except _Cancelled:
                msg = "Extract canceled — partial files may remain."
            except Exception as e:               # noqa: BLE001
                msg = ("Extract canceled — partial files may remain."
                       if cancel.is_set() else "Extract failed: %s" % e)
            state["done"] = msg

        self.set(busy={"kind": "extract", "text": "Extracting…"},
                 busy_btn=btn, cancelling=False, status="")
        what = ("all %d partitions" % len(path) if kind == "all"
                else top_name if top_name
                else "%s from %s" % (path, shown.device if shown else "?"))
        self.log("Extracting %s to %s…" % (what, os.path.normpath(dest)),
                 "info")
        threading.Thread(target=_work, daemon=True,
                         name="pad-pex-extract").start()
        self._extract_tick(state)

    @rpc
    def cancel_extract(self):
        if self._cancel is not None and self._busy_kind in (
                "extract", "prepare"):
            self._cancel.set()
            self.set(cancelling=True)
            return True
        return False

    def _extract_tick(self, state):
        if state["done"] is not None:
            self._finish(state["done"])
            return
        note = state["note"]
        self.set(busy={"kind": "extract",
                       "text": "Extracting…%s" % (("  " + note) if note
                                                  else "")})
        self.ctx.loop.after(90, self._extract_tick, state)

    def _finish(self, msg):
        self._busy = False
        self._busy_kind = None
        self._cancel = None
        self.set(busy=None, busy_btn=None, cancelling=False, status=msg)
        if self._forget:
            self._forget_image()
        else:
            self._enable_part_actions()
        self.log(msg, "error" if ("failed" in msg.split(":")[0].lower())
                 else "info")

    # ------------------------------------------------------------------
    # replace (the one write)
    # ------------------------------------------------------------------
    @rpc
    def replace(self, path):
        """Right-click → Replace with… (Tk ``_pex_replace_selected``)."""
        if self._busy or self._card is None or path in self._dirs:
            return False
        part = self._part()
        if part is not None and part.read_only:
            # the page offers no Replace here and shows this reason
            compat.messagebox.showinfo("Files can't be replaced",
                                       part.read_only)
            return False
        keeps_record = getattr(self._card, "KEEPS_RECORD", False)
        try:
            cur_size = self._card.file_size(self._part_index, path)
        except Exception:                        # noqa: BLE001
            cur_size = None
        src = self.window.ask_open(
            "pex_replace", "Replace %s" % (os.path.basename(path) or path))
        if not src:
            return False
        try:
            new_size = os.path.getsize(src)
        except OSError:
            new_size = None
        if cur_size is None or new_size is None or new_size == cur_size:
            note = ""
        else:
            note = ("This file is a different size (%s → %s), so it is %s in "
                    "the image. That goes through Linux (WSL2 on Windows)."
                    % (human(cur_size), human(new_size),
                       "grown" if new_size > cur_size else "shrunk"))
        if keeps_record:
            note = (note + " The file's validation record is refreshed "
                    "automatically.").strip()
        if not compat.messagebox.askyesno(
                "Replace in this image",
                "This WRITES to the image:\n\n  %s\n\nreplacing\n\n"
                "  %s  (%s)\n\nwith\n\n  %s\n\n%s  Keep a backup of the image "
                "if it's precious.\n\nReplace it?"
                % (os.path.normpath(self.partition_image_var.get() or ""),
                   path,
                   human(cur_size) if cur_size is not None else "size unknown",
                   os.path.normpath(src), note),
                icon="warning"):
            return False
        self._run_replace(path, src, cur_size)
        return True

    def _run_replace(self, path, src, cur_size=None):
        """Worker-thread replace; no Cancel (Tk ``_pex_run_replace``)."""
        self._busy = True
        self._busy_kind = "replace"
        part = self._part_index
        image_path = self._image_path
        state = {"done": None, "log": []}
        self.set(busy={"kind": "replace", "text": "Replacing…"},
                 busy_btn=None, status="")
        shown = self._part()
        opener = self.mfr.open_partition_image
        self.log("Replacing %s on %s…"
                 % (path, shown.device if shown else "?"), "info")

        def _work():
            try:
                with opener(image_path) as c:
                    keeps = getattr(c, "KEEPS_RECORD", False)
                    n, refreshed = c.replace_file(
                        part, path, src, allow_resize=True,
                        log=lambda m, lvl="info": state["log"].append(
                            (m, lvl)))
                state["n"] = n
                resized = ""
                if cur_size is not None and n != cur_size:
                    resized = (" — %s in the image from %s"
                               % ("grown" if n > cur_size else "shrunk",
                                  human(cur_size)))
                state["done"] = "Replaced %s (%s)%s%s." % (
                    path, human(n), resized,
                    "" if not keeps
                    else ", validation record refreshed" if refreshed
                    else "; not in the validation manifest — no record to "
                         "refresh")
            except Exception as e:               # noqa: BLE001
                state["done"] = "Replace failed: %s" % e

        def _tick():
            if state["done"] is None:
                self.ctx.loop.after(90, _tick)
                return
            msg = state["done"]
            for line, lvl in state["log"]:
                self.log(line, lvl)
            self._finish(msg)
            if not msg.startswith("Replace failed"):
                from ...core import card_edits
                card_edits.record_replace(image_path, part, path, cur_size,
                                          state.get("n"), src)
                self._report_extract_impact(image_path, path)
                self._map_same = True
                self.open_image()
                self._map_same = False
                self.set(status=msg)

        threading.Thread(target=_work, daemon=True,
                         name="pad-pex-replace").start()
        _tick()

    def _report_extract_impact(self, image_path, card_path):
        """Say in the log whether a finished Replace makes the open extract
        stale (Tk ``_pex_report_extract_impact``)."""
        from ...core import card_paths, extract_source
        var = getattr(self.window, "write_assets_var", None)
        assets = ((var.get() if var is not None else "") or "").strip()
        if not assets:
            return
        rec = extract_source.read_extract_source(assets) or {}
        recorded = rec.get("input_path") or ""
        if (not recorded or os.path.normcase(os.path.abspath(recorded))
                != os.path.normcase(os.path.abspath(image_path))):
            return
        if not self._spec().find:
            # card_paths knows Stern's layouts only
            self.log("%s was extracted from this image. Run Extract again if "
                     "you want the Replace tabs to show the new file."
                     % os.path.basename(assets), "info")
        elif card_paths.is_extract_source(assets, card_path):
            self.log("This image is where %s was extracted from, and %s is "
                     "one of the files those assets came from — re-run "
                     "Extract so the Replace tabs match the card."
                     % (os.path.basename(assets), card_path), "warning")
        else:
            self.log("This image is where %s was extracted from, but %s is "
                     "not one of the files those assets came from — no "
                     "re-Extract needed."
                     % (os.path.basename(assets), card_path), "info")

    # ------------------------------------------------------------------
    # lifecycle
    # ------------------------------------------------------------------
    def _close_card(self):
        if self._card is not None:
            try:
                self._card.close()
            except Exception:                    # noqa: BLE001
                pass
        self._card = None
        self._part_index = None
        self._clear_tree()
        self._map_reset()


TAB = PartitionsTab
