"""Official Stern stock fingerprints: is this card the one Stern shipped?

Until this table existed, "stock" meant whatever card was extracted: the
project's ``.checksums.md5`` baseline is that card, ``.pad-build.json`` only
knows cards PAD built on THIS machine, and the version stamp comes from the
update index, which a built card keeps (a shared Heisei 1.96 card reads as
Godzilla LE 1.16).  A revision extracted as if it were stock then shows up as
conflicts later (PAD-421).  The table answers the question from the bytes:

* One entry per official release, keyed by the card's own
  ``/spk/index/<title>-<version>.sidx`` name (``godzilla_le-1_16_0.sidx``).
  A Spike 3 release's key has ``_spike3`` on the end of that name
  (PAD-2508): Stern gives a game that is out on both boards ONE index name
  (``star_wars_elg-1_10_0.sidx``) and two different sets of files.
* ``files``: every file Stern's validation manifest indexes, with its size and
  the first 16 hex digits of its MD5 -- taken from the official card's own
  ``.sidx`` and checked against the bytes on that card when the table was
  made (``scripts/make_stock_prints.py``).
* ``pictures``: the first 8 hex digits of the MD5 of every picture embedded in
  the release's ``scene.radium`` files -- the same digits the extract puts at
  the end of a ``radimg_..._<md5[:8]>`` file name, so a project folder can be
  checked against stock without touching a card.
* ``videos``: which of ``files`` are videos (the ``ftyp`` sniff), so a card
  read knows them without opening each one (PAD-626: on a spinning disk
  that sniff took a cold Stranger Things card 93 s).  A table made before
  PAD-626 has no ``videos``: the card is then sniffed as before.

Hashes only: nothing of Stern's ships in the table.

Checking a card is a manifest read, not a hash of the card: every Spike 2
and Spike 3 card carries a ``.sidx`` whose records Stern's ``spk`` re-validates at boot,
and every PAD build rewrites the records of the files it changed (see
:mod:`.sidx`), so a card that boots has a manifest that tells the truth about
its files.  Diffing it against the official one costs one directory walk plus
reading the radiums of the scenes that changed (to count pictures).
"""

import hashlib
import json
import lzma
import os

from . import sidx as sidx_mod

#: The shipped table, beside this module.
TABLE_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                          "data", "stock_prints.json.xz")
TABLE_FORMAT = 1
#: Hex digits of each file MD5 kept in the table (64 bits: a collision between
#: a changed file and its own stock digest is not a real-world event).
FILE_DIGITS = 16
#: Hex digits of each picture MD5 -- the extract's ``radimg_`` suffix length.
PICTURE_DIGITS = 8

_SCENE = "/scene.radium"

_table_cache = {}


# ---------------------------------------------------------------------------
# The table
# ---------------------------------------------------------------------------

def load_table(path=None):
    """``{sidx_name: release}`` from the shipped table (cached), or ``{}``
    when it is missing or unreadable -- every caller then reads "no official
    record", never a verdict."""
    path = path or TABLE_PATH
    try:
        st = os.stat(path)
    except OSError:
        return {}
    key = (path, st.st_size, st.st_mtime_ns)
    hit = _table_cache.get(path)
    if hit and hit[0] == key:
        return hit[1]
    try:
        with lzma.open(path, "rt", encoding="utf-8") as f:
            data = json.load(f)
        releases = data.get("releases") if data.get("format") == TABLE_FORMAT \
            else None
        if not isinstance(releases, dict):
            releases = {}
    except (OSError, ValueError, EOFError, AttributeError, lzma.LZMAError):
        releases = {}
    _table_cache[path] = (key, releases)
    return releases


def save_table(releases, path=None):
    """Write *releases* as the table (the generator's half of
    :func:`load_table`).  Keys and paths are sorted so a regenerated table
    diffs cleanly."""
    path = path or TABLE_PATH
    os.makedirs(os.path.dirname(path), exist_ok=True)
    data = {"format": TABLE_FORMAT, "releases": releases}
    raw = json.dumps(data, sort_keys=True, separators=(",", ":"))
    # xz, not gzip: an LE and a Pro release share most paths, and gzip's
    # 32 KB window never sees the repeat (1.0 MB vs 2.3 MB for 53 releases).
    with open(path, "wb") as out:
        out.write(lzma.compress(raw.encode("utf-8"),
                                preset=9 | lzma.PRESET_EXTREME))


def is_spike3(paths):
    """Do the card-relative *paths* belong to a Spike 3 card?  Its title folder
    holds the program and its sounds in ``spike3/``; no Spike 2 card has one."""
    return any(p.lstrip("/").split("/", 2)[1:2] == ["spike3"] for p in paths)


def release_key(sidx_name, spike3=False):
    """The table's key for a card whose release index is *sidx_name*."""
    name = os.path.basename(sidx_name or "").lower()
    stem, ext = os.path.splitext(name)
    # parity: dispatch, one index name can be a release on each board
    if spike3 and not stem.endswith("_spike3"):
        return stem + "_spike3" + ext
    return name


def release_for(sidx_name, table=None, paths=()):
    """The official release named by the card's ``.sidx``, or ``None``.
    *paths*: the files the card holds (or its manifest lists), which say
    whether it is the Spike 2 or the Spike 3 release of that name."""
    if not sidx_name:
        return None
    table = load_table() if table is None else table
    return table.get(release_key(sidx_name, is_spike3(paths)))  # parity: dispatch, a release is keyed by its board


def releases_named(sidx_name, table=None):
    """Every release *sidx_name* can mean: the Spike 2 one, the Spike 3 one,
    or both."""
    if not sidx_name:
        return []
    table = load_table() if table is None else table
    keys = dict.fromkeys((release_key(sidx_name), release_key(sidx_name, True)))
    return [table[k] for k in keys if k in table]


def picture_set(release):
    """The release's stock picture digests as a set."""
    blob = (release or {}).get("pictures") or ""
    return {blob[i:i + PICTURE_DIGITS]
            for i in range(0, len(blob), PICTURE_DIGITS)}


def video_set(release):
    """The release's video paths as a set, or ``None`` when the table has no
    record of them (made before PAD-626)."""
    vids = (release or {}).get("videos")
    return set(vids) if isinstance(vids, list) else None


def release_videos(reader, files):
    """The paths of *files* (``{path: ...}``, card-relative) that are videos
    on the partition *reader* reads, by sniffing every one: the generator's
    half of :func:`video_set`."""
    from .info import _sniff_videos
    todo = [(p, nd) for p, nd in sorted(_file_nodes(reader).items())
            if p in files and nd["size"] >= 0x1000]
    found = _sniff_videos(reader, {"to_sniff": todo}, stock=False)
    return sorted(found["video_paths"])


def folder_name(folder):
    """``"godzilla_le"`` -> ``"Godzilla LE"`` (the way the Multi-boot tab
    names an image by its game folder)."""
    from .multiimage import _EDITIONS
    words = [w for w in (folder or "").replace("_", " ").split() if w]
    return " ".join(_EDITIONS.get(w.lower(), w.capitalize()) for w in words)


def release_label(release):
    """``"Godzilla LE 1.16"`` for a release entry."""
    return "%s %s" % (release.get("name") or release.get("folder") or "?",
                      _short_version(release.get("version")))


def _short_version(v):
    """``"1.16.0"`` -> ``"1.16"`` (Stern's own way of naming a build);
    ``"1.58.1"`` stays as it is."""
    v = v or "?"
    parts = v.split(".")
    if len(parts) == 3 and parts[2] == "0":
        return ".".join(parts[:2])
    return v


# ---------------------------------------------------------------------------
# Making an entry (the generator; also how a test proves the round trip)
# ---------------------------------------------------------------------------

def radium_pictures(data):
    """The picture digests (``md5[:8]``) of every image inside one
    ``scene.radium``, exactly as the extract names them."""
    from .engine import parse_radium_images
    out = set()
    for im in parse_radium_images(data):
        raw = data[im["data_off"]:im["data_off"] + im["length"]]
        out.add(hashlib.md5(raw).hexdigest()[:PICTURE_DIGITS])
    return out


def _md5_node(reader, node):
    h = hashlib.md5()
    for _off, chunk in reader.read_file_chunks(node):
        h.update(chunk)
    return h.hexdigest()


#: :func:`make_release` re-hashes every indexed file up to this size against
#: the manifest by default: the scenes, pictures and program, a few hundred
#: MB a card.  The videos and the sound bank (GBs, minutes a card on a
#: spinning disk) only with ``verify_max=None``.
VERIFY_MAX = 32 << 20


def make_release(card_path, verify=True, log=None, cancel=None,
                 verify_max=VERIFY_MAX):
    """Read one official card into a table entry ``(key, release)``.

    With *verify* every indexed file up to *verify_max* bytes (all of them
    when it is ``None``) is read and hashed, and a single one whose bytes
    disagree with the card's own manifest refuses the card: an entry is only
    made from a card that is what its manifest says.  A card with a
    ``.pad-build.json`` beside it is PAD's build, never stock, and is refused
    outright.  The radiums are read either way (their pictures are the
    ``pictures`` field)."""
    from .compare import _probe
    from .explorer import CardImage
    from .engine import BUILD_MANIFEST_SUFFIX
    log = log or (lambda *a, **k: None)
    cancel = cancel or (lambda: False)
    if os.path.exists(str(card_path) + BUILD_MANIFEST_SUFFIX):
        raise ValueError("%s is a card PAD built, not an official one"
                         % card_path)
    probe = _probe(card_path)
    files = probe["files"]
    if not files or not probe["sidx_name"]:
        raise ValueError("%s: no readable .sidx manifest" % card_path)
    folders = probe["folders"]
    folder = next(iter(folders)) if len(folders) == 1 else ""
    pictures = set()
    bad = []
    with CardImage(card_path) as card:
        reader = card.reader(probe["part"])
        nodes = {}
        for fpath, _ino, node in reader.iter_regular_files(min_size=0,
                                                           max_depth=20):
            nodes[fpath.lstrip("/")] = node
        for i, (rel, (size, md5)) in enumerate(sorted(files.items())):
            if cancel():
                raise RuntimeError("cancelled")
            node = nodes.get(rel)
            if node is None:
                bad.append("%s: missing" % rel)
                continue
            if rel.endswith(_SCENE):
                data = reader.read_file_bytes(node)
                pictures |= radium_pictures(data)
                if verify and hashlib.md5(data).hexdigest() != md5:
                    bad.append("%s: bytes differ from the manifest" % rel)
            elif node["size"] != size:
                bad.append("%s: size differs from the manifest" % rel)
            elif verify and (verify_max is None or size <= verify_max):
                if _md5_node(reader, node) != md5:
                    bad.append("%s: bytes differ from the manifest" % rel)
            if i % 200 == 0:
                log("  %d/%d files" % (i, len(files)))
        videos = release_videos(reader, files)
    if bad:
        raise ValueError("%s is not consistent with its own manifest "
                         "(%d file(s)), e.g. %s"
                         % (card_path, len(bad), bad[0]))
    release = {
        "folder": folder,
        "name": folder_name(folder),
        "version": probe["version"] or "",
        "edition": probe["edition"] or "",
        "card": os.path.basename(card_path),
        "files": {rel: [size, md5[:FILE_DIGITS]]
                  for rel, (size, md5) in sorted(files.items())},
        "pictures": "".join(sorted(pictures)),
        "videos": videos,
    }
    return release_key(probe["sidx_name"], is_spike3(files)), release  # parity: dispatch, a release is keyed by its board


# ---------------------------------------------------------------------------
# Checking a card
# ---------------------------------------------------------------------------

def _scene_of(path, scene_dirs):
    d = path.rsplit("/", 1)[0] if "/" in path else ""
    while d:
        if d in scene_dirs:
            return d
        d = d.rsplit("/", 1)[0] if "/" in d else ""
    return None


def diff_manifest(release, card_files, video_paths=(), radium_reader=None):
    """What a card's manifest (``{path: (size, md5)}``) changes from the
    official *release*.

    Returns ``{"scenes", "pictures", "videos", "sounds", "music", "program",
    "other", "added", "deleted", "changed"}``: counts of changed scene
    folders, pictures (distinct radium pictures not in the release's stock
    set, plus added or changed picture files), videos, music banks and other
    files; ``sounds`` and ``program`` are True when the packed sound bank /
    game program differ; ``added`` / ``deleted`` count files the card has
    that the release doesn't and the other way round; ``changed`` is every
    path that differs from stock (added, deleted or modified), sorted.

    *radium_reader*, when given, is called with a changed ``scene.radium``
    path and returns its bytes, so the pictures inside it can be counted one
    by one; without it each changed radium counts as one picture change."""
    stock = release.get("files") or {}
    card = {p: (int(s), m[:FILE_DIGITS]) for p, (s, m) in card_files.items()}
    stock_t = {p: (int(v[0]), v[1]) for p, v in stock.items()}
    added = sorted(p for p in card if p not in stock_t)
    deleted = sorted(p for p in stock_t if p not in card)
    modified = sorted(p for p in card if p in stock_t and card[p] != stock_t[p])
    scene_dirs = {p[:-len(_SCENE)] for p in list(card) + list(stock_t)
                  if p.endswith(_SCENE)}
    videos = set(v.lstrip("/") for v in video_paths)
    stock_pics = picture_set(release)
    out = {"scenes": 0, "pictures": 0, "videos": 0, "sounds": False,
           "music": 0, "program": False, "other": 0,
           "added": len(added), "deleted": len(deleted),
           "changed": sorted(added + deleted + modified)}
    changed_scenes = {s for s in (_scene_of(p, scene_dirs) for p in deleted)
                      if s is not None}
    new_pics = set()
    for p in added + modified:
        base = p.rsplit("/", 1)[-1]
        scene = _scene_of(p, scene_dirs)
        if scene is not None:
            changed_scenes.add(scene)
        if p.endswith("/image.bin"):
            out["sounds"] = True
        elif base.startswith("image-sc") and base.endswith(".bin"):
            out["music"] += 1
        elif base == "game" and p.count("/") == 1:
            out["program"] = True
        elif p in videos:
            out["videos"] += 1
        elif p.endswith(_SCENE):
            try:
                if radium_reader is None:
                    raise LookupError
                new_pics |= radium_pictures(radium_reader(p)) - stock_pics
            except Exception:                             # noqa: BLE001
                new_pics.add(p)
        elif scene is not None or p.lower().endswith(
                (".png", ".jpg", ".jpeg", ".bmp", ".tga", ".dds")):
            out["pictures"] += 1
        else:
            out["other"] += 1
    out["pictures"] += len(new_pics)
    out["scenes"] = len(changed_scenes)
    return out


def check_card(card_path, table=None, deep=False, cancel=None):
    """Is the card at *card_path* an official Stern release?

    One metadata walk of the card's data partition (the walk the Image Info
    probe does) plus its ``.sidx``; with *deep* every file whose size still
    matches is hashed too.  See :func:`check_walked` for the answer."""
    from .explorer import CardImage
    from .info import _walk_partition
    try:
        with CardImage(card_path) as card:
            parts = [pt for pt in card.partitions() if pt.browsable]
            parts.sort(key=lambda pt: pt.size, reverse=True)
            for pt in parts:
                reader = card.reader(pt.index)
                found = _walk_partition(reader)
                if found["sidx_node"] is not None:
                    return check_walked(reader, found, table, deep=deep,
                                        cancel=cancel)
    except Exception as e:                                # noqa: BLE001
        return _unreadable("Could not read the card (%s)." % e)
    return check_walked(None, {"sidx_node": None}, table)


def _unreadable(text, sidx_name=""):
    return {"status": "unreadable", "label": "", "diff": None,
            "sidx": sidx_name, "stale": 0, "deep": False, "text": text}


def _file_nodes(reader):
    """``{path: inode}`` for every regular file on the partition (one
    metadata walk; no file bytes are read).  The primary image's only: a
    compact multi-boot card's other games (``img1/`` ...) are not this card's
    files (PAD-1100, :func:`.info.other_image_path`)."""
    from .info import other_image_path
    return {fp.lstrip("/"): nd for fp, _i, nd in
            reader.iter_regular_files(min_size=0, max_depth=20)
            if not other_image_path(fp)}


# ---------------------------------------------------------------------------
# The card's fingerprint (PAD-427: a project finds its cards by this)
# ---------------------------------------------------------------------------

#: Hex digits of a card fingerprint.
PRINT_DIGITS = 32


def print_of(sidx_name, files):
    """The fingerprint of a card whose release index is *sidx_name* and
    whose files are *files* (``{path: (size, md5 or "-")}``).

    Deterministic, and cheap to take from a card: one metadata walk plus its
    ``.sidx``.  Each file contributes its REAL size (from the inode) and its
    manifest MD5 only while the manifest's size for it still agrees; a file
    whose size moved is "-" (changed, bytes not hashed).  PAD rewrites the
    records of every file it builds (:mod:`.sidx`), so two of PAD's builds
    that differ in any file have different prints; a card built elsewhere
    that swapped a file for one of exactly the same size and left Stern's
    record alone can't be told apart this way (the deep stock check can)."""
    h = hashlib.sha1((os.path.basename(sidx_name or "").lower() + "\n")
                     .encode("utf-8"))
    for p in sorted(files):
        size, md5 = files[p]
        h.update(("%s\t%d\t%s\n" % (p, int(size), (md5 or "-")[:FILE_DIGITS]))
                 .encode("utf-8"))
    return h.hexdigest()[:PRINT_DIGITS]


def release_print(sidx_name, release):
    """The fingerprint the official card of *release* has (no card needed:
    the table holds every file's size and MD5)."""
    return print_of(sidx_name, {p: (int(v[0]), v[1]) for p, v in
                                (release.get("files") or {}).items()})


def _print_files(nodes, manifest, paths):
    out = {}
    for p in paths:
        node = nodes.get(p)
        if node is None:
            continue                      # not on the card
        rec = manifest.get(p)
        size = node["size"]
        out[p] = (size, rec[1] if rec is not None and rec[0] == size else "-")
    return out


def card_print(card_path, table=None):
    """``{"print", "sidx", "label", "official"}`` for the card at
    *card_path*, or ``None`` when it has no readable Stern manifest.

    One metadata walk of the data partition (no video sniffing, unlike the
    Image Info probe) plus the ``.sidx``.  ``label`` names the release the
    card's index claims ("Godzilla LE 1.16", ``""`` when the table has no
    record of it) and ``official`` is True when the print is that release's
    own.  Opens the image: call off the UI thread."""
    from .explorer import CardImage
    table = load_table() if table is None else table
    with CardImage(card_path) as card:
        parts = [pt for pt in card.partitions() if pt.browsable]
        parts.sort(key=lambda pt: pt.size, reverse=True)
        for pt in parts:
            reader = card.reader(pt.index)
            nodes = _spike3_multi_img0(_file_nodes(reader))
            # PAD-1100: the card's own versioned index, whatever order the
            # directory lists it in beside a bare <game>.sidx
            from .info import index_name
            name = index_name(p[len("spk/index/"):] for p in nodes
                              if p.startswith("spk/index/")
                              and p.count("/") == 2)
            if not name:
                continue
            sidx_path = "spk/index/" + name
            try:
                manifest = sidx_mod.manifest_files(
                    reader.read_file_bytes(nodes[sidx_path]))
            except Exception:                             # noqa: BLE001
                manifest = {}
            if not manifest:
                return None
            return _print_answer(sidx_path, nodes, manifest, table)
    return None


def spike1_card_print(card_path, table=None):
    """:func:`card_print` for a Spike 1 card, or ``None``.  Its game is on
    the partition with the big ``image.bin``, not the largest one: the first
    index a plain walk meets is the system's (``spike-1_2_0.sidx``)."""
    from . import spike1
    from .formats import open_card, spike1_linux_partitions
    table = load_table() if table is None else table
    try:
        with open_card(card_path) as f:
            reader, _game, _image, sidx_path, sidx_node = spike1.locate_assets(
                f, spike1_linux_partitions(card_path))
            if not sidx_path:
                return None
            manifest = sidx_mod.manifest_files(
                reader.read_file_bytes(sidx_node))
            if not manifest:
                return None
            return _print_answer(sidx_path.lstrip("/"), _file_nodes(reader),
                                 manifest, table)
    except (spike1.Spike1Error, OSError, ValueError):
        return None


#: PAD-2122: a Spike 3 multi-boot card (tools/spike3_emu/mks3multi.py) keeps image 0's games tree in
#: /games/pad/img0 and only LINKS spk/ to it, so the walk sees no spk/index at the top
_S3_MULTI_IMG0 = "pad/img0/"


def _image0_path(path):
    """A path as the card's first game has it, wherever a Spike 3 multi-boot
    card keeps that game."""
    path = path.lstrip("/")
    return path[len(_S3_MULTI_IMG0):] if path.startswith(_S3_MULTI_IMG0) \
        else path


def _spike3_multi_img0(nodes):
    """*nodes* as they are, or, for a Spike 3 multi-boot card's games partition (no ``spk/index`` of its own,
    image 0's under ``pad/img0/``), image 0's tree as if it were the card's: the machine's first game, as a
    Spike 2 multi-boot card's primary image is."""
    if any(p.startswith("spk/index/") for p in nodes):
        return nodes
    if not any(p.startswith(_S3_MULTI_IMG0 + "spk/index/") for p in nodes):
        return nodes
    n = len(_S3_MULTI_IMG0)
    return {p[n:]: nd for p, nd in nodes.items() if p.startswith(_S3_MULTI_IMG0)}


_judged = {}


def judge_print(info):
    """A remembered :func:`card_print` answer, judged by the table shipped
    NOW (PAD-2508): a card measured before the table knew its release was
    remembered as no official one.  ``None`` when the answer can't be told
    without the card: its index names a release on both boards and the answer
    is older than the ``board`` record."""
    if info.get("official") or not info.get("sidx"):
        return info
    table = load_table()
    key = (id(table), info["sidx"], info.get("print"), info.get("board"))
    if key not in _judged:
        board = info.get("board")
        named = releases_named(info["sidx"], table) if not board else [
            r for r in [table.get(release_key(info["sidx"],
                                              board == "spike3"))] if r]  # parity: dispatch, a release is keyed by its board
        if not named:
            return info
        hit = next((r for r in named if info.get("print") ==
                    release_print(info["sidx"], r)), None)
        if hit is None and len(named) > 1:
            _judged[key] = None
        else:
            rel = hit or (named[0] if named else None)
            _judged[key] = {"official": hit is not None,
                            "label": release_label(rel) if rel else ""}
    got = _judged[key]
    return None if got is None else dict(info, **got)


def _print_answer(sidx_path, nodes, manifest, table):
    sidx_name = os.path.basename(sidx_path).lower()
    release = release_for(sidx_name, table, manifest)
    paths = set(manifest) | set((release or {}).get("files") or {})
    pr = print_of(sidx_name, _print_files(nodes, manifest, paths))
    return {"print": pr, "sidx": sidx_name,
            "board": "spike3" if is_spike3(manifest) else "spike2",  # parity: dispatch, a release is keyed by its board
            "label": release_label(release) if release else "",
            "official": bool(release) and pr == release_print(sidx_name,
                                                              release)}


def card_files(reader, manifest, paths, deep=False, cancel=None, nodes=None):
    """``({path: (size, md5)}, stale)``: what the card really holds at each
    of *paths*, and how many of its own manifest records are out of date.

    The manifest is NOT the whole truth.  A build can leave the records of
    the files it changed as Stern wrote them: DragonRR's Heisei card replaced
    541 videos and kept every one's stock size and MD5 in its manifest, and
    PAD's own Spike 2 builds did the same for every video they copied on
    whole until PAD-1242.  So each file's size is taken
    from the filesystem (free: the walk already read the inodes), and a size
    that disagrees with the record marks the file changed.  With *deep*, the
    bytes of every file whose size still agrees are hashed as well, which
    also catches a same-size replacement (minutes on a spinning disk)."""
    cancel = cancel or (lambda: False)
    if nodes is None:
        nodes = _file_nodes(reader)
    out, stale = {}, 0
    for p in paths:
        node = nodes.get(p)
        rec = manifest.get(p)
        if node is None:
            continue                      # not on the card: deleted
        size = node["size"]
        if rec is not None and rec[0] == size and not deep:
            out[p] = rec
            continue
        if cancel():
            raise RuntimeError("cancelled")
        if rec is not None and rec[0] == size or deep:
            md5 = _md5_node(reader, node)
        else:
            md5 = "?" * 32                # another size: changed, unhashed
        out[p] = (size, md5)
        if rec is not None and (rec[0] != size or rec[1] != md5):
            stale += 1
    return out, stale


def check_walked(reader, found, table=None, deep=False, cancel=None):
    """The stock verdict for a partition already walked by
    ``info._walk_partition`` (*found*), read through *reader*.

    Returns a dict: ``status`` is ``"official"`` (every file matches the
    release Stern shipped), ``"modified"`` (it names an official release but
    files differ -- ``diff`` holds :func:`diff_manifest`'s counts),
    ``"unknown"`` (a release the table has no record of) or ``"unreadable"``
    (no manifest).  ``label`` is the release ("Godzilla LE 1.16"), ``stale``
    how many of the card's own manifest records disagree with its files,
    ``deep`` whether every file's bytes were hashed, and ``text`` the line
    the app shows."""
    node = found.get("sidx_node")
    if reader is None or node is None:
        return _unreadable("No Stern validation manifest on this card, so it "
                           "can't be checked against the official release.")
    sidx_name = os.path.basename(found.get("sidx_path") or "")
    try:
        manifest = sidx_mod.manifest_files(reader.read_file_bytes(node))
    except Exception:                                     # noqa: BLE001
        manifest = {}
    if not manifest:
        return _unreadable("The card's validation manifest can't be read, so "
                           "it can't be checked against the official "
                           "release.", sidx_name)
    table = load_table() if table is None else table
    release = release_for(sidx_name, table, manifest)
    if release is None:
        out = _unreadable("%s is not a release PAD has an official record "
                          "of, so it can't be checked against stock."
                          % sidx_name, sidx_name)
        out["status"] = "unknown"
        return out
    nodes = _spike3_multi_img0(_file_nodes(reader))
    files, stale = card_files(reader, manifest,
                              set(manifest) | set(release.get("files") or {}),
                              deep=deep, cancel=cancel, nodes=nodes)
    printed = _print_answer(sidx_name, nodes, manifest, table)

    def read_radium(rel):
        return reader.read_file_bytes(nodes[rel])

    label = release_label(release)
    videos = [_image0_path(v) for v in found.get("video_paths") or ()]
    diff = diff_manifest(release, files, videos,
                         radium_reader=read_radium)
    status = "official" if not diff["changed"] else "modified"
    text = describe(status, label, diff)
    if stale:
        # Not proof of who built it (PAD-1242): PAD's own Spike 2 builds left
        # the records of the videos they copied on whole as Stern's
        text += (" Its own manifest still lists %s as Stern's."
                 % _plural(stale, "changed file"))
    if status == "official" and not deep:
        text = ("Official %s - every file matches the card Stern released "
                "(by the card's manifest and file sizes)." % label)
    return {"status": status, "label": label, "diff": diff,
            "sidx": sidx_name, "stale": stale, "deep": bool(deep),
            "text": text, "print": printed["print"],
            "board": printed["board"]}


def _plural(n, word):
    return "%d %s%s" % (n, word, "" if n == 1 else "s")


def change_words(diff):
    """``["3 scenes", "12 pictures", "the sound bank"]`` for a diff."""
    bits = []
    if diff.get("scenes"):
        bits.append(_plural(diff["scenes"], "scene"))
    if diff.get("pictures"):
        bits.append(_plural(diff["pictures"], "picture"))
    if diff.get("videos"):
        bits.append(_plural(diff["videos"], "video"))
    if diff.get("sounds"):
        bits.append("the sound bank")
    if diff.get("music"):
        bits.append(_plural(diff["music"], "music bank"))
    if diff.get("program"):
        bits.append("the game program")
    if diff.get("other"):
        bits.append(_plural(diff["other"], "other file"))
    if diff.get("deleted"):
        bits.append("%s removed" % _plural(diff["deleted"], "file"))
    return bits


def describe(status, label, diff):
    """The one line: ``"Official Godzilla LE 1.16 - ..."`` or ``"Godzilla
    LE 1.16, modified: differs from the official card in 3 scenes, 12
    pictures, the sound bank."``."""
    if status == "official":
        return "Official %s - every file matches the card Stern released."             % label
    bits = change_words(diff or {})
    if not bits:
        bits = [_plural(len((diff or {}).get("changed") or ()), "file")]
    return "%s, modified: differs from the official card in %s."         % (label, ", ".join(bits))


# ---------------------------------------------------------------------------
# Checking a project folder (its pictures carry their own digests)
# ---------------------------------------------------------------------------

def project_pictures(assets_dir):
    """``(game_folder, digests)`` for the radium pictures a Spike extract
    named by their digest (``images/scene_textures/radium_images.txt``), or
    ``None`` when the project has no such manifest."""
    path = os.path.join(assets_dir, "images", "scene_textures",
                        "radium_images.txt")
    try:
        with open(path, "r", encoding="utf-8") as f:
            lines = f.read().splitlines()
    except OSError:
        return None
    out = set()
    folder = ""
    for line in lines:
        if not line or line.startswith("#"):
            continue
        cols = line.split("	")
        if not folder and len(cols) > 1:
            folder = cols[1].lstrip("/").split("/", 1)[0]
        stem = os.path.splitext(cols[0].rsplit("/", 1)[-1])[0]
        tail = stem.rsplit("_", 1)[-1]
        if len(tail) == PICTURE_DIGITS and all(
                c in "0123456789abcdef" for c in tail):
            out.add(tail)
    return folder, out


def sidx_for(folder, version):
    """The ``.sidx`` name of *folder* at *version*: ``("godzilla_le",
    "1.16.0")`` -> ``"godzilla_le-1_16_0.sidx"``."""
    return "%s-%s.sidx" % (folder, (version or "").replace(".", "_"))


def check_project(assets_dir, table=None):
    """Was the project at *assets_dir* extracted from the official card?

    The verdict the extract stamped from the card's own manifest (it covers
    sounds, videos and the program too) is the answer when the project has
    one.  Older projects are answered from their pictures: an extract names
    each radium picture by its digest ON THE CARD it came from, so a picture
    the official release doesn't have came off a modified card.

    Returns ``{"status", "label", "text"}`` -- ``status`` ``"official"``,
    ``"modified"`` or ``"unknown"`` (nothing to go on: not a Spike extract,
    or a release PAD has no record of)."""
    from ...core.extract_source import read_extract_source
    unknown = {"status": "unknown", "label": "", "text": ""}
    rec = read_extract_source(assets_dir) or {}
    stamped = rec.get("stock")
    table = load_table() if table is None else table
    if isinstance(stamped, dict) and stamped.get("status") in (
            "official", "modified") and not _other_boards(
                assets_dir, stamped, rec, table):
        return {"status": stamped["status"],
                "label": stamped.get("label") or "",
                "text": stamped.get("text") or ""}
    got = project_pictures(assets_dir)
    if got is None or not got[0] or not got[1]:
        return unknown
    folder, pics = got
    version = rec.get("card_version") or ""
    release = _the_projects(assets_dir, releases_named(
        sidx_for(folder, version), table), rec) if version else None
    if release is None:
        # No version stamp: only an exact match can be named.
        release = _the_projects(assets_dir, [
            r for r in table.values() if r.get("folder") == folder
            and pics <= picture_set(r)], rec)
        if release is None:
            return unknown
    label = release_label(release)
    extra = len(pics - picture_set(release))
    if not extra:
        return {"status": "official", "label": label,
                "text": "Extracted from the official %s card." % label}
    return {"status": "modified", "label": label,
            "text": "Extracted from a modified %s card: %s." % (
                label, "1 picture is not the official one" if extra == 1
                else "%d pictures are not the official ones" % extra)}


# ---------------------------------------------------------------------------
# What a project's extract holds that the official card doesn't (PAD-427)
# ---------------------------------------------------------------------------

def _the_projects(assets_dir, releases, rec=None):
    """The one of *releases* the project at *assets_dir* is an extract of, or
    ``None`` for an empty list.  Two only when Stern gave a game's Spike 2 and
    Spike 3 release one name: the one more of the project's files came from
    (their paths and sizes on the card, and its pictures' digests), and on a
    tie the board the extracted card's file name says."""
    if len(releases) < 2:
        return releases[0] if releases else None
    rows = [(c, s) for m in ("video/manifest.txt", "images/manifest.txt")
            for _o, c, s in _manifest_rows(assets_dir, m)]
    pics = (project_pictures(assets_dir) or ("", set()))[1]
    named3 = "_spike3" in str((rec or {}).get("input_name") or "").lower()

    def fit(rel):
        files = rel.get("files") or {}
        n = sum(1 for c, s in rows
                if c in files and s in (None, int(files[c][0])))
        return (n + len(pics & picture_set(rel)), is_spike3(files) == named3)  # parity: dispatch, a release is keyed by its board
    return max(releases, key=fit)


def _other_boards(assets_dir, stamped, rec, table):
    """Was the project's stock stamp measured against the other board's
    release of the same name?  (Before PAD-2508 the Spike 3 Star Wars Home
    Edition card was held against the Spike 2 one, and read as modified.)"""
    named = releases_named(stamped.get("sidx"), table)
    if len(named) < 2 or stamped.get("status") != "modified":
        return False
    mine = _the_projects(assets_dir, named, rec)
    return stamped.get("label") != release_label(mine)


def project_release(assets_dir, table=None):
    """``(sidx_name, release)`` the project at *assets_dir* is of, or
    ``(None, None)``: its lineage's release, else the extract's stock
    stamp, else the picture folder at the stamped ``card_version``."""
    from ...core.extract_source import read_extract_source
    from ...core import lineage
    table = load_table() if table is None else table
    names = [((lineage.read_lineage(assets_dir) or {}).get("stock")
              or {}).get("sidx")]
    rec = read_extract_source(assets_dir) or {}
    names.append((rec.get("stock") or {}).get("sidx")
                 if isinstance(rec.get("stock"), dict) else None)
    got = project_pictures(assets_dir)
    if got and got[0] and rec.get("card_version"):
        names.append(sidx_for(got[0], rec["card_version"]))
    for name in names:
        release = _the_projects(assets_dir, releases_named(name, table), rec)
        if release is not None:
            return os.path.basename(name).lower(), release
    # No version recorded (an extract older than the stamps, or a custom
    # card's name): the table holds one release per title, the latest, so
    # the title folder names it -- unless the card's file name says it is
    # another version.
    folder = (got or ("", ()))[0] or next(
        (card.split("/", 1)[0] for rel_manifest in (
            "video/manifest.txt", "images/manifest.txt")
         for _o, card, _s in _manifest_rows(assets_dir, rel_manifest)
         if "/" in card), "")
    from ...core.extract_source import version_hint_from_name
    hint = (version_hint_from_name(rec.get("input_name")) or "").split(" ")[0]
    of_title = [r for r in table.values()
                if folder and r.get("folder") == folder
                and (not hint or hint == r.get("version"))]
    release = _the_projects(assets_dir, of_title, rec)
    return next(((n, r) for n, r in table.items() if r is release),
                (None, None))


def _manifest_rows(assets_dir, rel_manifest):
    """``[(output, card path without the leading /, bytes or None)]``."""
    path = os.path.join(assets_dir, *rel_manifest.split("/"))
    out = []
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                cols = line.rstrip("\n").split("\t")
                if not line.strip() or line.startswith("#") or len(cols) < 2:
                    continue
                try:
                    size = int(cols[2]) if len(cols) > 2 else None
                except ValueError:
                    size = None
                out.append((cols[0].strip(), cols[1].strip().lstrip("/"),
                            size))
    except (OSError, UnicodeDecodeError):
        return []
    return out


def project_off_stock(assets_dir, table=None):
    """Which of the project's EXTRACTED files are not the official card's:
    what the card it was extracted from already carried, measured against
    the release Stern shipped rather than against that card.

    Reads nothing but the project's own sidecars: each clip and loose
    picture is a byte copy of its card file, so its baseline MD5
    (``.checksums.md5``, taken at extract) is compared with the release's
    record; a scene texture is decoded, so its card size (the extract's
    manifest) is compared; a radium picture is named by its digest.

    Returns ``{"label", "videos", "pictures", "files"}`` -- counts, and the
    project-relative paths that differ -- or ``None`` when there is no
    official record to measure against."""
    from ...core.checksums import read_baseline_any
    sidx_name, release = project_release(assets_dir, table)
    if release is None:
        return None
    stock = release.get("files") or {}
    base = read_baseline_any(assets_dir) or {}
    files = []

    def by_md5(rel, card):
        rec, md5 = stock.get(card), base.get(rel)
        return rec is not None and md5 is not None and \
            md5[:FILE_DIGITS] != rec[1]

    n_vid = 0
    for name, card, _size in _manifest_rows(assets_dir, "video/manifest.txt"):
        if by_md5("video/" + name, card):
            n_vid += 1
            files.append("video/" + name)
    n_pic = 0
    for out, card, _size in _manifest_rows(assets_dir, "images/manifest.txt"):
        if by_md5("images/" + out, card):
            n_pic += 1
            files.append("images/" + out)
    for out, card, size in _manifest_rows(
            assets_dir, "images/scene_textures/manifest.txt"):
        rec = stock.get(card)
        if rec is not None and size is not None and size != int(rec[0]):
            n_pic += 1
            files.append("images/" + out)
    stock_pics = picture_set(release)
    for out, _card, _size in _manifest_rows(
            assets_dir, "images/scene_textures/radium_images.txt"):
        stem = os.path.splitext(out.rsplit("/", 1)[-1])[0]
        tail = stem.rsplit("_", 1)[-1]
        if len(tail) == PICTURE_DIGITS and tail not in stock_pics:
            n_pic += 1
            files.append("images/" + out)
    return {"label": release_label(release), "videos": n_vid,
            "pictures": n_pic, "files": sorted(set(files))}


def off_stock_words(got):
    """``"533 videos and 26 pictures differ from the official Godzilla LE
    1.16 card"``, or ``""`` when nothing does."""
    if not got:
        return ""
    bits = []
    if got["videos"]:
        bits.append(_plural(got["videos"], "video"))
    if got["pictures"]:
        bits.append(_plural(got["pictures"], "picture"))
    if not bits:
        return ""
    return "%s %s from the official %s card" % (
        " and ".join(bits), "differs" if sum(
            (got["videos"], got["pictures"])) == 1 else "differ",
        got["label"])


# ---------------------------------------------------------------------------
# Is this card's CONTENT the project's?  (Simon, 2026-11-28, the Select card
# tab's "Existing extraction" box: "Yes, tighten it" - a folder matched by the
# card's file name and size alone is checked against what is on the card.)
# ---------------------------------------------------------------------------

def card_matches_project(card_path, assets_dir):
    """Does the card at *card_path* hold the files the project at *assets_dir*
    was extracted from?  ``True`` / ``False``, or ``None`` when there is
    nothing to compare (not a Spike 2 card, or a project with no manifests).

    One metadata walk of the card plus its ``.sidx`` (as :func:`card_print`):
    every clip and loose picture the extract copied (``video/manifest.txt``,
    ``images/manifest.txt``) must be on the card at the size the extract
    recorded, with the card's own record of its MD5 the one the extract's
    baseline took of the copy.  The release index must be the one the extract
    stamped, when it stamped one.  Opens the image: call off the UI thread."""
    from ...core.checksums import read_baseline_any
    from ...core.extract_source import read_extract_source
    from .explorer import CardImage
    rows = [("video/" + o, c, s) for o, c, s in
            _manifest_rows(assets_dir, "video/manifest.txt")]
    rows += [("images/" + o, c, s) for o, c, s in
             _manifest_rows(assets_dir, "images/manifest.txt")]
    if not rows:
        return None
    rec = read_extract_source(assets_dir) or {}
    stamped = (rec.get("stock") or {}).get("sidx") if isinstance(
        rec.get("stock"), dict) else None
    base = read_baseline_any(assets_dir) or {}
    with CardImage(card_path) as card:
        parts = [pt for pt in card.partitions() if pt.browsable]
        parts.sort(key=lambda pt: pt.size, reverse=True)
        for pt in parts:
            reader = card.reader(pt.index)
            nodes = _file_nodes(reader)
            from .info import index_name
            name = index_name(p[len("spk/index/"):] for p in nodes
                              if p.startswith("spk/index/")
                              and p.count("/") == 2)
            if not name:
                continue
            if stamped and os.path.basename(stamped).lower() != name.lower():
                return False
            try:
                manifest = sidx_mod.manifest_files(
                    reader.read_file_bytes(nodes["spk/index/" + name]))
            except Exception:                             # noqa: BLE001
                manifest = {}
            for rel, path, size in rows:
                node = nodes.get(path)
                if node is None:
                    return False
                if size is not None and int(node["size"]) != int(size):
                    return False
                got, md5 = manifest.get(path), base.get(rel)
                if (got is not None and md5 and int(got[0]) == int(node["size"])
                        and md5[:FILE_DIGITS] != got[1][:FILE_DIGITS]):
                    return False
            return True
    return None
