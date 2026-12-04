"""Stern Spike 2: the project a card was built from, on the card itself (core/project_bundle).

Simon (2026-12-04): "I don't really understand how on earth we can lose settings etc.. when the entire build was
created by PAD itself. Can we fix this?" - after a Write, :func:`put_on_card` puts the project's bundle in
``/games/.pad_project`` (the games partition, outside the game's own folder: the game never looks there and its
validation never checks it), with the UNDO data: the original bytes of everything the Write changed on the card, so
the very card the author started from can be made again from the built one (:func:`rebuild_original`). An Extract of
a card that carries its project restores it (:func:`read_from_card`, then core/project_bundle.restore_files).

Simon's choices (2026-12-04): on for every Write, off for a Write built for sharing unless the author ticks it; the
undo data goes on only when the card has room (a restore then asks for the official release); a Write never fails
because the project did not fit - it says so and the card is written without it.
"""
import os
import shutil
import tempfile

from ...core import project_bundle as PB

#: The sidecar's switch: True / False, or absent (on, except for a Write built for sharing)
SWITCH_KEY = "project_on_card"
#: Free space the games partition keeps after the project goes on (the machine's own updater unpacks into /games)
HEADROOM = 256 * 1024 * 1024                          # card_size.FIT_SPARE


def wanted(project):
    """Whether a Write of *project* carries the project: the author's tick, else on unless built for sharing."""
    from ...core import staged_changes
    try:
        v = staged_changes.load(project).get(SWITCH_KEY)
    except Exception:                                   # noqa: BLE001
        v = None
    if v is not None:
        return bool(v)
    try:
        from ...core import card_extras
        return not card_extras.load_share(project)      # PAD-1531's "built for sharing"
    except Exception:                                   # noqa: BLE001 - no sharing switch: on
        return True


def set_wanted(project, on):
    from ...core import staged_changes
    data = staged_changes.load(project)
    data[SWITCH_KEY] = bool(on)
    staged_changes.save(project, data)


def replaced_rels(project):
    """The project's extracted files a Write stages from a picked file (the Replace tabs' picks)."""
    from ...core import staged_changes
    try:
        data = staged_changes.load(project)
    except Exception:                                   # noqa: BLE001
        return set()
    out = set()
    for k in ("audio", "video", "image"):
        v = data.get(k)
        if isinstance(v, dict):
            out |= {str(r).replace("\\", "/") for r in v}
    return out


def _p3_offset():
    from . import card_size
    return card_size.P3_START * card_size.SECTOR


def put_on_card(output, assets_dir, log=None, cancel=None):
    """Put *assets_dir*'s project (and, room allowing, the undo data) on the built card *output*; restamps the build
    record. Returns a short note for the Write's summary ("" when nothing went on)."""
    from . import engine
    log = log or (lambda *a, **k: None)
    rec = engine.read_build_manifest(output) or {}
    if not rec.get("complete"):
        return ""
    from ...core import pad_temp
    work = pad_temp.mkdtemp(prefix="pad_project_")
    try:
        bundle = os.path.join(work, "bundle")
        try:
            man = PB.assemble(assets_dir, bundle, replaced=replaced_rels(assets_dir), log=log)
        except PB.BundleError as e:
            log(str(e), "warning")
            return ""
        _check(cancel)
        project_bytes = PB.bundle_size(bundle)
        undo_dir = os.path.join(work, "undo")
        try:
            undo, undo_bytes = undo_entries(output, rec, undo_dir, log)
        except Exception as e:                          # noqa: BLE001 - no undo data: a restore asks for the original
            log("The original card's bytes could not be kept with the project (%s); a restore of this card will ask "
                "for the official card image." % e, "info")
            undo, undo_bytes = None, 0
        _check(cancel)
        free = _free_bytes(output)
        if project_bytes + HEADROOM > free:
            log("The project was not put on the card: it needs %s and the card has %s free (%s of it kept for the "
                "game's own updates). Build for a bigger SD card to carry it."
                % (PB._size_words(project_bytes), PB._size_words(free), PB._size_words(HEADROOM)), "warning")
            return ""
        if undo is not None and project_bytes + undo_bytes + HEADROOM > free:
            log("The original card's bytes (%s) did not fit beside the project, so they were left off: a restore "
                "of this card asks for the official card image." % PB._size_words(undo_bytes), "info")
            undo = None
        if undo is not None:
            for n in os.listdir(undo_dir):
                dst = os.path.join(bundle, n)
                if not os.path.exists(dst):
                    shutil.move(os.path.join(undo_dir, n), dst)
        man["undo"] = undo
        man["original"] = _original_id(rec)
        PB._write_json(os.path.join(bundle, PB.MANIFEST), man)
        _write(output, bundle, log)
        rec = engine.read_build_manifest(output) or rec
        rec["output"] = engine._file_stamp(output)
        rec[SWITCH_KEY] = {"bytes": PB.bundle_size(bundle), "undo": undo is not None}
        engine._write_build_manifest(output, rec)
        note = "the project (%s%s)" % (PB._size_words(PB.bundle_size(bundle)),
                                      ", with the original card's bytes" if undo is not None else "")
        log("The card carries its project: %s." % note, "info")
        return note
    finally:
        shutil.rmtree(work, ignore_errors=True)


def _check(cancel):
    if cancel is not None and cancel():
        from .card_size import Cancelled
        raise Cancelled()


def _original_id(rec):
    """What names the card the build was made from, without where it was: its name, size and fingerprint."""
    stock = rec.get("stock") or {}
    lin = rec.get("lineage") or {}
    return {"name": os.path.basename(str(stock.get("path") or "")), "size": stock.get("size"),
            "print": lin.get("parent") or (rec.get("stock_print") if isinstance(rec.get("stock_print"), str) else None)}


def _free_bytes(output):
    from . import card_size
    sp = card_size.read_space(output)
    return int(sp.free) * int(sp.block_size)


def undo_entries(output, rec, out_dir, log):
    """The original bytes of everything the build at *output* changed on the system and games partitions, as
    pieces in *out_dir*: ``([{path, kind, piece?, ranges?, size?}], bytes)``. ``kind``: ``file`` (the original file
    whole), ``ranges`` (the original bytes of the ranges the build patched in place) or ``absent`` (the build added
    it)."""
    from ...core import remote_send as RS
    os.makedirs(out_dir, exist_ok=True)
    pieces = PB._Pieces(out_dir)
    plan = RS._open_spike2(output, rec, log)
    entries = []
    try:
        for op in plan.ops:
            out_t, src_t = plan.trees[RS._mount_of(op.path)]
            s = src_t.get(op.path)
            if op.kind == "patch":
                data = b"".join(stock or b"" for _off, _built, stock in op.ranges)
                e = pieces.add_bytes(data, op.path)
                entries.append({"path": op.path, "kind": "ranges", "piece": e["piece"],
                                "ranges": [[int(off), len(stock or b"")] for off, _b, stock in op.ranges]})
                continue
            if s is None:
                entries.append({"path": op.path, "kind": "absent", "dir": op.kind == "mkdir"})
                continue
            if s[0] == "file":
                tmp = os.path.join(out_dir, ".part")
                with open(tmp, "wb") as f:
                    for _off, chunk in src_t.chunks(s[1]):
                        f.write(chunk)
                e = pieces.add_file(tmp, op.path)
                os.remove(tmp)
                node = s[1]
                entries.append({"path": op.path, "kind": "file", "piece": e["piece"], "size": e["size"],
                                "mode": int(node["mode"]) & 0o7777, "uid": node["uid"], "gid": node["gid"]})
            elif s[0] == "symlink":
                entries.append({"path": op.path, "kind": "link", "target": src_t.link(s[1]).decode("utf-8", "replace")
                                if isinstance(src_t.link(s[1]), bytes) else src_t.link(s[1])})
    finally:
        plan.close()
    return entries, pieces.total


def _write(output, bundle, log):
    """Copy every file of *bundle* into ``/.pad_project`` of the games partition of *output*; pieces an earlier
    Write left there that this bundle does not use are emptied."""
    from ...core import ext4_grow
    off = _p3_offset()
    have = set(os.listdir(bundle))
    jobs = [("%s/%s" % (PB.CARD_DIR, n), os.path.join(bundle, n)) for n in sorted(have) if n != PB.MANIFEST]
    stale = [n for n in _on_card_names(output) if n not in have]
    empty = None
    if stale:
        empty = os.path.join(bundle, ".empty")
        open(empty, "wb").close()
        jobs += [("%s/%s" % (PB.CARD_DIR, n), empty) for n in stale]
    jobs.append(("%s/%s" % (PB.CARD_DIR, PB.MANIFEST), os.path.join(bundle, PB.MANIFEST)))  # last: a whole bundle
    epoch = ext4_grow.partition_epoch(output, off)
    ext4_grow.grow_files_pinned(output, off, jobs, epoch, log=log)
    if empty:
        os.remove(empty)


def _reader(f, size=None):
    from .ext4 import Ext4Reader
    off = _p3_offset()
    if size is None:
        f.seek(0, os.SEEK_END)
        size = f.tell()
    return Ext4Reader(f, off, size - off)


def _on_card_names(image):
    """The file names in ``/.pad_project`` of *image*'s games partition (none when there is no such folder)."""
    try:
        with open(image, "rb") as f:
            r = _reader(f)
            return [rel.split("/", 1)[1] for rel, kind, _ino, _node in r.iter_tree()
                    if kind == "file" and rel.startswith(PB.CARD_DIR + "/") and rel.count("/") == 1]
    except Exception:                                   # noqa: BLE001 - not a Spike 2 card, or none there
        return []


def card_manifest(image):
    """The manifest of the project card image *image* carries, or None (no project on it, or not a Spike 2 card)."""
    import json
    try:
        with open(image, "rb") as f:
            r = _reader(f)
            for rel, kind, _ino, node in r.iter_tree():
                if kind == "file" and rel == "%s/%s" % (PB.CARD_DIR, PB.MANIFEST):
                    data = b"".join(chunk for _off, chunk in r.read_file_chunks(node))
                    return json.loads(data.decode("utf-8"))
    except Exception:                                   # noqa: BLE001
        return None
    return None


def carries_project(image):
    """True when the card image *image* carries a project (its ``/.pad_project/manifest.json``)."""
    return PB.MANIFEST in _on_card_names(image)


def read_from_card(image, dst):
    """Copy the project bundle of card image *image* into folder *dst*; returns its manifest."""
    os.makedirs(dst, exist_ok=True)
    with open(image, "rb") as f:
        r = _reader(f)
        for rel, kind, _ino, node in r.iter_tree():
            if kind != "file" or not rel.startswith(PB.CARD_DIR + "/") or rel.count("/") != 1:
                continue
            name = rel.split("/", 1)[1]
            if name in ("", ".", "..") or "\\" in name or ":" in name:
                continue                                # PAD-1905 review: never a name outside dst
            if node["size"] == 0 and name != PB.MANIFEST:
                continue                                # a piece an earlier Write left, emptied
            with open(os.path.join(dst, name), "wb") as out:
                for _off, chunk in r.read_file_chunks(node):
                    out.write(chunk)
    return PB.read_manifest(dst)


def rebuild_original(built, bundle_dir, out_image, log=None):
    """Make the card the author started from: a copy of *built* at *out_image* with the undo data of the bundle in
    *bundle_dir* put back (every file and patched range the Write changed). Raises :class:`PB.BundleError` when the
    bundle has no undo data (the official card image is needed instead)."""
    from ...core import ext4_grow
    from ...core import remote_send as RS
    log = log or (lambda *a, **k: None)
    man = PB.read_manifest(bundle_dir)
    undo = man.get("undo")
    if not undo:
        raise PB.BundleError("This card's project was written without the original card's bytes.")
    shutil.copyfile(built, out_image)
    jobs = {RS.ROOT: [], RS.GAMES: []}
    ranges = []
    for e in undo:
        mount = RS._mount_of(e["path"])
        rel = e["path"][len(mount):].lstrip("/") if mount != "/" else e["path"].lstrip("/")
        if e["kind"] == "file":
            jobs[mount].append((rel, os.path.join(bundle_dir, e["piece"])))
        elif e["kind"] == "ranges":
            ranges.append((mount, rel, e))
    # what the Write added goes again, and so does the project's own folder (the original card had neither)
    gone = {RS.ROOT: [], RS.GAMES: ["%s/%s" % (PB.CARD_DIR, n) for n in _on_card_names(out_image)]
            + [PB.CARD_DIR + "/"]}
    for e in undo:
        if e["kind"] == "absent":
            mount = RS._mount_of(e["path"])
            rel = e["path"][len(mount):].lstrip("/") if mount != "/" else e["path"].lstrip("/")
            gone[mount].append(rel + "/" if e.get("dir") else rel)
    parts = {n: (start, size) for n, start, size in _partitions(out_image)}
    for mount, n in ((RS.ROOT, 2), (RS.GAMES, 3)):
        off = parts[n][0]
        epoch = ext4_grow.partition_epoch(out_image, off)
        if jobs[mount]:
            ext4_grow.grow_files_pinned(out_image, off, jobs[mount], epoch, log=log)
        if gone[mount]:
            ext4_grow.remove_paths(out_image, off, gone[mount], epoch, log=log)
    if ranges:
        _put_ranges(out_image, parts, ranges, bundle_dir)
    log("Made the original card again from the built one (%d file(s) and %d patched file(s) put back)."
        % (sum(len(v) for v in jobs.values()), len(ranges)), "info")
    return out_image


def _partitions(image):
    """``[(number, byte offset, byte size)]`` of the card image's partitions."""
    from ...core import remote_send as RS
    return [(p[0], p[2], p[3]) for p in RS._partitions(image)]


def _put_ranges(image, parts, ranges, bundle_dir):
    """Write the original bytes of patched ranges back in place (the file's blocks are where the build left them)."""
    from ...core import remote_send as RS
    from .ext4 import Ext4Reader
    with open(image, "r+b") as f:
        for mount, rel, e in ranges:
            n = 2 if mount == RS.ROOT else 3
            off, size = parts[n]
            r = Ext4Reader(f, off, size)
            node = None
            for path, kind, _ino, nd in r.iter_tree():
                if path == rel and kind == "file":
                    node = nd
                    break
            if node is None:
                raise PB.BundleError("a patched file of the original card is missing on this card (%s)" % rel)
            with open(os.path.join(bundle_dir, e["piece"]), "rb") as p:
                data = p.read()
            at = 0
            runs = list(r.mapped_ranges(node))
            for file_off, length in e["ranges"]:
                _write_file_range(f, runs, file_off, data[at:at + length], r.block_size)
                at += length


def _write_file_range(f, runs, file_off, data, block_size):
    """Write *data* at byte *file_off* of a file whose blocks are *runs* ``[(file_off, disk_off, n)]``."""
    pos = 0
    while pos < len(data):
        want = file_off + pos
        for r_off, d_off, n in runs:
            if r_off <= want < r_off + n:
                k = min(len(data) - pos, r_off + n - want)
                f.seek(d_off + (want - r_off))
                f.write(data[pos:pos + k])
                pos += k
                break
        else:
            raise PB.BundleError("a patched range lies outside its file's blocks")
