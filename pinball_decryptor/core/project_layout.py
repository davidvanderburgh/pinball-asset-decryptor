"""Where a project folder keeps its pictures, videos and sounds, and which game it is of (Compare projects, PAD-2429).

A Stern project has them in ``images/``, ``video/`` and ``audio/`` with lists of where the card keeps
each.  The other makers' projects are the game's own folders as the maker laid them out
(``pictures/``, ``sound packs/``, ``_EDITABLE ASSETS/`` ...), and there the Replace tabs' own scans
say what a slot is.  Everything that compares, merges or packs two projects asks here.

A picture has two names: the one a comparison uses (*rel*) and the one the project's settings use
(*key*).  On Stern they differ by ``images/``; elsewhere both are the file's place in the project.
"""
import json
import os

STERN = "stern"
KINDS = ("image", "video", "audio")
#: two projects whose game is not known have to share this much of the smaller one's files
SHARED_LEAST = 0.20
#: what a maker's Extract leaves in a project that no other maker's has
_MARKS = ((".spooky_meta", "spooky"),)

_HINTS = {}
_LABELS = {}


def _norm(folder):
    return os.path.normcase(os.path.realpath(str(folder)))


def _stamp(folder):
    out = []
    for path in (folder, os.path.join(folder, ".checksums.md5")):
        try:
            out.append(os.stat(path).st_mtime_ns)
        except OSError:
            out.append(0)
    return tuple(out)


def remember(folder, maker):
    """The app knows *folder* is a project of *maker* (its list of projects, the project that is open)."""
    if folder and maker:
        _HINTS[_norm(folder)] = str(maker)


def _makers():
    from . import registry
    if not registry.all_manufacturers():
        registry.load_plugins()
    return registry


def offered(mfr):
    """Whether two projects of *mfr*'s games can be compared: Extract gives files its tabs can replace."""
    caps = getattr(mfr, "capabilities", None)
    return any(getattr(caps, "replace_" + k, False) for k in KINDS + ("text",))


def _pack_manifest(folder):
    from .project_pack import MANIFEST
    try:
        with open(os.path.join(folder, MANIFEST), encoding="utf-8") as f:
            man = json.load(f)
        return man if isinstance(man, dict) else None
    except (OSError, ValueError):
        return None


def _inside(rel):
    """Whether *rel*, out of a pack somebody made, is a place inside the project."""
    return isinstance(rel, str) and not (":" in rel or "\\" in rel or {"", ".", ".."} & set(rel.split("/")))


def _maker_of(folder, man):
    if man is not None:
        return str(man.get("maker") or STERN)
    from . import project_file
    try:
        if project_file.has_anchor(folder):
            return str(project_file.load_anchor(folder)["manufacturer"])
    except (OSError, ValueError, KeyError):
        pass
    if _norm(folder) in _HINTS:
        return _HINTS[_norm(folder)]
    for name, maker in _MARKS:
        if os.path.isfile(os.path.join(folder, name)):
            return maker
    # before PAD kept a project file: only Stern's Extract writes these
    if os.path.isdir(os.path.join(folder, "images")) or os.path.isfile(os.path.join(folder, "video", "manifest.txt")):
        return STERN
    return ""


class Layout:
    """One project folder.  Its lists are read once, when first asked for."""

    def __init__(self, folder, maker=""):
        self.folder = os.path.normpath(str(folder))
        self._man = _pack_manifest(self.folder)
        #: the maker's key, "" when nothing in the folder says
        self.maker = _maker_of(self.folder, self._man) or maker
        # parity: dispatch, a Stern SAM project has decoded animations beside its pictures and no scene lists
        self.sam = self.maker == STERN and (bool(self._man.get("sam")) if self._man is not None else
                                            os.path.isdir(os.path.join(self.folder, "animations")))
        # parity: dispatch, only Stern's Extract writes lists of where the card keeps each file
        self.listed = self.maker == STERN and not self.sam
        self.prefix = "images/" if self.listed else ""
        self._files, self._label = {}, None

    # -- a picture's two names
    def key(self, rel):
        return self.prefix + rel

    def rel(self, key):
        """The name a comparison uses for the settings' *key*, None for a file that is no picture of it."""
        return key[len(self.prefix):] if key.startswith(self.prefix) else None

    def path(self, rel):
        return os.path.join(self.folder, *self.key(rel).split("/"))

    # -- what is in it
    def files(self, kind):
        """Every slot of *kind* (:data:`KINDS`), by its place in the project."""
        if kind not in self._files:
            self._files[kind] = self._scan(kind)
        return self._files[kind]

    def _scan(self, kind):
        if self.pack and not self.listed:                # its files stand alone: it says what each is
            slots = self._man.get("slots")
            got = slots.get(kind) if isinstance(slots, dict) else None
            return [r for r in got if _inside(r)] if isinstance(got, list) else []
        from .audio_slots import scan_audio_slots
        from .image_slots import scan_image_slots
        from .video_slots import scan_video_slots
        scan = {"image": scan_image_slots, "video": scan_video_slots, "audio": scan_audio_slots}[kind]
        roots, exts, keep = None, None, ()
        mfr = _makers().get_manufacturer(self.maker) if self.maker else None
        if self.sam or self.listed:                      # its own hooks answer for the era that is open, not this one
            roots = [os.path.join(self.folder, d) for d in {
                "image": ("images", "animations"), "video": ("video",), "audio": ("audio",)}[kind]]
            roots = [r for r in roots if os.path.isdir(r)]
            if not roots:
                return []
        elif mfr is not None:
            if not getattr(mfr.capabilities, "replace_" + kind, False):
                return []
            roots = getattr(mfr, kind + "_slot_dirs")(self.folder)
            exts = getattr(mfr, kind + "_slot_exts")(self.folder)
            keep = mfr.slot_keep_dirs(self.folder)
            if roots is not None and not any(os.path.isdir(r) for r in roots):
                return []
        got = scan(self.folder, roots=roots, exts=exts, probe=False, keep_dirs=keep)
        return [s.rel_path.replace("\\", "/") for s in got]

    @property
    def pack(self):
        """Whether it is an opened pack, which holds only what differed."""
        return self._man is not None

    def comparable(self):
        """Whether it holds anything a comparison can list."""
        if self._man is not None:
            return True
        if self.listed:
            return any(os.path.isdir(os.path.join(self.folder, d)) for d in ("images", "video", "audio", "text"))
        return any(self.files(k) for k in KINDS) or self.has_text()

    def has_text(self):
        from . import text_manifest
        return bool(text_manifest.load(self.folder))

    # -- which game it is of
    def label(self):
        """The game and version off Stern as the maker's modes name them (``Wonka-v03.03``), ``""`` when not known."""
        if self._label is None:
            if self._man is not None:
                self._label = str(self._man.get("label") or "")
            else:                                        # a side is read anew for every step: look once
                key = (_norm(self.folder), self.maker, _stamp(self.folder))
                if key not in _LABELS:
                    _LABELS[key] = self._find_label()
                self._label = _LABELS[key]
        return self._label

    def _find_label(self):
        if self.listed or self.sam or not self.maker:
            return ""
        from . import staged_modes
        mfr = _makers().get_manufacturer(self.maker)
        mod = staged_modes.module(staged_modes.capability(mfr)) if mfr else None
        if mod is None:
            return ""
        try:
            got = staged_modes.label_for(mod, "", self.folder)
            if not got and hasattr(mod, "label_for_sounds"):
                got = mod.label_for_sounds([os.path.basename(r) for r in self.files("audio")])
        except Exception:                                # noqa: BLE001 - a game PAD does not know
            got = ""
        return str(got or "")

    def title(self):
        """The game without its version, None when not known."""
        if self.maker in (STERN, ""):
            from . import mod_transfer as MT
            from ..plugins.stern.mode_project import title_family
            g = MT._game_folder(self.folder) or (self._man or {}).get("game")
            return title_family(g) if g else None
        return title_of(self.maker, self.label()) or None

    def version(self):
        """The game's version off Stern, ``""`` when its label has none."""
        return self.label().rpartition("-")[2] if "-" in self.label() else ""


def title_of(maker, label):
    """The game a label is of: two versions of one game have the same."""
    if not label:
        return ""
    from . import staged_modes
    mfr = _makers().get_manufacturer(maker)
    mod = staged_modes.module(staged_modes.capability(mfr)) if mfr else None
    try:
        for t in mod.titles():
            if t.get("label") == label and t.get("game"):
                return str(t["game"])
    except Exception:                                    # noqa: BLE001
        pass
    return label.rpartition("-")[0] or label


def maker_name(key):
    mfr = _makers().get_manufacturer(key) if key else None
    return getattr(mfr, "display", "") or getattr(mfr, "name", "") or key


def of_pair(here, there):
    """The layouts of two projects to compare: one that does not say its maker is taken for the other's."""
    a, b = Layout(here), Layout(there)
    if not a.maker and b.maker:
        a = Layout(here, b.maker)
    elif not b.maker and a.maker:
        b = Layout(there, a.maker)
    return a, b


def shared(a, b):
    """How much of the smaller project's files the other has too, by their place (0 to 1)."""
    x, y = ({r for k in KINDS for r in p.files(k)} for p in (a, b))
    least = min(len(x), len(y))
    return len(x & y) / least if least else 0.0
