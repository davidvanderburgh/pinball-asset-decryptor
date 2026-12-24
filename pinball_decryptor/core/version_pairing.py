"""PAD-2364: which file of a new game version is which file of the old one, for every maker but Stern's Spike 2/3.

Those two number every sound and hide pictures inside scene files, so :mod:`core.mod_transfer` pairs them by
content signatures and card manifests. Everywhere else an extract is a plain tree of files whose baseline
(``.checksums.md5``) holds each one's stock md5, and that is enough:

* a file with a **real name** (the game asks for it by that path) is the file of the same path. When its stock
  content changed the edit still goes there and the report says so. Only when the path is gone is its content
  looked for elsewhere (a folder that moved);
* a file whose name is **only a number** (the extractor counted) pairs by its stock content. When the number now
  holds something else, the edit is listed and not applied.

What a maker's extract looks like is its :class:`Layout`, given by ``Manufacturer.version_layout``. The rest of
this module is the same for all of them:

:class:`Pairing`     one old and one new extract: ``pair`` places files, ``place`` answers for one;
:func:`plan`         the plan :func:`core.mod_transfer.apply_transfer` takes, with ``edited`` (files changed in the
                     folder itself) on top of the usual parts;
:func:`detail_lines` what the log says about a plan;
:func:`diff_baked`   the edits of a modded extract, against a stock one of the same version (or of the new one).
"""
import os
import re

from . import checksums, staged_changes, staged_originals, text_manifest

#: ``plan["pairing"]`` of a plan made here
MARK = "files"

#: files that hold many assets, or are the game: an edit inside one is made by the Write, from the staged
#: change. The new version has its own, so one is never carried whole.
_CONTAINER_EXTS = frozenset({
    ".pck", ".assets", ".ress", ".resource", ".bundle", ".unity3d", ".exe", ".dll", ".so", ".elf", ".x86_64",
    ".img", ".bin", ".rom", ".dat", ".iso", ".pkg", ".upd", ".fun", ".zip", ".gz", ".xz", ".tar", ".7z", ".pyc",
    ".pyo", ".pyd", ".bnk", ".cdmd"})
_CONTAINER_NAMES = re.compile(r"^(level\d+|globalgamemanagers.*|unity default resources|game)$", re.IGNORECASE)
_MAGICS = (b"\x7fELF", b"MZ", b"GDPC", b"UnityFS", b"PK\x03\x04", b"\x1f\x8b")


class Layout:
    """How one maker's extract names its files. This one is the plain case: every name comes from the game."""

    def __init__(self, mfr_key="", text_linked=False, numbered="", counted="", made_dirs=()):
        """*mfr_key*: the maker's (:mod:`core.default_settings`). *text_linked*: a line of text is one line for
        the game wherever it is found (``Manufacturer.text_rows_linked``). *numbered*: a pattern of the files
        whose name is only the extractor's count. *counted*: a pattern of the folders whose files have a real
        name behind that count (``0012_jackpot.wav``). *made_dirs*: top folders the Extract fills after it has
        written the baseline."""
        self.mfr_key = mfr_key
        self.text_linked = text_linked
        self.numbered = re.compile(numbered) if numbered else None
        self.counted = re.compile(counted) if counted else None
        self.made_dirs = tuple(made_dirs)

    def root(self, project):
        """The folder of *project* named after the game's version ("" where there is none)."""
        return ""

    def move(self, rel, old, new):
        """*rel* of a project whose :meth:`root` is *old*, as one whose root is *new* writes it."""
        if not old or old == new:
            return rel
        parts = rel.split("/")
        for i, p in enumerate(parts[:2]):
            if p == old:
                parts[i:i + 1] = [new] if new else []
                break
        return "/".join(parts)

    def identity(self, rel):
        """What names the file *rel* from one version to the next: the path itself, the path without the
        number the extractor gave it, or None when that number is all there is."""
        if self.numbered is not None and self.numbered.match(rel):
            return None
        if self.counted is not None and self.counted.match(rel):
            head, _s, name = rel.rpartition("/")
            return "%s/%s" % (head, re.sub(r"^\d+_", "", name))
        return rel

    def made(self, rel):
        """True for a file the Extract makes that its baseline leaves out (not one of the user's own)."""
        return rel == "fl_decrypted.dat" or rel == "text/strings.tsv" or rel.lower().endswith(".img") \
            or rel.split("/", 1)[0] in self.made_dirs

    def rebuilt(self, rel, changed):
        """True for a changed file the Write makes from another one of *changed* (a set of rels)."""
        return False

    def setting_rows(self, project):
        """``(rows, slots)`` of the default settings of the game in *project*, or None when they can't be
        read from a project folder."""
        from . import default_settings
        if not default_settings.supported(self.mfr_key):
            return None
        got = default_settings.read(self.mfr_key, project)
        return got.rows, got.slots


def _ext(rel):
    return os.path.splitext(rel)[1].lower()


def _base(rel):
    return rel.rpartition("/")[2]


def _is_media(rel):
    from .modpack import _kind_of
    return _kind_of(rel) != "other"


def is_container(rel, path):
    """Whether the changed file *rel* (at *path*) is a game program or a file many assets are packed in."""
    if _ext(rel) in _CONTAINER_EXTS or _CONTAINER_NAMES.match(_base(rel)):
        return True
    try:
        with open(path, "rb") as f:
            head = f.read(8)
    except OSError:
        return False
    return head.startswith(_MAGICS)


class Pairing:
    """The files of the extract *src* (the old version) against those of *dst* (the new one)."""

    def __init__(self, src, dst, layout):
        self.src, self.dst, self.layout = src, dst, layout
        self.src_base = checksums.read_baseline_any(src)
        self.dst_base = checksums.read_baseline_any(dst)
        self.src_root, self.dst_root = layout.root(src), layout.root(dst)
        self._walked = {}               # (side, top folder) -> {rel: size}, the files its baseline leaves out
        self._md5 = {}
        self._by_md5 = {}               # side -> {(md5, ext): [rel]}
        self._by_ident = {}             # side -> {identity: [rel]}
        self._by_name = {}              # side -> {file name: [rel]}
        self._one = {}

    # -- the two sides
    def _side(self, side):
        return (self.src, self.src_base) if side == "src" else (self.dst, self.dst_base)

    def to_target(self, rel):
        return self.layout.move(rel, self.src_root, self.dst_root)

    def ident(self, side, rel):
        got = self.layout.identity(self.to_target(rel) if side == "src" else rel)
        return None if got is None else got.casefold()

    def _extra(self, side, rel):
        """The files under *rel*'s top folder that the side's baseline does not list: ``{rel: size}``."""
        top = rel.split("/", 1)[0]
        key = (side, top)
        if key not in self._walked:
            folder, base = self._side(side)
            out = {}
            for d, dirs, files in os.walk(os.path.join(folder, top)):
                dirs.sort()
                for fn in sorted(files):
                    p = os.path.join(d, fn)
                    r = os.path.relpath(p, folder).replace(os.sep, "/")
                    if r not in base and not fn.startswith("."):
                        try:
                            out[r] = os.path.getsize(p)
                        except OSError:
                            pass
            self._walked[key] = out
        return self._walked[key]

    def _index(self, side):
        if side not in self._by_md5:
            by_md5, by_ident, by_name = {}, {}, {}
            for r, md5 in self._side(side)[1].items():
                by_md5.setdefault((md5, _ext(r)), []).append(r)
                by_ident.setdefault(self.ident(side, r), []).append(r)
                by_name.setdefault(_base(r).casefold(), []).append(r)
            self._by_md5[side], self._by_ident[side], self._by_name[side] = by_md5, by_ident, by_name

    def _exists(self, rel):
        from .mod_transfer import _stock_exists
        return _stock_exists(self.dst, rel)

    def stock_md5(self, side, rel):
        """The md5 *rel* had when it was extracted, or None."""
        folder, base = self._side(side)
        if rel in base:
            return base[rel]
        key = (side, rel)
        if key not in self._md5:
            from .mod_transfer import _stock_path
            try:
                self._md5[key] = checksums.md5_file(_stock_path(folder, rel))
            except OSError:
                self._md5[key] = None
        return self._md5[key]

    def _holders(self, side, md5, rel):
        """Every file of *side* whose stock content is *md5*, of *rel*'s type."""
        self._index(side)
        ext = _ext(rel)
        out = list(self._by_md5[side].get((md5, ext), ()))
        if rel not in self.src_base:                    # Extract made it after the baseline: look in the folder
            from .mod_transfer import _stock_path
            try:
                size = os.path.getsize(_stock_path(self.src, rel))
            except OSError:
                return out
            probe = rel if side == "src" else self.to_target(rel)
            out += [r for r, n in self._extra(side, probe).items()
                    if n == size and _ext(r) == ext and self.stock_md5(side, r) == md5]
        return out

    def _named(self, side, ident, rel):
        """Every file of *side* with the identity *ident*."""
        if ident is None:
            return []
        self._index(side)
        out = list(self._by_ident[side].get(ident, ()))
        if not out and rel not in self.src_base:
            probe = rel if side == "src" else self.to_target(rel)
            out = [r for r in self._extra(side, probe) if self.ident(side, r) == ident]
        return out

    def _own_place(self, rel):
        """The new version's file of the same name as *rel*, or None (none, or the name is only a number,
        or several files share it)."""
        ident = self.ident("src", rel)
        here = self._named("dst", ident, rel)
        if len(here) != 1 or not self._exists(here[0]):
            return None
        return here[0] if len(self._named("src", ident, rel)) <= 1 else None

    # -- the answers
    def pair(self, rank):
        """Where each file of *rank* (``{rel: n}``, lower first where the new version has too few places) goes:
        ``{rel: {"how", "tgt_rel", "changed", "reason", "taken_by", "near"}}``, ``how`` being "matched",
        "remapped", "flagged" (the number holds something else now; ``tgt_rel`` is that file) or "dropped"."""
        from .mod_transfer import _natural, _pair_twins
        order = sorted(rank, key=lambda r: (rank[r], _natural(r)))
        out, taken = {}, {}

        def _put(r, t, changed):
            if t in taken:
                out[r] = {"how": "dropped", "taken_by": taken[t],
                          "reason": "%s has its place in the new version" % taken[t]}
                return
            taken[t] = r
            out[r] = {"how": "matched" if t == self.to_target(r) else "remapped", "tgt_rel": t,
                      "changed": bool(changed)}

        md5s = {r: self.stock_md5("src", r) for r in order}
        for r in order:                                 # 1. the same name
            t = self._own_place(r)
            if t is not None:
                _put(r, t, md5s[r] is None or self.stock_md5("dst", t) != md5s[r])

        groups = {}                                     # 2. the same content
        for r in order:
            if r not in out and md5s[r]:
                groups.setdefault((md5s[r], _ext(r)), []).append(r)
        for (md5, _e), srcs in groups.items():
            twins = sorted({r for r in self._holders("src", md5, srcs[0]) if self._own_place(r) is None}
                           | set(srcs), key=_natural)
            # a file that is some other old file by name is not up for grabs
            tgts = sorted((t for t in self._holders("dst", md5, srcs[0])
                           if t not in taken and self._exists(t) and not self._named_in_src(t)), key=_natural)
            if not tgts:
                continue
            pairs = _pair_twins(twins, tgts, rank, (
                (lambda _s: 0, lambda _t: 0, True),     # as many as before: the same order
                (lambda s: self.to_target(s), lambda t: t, False),
                (lambda s: _base(s).casefold(), lambda t: _base(t).casefold(), True)))
            for r in srcs:
                if r in pairs:
                    _put(r, pairs[r], False)
                else:
                    holder = next((taken[t] for t in tgts if t in taken), None)
                    out[r] = {"how": "dropped", "reason": "the new version has fewer copies of it"}
                    if holder:
                        out[r]["taken_by"] = holder
        for r in order:
            if r in out:
                continue
            same, ident = self.to_target(r), self.ident("src", r)
            if ident is not None:                       # 3. the one file of that name, in another folder
                self._index("src")
                self._index("dst")
                name = _base(r).casefold()
                there = self._by_name["dst"].get(name, ())
                if len(there) == 1 and len(self._by_name["src"].get(name, ())) == 1 and self._exists(there[0]) \
                        and there[0] not in taken and "/" in r:
                    _put(r, there[0], True)
                    continue
                out[r] = {"how": "dropped", "reason": "that file is not in the new version"}
            elif self._exists(same):                    # 4. the number is there, with something else in it
                out[r] = {"how": "flagged", "tgt_rel": same,
                          "reason": "%s is something else in the new version" % _base(same)}
            else:
                out[r] = {"how": "dropped", "reason": "the new version has nothing with the same content"}
        return out

    def _named_in_src(self, tgt):
        """Whether the target file *tgt* is, by name, a file the old version had too."""
        ident = self.layout.identity(tgt)
        if ident is None:
            return False
        self._index("src")
        here = self._by_ident["src"].get(ident.casefold(), ())
        return len(here) == 1

    def place(self, rel):
        """The new version's file for *rel* alone, or None."""
        if rel not in self._one:
            got = self.pair({rel: 0})[rel]
            self._one[rel] = got["tgt_rel"] if got["how"] in ("matched", "remapped") else None
        return self._one[rel]

    def media(self, placed=None):
        """``rel -> [new rel]`` for the settings a project keeps per file: *placed* (``{rel: [new rel]}``, the
        transfer's own answers) first."""
        placed = placed or {}

        def to(rel):
            if rel in placed:
                return list(placed[rel])
            t = self.place(rel)
            return [t] if t else []
        return to


# ---------------------------------------------------------------------------------------------------- the plan
def _split(places, saved):
    """``{"matched", "remapped", "flagged", "dropped"}`` of *saved* (``{rel: what}``) by :meth:`Pairing.pair`'s
    *places*, in the shape ``mod_transfer._plan_audio`` gives."""
    out = {"matched": [], "remapped": [], "flagged": [], "dropped": []}
    for rel, repl in (saved or {}).items():
        p = dict(places[rel])
        out[p.pop("how")].append({"src_rel": rel, "repl": repl, "size": None, "near": [], **p})
    return out


def _by_rel(places, saved):
    """The same for pictures and clips, whose entries name the target's file as ``rel``. A number that holds
    something else now counts as dropped: a picture has no "apply anyway"."""
    got = _split(places, saved)
    matched = [{"rel": e["tgt_rel"], "src_rel": e["src_rel"], "repl": e["repl"], "how": "path",
                "content_changed": e["changed"]} for e in got["matched"] + got["remapped"]]
    dropped = [dict({"rel": e["src_rel"], "repl": e["repl"], "reason": e["reason"]},
                    **({"taken_by": e["taken_by"]} if e.get("taken_by") else {}))
               for e in got["dropped"] + got["flagged"]]
    return matched, dropped


def edited_files(project, layout, explained=()):
    """``([rel], [container rel])``: the files of *project* whose bytes are not the ones Extract put there and
    that no staged change in *explained* accounts for. The second list are packed files and game programs changed
    by hand (one the Write itself rewrote has a snapshot, and is left out: it is made again)."""
    from .modpack import _is_packable
    changed = checksums.all_changed(project)
    skip = set(explained)
    out, packed = [], []
    for rel in sorted(changed):
        path = os.path.join(project, *rel.split("/"))
        if rel in skip or layout.made(rel) or not _is_packable(rel) or layout.rebuilt(rel, changed) or not os.path.isfile(path):
            continue
        if is_container(rel, path):
            if not staged_originals.has_snapshot(project, rel):
                packed.append(rel)
            continue
        out.append(rel)
    return out, packed


def _plan_edited(pairing, saved, src_rows, own_rels, files=None):
    """The ``edited`` part of a plan. *files* are ``{rel: path of the edited file}`` of a compare
    (:func:`diff_baked`); without them the old project itself is looked over."""
    src, dst = pairing.src, pairing.dst
    matched, dropped = [], []
    if files is None:
        staged = set(own_rels)
        for k in ("audio", "video", "image", "video_variants"):
            staged.update(saved.get(k) or ())
        staged.update(((saved.get("sound_modes") or {}).get("slots") or ())
                      if isinstance(saved.get("sound_modes"), dict) else ())
        staged.update(text_manifest.split_part(r["path"])[0] for r in src_rows
                      if r["replacement"] and r["replacement"] != r["original"])
        rels, packed = edited_files(src, pairing.layout, staged)
        files = {r: os.path.join(src, *r.split("/")) for r in rels}
        dropped = [{"rel": r, "reason": "it is a game program or a packed file, and the new version has its own"}
                   for r in packed]
    if not files:
        return matched, dropped
    yours = set(checksums.changed_rels(dst, [t for t in map(pairing.place, files) if t in pairing.dst_base],
                                       pairing.dst_base))
    for rel, p in pairing.pair(dict.fromkeys(files, 0)).items():
        path = files[rel]
        if p["how"] in ("dropped", "flagged"):
            dropped.append({"rel": rel, "reason": p["reason"]})
            continue
        t = p["tgt_rel"]
        try:
            md5 = checksums.md5_file(path)
        except OSError:
            dropped.append({"rel": rel, "reason": "the edited file can't be read"})
            continue
        if md5 == pairing.stock_md5("dst", t):
            continue                                    # the new version came with the same change
        if p["changed"] and not _is_media(rel):
            dropped.append({"rel": rel, "reason": "the new version changed this file too"})
            continue
        prior = _edited_by_transfer(dst).get(t)
        if t in yours and prior is None and checksums.md5_file(os.path.join(dst, *t.split("/"))) != md5:
            dropped.append({"rel": rel, "reason": "you already changed this file in the new project"})
            continue
        matched.append({"src_rel": rel, "rel": t, "repl": path, "md5": md5, "content_changed": p["changed"]})
    return matched, dropped


def _edited_by_transfer(project):
    """``{rel: md5}`` of the edited files earlier transfers put in *project* and that still hold them."""
    out = {}
    for rec in (staged_changes.load(project).get("transfers") or {}).values():
        for rel, md5 in ((rec.get("edited") or {}) if isinstance(rec, dict) else {}).items():
            try:
                if checksums.md5_file(os.path.join(project, *rel.split("/"))) == md5:
                    out[rel] = md5
            except OSError:
                continue
    return out


def _plan_text(pairing, src_rows, whole=()):
    """Each edited line goes to the same line of the same file. Where that file is not in the new version, to the
    line in a file the old version did not have. *whole* are files carried as they are, their text with them."""
    src_paths = {pairing.to_target(r["path"]) for r in src_rows}
    here, by_text = {}, {}
    for r in text_manifest.load(pairing.dst):
        here[(r["path"], r["original"])] = r
        by_text.setdefault(r["original"], []).append(r["path"])
    tgt_paths = {p for p, _o in here}
    matched, dropped, seen = [], [], set()
    for r in src_rows:
        rep, orig = r["replacement"], r["original"]
        path = pairing.to_target(r["path"])
        if not rep or rep == orig or text_manifest.split_part(r["path"])[0] in whole or (path, orig) in seen:
            continue
        seen.add((path, orig))
        entry = {"original": orig, "new": rep, "src_path": r["path"]}
        if (path, orig) in here:
            matched.append(dict(entry, path=path, targets=1))
            continue
        there = by_text.get(orig, [])
        if not pairing.layout.text_linked:
            there = [p for p in there if p not in src_paths]
            named = [p for p in there if _base(p).casefold() == _base(path).casefold()]
            there = named or there
        if there and (len(there) == 1 or pairing.layout.text_linked):
            matched += [dict(entry, path=p, targets=1) for p in there]
        else:
            dropped.append(dict(entry, reason=(
                "that line is not in the file any more" if path in tgt_paths else
                "it is in %d other files now" % len(there) if there else
                "its file is not in the new version")))
    return matched, dropped


def _plan_group_tags(pairing, saved):
    tags = saved.get("image_group_tags")
    matched, dropped = [], []
    for key, name in sorted((tags if isinstance(tags, dict) else {}).items()):
        if not name:
            continue
        head, sep, folder = key.rpartition("::")
        new = pairing.to_target(folder)
        ok = folder in ("", ".", "(root)") or os.path.isdir(os.path.join(pairing.dst, *new.split("/")))
        (matched if ok else dropped).append(
            {"key": head + sep + new, "name": name} if ok else
            {"key": key, "name": name, "reason": "that folder is not in the new version"})
    return matched, dropped


def translate_settings(src_rows, dst_rows, vals):
    """*vals* (``{setting: value}`` of a game whose settings are *src_rows*) for one whose settings are
    *dst_rows*: ``(vals, [(name, reason)])``. A setting is the one of the same name, unless that name is the
    setting's number (``AD_12``), where it is the one with the same label. A choice is found again by its
    caption, since its stored value is a place in the list."""
    def _labels(r):
        got = r.get("labels")
        return list(got.items()) if isinstance(got, dict) else list(enumerate(got or ()))

    def _unique(rows):
        seen = {}
        for r in rows:
            seen.setdefault((r.get("group"), r.get("label")), []).append(r)
        return {k: v[0] for k, v in seen.items() if len(v) == 1}
    old, new = {r["name"]: r for r in src_rows}, {r["name"]: r for r in dst_rows}
    numbered = any(re.match(r"^AD_\d+$", n) for n in old)
    old_label, new_label = _unique(src_rows), _unique(dst_rows)
    out, lost = {}, []
    for name, v in vals.items():
        a = old.get(name)
        if a is None:                                   # not one of the old game's own: as it is
            if numbered or name not in new:
                lost.append((name, "the new version has no such setting"))
            else:
                out[name] = v
            continue
        said = a.get("label") or name
        key = (a.get("group"), a.get("label"))
        b = (new_label.get(key) if key in old_label else None) if numbered else new.get(name) or (
            new_label.get(key) if key in old_label else None)
        if b is None:
            lost.append((said, "the new version has no such setting"))
            continue
        if isinstance(v, (list, tuple)):                # a range: the two ends as they are
            out[b["name"]] = v
            continue
        if a.get("kind") == "enum" and _labels(a) and _labels(b):
            caption = dict(_labels(a)).get(v)
            at = [i for i, c in _labels(b) if str(c).casefold() == str(caption).casefold()]
            if not at:
                lost.append((said, "the new version has no choice \"%s\"" % caption))
                continue
            v = at[0]
        elif isinstance(v, int) and b.get("min") is not None and b.get("max") is not None \
                and not min(b["min"], b["default"]) <= v <= max(b["max"], b["default"]):
            lost.append((said, "the new version only takes %s to %s" % (b["min"], b["max"])))
            continue
        out[b["name"]] = v
    return out, lost


def _plan_defaults(pairing, saved, keys, log):
    """``({key: {name: value}}, [{"key", "name", "reason"}])`` of the default settings staged in the old project."""
    vals = {k: dict(saved[k]) for k in keys if isinstance(saved.get(k), dict) and saved[k]}
    if not vals:
        return {}, []
    try:
        a, b = pairing.layout.setting_rows(pairing.src), pairing.layout.setting_rows(pairing.dst)
    except Exception as e:                              # noqa: BLE001 - a maker's reader on a folder it can't read
        log("Settings: the two versions' own lists could not be compared (%s), so the settings go over by name."
            % e, "warning")
        a = b = None
    if not a or not b:
        return vals, []
    out, lost = {}, []
    for key, mine in vals.items():
        if key == "high_scores":
            slots = {s["label"] for s in b[1]}
            kept = {n: v for n, v in mine.items() if not slots or n in slots}
            gone = [(n, "the new version has no such high score") for n in mine if n not in kept]
        else:
            kept, gone = translate_settings(a[0], b[0], mine)
        if kept:
            out[key] = kept
        lost += [{"key": key, "name": n, "reason": why} for n, why in gone]
    return out, lost


def plan(source_dir, target_dir, layout, saved=None, src_text_rows=None, edited=None, log_cb=None):
    """:func:`core.mod_transfer.plan_transfer` for a maker with a *layout*. *edited* are the changed files a
    compare found (``{rel: path}``); without it the old project is looked over for them."""
    from . import mod_transfer as MT, project_carry
    log = log_cb or (lambda *_a, **_k: None)
    if saved is None:
        saved = staged_changes.load(source_dir)
    P = Pairing(source_dir, target_dir, layout)
    if P.src_root != P.dst_root:
        log("Version folder: %s -> %s" % (P.src_root or "(none)", P.dst_root or "(none)"), "info")
    sm = staged_changes.sound_modes_of(saved) or {}
    slots = sm.get("slots") or {}
    loose = MT._loose_sound_settings(saved, sm)
    audio = saved.get("audio") or {}
    places = P.pair({**dict.fromkeys(loose, 1), **dict.fromkeys(slots, 0), **dict.fromkeys(audio, 0)})
    a, m, s = _split(places, audio), _split(places, slots), _split(places, dict.fromkeys(loose))
    videos, variants = saved.get("video") or {}, MT._variant_map(saved.get("video_variants"))
    clips = P.pair(dict.fromkeys([*videos, *variants], 0))
    v_matched, v_dropped = _by_rel(clips, videos)
    vv_matched, vv_dropped = _by_rel(clips, variants)
    images = saved.get("image") or {}
    i_matched, i_dropped = _by_rel(P.pair(dict.fromkeys(images, 0)), images)
    rows = text_manifest.load(source_dir) if src_text_rows is None else src_text_rows
    e_matched, e_dropped = _plan_edited(P, saved, rows, (), edited)
    if edited is not None:
        # a file the compare found changed and that holds text: carried whole, or line by line
        lines = {text_manifest.split_part(r["path"])[0] for r in rows}
        e_dropped = [e for e in e_dropped if e["rel"] not in lines]
    t_matched, t_dropped = _plan_text(P, rows, {e["src_rel"] for e in e_matched})
    g_matched, g_dropped = _plan_group_tags(P, saved)
    defaults, d_dropped = _plan_defaults(P, saved, MT._MERGE_KEYS, log)
    out = {
        "pairing": MARK,
        "audio": a, "video": {"matched": v_matched, "dropped": v_dropped},
        "video_variants": {"matched": vv_matched, "dropped": vv_dropped},
        "image": {"matched": i_matched, "dropped": i_dropped},
        "text": {"matched": t_matched, "dropped": t_dropped},
        "group_tags": {"matched": g_matched, "dropped": g_dropped},
        "own_clips": {"matched": [], "dropped": []},
        "sound_modes": dict(m, names=list(sm.get("names") or []), levels=dict(sm.get("levels") or {}),
                            eqs=dict(sm.get("eqs") or {}), random=list(sm.get("random") or []),
                            mode_random=dict(sm.get("mode_random") or {}),
                            attract=list(sm.get("attract") or []), attract_gap=sm.get("attract_gap") or 0,
                            attract_eqs=dict(sm.get("attract_eqs") or {}), shots=list(sm.get("shots") or [])),
        "sound_settings": {"matched": s["matched"] + s["remapped"]},
        "edited": {"matched": e_matched, "dropped": e_dropped},
        "toggles": {k: saved[k] for k in MT._TOGGLE_KEYS if k in saved},
        "defaults": defaults, "defaults_dropped": d_dropped,
        "sections": project_carry.plan_sections(saved, staged_changes.load(target_dir)),
        "files": project_carry.plan_files(source_dir, target_dir, P)}
    out["totals"] = {
        "transfer": (sum(len(x["matched"]) + len(x.get("remapped") or ()) for x in (
            a, m, out["video"], out["video_variants"], out["image"], out["text"], out["group_tags"], out["edited"]))
            + sum(len(v) for v in defaults.values()) + len(out["sections"]["carried"]) + len(out["files"])),
        "flagged": len(a["flagged"]) + len(m["flagged"]),
        "dropped": sum(len(x["dropped"]) for x in (
            a, m, out["video"], out["video_variants"], out["image"], out["text"], out["group_tags"],
            out["edited"])) + len(d_dropped)}
    return out


def apply_edited(target_dir, plan_, record, prior):
    """Put *plan_*'s edited files into *target_dir*, each one's stock file kept as its snapshot first, and take
    back the ones the *prior* transfer of the same project put there that this one doesn't. ``(n, taken back)``."""
    import shutil
    base = checksums.read_baseline_any(target_dir)
    done = record.setdefault("edited", {})
    for e in (plan_.get("edited") or {}).get("matched") or ():
        rel, dst = e["rel"], os.path.join(target_dir, *e["rel"].split("/"))
        try:
            staged_originals.snapshot(target_dir, rel, base.get(rel))
            shutil.copyfile(e["repl"], dst)
        except OSError:
            continue
        done[rel] = e["md5"]
    back = 0
    for rel, md5 in (prior.get("edited") or {}).items():
        try:
            if rel not in done and checksums.md5_file(os.path.join(target_dir, *rel.split("/"))) == md5:
                back += bool(staged_originals.revert(target_dir, rel))
        except OSError:
            continue
    return len(done), back


# ---------------------------------------------------------------------------------------------------- the log
def detail_lines(plan_, cap):
    """What a plan of :func:`plan` carries under another name, and all it can't carry, by name."""
    from . import project_carry
    from .mod_transfer import _detail_block, _text_snippet
    out = []
    sec = plan_.get("sections") or {}
    if sec.get("carried"):
        out.append(("info", "Transfer: carried as they are: %s." % project_carry.section_words(sec["carried"])))
    if sec.get("kept"):
        out.append(("info", "Transfer: the new project already has its own %s, so those stay as they are there."
                    % project_carry.section_words(sec["kept"])))
    if plan_.get("files"):
        out.append(("info", "Transfer: %d file(s) you added go into the new project." % len(plan_["files"])))

    def _why(e):
        name = e.get("src_rel") or e.get("rel") or e.get("key") or e.get("name")
        if e.get("taken_by"):
            return "%s: another replacement has its place (%s)" % (name, e["taken_by"])
        return "%s: %s" % (name, e["reason"]) if e.get("reason") else name

    def _to(e):
        return "%s  ->  %s" % (e["src_rel"], e.get("tgt_rel") or e["rel"])
    parts = (("audio", "sound replacement(s)"), ("sound_modes", "sound(s) with music mode files"),
             ("video", "video replacement(s)"), ("video_variants", "clip(s) with random clips"),
             ("image", "picture replacement(s)"), ("edited", "file(s) you edited"))
    for key, words in parts:
        p = plan_.get(key) or {}
        placed = [dict(e, tgt_rel=e.get("tgt_rel") or e["rel"])
                  for e in (p.get("matched") or []) + (p.get("remapped") or [])]
        _detail_block(out, "info", "Transfer: %d " + words + " have another place in the new version:",
                      [e for e in placed if e["src_rel"] != e["tgt_rel"]], _to, cap)
        _detail_block(out, "warning", "Transfer: %d " + words + " carried, but the new version changed the "
                      "original too. Check these before you use them:",
                      [e for e in placed if e.get("changed") or e.get("content_changed")],
                      lambda e: e["tgt_rel"], cap)
        _detail_block(out, "error", "Transfer: %d " + words + " NOT carried, because that number is "
                      "something else in the new version:", p.get("flagged"), lambda e: e["src_rel"], cap)
        _detail_block(out, "error", "Transfer: %d " + words + " NOT carried:", p.get("dropped"), _why, cap)
    _detail_block(out, "error", "Transfer: %d text edit(s) NOT carried:", (plan_.get("text") or {}).get("dropped"),
                  lambda e: "%s in %s: %s" % (_text_snippet(e["original"]), e["src_path"], e["reason"]), cap)
    _detail_block(out, "error", "Transfer: %d default setting(s) NOT carried:", plan_.get("defaults_dropped"),
                  _why, cap)
    _detail_block(out, "error", "Transfer: %d renamed picture group(s) NOT carried:",
                  (plan_.get("group_tags") or {}).get("dropped"), _why, cap)
    return out


# ---------------------------------------------------------------------------------------------------- compares
def diff_baked(modded_dir, base_dir, layout, same_version=True, log_cb=None):
    """The edits inside the extract *modded_dir* itself, as ``{"saved", "text_rows", "edited", "notes"}`` for
    :func:`plan`. *base_dir* is the stock extract of the same version; with *same_version* False it is the new
    version's, and what comes back is keyed by its files: media only, for the user to look through, since a
    difference can then be the maker's own."""
    from .mod_transfer import _pair_text_lists
    from .modpack import _is_packable, _kind_of
    log = log_cb or (lambda *_a, **_k: None)
    P = Pairing(modded_dir, base_dir, layout)
    saved = {"audio": {}, "video": {}, "image": {}}
    edited, only_here = {}, 0
    changed = set()
    now = dict(P.src_base)                              # what the modded folder holds, edits made since included
    for rel in checksums.all_changed(modded_dir, quick=True):
        try:
            now[rel] = checksums.md5_file(os.path.join(modded_dir, *rel.split("/")))
        except OSError:
            now.pop(rel, None)
    for rel, md5 in now.items():
        t = P.to_target(rel)
        if t not in P.dst_base:
            only_here += 1
        elif P.dst_base[t] != md5 and _is_packable(rel):
            changed.add(rel)
    packed = []
    for rel in sorted(changed):
        t, path = P.to_target(rel), os.path.join(modded_dir, *rel.split("/"))
        if layout.rebuilt(rel, changed) or (not same_version and layout.identity(rel) is None):
            continue
        kind = _kind_of(rel)
        if kind in saved:
            saved[kind][t] = path
        elif same_version:
            if is_container(rel, path):
                packed.append(rel)
            else:
                edited[t] = path
    rows = []
    # what Extract makes after its baseline (Chicago Gaming's sounds and pictures) is compared file by file
    for top in layout.made_dirs:
        theirs = P._extra("dst", top + "/")
        for rel, size in P._extra("src", top + "/").items():
            t, kind = P.to_target(rel), _kind_of(rel)
            if kind not in saved or t not in theirs or (not same_version and layout.identity(rel) is None):
                continue
            path = os.path.join(modded_dir, *rel.split("/"))
            if theirs[t] != size or checksums.md5_file(path) != P.stock_md5("dst", t):
                saved[kind][t] = path
    if same_version:
        olds, news = {}, {}
        for r in text_manifest.load(base_dir):
            olds.setdefault(r["path"], []).append(r["original"])
        for r in text_manifest.load(modded_dir):
            news.setdefault(P.to_target(r["path"]), []).append(r["replacement"] or r["original"])
        for path, a in olds.items():
            pairs, _left = _pair_text_lists(a, news.get(path) or [])
            rows += [{"path": path, "original": o, "replacement": n} for o, n in pairs if o != n]
    n = {k: len(v) for k, v in saved.items()}
    log("Compared the two folders: %d sound(s), %d video(s), %d picture(s), %d other file(s) and %d line(s) of "
        "text differ." % (n["audio"], n["video"], n["image"], len(edited), len(rows)), "info")
    if packed:
        log("%d packed file(s) or game program(s) differ too. They are not carried, since the new version has its "
            "own: %s%s" % (len(packed), ", ".join(packed[:5]), " ..." if len(packed) > 5 else ""), "warning")
    return {"saved": {k: v for k, v in saved.items() if v}, "text_rows": rows, "edited": edited,
            "notes": {"packed": packed, "only_modded": only_here}}
