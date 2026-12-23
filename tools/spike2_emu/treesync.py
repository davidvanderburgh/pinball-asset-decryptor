#!/usr/bin/env python3
"""treesync - what is on a multi-boot card's games trees, and how to change ONLY what changed.

Item 93.  mkmulticard.py builds a multi-boot card by copying whole partitions; a one-file
change used to mean a rebuild.  This module is the record and the engine behind
`mkmulticard.py update`:

  * a MANIFEST of a games tree - every file's sha256, size, mode, owner and mtime, every
    symlink's target, every directory's mode - computed by hashing the tree through the
    pure-Python ext4 reader (1 MiB reads along each file's extents, holes and unwritten
    extents as zeros, exactly what a mounted filesystem serves).  Metadata is never taken
    for identity: two cards were found with files identical in path, size and mtime and
    different in content (an in-place edit that left the inode alone);
  * a host-side CACHE of source manifests keyed by the card file's size + mtime + the
    partition's UUID, so a source that did not change is never hashed twice (and a source
    that changed while it was being hashed is thrown away, not cached);
  * the card's record, trees.json (kept on p2 beside build.json by mkmulticard): the
    manifest of every tree on the card, the stamp of the source it came from, which
    partitions have been written in place, and a DIRTY flag while an update runs;
  * the DIFF between the recorded tree and a source's, the ROOM an update needs (counting
    the moment a replacement's temporary file coexists with the file it replaces), and
    the executor that applies it through a FsOps - the mounted partition for real, an
    in-memory filesystem in the tests - with every write tmp + rename, removals of whole
    trees first, file removals last, and every step idempotent so a re-run converges.

Nothing here mounts, needs root, or knows a partition table: mkmulticard.py owns the
loop mount, the p2 record and the CLI.  Everything here runs on Windows in the tests.
"""
import collections
import errno
import hashlib
import io
import json
import os
import re
import sys
import tempfile
import time

TREES_NAME = "trees.json"            # the card's record, on p2 beside build.json
TREES_FORMAT = 1
TREES_FORMAT_DELTAS = 2              # written only when a tree stores a delta (item 107): older tools refuse it
CACHE_DIRNAME = "pinball_spike2_multiboot"
CACHE_ENV = "MULTIBOOT_CACHE"
HASH_CHUNK = 1 << 20                  # 1 MiB reads: fast on DrvFs, 8 MiB reads are not
ROOM_MARGIN = 64 << 20                # what an update keeps free after itself
TMP_MARK = ".tmp."                    # a file being written: <name>.tmp.<pid>
SKIP_ROOT = ("lost+found",)
BLOBS_DIR = ".blobs"                  # the compact layout's store (item 95): one inode per unique file
STORE_SKIP = (BLOBS_DIR, ".multiboot", "lost+found")
TREE_SKIP = (".multiboot",)           # in EVERY store tree: where the tree's own delta index lives (item 107)
DELTA_SUFFIX = ".delta"               # a delta blob's name: <blob_key>.delta (item 107)
DELTA_INDEX = ".multiboot/deltas"     # a tree's own list of its delta files, what the card reads at boot
DELTA_MIN_SIZE = 1 << 20              # files smaller than this are never deltas: the header would cost more


class TreesError(Exception):
    """A manifest, cache or executor refusal, with the reason in words."""


def _materialize():
    """codeselect/materialize.py - the delta FORMAT lives there (it is the file that ships
    to the card and rebuilds the deltas at boot, in the card python's own subset), and
    this module reads and writes the format through it so it is defined once."""
    d = os.path.join(os.path.dirname(os.path.abspath(__file__)), "codeselect")
    if d not in sys.path:
        sys.path.insert(0, d)
    import materialize
    return materialize


# ============================================================================ the model
FileRec = collections.namedtuple("FileRec", "sha256 size mode uid gid mtime")
LinkRec = collections.namedtuple("LinkRec", "target uid gid")
DirRec = collections.namedtuple("DirRec", "mode uid gid")


def _perm(mode):
    """The permission bits alone (the section says the type)."""
    return int(mode) & 0o7777


class TreeManifest:
    """One games tree: {rel: FileRec}, {rel: LinkRec}, {rel: DirRec}, rel relative to the tree's
    root with no leading slash.  `inodes` (rel -> inode number, files only) is transient - a
    reader's handle back to the bytes, never written to JSON."""

    def __init__(self, files=None, symlinks=None, dirs=None):
        self.files = dict(files or {})
        self.symlinks = dict(symlinks or {})
        self.dirs = dict(dirs or {})
        self.inodes = {}

    def bytes(self):
        return sum(r.size for r in self.files.values())

    def count(self):
        return len(self.files) + len(self.symlinks) + len(self.dirs)

    def __eq__(self, other):
        return (isinstance(other, TreeManifest) and self.files == other.files
                and self.symlinks == other.symlinks and self.dirs == other.dirs)

    def to_dict(self):
        return {
            "files": {k: {"sha256": r.sha256, "size": r.size, "mode": "%04o" % r.mode, "uid": r.uid,
                          "gid": r.gid, "mtime": r.mtime} for k, r in sorted(self.files.items())},
            "symlinks": {k: {"target": r.target, "uid": r.uid, "gid": r.gid} for k, r in sorted(self.symlinks.items())},
            "dirs": {k: {"mode": "%04o" % r.mode, "uid": r.uid, "gid": r.gid} for k, r in sorted(self.dirs.items())},
        }

    @classmethod
    def from_dict(cls, d):
        try:
            files = {k: FileRec(v["sha256"], int(v["size"]), int(v["mode"], 8), int(v["uid"]), int(v["gid"]),
                                int(v["mtime"])) for k, v in d.get("files", {}).items()}
            links = {k: LinkRec(v["target"], int(v["uid"]), int(v["gid"])) for k, v in d.get("symlinks", {}).items()}
            dirs = {k: DirRec(int(v["mode"], 8), int(v["uid"]), int(v["gid"])) for k, v in d.get("dirs", {}).items()}
        except (KeyError, TypeError, ValueError, AttributeError) as e:
            raise TreesError("a tree manifest is malformed: %s" % e)
        return cls(files, links, dirs)


class SourceManifest:
    """A TreeManifest plus where it came from: the card file's stamp, the partition's UUID,
    the subtree it describes ('' = the partition root), when it was hashed."""

    def __init__(self, tree, stamp, uuid, sub="", hashed=None, used_bytes=None):
        self.tree, self.stamp, self.uuid, self.sub = tree, dict(stamp), uuid, sub
        self.hashed = hashed or time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        self.used_bytes = used_bytes

    def to_dict(self):
        d = {"format": TREES_FORMAT, "stamp": self.stamp, "uuid": self.uuid, "sub": self.sub,
             "hashed": self.hashed, "used_bytes": self.used_bytes}
        d.update(self.tree.to_dict())
        return d

    @classmethod
    def from_dict(cls, d):
        if d.get("format") != TREES_FORMAT:
            raise TreesError("cached manifest format %r is not %d" % (d.get("format"), TREES_FORMAT))
        return cls(TreeManifest.from_dict(d), d["stamp"], d["uuid"], d.get("sub", ""), d.get("hashed"),
                   d.get("used_bytes"))


class ImageTrees:
    """One image as the card records it.  `deltas` (item 107): {rel: {"base": base blob
    key, "delta": delta blob name, "size": n, "bytes": payload bytes, "ranges": n}} for the
    files this tree stores as a DELTA of another tree's blob - on the card the tree's own
    file at `rel` is a hardlink to the BASE blob, so its content hashes to the base's
    sha256, not the recorded one; the record keeps the SOURCE's digest and this field is
    how verify knows why they differ (tree_as_on_card in mkmulticard)."""

    def __init__(self, index, device, sub, tree, stamp=None, uuid=None, bypass=None, deltas=None):
        self.index, self.device, self.sub, self.tree = index, device, sub, tree
        self.stamp = dict(stamp) if stamp else None
        self.uuid = uuid
        self.bypass = dict(bypass) if bypass else None       # {"game": sha, "sidx": sha} after a bypass
        self.deltas = {k: dict(v) for k, v in deltas.items()} if deltas else None

    def to_dict(self):
        d = {"index": self.index, "device": self.device, "tree": self.sub, "source": self.stamp,
             "uuid": self.uuid, "bytes": self.tree.bytes(), "bypass": self.bypass}
        if self.deltas:
            d["deltas"] = {k: self.deltas[k] for k in sorted(self.deltas)}
        d.update(self.tree.to_dict())
        return d

    @classmethod
    def from_dict(cls, d):
        try:
            deltas = d.get("deltas") or None
            if deltas is not None:
                deltas = {str(k): {"base": str(v["base"]), "delta": str(v["delta"]), "size": int(v["size"]),
                                   "bytes": int(v.get("bytes", 0)), "ranges": int(v.get("ranges", 0))}
                          for k, v in deltas.items()}
            return cls(int(d["index"]), d["device"], d.get("tree", ""), TreeManifest.from_dict(d),
                       d.get("source"), d.get("uuid"), d.get("bypass"), deltas)
        except (KeyError, TypeError, ValueError, AttributeError) as e:
            raise TreesError("trees.json image entry is malformed: %s" % e)

    def base_sha(self, rel):
        """The sha256 the card's own file at `rel` hashes to: the base blob's for a delta'd
        file, the recorded one otherwise."""
        if self.deltas and rel in self.deltas:
            return self.deltas[rel]["base"].split(".")[0]
        r = self.tree.files.get(rel)
        return r.sha256 if r else None

    def delta_names(self):
        return {v["delta"] for v in (self.deltas or {}).values()}


class CardTrees:
    """trees.json: every tree on the card, the primary's identity, what was synced, what is dirty."""

    def __init__(self, images, primary=None, synced=(), dirty=(), layout=None, tool="mkmulticard",
                 version=None, written=None):
        self.images = list(images)
        self.primary = dict(primary or {})       # {"p1_md5": ..., "p2_tree": ...}
        self.synced = sorted(set(int(n) for n in synced))
        self.dirty = sorted(set(int(n) for n in dirty))
        self.layout = layout
        self.tool, self.version = tool, version
        self.written = written or time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())

    def image(self, index):
        for im in self.images:
            if im.index == index:
                return im
        return None

    def has_deltas(self):
        return any(im.deltas for im in self.images)

    def delta_names(self):
        """Every delta blob some tree of this record names - what gc_blobs must keep."""
        out = set()
        for im in self.images:
            out |= im.delta_names()
        return out

    def to_json(self):
        # FORMAT 2 ONLY WHEN A DELTA EXISTS (item 107).  A tool from before deltas reading a
        # delta'd card would fail verify on every delta'd file (their content is the base's)
        # and, worse, its update's gc_blobs would REMOVE every delta blob - nothing links
        # them - and every variant would silently play the base's songs.  The format number
        # is what makes such a tool refuse the card out loud instead; a card without a delta
        # keeps format 1 so nothing older is refused for no reason.
        fmt = TREES_FORMAT_DELTAS if self.has_deltas() else TREES_FORMAT
        d = {"format": fmt, "tool": self.tool, "version": self.version, "written": self.written,
             "layout": self.layout, "primary": self.primary, "synced": self.synced, "dirty": self.dirty,
             "images": [im.to_dict() for im in sorted(self.images, key=lambda i: i.index)]}
        return json.dumps(d, sort_keys=True, separators=(",", ":")).encode("utf-8")

    @classmethod
    def from_json(cls, raw):
        try:
            d = json.loads(raw.decode("utf-8") if isinstance(raw, (bytes, bytearray)) else raw)
        except ValueError as e:
            raise TreesError("trees.json is not JSON: %s" % e)
        if not isinstance(d, dict) or d.get("format") not in (TREES_FORMAT, TREES_FORMAT_DELTAS):
            raise TreesError("trees.json format %r is not %d (a newer tool wrote it?)"
                             % (d.get("format") if isinstance(d, dict) else None, TREES_FORMAT_DELTAS))
        return cls([ImageTrees.from_dict(i) for i in d.get("images", [])], d.get("primary"), d.get("synced", ()),
                   d.get("dirty", ()), d.get("layout"), d.get("tool", "mkmulticard"), d.get("version"),
                   d.get("written"))


# ============================================================================ the blob store
def blob_key(rec):
    """The name of a file's blob in the compact layout's store: its content AND its mode,
    uid and gid - the whole identity a hardlink shares - so the name says everything a
    verify needs and two files alike in bytes but not in mode are two blobs.  mtime is
    not part of it: the blob keeps the first writer's."""
    return "%s.%04o.%d.%d" % (rec.sha256, rec.mode & 0o7777, rec.uid, rec.gid)


_BLOB_RE = re.compile(r"^([0-9a-f]{64})\.([0-7]{4})\.(\d+)\.(\d+)$")


def parse_blob_key(name):
    """-> (sha256, mode, uid, gid) or None for a name that is not a blob's."""
    m = _BLOB_RE.match(name)
    if not m:
        return None
    return m.group(1), int(m.group(2), 8), int(m.group(3)), int(m.group(4))


def delta_name(rec):
    """The name of a file's DELTA blob (item 107): its full blob key plus the suffix, so the
    name still says what the file hashes to and how it is owned."""
    return blob_key(rec) + DELTA_SUFFIX


def parse_delta_name(name):
    """-> (sha256, mode, uid, gid) of the FILE a delta blob rebuilds, or None."""
    if not name.endswith(DELTA_SUFFIX):
        return None
    return parse_blob_key(name[:-len(DELTA_SUFFIX)])


def dedup_costs(manifests, deltas=None):
    """What each image costs in a store, in order: the bytes of blobs FIRST needed by that
    image among the images before it (a file repeated inside one tree counts once too) ->
    (unique bytes per image, shared bytes = sum of tree bytes - sum of unique).
    A file stored as a DELTA (item 107) costs its delta's bytes the first time that delta
    is needed and nothing after; the base it rides on is some earlier image's blob and is
    costed there.  `deltas` is a list parallel to `manifests` of {rel: {"bytes": n, ...}}
    (a plan's, before any record exists); an ImageTrees' own `.deltas` is used when the
    list is not given."""
    seen = set()
    unique = []
    total = 0
    for i, man in enumerate(manifests):
        tree = man.tree if hasattr(man, "tree") else man
        mine_deltas = (deltas[i] if deltas is not None and i < len(deltas) else getattr(man, "deltas", None)) or {}
        mine = 0
        for rel, rec in tree.files.items():
            total += rec.size
            if rel in mine_deltas:
                k = delta_name(rec)
                if k not in seen:
                    seen.add(k)
                    mine += int(mine_deltas[rel].get("bytes", 0))
                continue
            k = blob_key(rec)
            if k not in seen:
                seen.add(k)
                mine += rec.size
        unique.append(mine)
    return unique, total - sum(unique)


# ============================================================================ hashing a tree
class _NoProgress:
    def add(self, n):
        pass


def hash_inode(reader, node, progress=None):
    """sha256 of a regular file's content as a mount would serve it (holes, unwritten
    extents as zeros), read in 1 MiB pieces; `progress.add(n)` per piece."""
    h = hashlib.sha256()
    p = progress or _NoProgress()
    for _off, data in reader.read_file_chunks(node, chunk=HASH_CHUNK):
        h.update(data)
        p.add(len(data))
    return h.hexdigest()


def _used_copy():
    """The app's core/used_copy.py, or None where the app's package is not beside this file."""
    try:
        from pinball_decryptor.core import used_copy
    except ImportError:
        root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        if root not in sys.path:
            sys.path.insert(0, root)
        try:
            from pinball_decryptor.core import used_copy
        except ImportError:
            return None
    return used_copy


def hash_inodes(reader, nodes, progress=None):
    """{inode number: sha256} of `nodes` {inode number: inode}: hash_inode's answers, read in
    the order the files lie on the disk (PAD-2329: file by file is 74 MB/s off a spinning disk
    that gives 118 in order)."""
    uc = _used_copy()
    if uc is None or not hasattr(reader, "_runs_flagged"):
        return {ino: hash_inode(reader, node, progress) for ino, node in nodes.items()}
    return uc.hash_files(reader, [uc.file_map(reader, ino, node) for ino, node in nodes.items()],
                         moved=progress.add if progress else None)


def hash_tree(reader, root_ino=2, progress=None, skip=SKIP_ROOT, hashes=None):
    """Walk + hash the tree under `root_ino` -> TreeManifest (inodes kept for the files).
    A special file (device, fifo, socket) is refused by name: a games tree has none, and a
    manifest that skipped one would lie.  `hashes` {inode number: sha256} are content hashes
    the caller has already taken (a copy of the partition takes them as it goes)."""
    man = TreeManifest()
    entries = list(reader.iter_tree(root_ino, skip=skip))
    if hashes is None:
        hashes = hash_inodes(reader, {ino: node for _r, kind, ino, node in entries if kind == "file"}, progress)
    for rel, kind, ino, node in entries:
        if kind == "file":
            man.files[rel] = FileRec(hashes[ino], node["size"], _perm(node["mode"]),
                                     node["uid"], node["gid"], node["mtime"])
            man.inodes[rel] = ino
        elif kind == "symlink":
            man.symlinks[rel] = LinkRec(reader.read_symlink(node), node["uid"], node["gid"])
        elif kind == "dir":
            man.dirs[rel] = DirRec(_perm(node["mode"]), node["uid"], node["gid"])
        else:
            raise TreesError("%s is a special file (mode %o); a games tree holds none and this record cannot hold one"
                             % (rel, node["mode"]))
    return man


def tree_bytes_budget(reader, root_ino=2, skip=SKIP_ROOT):
    """Sum of the regular files' sizes under `root_ino` - the meter's budget before a hash
    (a walk of the inodes only, no content read)."""
    return sum(node["size"] for _rel, kind, _ino, node in reader.iter_tree(root_ino, skip=skip) if kind == "file")


# ============================================================================ the host cache
def _editsource():
    """editsource.py beside this file (PAD-241's base card + edits folder source)."""
    here = os.path.dirname(os.path.abspath(__file__))
    if here not in sys.path:
        sys.path.insert(0, here)
    import editsource
    return editsource


def source_stamp(path):
    """{path, size, mtime_ns}: the identity of a card FILE for the cache (size + mtime, as
    cardmount.sh's cache key; the path is recorded for the reader, never compared).  A base
    card + edits folder (PAD-241) is the base's stamp plus an "edits" token that moves with
    the set, so neither the base alone nor the same base with other edits is ever taken for it."""
    es = _editsource().load(path)
    if es is not None:
        st = os.stat(es.base)
        return {"path": path, "size": st.st_size, "mtime_ns": st.st_mtime_ns, "edits": es.stamp_token()}
    st = os.stat(path)
    return {"path": os.path.abspath(path), "size": st.st_size, "mtime_ns": st.st_mtime_ns}


def stamps_equal(a, b):
    return bool(a) and bool(b) and a.get("size") == b.get("size") and a.get("mtime_ns") == b.get("mtime_ns")         and a.get("edits") == b.get("edits")


def stamp_key(stamp, uuid, sub=""):
    k = "%d-%d-%s" % (int(stamp["size"]), int(stamp["mtime_ns"]), (uuid or "")[:16])
    return k + ("-" + re.sub(r"[^A-Za-z0-9_.-]", "_", sub) if sub else "")


def cache_dir_candidates(extra=None):
    """Where cached manifests may be: --cache-dir / $MULTIBOOT_CACHE first, then every
    Windows user's %TEMP% seen from WSL (the app's own params cache lives beside it), then
    this process's temp dir.  Never under $HOME: the tool runs as root for a write and as the
    user for a read, and each would then have a cache the other cannot use."""
    out = []
    if extra:
        out.append(extra)
    if os.environ.get(CACHE_ENV):
        out.append(os.environ[CACHE_ENV])
    if out:
        return out          # an asked-for directory is THE cache: nothing else is searched
    users = "/mnt/c/Users"
    if os.path.isdir(users):
        for u in sorted(os.listdir(users)):
            if u.lower() in ("public", "default", "default user", "all users") or u.startswith("."):
                continue
            d = os.path.join(users, u, "AppData", "Local", "Temp", CACHE_DIRNAME)
            if os.path.isdir(d):
                out.append(d)
    out.append(os.path.join(tempfile.gettempdir(), CACHE_DIRNAME))
    seen, uniq = set(), []
    for d in out:
        if d not in seen:
            seen.add(d)
            uniq.append(d)
    return uniq


def cache_dir_for_write(extra=None):
    """Where a new manifest goes: the directory ASKED FOR (--cache-dir, $MULTIBOOT_CACHE),
    created if need be - an explicit choice is never passed over for a directory that merely
    exists - else the first candidate that exists, else the first candidate, created."""
    asked = extra or os.environ.get(CACHE_ENV)
    if asked:
        os.makedirs(asked, exist_ok=True)
        return asked
    cands = cache_dir_candidates(extra)
    for d in cands:
        if os.path.isdir(d):
            return d
    os.makedirs(cands[0], exist_ok=True)
    return cands[0]


def load_cached(stamp, uuid, sub="", cache_dir=None):
    """The cached SourceManifest for this stamp + uuid (+ subtree), or None.  A file that
    does not parse, or disagrees on format or uuid, is ignored - never trusted."""
    name = stamp_key(stamp, uuid, sub) + ".json"
    for d in cache_dir_candidates(cache_dir):
        p = os.path.join(d, name)
        if not os.path.isfile(p):
            continue
        try:
            with open(p, "rb") as f:
                man = SourceManifest.from_dict(json.loads(f.read().decode("utf-8")))
        except (OSError, ValueError, TreesError):
            continue
        if man.uuid != uuid or not stamps_equal(man.stamp, stamp) or man.sub != sub:
            continue
        touch_cached(p)
        return man
    return None


def touch_cached(p):
    """a cache entry was used: the space keeper drops the ones unused for 30 days, counted from
    the last use, not from when it was written (PAD-1598)"""
    try:
        os.utime(p, None)
    except OSError:
        pass


def store_cached(man, cache_dir=None):
    """Write the manifest into the cache (tmp + rename) -> its path."""
    d = cache_dir_for_write(cache_dir)
    p = os.path.join(d, stamp_key(man.stamp, man.uuid, man.sub) + ".json")
    tmp = p + TMP_MARK + str(os.getpid())
    with open(tmp, "wb") as f:
        f.write(json.dumps(man.to_dict(), sort_keys=True, separators=(",", ":")).encode("utf-8"))
    os.replace(tmp, p)
    return p


def source_manifest(path, part_offset, part_size, root_ino=2, sub="", cache_dir=None, progress=None,
                    force=False, reader_factory=None, skip=None, hashes=None, stamp=None, cached_only=False):
    """The manifest of the games tree at `root_ino` inside the ext4 at `part_offset` of the
    card file `path`: from the cache when the file's stamp + the partition's UUID match,
    else hashed now and cached.  The stamp is taken BEFORE the hash and checked AFTER it:
    a card being written while it is read is discarded (TreesError), never cached.
    `hashes` {inode number: sha256} with the `stamp` taken before they were read stand in for
    the hashing (and the cache is not asked); `cached_only` never hashes: a miss is (None, "").
    -> (SourceManifest, "cached" | "hashed")"""
    try:
        from pinball_decryptor.plugins.stern import ext4 as _ext4    # lazy: the pure parts need no app
    except ImportError:
        # run as a script from tools/spike2_emu the app's package is three directories up
        root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        if root not in sys.path:
            sys.path.insert(0, root)
        from pinball_decryptor.plugins.stern import ext4 as _ext4
    factory = reader_factory or (lambda f: _ext4.Ext4Reader(f, part_offset, part_size))
    before = stamp or source_stamp(path)
    with open(path, "rb") as f:
        reader = factory(f)
        uuid = reader.uuid()
        if not force and hashes is None:
            hit = load_cached(before, uuid, sub, cache_dir)
            if hit is not None:
                return hit, "cached"
        if cached_only:
            return None, ""
        tree = hash_tree(reader, root_ino, progress, skip=tuple(skip) if skip else SKIP_ROOT, hashes=hashes)
    after = source_stamp(path)
    if not stamps_equal(before, after):
        raise TreesError("%s changed while it was being read (size/mtime moved); run again when it is finished"
                         % path)
    man = SourceManifest(tree, before, uuid, sub)
    try:
        store_cached(man, cache_dir)
    except OSError:
        pass                                    # a cache is a convenience, never a refusal
    return man, "hashed"


# ============================================================================ the diff
Change = collections.namedtuple("Change", "op rel size")
# ops, in the order the executor applies them:
#   mkdir      a directory to create (shallow first)
#   write      a file to write (new, or replacing what is there) - tmp + rename
#   symlink    a symlink to create or re-point (unlink + symlink)
#   attr_dir   a directory whose mode/uid/gid moved
#   unlink     a file to remove
#   unsymlink  a symlink to remove
#   rmdir      a directory to remove (deep first)


def _depth(rel):
    return rel.count("/")


def diff_tree(old, new):
    """The changes that turn tree `old` (None = nothing there yet) into tree `new`, in
    application order.  A file is rewritten when its sha256, size, mode, uid or gid differ;
    an mtime alone moves nothing (metadata is not identity, and a card's mtimes are the
    first writer's).  A path that changes KIND is removed and created."""
    old = old or TreeManifest()
    ch = []
    o_kind = {}
    for k in old.files:
        o_kind[k] = "file"
    for k in old.symlinks:
        o_kind[k] = "symlink"
    for k in old.dirs:
        o_kind[k] = "dir"
    n_kind = {}
    for k in new.files:
        n_kind[k] = "file"
    for k in new.symlinks:
        n_kind[k] = "symlink"
    for k in new.dirs:
        n_kind[k] = "dir"
    # removals of anything whose kind changed happen before the creations (same path)
    kind_changed = {k for k in n_kind if k in o_kind and o_kind[k] != n_kind[k]}
    for rel in sorted(new.dirs, key=_depth):
        if rel not in old.dirs or rel in kind_changed:
            if rel in kind_changed:
                ch.append(Change({"file": "unlink", "symlink": "unsymlink"}[o_kind[rel]], rel, 0))
            ch.append(Change("mkdir", rel, 0))
        elif old.dirs[rel] != new.dirs[rel]:
            ch.append(Change("attr_dir", rel, 0))
    for rel in sorted(new.files):
        r = new.files[rel]
        if rel in kind_changed:
            ch.append(Change({"symlink": "unsymlink", "dir": "rmdir"}[o_kind[rel]], rel, 0))
            ch.append(Change("write", rel, r.size))
        elif rel not in old.files or old.files[rel][:5] != r[:5]:
            ch.append(Change("write", rel, r.size))
    for rel in sorted(new.symlinks):
        if rel in kind_changed:
            ch.append(Change({"file": "unlink", "dir": "rmdir"}[o_kind[rel]], rel, 0))
            ch.append(Change("symlink", rel, 0))
        elif rel not in old.symlinks or old.symlinks[rel] != new.symlinks[rel]:
            ch.append(Change("symlink", rel, 0))
    for rel in sorted(old.files):
        if rel not in n_kind:
            ch.append(Change("unlink", rel, old.files[rel].size))
    for rel in sorted(old.symlinks):
        if rel not in n_kind:
            ch.append(Change("unsymlink", rel, 0))
    for rel in sorted(old.dirs, key=_depth, reverse=True):
        if rel not in n_kind:
            ch.append(Change("rmdir", rel, 0))
    return ch


def room_needed(changes, old, new, margin=ROOM_MARGIN):
    """(need, peak): the bytes an update leaves the partition needing beyond what it frees,
    and the PEAK it demands while running - the largest replacement's new bytes coexist with
    the old inode until the rename, and nothing is freed before every write is done (adds
    before removals, so an interrupted update leaves every old file in place).
    Both include `margin`.  Compare `peak` with the partition's free bytes."""
    old = old or TreeManifest()
    adds = sum(c.size for c in changes if c.op == "write")
    freed = sum(old.files[c.rel].size for c in changes if c.op == "write" and c.rel in old.files)
    freed += sum(c.size for c in changes if c.op == "unlink")
    need = adds - freed + margin
    peak = adds + margin                        # every add lands before the first removal
    return need, max(need, peak)


# ============================================================================ trees on a card
TreeAction = collections.namedtuple("TreeAction", "index device old_sub new_sub action old_index")
# action: keep (same tree, same place), rename (same tree, moved), new (no tree yet), remove;
# old_index names the recorded image the request matched (None for new)


def match_trees(card, new_sources, subdir_for):
    """Match the requested image list to the trees the card records.  `new_sources` =
    [(index, device, stamp)] in the new order; `subdir_for(index) -> sub` names where
    image `index` lives ('' for the primary).  A recorded tree is matched by its source
    PATH first, then by an equal stamp (a copy at another path), else the image is new;
    recorded trees no request claims are removed.  Image 0 is always the primary (kept)."""
    used = set()
    out = []
    for index, device, stamp in new_sources:
        want = subdir_for(index)
        found = None
        if index == 0:
            found = card.image(0)
        else:
            for im in card.images:
                if im.index == 0 or im.index in used or not im.stamp:
                    continue
                if stamp and os.path.normcase(im.stamp.get("path", "")) == os.path.normcase(stamp.get("path", "")):
                    found = im
                    break
            if found is None:
                for im in card.images:
                    if im.index == 0 or im.index in used or not im.stamp:
                        continue
                    if stamps_equal(im.stamp, stamp):
                        found = im
                        break
            if found is None:
                # a tree recorded without a stamp (hashed off a card built before the record)
                # can only be matched by its position
                im = card.image(index)
                if im is not None and im.index not in used and not im.stamp:
                    found = im
        if found is None:
            out.append(TreeAction(index, device, None, want, "new", None))
        else:
            used.add(found.index)
            out.append(TreeAction(index, device, found.sub, want, "keep" if found.sub == want else "rename",
                                  found.index))
    for im in card.images:
        if im.index != 0 and im.index not in used:
            out.append(TreeAction(im.index, im.device, im.sub, None, "remove", im.index))
    return out


# ============================================================================ FsOps
class FsOps:
    """What the executor needs from a filesystem.  Paths are tree-relative (`rel`), rooted
    wherever the implementation says.  DirOps (mkmulticard) is os.* under a mountpoint;
    MemOps below is the tests' in-memory filesystem with inode numbers and link counts."""

    def lstat(self, rel):
        raise NotImplementedError

    def listdir(self, rel):
        raise NotImplementedError

    def mkdir(self, rel, mode, uid, gid):
        raise NotImplementedError

    def rmdir(self, rel):
        raise NotImplementedError

    def symlink(self, rel, target, uid, gid):
        raise NotImplementedError

    def unlink(self, rel):
        raise NotImplementedError

    def rename(self, a, b):
        raise NotImplementedError

    def link(self, src, dst):
        """A hard link: `dst` becomes another name for `src`'s inode."""
        raise NotImplementedError

    def write_stream(self, rel, chunks, mode, uid, gid, mtime):
        raise NotImplementedError

    def read_chunks(self, rel, chunk=HASH_CHUNK):
        """The bytes of a regular file, in `chunk` pieces (a base blob, for a delta)."""
        raise NotImplementedError

    def set_attrs(self, rel, mode=None, uid=None, gid=None):
        raise NotImplementedError

    def free_bytes(self):
        raise NotImplementedError

    def commit(self):
        pass

    # helpers every implementation gets for free
    def exists(self, rel):
        return self.lstat(rel) is not None

    def walk_files(self, rel=""):
        """Every regular file under `rel` (depth-first), for sweeps."""
        st = self.lstat(rel) if rel else {"kind": "dir"}
        if not st or st["kind"] != "dir":
            return
        for name in sorted(self.listdir(rel)):
            child = (rel + "/" + name) if rel else name
            cst = self.lstat(child)
            if cst is None:
                continue
            if cst["kind"] == "dir":
                yield from self.walk_files(child)
            elif cst["kind"] == "file":
                yield child, cst

    def rmtree(self, rel):
        st = self.lstat(rel)
        if st is None:
            return
        if st["kind"] == "dir":
            for name in list(self.listdir(rel)):
                self.rmtree(rel + "/" + name)
            self.rmdir(rel)
        else:
            self.unlink(rel)


class MemOps(FsOps):
    """An in-memory filesystem: {rel: entry} with inode numbers and link counts, a free-space
    budget that raises ENOSPC like a full partition, and an optional `abort_after` that
    raises after N mutating operations - the crash the executor must survive."""

    def __init__(self, free=1 << 40, abort_after=None):
        self.entries = {"": {"kind": "dir", "mode": 0o755, "uid": 0, "gid": 0, "ino": 2}}
        self.free = free
        self.next_ino = 3
        self.ops = 0
        self.abort_after = abort_after
        self.log = []

    def _tick(self, what):
        self.ops += 1
        self.log.append(what)
        if self.abort_after is not None and self.ops > self.abort_after:
            raise RuntimeError("simulated crash after %d operations (%s)" % (self.abort_after, what))

    def _parent(self, rel):
        return rel.rsplit("/", 1)[0] if "/" in rel else ""

    def _node(self, e):
        return e.get("node", e)

    def lstat(self, rel):
        e = self.entries.get(rel)
        if e is None:
            return None
        out = dict(self._node(e))
        out["kind"] = e["kind"]
        if e["kind"] == "file":
            out["size"] = len(out["data"])
            out["nlink"] = sum(1 for x in self.entries.values() if self._node(x).get("ino") == out["ino"])
        return out

    def listdir(self, rel):
        pre = rel + "/" if rel else ""
        return [k[len(pre):] for k in self.entries if k != rel and k.startswith(pre) and "/" not in k[len(pre):]]

    def mkdir(self, rel, mode, uid, gid):
        self._tick("mkdir " + rel)
        if rel in self.entries:
            raise OSError(errno.EEXIST, "exists", rel)
        if self._parent(rel) not in self.entries:
            raise OSError(errno.ENOENT, "no parent", rel)
        self.entries[rel] = {"kind": "dir", "mode": mode, "uid": uid, "gid": gid, "ino": self.next_ino}
        self.next_ino += 1

    def rmdir(self, rel):
        self._tick("rmdir " + rel)
        if self.listdir(rel):
            raise OSError(errno.ENOTEMPTY, "not empty", rel)
        del self.entries[rel]

    def symlink(self, rel, target, uid, gid):
        self._tick("symlink " + rel)
        if rel in self.entries:
            raise OSError(errno.EEXIST, "exists", rel)
        self.entries[rel] = {"kind": "symlink", "target": target, "uid": uid, "gid": gid, "mode": 0o777,
                             "ino": self.next_ino}
        self.next_ino += 1

    def _freed(self, e):
        n = self._node(e)
        if e["kind"] == "file" and not any(self._node(x).get("ino") == n["ino"] for x in self.entries.values()):
            self.free += len(n["data"])

    def unlink(self, rel):
        self._tick("unlink " + rel)
        e = self.entries.pop(rel)
        self._freed(e)

    def link(self, src, dst):
        self._tick("link %s -> %s" % (src, dst))
        e = self.entries[src]
        if e["kind"] != "file":
            raise OSError(errno.EPERM, "only a regular file can be hard-linked", src)
        if dst in self.entries:
            raise OSError(errno.EEXIST, "exists", dst)
        if self._parent(dst) not in self.entries:
            raise OSError(errno.ENOENT, "no parent", dst)
        self.entries[dst] = {"kind": "file", "node": self._node(e)}

    def rename(self, a, b):
        """Move an entry - and, for a directory, everything under it (entries are keyed by
        their full path, so a directory rename re-keys the subtree)."""
        self._tick("rename %s -> %s" % (a, b))
        e = self.entries.pop(a)
        old = self.entries.pop(b, None)
        if old is not None:
            self._freed(old)
        self.entries[b] = e
        if e["kind"] == "dir":
            pre = a + "/"
            for k in [k for k in self.entries if k.startswith(pre)]:
                self.entries[b + "/" + k[len(pre):]] = self.entries.pop(k)

    def write_stream(self, rel, chunks, mode, uid, gid, mtime):
        self._tick("write " + rel)
        if self._parent(rel) not in self.entries:
            raise OSError(errno.ENOENT, "no parent", rel)
        data = bytearray()
        for c in chunks:
            if len(c) > self.free:
                # what was written so far stays, as it would on disk
                node = {"data": bytes(data), "mode": mode, "uid": uid, "gid": gid, "mtime": mtime, "ino": self.next_ino}
                self.entries[rel] = {"kind": "file", "node": node}
                self.next_ino += 1
                self.free -= len(data)
                raise OSError(errno.ENOSPC, "no space left on device", rel)
            data += c
            self.free -= len(c)
        node = {"data": bytes(data), "mode": mode, "uid": uid, "gid": gid, "mtime": mtime, "ino": self.next_ino}
        self.entries[rel] = {"kind": "file", "node": node}
        self.next_ino += 1

    def read_chunks(self, rel, chunk=HASH_CHUNK):
        e = self.entries.get(rel)
        if e is None or e["kind"] != "file":
            raise OSError(errno.ENOENT, "no such file", rel)
        b = self._node(e)["data"]
        for i in range(0, len(b), chunk):
            yield b[i:i + chunk]

    def set_attrs(self, rel, mode=None, uid=None, gid=None):
        self._tick("attrs " + rel)
        e = self._node(self.entries[rel])
        if mode is not None:
            e["mode"] = mode
        if uid is not None:
            e["uid"] = uid
        if gid is not None:
            e["gid"] = gid

    def free_bytes(self):
        return self.free

    # the tests' view
    def read(self, rel):
        return self._node(self.entries[rel])["data"]

    def ino(self, rel):
        return self._node(self.entries[rel])["ino"]

    def manifest(self, prefix=""):
        """The tree under `prefix` as a TreeManifest (what a verify would record)."""
        man = TreeManifest()
        pre = prefix + "/" if prefix else ""
        for k, e in self.entries.items():
            if k == prefix or (pre and not k.startswith(pre)) or (not pre and k == ""):
                continue
            rel = k[len(pre):]
            if rel.split("/")[-1].find(TMP_MARK) >= 0:
                continue
            if not pre and rel.split("/")[0] in STORE_SKIP:
                continue
            if e["kind"] == "file":
                n = self._node(e)
                man.files[rel] = FileRec(hashlib.sha256(n["data"]).hexdigest(), len(n["data"]), n["mode"], n["uid"],
                                         n["gid"], n["mtime"])
            elif e["kind"] == "symlink":
                man.symlinks[rel] = LinkRec(e["target"], e["uid"], e["gid"])
            else:
                man.dirs[rel] = DirRec(e["mode"], e["uid"], e["gid"])
        return man


class MemSource:
    """The tests' source of bytes for a MemOps run: {rel: bytes} behind a TreeManifest."""

    def __init__(self, data):
        self.data = dict(data)

    def chunks(self, rel):
        b = self.data[rel]
        for i in range(0, max(len(b), 1), HASH_CHUNK):
            yield b[i:i + HASH_CHUNK]
        if not b:
            yield b""


class ReaderSource:
    """The bytes of a source tree through an Ext4Reader + the manifest's inode map."""

    def __init__(self, reader, manifest):
        self.reader, self.manifest = reader, manifest

    def chunks(self, rel):
        node = self.reader.read_inode(self.manifest.inodes[rel])
        for _off, data in self.reader.read_file_chunks(node, chunk=HASH_CHUNK):
            yield data


def mem_source_from(files):
    """{rel: (bytes, mode, uid, gid, mtime)} -> (TreeManifest, MemSource) for the tests."""
    man = TreeManifest()
    data = {}
    for rel, spec in files.items():
        if isinstance(spec, tuple) and spec and spec[0] == "symlink":
            _s, target = spec[:2]
            man.symlinks[rel] = LinkRec(target, 0, 0)
            continue
        if isinstance(spec, tuple) and spec and spec[0] == "dir":
            man.dirs[rel] = DirRec(spec[1] if len(spec) > 1 else 0o755, 0, 0)
            continue
        if isinstance(spec, tuple):
            b, mode, uid, gid, mtime = (spec + (0o644, 0, 0, 1_700_000_000))[:5]
        else:
            b, mode, uid, gid, mtime = spec, 0o644, 0, 0, 1_700_000_000
        man.files[rel] = FileRec(hashlib.sha256(b).hexdigest(), len(b), mode, uid, gid, mtime)
        data[rel] = b
    for rel in list(man.files) + list(man.symlinks):
        parts = rel.split("/")[:-1]
        for i in range(1, len(parts) + 1):
            d = "/".join(parts[:i])
            man.dirs.setdefault(d, DirRec(0o755, 0, 0))
    return man, MemSource(data)


# ============================================================================ the executor
def _join(prefix, rel):
    return (prefix + "/" + rel) if prefix and rel else (prefix or rel)


def tmp_name(rel):
    return rel + TMP_MARK + str(os.getpid())


def is_tmp(name):
    return TMP_MARK in name.rsplit("/", 1)[-1]


def sweep_tmp(ops, prefix=""):
    """Remove every `<name>.tmp.<pid>` under `prefix` - a write an earlier run did not finish."""
    n = 0
    for rel, _st in list(ops.walk_files(prefix)):
        if is_tmp(rel):
            ops.unlink(rel)
            n += 1
    return n


def apply_changes(ops, prefix, changes, new, source, progress=None, store=False, deltas=None):
    """Apply `changes` (diff_tree's order) to the tree at `prefix` on `ops`, taking bytes
    from `source.chunks(rel)`.  Every write is tmp + rename; nothing is removed before
    every add is done; every step is idempotent (a re-run after a crash converges).
    With `store` (item 95) a file is a HARDLINK to `.blobs/<blob_key>`: a blob the store
    already holds is linked without a byte read or written, a missing one is written into
    the store first.  -> {"written": n, "bytes": n, "removed": n, "linked": n}.
    With `deltas` too (item 107: {rel: {"base": base blob key, "ranges": [(off, len)]}},
    find_deltas' answer for this tree) a named file is stored as a DELTA BLOB - the
    header and the ranges' bytes, cut from the source in one pass - and the tree's own
    file is linked to the BASE blob; the stats then also carry "deltas" (blobs written),
    "delta_bytes" and "delta_files" ({rel: the record's entry}).  A base the store does
    not hold at that size is not an error: the file is stored whole, and "delta_skipped"
    counts it."""
    p = progress or _NoProgress()
    stats = {"written": 0, "bytes": 0, "removed": 0, "linked": 0}
    if deltas is not None:
        stats.update({"deltas": 0, "delta_bytes": 0, "delta_files": {}, "delta_skipped": 0})
    mz = _materialize() if deltas else None
    pending_removals = []
    for c in changes:
        rel = _join(prefix, c.rel)
        if c.op == "mkdir":
            st = ops.lstat(rel)
            d = new.dirs[c.rel]
            if st is None:
                ops.mkdir(rel, d.mode, d.uid, d.gid)
            elif st["kind"] != "dir":
                ops.unlink(rel)
                ops.mkdir(rel, d.mode, d.uid, d.gid)
            elif (st["mode"] & 0o7777, st["uid"], st["gid"]) != (d.mode, d.uid, d.gid):
                ops.set_attrs(rel, d.mode, d.uid, d.gid)
        elif c.op == "attr_dir":
            d = new.dirs[c.rel]
            ops.set_attrs(rel, d.mode, d.uid, d.gid)
        elif c.op == "write":
            r = new.files[c.rel]
            st = ops.lstat(rel)
            if st is not None and st["kind"] == "dir":
                ops.rmtree(rel)
            tmp = tmp_name(rel)
            if ops.exists(tmp):
                ops.unlink(tmp)
            dplan = deltas.get(c.rel) if (store and deltas) else None
            if dplan is not None:
                base = BLOBS_DIR + "/" + dplan["base"]
                bst = ops.lstat(base)
                if bst is None or bst["kind"] != "file" or bst.get("size") != r.size:
                    stats["delta_skipped"] += 1               # no such base here: stored whole below
                else:
                    ranges = [(int(o), int(n)) for o, n in dplan["ranges"]]
                    dname = delta_name(r)
                    dblob = BLOBS_DIR + "/" + dname
                    if ops.lstat(dblob) is None:
                        dtmp = BLOBS_DIR + "/" + TMP_MARK + dname + "." + str(os.getpid())
                        if ops.exists(dtmp):
                            ops.unlink(dtmp)
                        # the meter counts the SOURCE read (the whole file goes by), not the delta out.
                        # WORLD-READABLE, deliberately: on the machine root reads it, but the
                        # emulator rig reads the card through a user's fuse2fs mount, which honours
                        # the inode - a 0600 root delta was "Permission denied" there while every
                        # base blob (the game's own 0664) read fine (2026-09-11, the first real run)
                        ops.write_stream(dtmp, mz.delta_chunks(dplan["base"], r.sha256, r.size, ranges,
                                                               _metered(source.chunks(c.rel), p)),
                                         0o644, 0, 0, r.mtime)
                        ops.rename(dtmp, dblob)
                        stats["deltas"] += 1
                        stats["delta_bytes"] += mz.payload_bytes(ranges)
                    if not (st is not None and st["kind"] == "file" and st["ino"] == bst["ino"]):
                        ops.link(base, tmp)
                        ops.rename(tmp, rel)
                    stats["delta_files"][c.rel] = {"base": dplan["base"], "delta": dname, "size": r.size,
                                                   "bytes": mz.payload_bytes(ranges), "ranges": len(ranges)}
                    continue
            if store:
                blob = BLOBS_DIR + "/" + blob_key(r)
                bst = ops.lstat(blob)
                if bst is not None and st is not None and st["kind"] == "file" and st["ino"] == bst["ino"]:
                    continue                                # already that very blob
                if bst is None:
                    btmp = BLOBS_DIR + "/" + TMP_MARK + blob_key(r) + "." + str(os.getpid())
                    if ops.exists(btmp):
                        ops.unlink(btmp)
                    ops.write_stream(btmp, _metered(source.chunks(c.rel), p), r.mode, r.uid, r.gid, r.mtime)
                    ops.rename(btmp, blob)
                    stats["written"] += 1
                    stats["bytes"] += r.size
                else:
                    stats["linked"] += 1
                ops.link(blob, tmp)
                ops.rename(tmp, rel)
                continue
            ops.write_stream(tmp, _metered(source.chunks(c.rel), p), r.mode, r.uid, r.gid, r.mtime)
            ops.rename(tmp, rel)
            stats["written"] += 1
            stats["bytes"] += r.size
        elif c.op == "symlink":
            r = new.symlinks[c.rel]
            st = ops.lstat(rel)
            if st is not None:
                same = st["kind"] == "symlink" and st.get("target") == r.target
                if same and st["uid"] == r.uid and st["gid"] == r.gid:
                    continue
                ops.rmtree(rel) if st["kind"] == "dir" else ops.unlink(rel)
            ops.symlink(rel, r.target, r.uid, r.gid)
        elif c.op in ("unlink", "unsymlink", "rmdir"):
            pending_removals.append(c)
        else:
            raise TreesError("unknown change %r" % (c,))
    for c in pending_removals:                    # removals last, in diff order (files, links, dirs deep-first)
        rel = _join(prefix, c.rel)
        st = ops.lstat(rel)
        if st is None:
            continue
        if c.op == "rmdir":
            if st["kind"] == "dir":
                ops.rmdir(rel)
            else:
                ops.unlink(rel)
        else:
            ops.rmtree(rel) if st["kind"] == "dir" else ops.unlink(rel)
        stats["removed"] += 1
    return stats


def adopt_tree(ops, prefix, manifest):
    """Make every file of the tree at `prefix` a hardlink into the store WITHOUT rewriting
    a byte: a file whose blob is not in the store BECOMES the blob (linked into `.blobs`);
    one whose blob is there is replaced by a link to it (the duplicate inode is freed).
    The primary's own tree at a store card's root, and a store card built before its record.
    -> {"adopted": n, "deduped": n, "bytes_freed": n}."""
    stats = {"adopted": 0, "deduped": 0, "bytes_freed": 0}
    if not ops.exists(BLOBS_DIR):
        ops.mkdir(BLOBS_DIR, 0o700, 0, 0)
    for rel, rec in sorted(manifest.files.items()):
        full = _join(prefix, rel)
        st = ops.lstat(full)
        if st is None or st["kind"] != "file":
            continue
        blob = BLOBS_DIR + "/" + blob_key(rec)
        bst = ops.lstat(blob)
        if bst is None:
            ops.link(full, blob)
            stats["adopted"] += 1
        elif bst["ino"] != st["ino"]:
            tmp = tmp_name(full)
            if ops.exists(tmp):
                ops.unlink(tmp)
            ops.link(blob, tmp)
            ops.rename(tmp, full)
            stats["deduped"] += 1
            stats["bytes_freed"] += rec.size
    return stats


def gc_blobs(ops, keep_deltas=None):
    """Remove every blob no tree links any more (nlink 1: the store's own name) and every
    half-written one.  A DELTA blob (item 107) is never linked, so its link count says
    nothing: it is removed only when `keep_deltas` (the record's delta_names()) is given
    and does not name it; with `keep_deltas` None every delta is left alone.
    -> (n removed, bytes)."""
    n = nbytes = 0
    if not ops.exists(BLOBS_DIR):
        return 0, 0
    names = sorted(ops.listdir(BLOBS_DIR))
    # PAD-1626: the BASE of every delta that stays is kept too, linked or not.  A bypass that
    # patched the last tree linking the stock game left a third tree's delta over it with
    # nothing to rebuild from (verify: "base ... missing"; at boot the image lost its game).
    bases = set()
    for name in names:
        if (name.endswith(DELTA_SUFFIX) and not is_tmp(name)
                and (keep_deltas is None or name in keep_deltas)):
            base = delta_base(ops, BLOBS_DIR + "/" + name)
            if base:
                bases.add(base)
    for name in names:
        rel = BLOBS_DIR + "/" + name
        st = ops.lstat(rel)
        if st is None or st["kind"] != "file":
            continue
        if is_tmp(name):
            dead = True
        elif name.endswith(DELTA_SUFFIX):
            dead = keep_deltas is not None and name not in keep_deltas
        elif name in bases:
            dead = False
        else:
            dead = st.get("nlink", 1) <= 1
        if dead:
            ops.unlink(rel)
            n += 1
            nbytes += st.get("size", 0)
    return n, nbytes


def delta_base(ops, rel):
    """The base blob key a delta blob at `rel` names in its header, or None when it is not one
    (PAD-1626).  Reads only as far as the header's blank line."""
    mz = _materialize()
    buf = b""
    try:
        for c in ops.read_chunks(rel, 1 << 16):
            buf += c
            if b"\n\n" in buf or len(buf) > 64 << 20:
                break
        return mz.read_header(io.BytesIO(buf))["base"]
    except (ValueError, OSError, KeyError):
        return None


def delta_content(ops, entry):
    """The bytes of a file a store tree keeps as a DELTA (item 107; `entry` is the record's
    {"base", "delta", "size", ...}): the base blob with the delta's ranges laid over it, what
    materialize.py rebuilds at boot - the file the tree really holds, where the tree's own
    name for it links the BASE (PAD-1626: the bypass patched that, the stock game).  Raises
    ValueError when the blobs are missing or rebuild to another size or digest."""
    mz = _materialize()
    base_rel, delta_rel = BLOBS_DIR + "/" + entry["base"], BLOBS_DIR + "/" + entry["delta"]
    if ops.lstat(base_rel) is None or ops.lstat(delta_rel) is None:
        raise ValueError("delta %s or its base %s is not in the store" % (entry["delta"], entry["base"]))
    work = io.BytesIO(b"".join(ops.read_chunks(base_rel)))
    delta = io.BytesIO(b"".join(ops.read_chunks(delta_rel)))
    h = mz.read_header(delta)
    mz.apply_delta(work, delta, h)
    data = work.getvalue()
    if len(data) != h["size"] or (h.get("sha256") and hashlib.sha256(data).hexdigest() != h["sha256"]):
        raise ValueError("delta %s does not rebuild to the file it names" % entry["delta"])
    return data


def write_delta_index(ops, prefix, delta_files):
    """Write (or remove) a tree's own list of its delta files, `<prefix>/.multiboot/deltas`
    (item 107) - the tab lines materialize.py reads on the card.  `delta_files` is
    apply_changes' "delta_files" (or an ImageTrees.deltas); empty = no index, and a stale
    one is removed.  -> True when an index is in place."""
    mz = _materialize()
    d = _join(prefix, ".multiboot")
    idx = _join(prefix, DELTA_INDEX)
    if not delta_files:
        if ops.exists(idx):
            ops.unlink(idx)
        if ops.exists(d) and not ops.listdir(d):
            ops.rmdir(d)
        return False
    if not ops.exists(d):
        ops.mkdir(d, 0o755, 0, 0)
    entries = [(rel, v["base"], v["delta"], int(v["size"])) for rel, v in delta_files.items()]
    tmp = tmp_name(idx)
    if ops.exists(tmp):
        ops.unlink(tmp)
    ops.write_stream(tmp, [mz.index_bytes(entries)], 0o644, 0, 0, int(time.time()))
    ops.rename(tmp, idx)
    return True


def _metered(chunks, progress):
    for c in chunks:
        progress.add(len(c))
        yield c


# ============================================================================ deltas (item 107)
_DELTA_CACHE_FORMAT = 1
MISS = object()                       # load_cached_delta: nothing cached (None there means "not a delta")


def _delta_cache_name(base_sha, new_sha):
    return "delta-%s-%s.json" % (base_sha, new_sha)


def load_cached_delta(base_sha, new_sha, size, cache_dir=None):
    """The cached compare of one (base, variant) pair -> ranges (a list), None for "compared
    and NOT a delta", or the sentinel MISS when nothing is cached."""
    name = _delta_cache_name(base_sha, new_sha)
    for d in cache_dir_candidates(cache_dir):
        p = os.path.join(d, name)
        if not os.path.isfile(p):
            continue
        try:
            with open(p, "rb") as f:
                rec = json.loads(f.read().decode("utf-8"))
            if rec.get("format") != _DELTA_CACHE_FORMAT or int(rec.get("size", -1)) != size:
                continue
            touch_cached(p)
            ranges = rec.get("ranges")
            return None if ranges is None else [(int(o), int(n)) for o, n in ranges]
        except (OSError, ValueError, TypeError):
            continue
    return MISS


def store_cached_delta(base_sha, new_sha, size, ranges, cache_dir=None):
    try:
        d = cache_dir_for_write(cache_dir)
        p = os.path.join(d, _delta_cache_name(base_sha, new_sha))
        tmp = p + TMP_MARK + str(os.getpid())
        with open(tmp, "wb") as f:
            f.write(json.dumps({"format": _DELTA_CACHE_FORMAT, "size": size,
                                "ranges": None if ranges is None else [[o, n] for o, n in ranges]},
                               separators=(",", ":")).encode("utf-8"))
        os.replace(tmp, p)
    except OSError:
        pass                                    # a cache is a convenience, never a refusal


def find_deltas(manifests, chunks_of, cache_dir=None, progress=None, min_size=DELTA_MIN_SIZE, note=None):
    """Which files of each tree can be stored as a DELTA of an earlier tree's FULL blob at the
    same path (item 107): the same size, another sha256, at least `min_size`, and a block
    compare of the two (materialize.find_delta) finding no more than its fraction differing.
    Every full blob seen at that path is tried in order (a variant of a variant may be near
    the second and nothing like the first); the compare stops early past the limit.  A
    variant whose sha an earlier tree already stores as a delta shares that delta blob.
    `chunks_of(i, rel)` yields tree i's bytes at `rel`; `progress.add(n)` sees every byte
    read; `note(text)` is told each compare.  Compares are cached by (base sha, new sha) -
    negatives too - so a re-plan reads nothing.
    -> [{rel: {"base": base blob key, "ranges": [(off, len)], "bytes": n}}], one per tree."""
    mz = _materialize()
    p = progress or _NoProgress()
    out = []
    fulls = {}                # rel -> [(index, FileRec)] of every full blob at that path, in order
    known = {}                # rel -> {sha: entry} of every delta at that path so far
    for i, man in enumerate(manifests):
        tree = man.tree if hasattr(man, "tree") else man
        mine = {}
        for rel, rec in sorted(tree.files.items()):
            cands = fulls.get(rel)
            if rec.size >= min_size and cands and not any(b.sha256 == rec.sha256 for _j, b in cands):
                prior = known.get(rel, {}).get(rec.sha256)
                if prior is not None:
                    mine[rel] = dict(prior)
                    continue
                for j, brec in cands:
                    if brec.size != rec.size:
                        continue
                    ranges = load_cached_delta(brec.sha256, rec.sha256, rec.size, cache_dir)
                    if ranges is MISS:
                        if note:
                            note("comparing image %d's %s with image %d's (%d bytes)" % (i, rel, j, rec.size))
                        ranges = mz.find_delta(_metered(chunks_of(j, rel), p), _metered(chunks_of(i, rel), p),
                                               rec.size)
                        store_cached_delta(brec.sha256, rec.sha256, rec.size, ranges, cache_dir)
                    if ranges:
                        entry = {"base": blob_key(brec), "ranges": ranges, "bytes": mz.payload_bytes(ranges)}
                        mine[rel] = entry
                        known.setdefault(rel, {})[rec.sha256] = entry
                        break
            if rel not in mine and not any(b.sha256 == rec.sha256 for _j, b in fulls.get(rel, ())):
                fulls.setdefault(rel, []).append((i, rec))
        out.append(mine)
    return out


def apply_tree_actions(ops, actions, tmp_tag=None):
    """Whole-tree moves for the multi layout, BEFORE any file change: removed trees go first
    (they free room and nothing needs them), then renames in two phases (`imgK` ->
    `.rename.<tag>.K` -> new name) so a permutation never collides.  New trees are created
    empty (their contents are a diff against nothing).  -> [(action, old, new)] done."""
    tag = tmp_tag or str(os.getpid())
    done = []
    for a in actions:
        if a.action == "remove" and a.old_sub:
            ops.rmtree(a.old_sub)
            done.append(("remove", a.old_sub, None))
    moves = [(a.old_sub, a.new_sub) for a in actions if a.action == "rename" and a.old_sub and a.new_sub]
    parked = []
    for old, new in moves:
        if ops.exists(old):
            park = ".rename.%s.%s" % (tag, old)
            ops.rename(old, park)
            parked.append((park, new, old))
    for park, new, old in parked:
        if ops.exists(new):
            ops.rmtree(new)
        ops.rename(park, new)
        done.append(("rename", old, new))
    for a in actions:
        if a.action == "new" and a.new_sub and not ops.exists(a.new_sub):
            ops.mkdir(a.new_sub, 0o755, 0, 0)
            done.append(("new", None, a.new_sub))
    return done


def sweep_parked(ops, tag=None):
    """Remove `.rename.*` leftovers of an interrupted move (their contents were re-synced)."""
    n = 0
    for name in list(ops.listdir("")):
        if name.startswith(".rename.") and (tag is None or name.startswith(".rename.%s." % tag)):
            ops.rmtree(name)
            n += 1
    return n


def _main(argv=None):
    print("treesync is a library; see mkmulticard.py update", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(_main())
