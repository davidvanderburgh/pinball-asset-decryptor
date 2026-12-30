"""Stern Spike 2 and Spike 3: the project a card was built from, on the card itself (core/project_bundle).

Simon (2026-12-04): "I don't really understand how on earth we can lose settings etc.. when the entire build was
created by PAD itself. Can we fix this?" - after a Write, :func:`put_on_card` puts the project's bundle in
``/games/.pad_project`` (the games partition, outside the game's own folder: the game never looks there and its
validation never checks it), with the UNDO data: the original bytes of everything the Write changed on the card, so
the very card the author started from can be made again from the built one (:func:`rebuild_original`). An Extract of
a card that carries its project restores it (:func:`read_from_card`, then core/project_bundle.restore_files).

Simon's choices (2026-12-04): on for every Write, off for a Write built for sharing unless the author ticks it; the
undo data goes on only when the card has room (a restore then asks for the official release); a Write never fails
because the project did not fit - it says so and the card is written without it.

PAD-2146: a Spike 3 card carries it too, in ``/games/.pad_project`` of its encrypted games volume (p6, LUKS2 over
ext4), put on through the volume's own key as the Spike 3 Write's grown files are. A Spike 3 card never carries the
undo data (its Write is not a Spike 2 tree diff): a restore of its whole project asks for the card it was built from.
"""
import contextlib
import os
import shutil
import tempfile

from ...core import kept_bundle
from ...core import project_bundle as PB
from ...core.project_carrier import (DEFAULT_LEVEL, LEVELS, SWITCH_KEY, level, replaced_rels, set_level,  # noqa: F401
                                     set_wanted, wanted)

#: Free space the games partition keeps after the project goes on (the machine's own updater unpacks into /games)
HEADROOM = 256 * 1024 * 1024                          # card_size.FIT_SPARE
#: Simon (2026-12-05: "we need three options - absolute minimum to make the card work on the machine / Standard - able
#: to extract the card and reform but not project kind of stuff - however this would include the ability to change
#: themes properly. Ability to add modes, edit them and so on. / Full"):
#: - "minimum": nothing beside the game;
#: - "standard": the settings only (core/project_bundle.assemble_settings) - an Extract of the card restores them over
#:   the card's own files; none of the author's own files go;
#: - "full": the whole project with the author's picked files and, room allowing, the original card's bytes.
#: Simon (2026-12-05): "Generally all settings which are in PAD should be included in the write unless the writer
#: check the all off button" - Standard for every Write, built for sharing too (it carries none of the author's files)
#: PAD-2482: every maker's Write offers the same three, so the choice itself lives in core/project_carrier


#: Simon (2026-12-05: co-op media - "Provide another check box for this please"): the Standard level carries the co-op
#: characters' pictures, clips and sounds (the project's ``coop/`` folder) too. Off unless ticked: they are the
#: author's own files.
COOP_KEY = "project_on_card_coop"


def coop_media(project):
    from ...core import staged_changes
    try:
        return staged_changes.load(project).get(COOP_KEY) is True
    except Exception:                                   # noqa: BLE001
        return False


def set_coop_media(project, on):
    from ...core import staged_changes
    data = staged_changes.load(project)
    if on:
        data[COOP_KEY] = True
    else:
        data.pop(COOP_KEY, None)
    staged_changes.save(project, data)


#: Simon (2026-12-21: "Behind a tick"): the Standard level carries the Split Flipper Battle's own pictures, music and
#: sounds (the project's ``battle/`` folder, plugins/stern/split_battle.ASSET_DIR) too. Off unless ticked, as the
#: co-op media: they are the author's own files. The battle's settings always go.
BATTLE_KEY = "project_on_card_battle"


def battle_media(project):
    from ...core import staged_changes
    try:
        return staged_changes.load(project).get(BATTLE_KEY) is True
    except Exception:                                   # noqa: BLE001
        return False


def set_battle_media(project, on):
    from ...core import staged_changes
    data = staged_changes.load(project)
    if on:
        data[BATTLE_KEY] = True
    else:
        data.pop(BATTLE_KEY, None)
    staged_changes.save(project, data)


def _p3_offset():
    from . import card_size
    return card_size.P3_START * card_size.SECTOR


#: the room a bundle takes on the card past its own bytes: each file rounded up to a 4 KiB block, and this much more
#: for folders and the file system's own records
CARD_SLACK = 16 * 1024 * 1024


def card_room(bundle):
    """The bytes the bundle folder *bundle* takes on the card's ext4 games partition (each file in whole blocks)."""
    total = CARD_SLACK
    for root, _dirs, names in os.walk(bundle):
        for n in names:
            try:
                size = os.path.getsize(os.path.join(root, n))
            except OSError:
                continue
            total += -(-size // 4096) * 4096
    return total


class Prepared:
    """A project bundled BEFORE the build (:func:`prepare`): its folder and the room it takes on the card, so a build
    made as small as it can be keeps that room free for it (engine.write_image ``project_room``)."""

    def __init__(self, lvl, work, bundle, room, keep=None):
        self.lvl, self.work, self.bundle, self.room, self.keep = lvl, work, bundle, room, keep

    def close(self):
        if self.keep is not None:                       # the project's kept bundle: let go, not removed
            self.keep.close()
        shutil.rmtree(self.work, ignore_errors=True)


def prepare(assets_dir, log=None, cancel=None, lvl=None):
    """Simon (2026-12-07): "Nathan sets 1GB - connected?" - yes.  A Write made "as small as it can be" with 1 GB kept
    free cut the games partition before the project went on, so Nathan's whole project (14 GB) found 1 GB and the card
    carried nothing.  So the project is bundled here, after the Write's Stage step (the project's files are final) and
    before the build, and the build's fit keeps :attr:`Prepared.room` free for it.

    "full": the whole bundle, made now and put on as it is.  "standard": its settings, measured now (they are made
    again after the build, which writes some of what they carry) with room to spare.  Returns None for "minimum" or
    when nothing can be bundled (said in the log; the build goes on)."""
    log = log or (lambda *a, **k: None)
    lvl = lvl or level(assets_dir)
    if lvl == "minimum" or not os.path.isdir(assets_dir):
        return None
    from ...core import pad_temp
    work = pad_temp.mkdtemp(prefix="pad_project_")
    bundle, keep = os.path.join(work, "bundle"), None
    try:
        if lvl == "full":
            _man, bundle, keep = PB.assemble_kept(assets_dir, bundle, replaced=replaced_rels(assets_dir), log=log)
            room = card_room(bundle)
        else:
            PB.assemble_settings(assets_dir, bundle, log=lambda *a, **k: None, dirs=_settings_dirs(assets_dir))
            room = 2 * card_room(bundle)                # made again after the build: room for it to grow
        _check(cancel)
        return Prepared(lvl, work, bundle, room, keep)
    except PB.BundleError as e:
        log(str(e), "warning")
    except Exception as e:                              # noqa: BLE001 - measured after the build instead
        if keep is not None:
            keep.close()
        if type(e).__name__ == "Cancelled":
            shutil.rmtree(work, ignore_errors=True)
            raise
        log("The project could not be measured before the build (%s); it is put on after it, if it fits." % e,
            "info")
    shutil.rmtree(work, ignore_errors=True)
    return None


def _settings_dirs(assets_dir):
    return (PB.SETTINGS_DIRS + ((PB.COOP_DIR,) if coop_media(assets_dir) else ())
            + ((PB.BATTLE_DIR,) if battle_media(assets_dir) else ()))


def put_on_card(output, assets_dir, log=None, cancel=None, lvl=None, prepared=None):
    """Put *assets_dir*'s project at level *lvl* (:data:`LEVELS`; None: the project's own :func:`level`) on the built
    card *output*: "full" is the whole project and, room allowing, the undo data; "standard" the settings only.
    *prepared* (:func:`prepare`): the bundle made before the build, used as it is for "full".
    Restamps the build record. Returns a short note for the Write's summary ("" when nothing went on).

    Simon (2026-12-07): "Even standard ... should be able to recreate the install - just doesn't have the original
    files": a whole project that does not fit puts the settings on instead (said in the log and the summary), never
    nothing."""
    from . import engine
    log = log or (lambda *a, **k: None)
    lvl = lvl or (prepared.lvl if prepared is not None else level(assets_dir))
    if lvl == "minimum":
        return ""
    rec = engine.read_build_manifest(output) or {}
    if not rec.get("complete"):
        return ""
    from ...core import pad_temp
    work, keep = pad_temp.mkdtemp(prefix="pad_project_"), None
    try:
        bundle = os.path.join(work, "bundle")
        if lvl == "standard":
            kept_bundle.drop(assets_dir)                # the whole project no longer goes on: gigabytes for nothing
            return _put_settings(output, assets_dir, bundle, rec, log, cancel)
        if prepared is not None and prepared.lvl == "full" and os.path.isdir(prepared.bundle):
            bundle = prepared.bundle
            man = PB.read_manifest(bundle)
        else:
            # PAD-1939: a project that cannot fit is not bundled to find out (8 minutes for 19 GB)
            free = _room(output)
            try:
                floor = PB.size_floor(assets_dir, replaced=replaced_rels(assets_dir))
            except Exception:                           # noqa: BLE001 - bundled and measured instead
                floor = 0
            if floor + HEADROOM > free:
                return _too_big(output, assets_dir, work, rec, log, cancel, floor, free, "at least ")
            try:
                man, bundle, keep = PB.assemble_kept(assets_dir, bundle, replaced=replaced_rels(assets_dir), log=log)
            except PB.BundleError as e:
                log(str(e), "warning")
                return ""
        _check(cancel)
        project_bytes = PB.bundle_size(bundle)
        free = _room(output)
        if project_bytes + HEADROOM > free:
            return _too_big(output, assets_dir, work, rec, log, cancel, project_bytes, free)
        undo_dir = os.path.join(work, "undo")
        try:
            # parity: a Spike 3 card is encrypted and keeps no undo data
            if is_spike3(output):
                raise PB.BundleError("a Spike 3 card does not keep them")
            held = prepared.keep if keep is None and prepared is not None else keep
            undo, undo_bytes, undo_dir = _undo_kept(output, rec, undo_dir, log, held)
        except Exception as e:                          # noqa: BLE001 - no undo data: a restore asks for the original
            log("The original card's bytes could not be kept with the project (%s); a restore of this card will ask "
                "for the official card image." % e, "info")
            undo, undo_bytes = None, 0
        _check(cancel)
        if undo is not None and project_bytes + undo_bytes + HEADROOM > free:
            log("The original card's bytes (%s) did not fit beside the project, so they were left off: a restore "
                "of this card asks for the official card image." % PB._size_words(undo_bytes), "info")
            undo = None
        man["undo"] = undo
        man["original"] = _original_id(rec)
        PB._write_json(os.path.join(bundle, PB.MANIFEST), man)
        if undo is None:
            _write(output, bundle, log)
            size = PB.bundle_size(bundle)
        else:                                           # beside the bundle, which a kept one is without them
            _write(output, bundle, log, undo_dir)
            size = PB.bundle_size(bundle) + sum(os.path.getsize(os.path.join(undo_dir, n)) for n in os.listdir(undo_dir)
                                                if not os.path.exists(os.path.join(bundle, n)))
        rec = engine.read_build_manifest(output) or rec
        rec["output"] = engine._file_stamp(output)
        rec[SWITCH_KEY] = {"bytes": size, "undo": undo is not None}
        engine._write_build_manifest(output, rec)
        note = "the project (%s%s)" % (PB._size_words(size),
                                      ", with the original card's bytes" if undo is not None else "")
        log("The card carries its project: %s." % note, "info")
        return note
    finally:
        if keep is not None:
            keep.close()
        shutil.rmtree(work, ignore_errors=True)


def _too_big(output, assets_dir, work, rec, log, cancel, need, free, least=""):
    """The whole project (*need* bytes, *least*: "at least ") does not fit the *free* room: the settings go on."""
    log("The whole project did not fit on the card: it needs %s%s and the card has %s free (%s of it kept for "
        "the game's own updates). The card carries the project's settings instead: an Extract of it puts "
        "them back on the card's own files, without your original files. For the whole project, build for "
        "a bigger SD card or keep more free room."
        % (least, PB._size_words(need), PB._size_words(free), PB._size_words(HEADROOM)), "warning")
    note = _put_settings(output, assets_dir, os.path.join(work, "settings"), rec, log, cancel)
    if note:
        note += " (the whole project, %s%s, did not fit)" % (least, PB._size_words(need))
    return note


def clear_from_card(output, log=None):
    """Empty the project an earlier Write left on *output* (a card built from a card that carried one, at the
    "minimum" level): its files are emptied in place, so the card carries no project. Returns True when it had one."""
    names = _on_card_names(output)
    if not names or card_manifest(output) is None:
        return False
    # parity: dispatch, each era has its own card writer (a Spike 3 one can only empty them)
    if not is_spike3(output):
        _take_off(output, names, log)
        if log:
            log("The project the starting card carried was taken off: this card carries none.", "info")
        return True
    from ...core import ext4_grow, pad_temp
    work = pad_temp.mkdtemp(prefix="pad_project_clear_")
    try:
        empty = os.path.join(work, ".empty")
        open(empty, "wb").close()
        jobs = [("%s/%s" % (PB.CARD_DIR, n), empty) for n in sorted(names)]
        _spike3_grow(output, jobs, log)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    if log:
        log("The project the starting card carried was taken off: this card carries none.", "info")
    return True


def _put_settings(output, assets_dir, bundle, rec, log, cancel):
    """The "standard" level: the project's settings only (core/project_bundle.assemble_settings), no undo data."""
    from . import engine
    try:
        man = PB.assemble_settings(assets_dir, bundle, log=log, dirs=_settings_dirs(assets_dir))
    except PB.BundleError as e:
        log(str(e), "warning")
        return ""
    _check(cancel)
    size = PB.bundle_size(bundle)
    free = _room(output)
    if size + HEADROOM > free:
        log("The settings were not put on the card: they need %s and the card has %s free (%s of it kept for the "
            "game's own updates)." % (PB._size_words(size), PB._size_words(free), PB._size_words(HEADROOM)),
            "warning")
        return ""
    man["original"] = _original_id(rec)
    PB._write_json(os.path.join(bundle, PB.MANIFEST), man)
    _write(output, bundle, log)
    rec = engine.read_build_manifest(output) or rec
    rec["output"] = engine._file_stamp(output)
    rec[SWITCH_KEY] = {"bytes": PB.bundle_size(bundle), "undo": False, "level": "standard"}
    engine._write_build_manifest(output, rec)
    note = "its settings (%s)" % PB._size_words(PB.bundle_size(bundle))
    log("The card carries %s: an Extract of it can put them back." % note, "info")
    return note


def _check(cancel):
    if cancel is not None and cancel():
        from .card_size import Cancelled
        raise Cancelled()


def _original_id(rec):
    """What names the card the build was made from, without where it was: its name, size and fingerprint."""
    stock = rec.get("stock") or {}
    lin = rec.get("lineage") or {}
    if not stock and rec.get("spike3"):                 # PAD-2146: the Spike 3 Write's record
        stock = {"path": rec.get("original") or rec.get("source_path"), "size": rec.get("original_size")}
    return {"name": os.path.basename(str(stock.get("path") or "")), "size": stock.get("size"),
            "print": lin.get("parent") or (rec.get("stock_print") if isinstance(rec.get("stock_print"), str) else None)}


def _free_bytes(output):
    from . import card_size
    # parity: dispatch, each era has its own free-space reader
    if is_spike3(output):
        with _games_tree(output) as r:
            sp = card_size.p3_space(r)
    else:
        sp = card_size.read_space(output)
    return int(sp.free) * int(sp.block_size)


def _room(output):
    """The bytes a project may take on *output*: what is free, and what the project the last build left there holds
    (PAD-2274: a build updated in place), which this one replaces."""
    free = _free_bytes(output)
    # parity: a Spike 3 card is always built from the original, so none is there
    if not is_spike3(output):
        free += sum(_on_card_sizes(output).values())
    return free


def is_spike3(image):
    """True when *image* is a Stern Spike 3 card (its project lives on the encrypted games volume)."""
    try:
        from . import spike3
        # parity: dispatch, each era has its own card check, Spike 3 is encrypted
        return spike3.is_spike3_card(image)
    except Exception:                                   # noqa: BLE001
        return False


#: PAD-2146: the key a Spike 3 Write was given, by the card it built (:func:`remember_keys`)
_S3_KEYS = {}


def remember_keys(image, key_source):
    """The key that opens the Spike 3 card *image* (the Write's own, when it was given one)."""
    if key_source is not None:
        _S3_KEYS[os.path.normcase(os.path.abspath(image))] = key_source


def _spike3_keys(image):
    ks = _S3_KEYS.get(os.path.normcase(os.path.abspath(image)))
    if ks is not None:
        return ks
    from ...core import ssh_spike3
    try:
        return ssh_spike3.key_for(image)                # the built card's original's key, or the user's own
    except Exception:                                   # noqa: BLE001 - open_games says there is none
        return None


@contextlib.contextmanager
def _games_tree(image):
    """An :class:`.ext4.Ext4Reader` over the games partition of the card image *image*: Spike 2's p3, or Spike 3's
    games volume unlocked with its key."""
    # parity: dispatch, each era has its own games volume reader
    if is_spike3(image):
        from . import spike3_card
        from .ext4 import Ext4Reader
        vol = spike3_card.open_games(image, key_source=_spike3_keys(image))
        try:
            yield Ext4Reader(vol, 0, vol.size)
        finally:
            vol.close()
    else:
        with open(image, "rb") as f:
            yield _reader(f)


def _spike3_grow(output, jobs, log):
    """Copy each ``(card_rel, host file)`` of *jobs* onto the Spike 3 card *output*'s games volume, through its key."""
    from ...core import ext4_grow
    from . import spike3_card
    vol = spike3_card.open_games(output, key_source=_spike3_keys(output))
    try:
        luks = {"key": vol.master_key, "offset": vol.segment_offset, "sector_size": vol._sector,
                "cipher": vol.header.segment("0")["encryption"]}
        poff, psize = vol.part_offset, vol.part["sectors"] * 512
    finally:
        vol.close()
    grown = ext4_grow.grow_files(output, poff, jobs, log=log, luks=luks, part_size=psize)
    if grown < len(jobs):
        raise PB.BundleError("%d of the project's %d file(s) could not be copied onto the card"
                             % (len(jobs) - grown, len(jobs)))


def _undo_kept(output, rec, work, log, keep):
    """:func:`undo_entries` in the project's kept store *keep* (core/kept_bundle), which reads the original card's
    files once, or in the folder *work* without one; returns the folder too."""
    if keep is not None:
        try:
            entries, size = undo_entries(output, rec, keep.undo.dir, log, keep)
            keep.save()
            return entries, size, keep.undo.dir
        except (OSError, _NoRoom):
            keep.undo.sweep(())
    return undo_entries(output, rec, work, log) + (work,)


class _NoRoom(Exception):
    """The project's drive is too full to keep the original card's files on."""


def undo_entries(output, rec, out_dir, log, keep=None):
    """The original bytes of everything the build at *output* changed on the system and games partitions, as
    pieces in *out_dir*: ``([{path, kind, piece?, ranges?, size?}], bytes)``. ``kind``: ``file`` (the original file
    whole), ``ranges`` (the original bytes of the ranges the build patched in place) or ``absent`` (the build added
    it). *keep* (core/kept_bundle.Kept, *out_dir* its ``undo`` folder): a file read for an earlier build is not read
    again."""
    from ...core import remote_send as RS
    os.makedirs(out_dir, exist_ok=True)
    shelf = keep.undo if keep is not None else None
    pieces = PB._Pieces(out_dir, shelf)
    plan = RS._open_spike2(output, rec, log, digest=False)
    entries = []
    try:
        if shelf is not None:
            shelf.of(plan.source)
            olds = [(op, plan.trees[RS._mount_of(op.path)][1].get(op.path)) for op in plan.ops]
            if not keep.room_for(sum(s[1]["size"] for op, s in olds if op.kind != "patch" and s is not None
                                     and s[0] == "file" and shelf.file(op.path) is None)):
                raise _NoRoom()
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
                node, kept = s[1], shelf.file(op.path) if shelf is not None else None
                if kept is None:
                    kept = pieces.add_chunks(chunk for _off, chunk in src_t.chunks(node))
                    if shelf is not None:
                        shelf.note(op.path, *kept)
                else:
                    pieces.again(*kept)
                entries.append({"path": op.path, "kind": "file", "piece": kept[0], "size": kept[1],
                                "mode": int(node["mode"]) & 0o7777, "uid": node["uid"], "gid": node["gid"]})
            elif s[0] == "symlink":
                entries.append({"path": op.path, "kind": "link", "target": src_t.link(s[1]).decode("utf-8", "replace")
                                if isinstance(src_t.link(s[1]), bytes) else src_t.link(s[1])})
        if shelf is not None:
            shelf.sweep({e["piece"] for e in entries if e.get("piece")})
    finally:
        plan.close()
    return entries, pieces.total


def _take_off(output, names, log, jobs=()):
    """Take the files *names* out of ``/.pad_project`` (and the folder with them, when nothing else goes in), and
    copy *jobs* on in the same go."""
    from ...core import ext4_grow
    off = _p3_offset()
    epoch = ext4_grow.partition_epoch(output, off)
    ext4_grow.grow_files_pinned(output, off, list(jobs), epoch, log=log,
                                remove=["%s/%s" % (PB.CARD_DIR, n) for n in sorted(names)],
                                rmdirs=() if jobs else [PB.CARD_DIR])


def _write(output, bundle, log, beside=None):
    """Copy every file of *bundle* (and of the folder *beside*) into ``/.pad_project`` of the games partition of *output*; pieces an earlier
    Write left there that this bundle does not use come off (Spike 3: are emptied), and one that is there already
    stays (PAD-2274: a piece is named by the SHA-256 of its bytes, so the same name is the same bytes)."""
    have = {n: os.path.join(d, n) for d in (beside, bundle) if d for n in os.listdir(d)}
    # parity: dispatch, each era has its own card writer (a Spike 3 one can't take a file off)
    if not is_spike3(output):
        there = _on_card_sizes(output)
        jobs = [("%s/%s" % (PB.CARD_DIR, n), have[n]) for n in sorted(have)
                if n != PB.MANIFEST and not (len(n) == 64 and there.get(n) == os.path.getsize(have[n]))]
        jobs.append(("%s/%s" % (PB.CARD_DIR, PB.MANIFEST), os.path.join(bundle, PB.MANIFEST)))  # last: a whole bundle
        _take_off(output, set(there) - set(have), log, jobs)
        return
    jobs = [("%s/%s" % (PB.CARD_DIR, n), have[n]) for n in sorted(have) if n != PB.MANIFEST]
    stale = [n for n in _on_card_names(output) if n not in have]
    empty = None
    if stale:
        empty = os.path.join(bundle, ".empty")
        open(empty, "wb").close()
        jobs += [("%s/%s" % (PB.CARD_DIR, n), empty) for n in stale]
    jobs.append(("%s/%s" % (PB.CARD_DIR, PB.MANIFEST), os.path.join(bundle, PB.MANIFEST)))  # last: a whole bundle
    _spike3_grow(output, jobs, log)
    if empty:
        os.remove(empty)


def _reader(f, size=None):
    from .ext4 import Ext4Reader
    off = _p3_offset()
    if size is None:
        f.seek(0, os.SEEK_END)
        size = f.tell()
    return Ext4Reader(f, off, size - off)


def _bundle_files(r):
    """``[(name, inode)]`` of the regular files in ``/.pad_project`` of the partition *r* reads (looked up, never the
    whole tree walked: a Spike 3 games volume is tens of GB, decrypted as it is read)."""
    from .mode_write import lookup
    d = lookup(r, PB.CARD_DIR)
    if d is None or (d["mode"] & 0xF000) != 0x4000:
        return []
    out = []
    for name, ino, _t in r._iter_dir(d):
        if name in (".", ".."):
            continue
        node = r.read_inode(ino)
        if (node["mode"] & 0xF000) == 0x8000:
            out.append((name, node))
    return out


def _on_card_names(image):
    """The file names in ``/.pad_project`` of *image*'s games partition (none when there is no such folder)."""
    try:
        with _games_tree(image) as r:
            return [name for name, _node in _bundle_files(r)]
    except Exception:                                   # noqa: BLE001 - not a Stern card, or none there
        return []


def _on_card_sizes(image):
    """``{name: bytes}`` of the files in ``/.pad_project`` of *image*."""
    try:
        with _games_tree(image) as r:
            return {name: int(node["size"]) for name, node in _bundle_files(r)}
    except Exception:                                   # noqa: BLE001 - not a Stern card, or none there
        return {}


def card_manifest(image):
    """The manifest of the project card image *image* carries, or None (no project on it, or not a Stern card)."""
    import json
    try:
        with _games_tree(image) as r:
            for name, node in _bundle_files(r):
                if name == PB.MANIFEST:
                    data = b"".join(chunk for _off, chunk in r.read_file_chunks(node))
                    return json.loads(data.decode("utf-8"))
    except Exception:                                   # noqa: BLE001
        return None
    return None


def carries_project(image):
    """True when the card image *image* carries a project (a ``/.pad_project/manifest.json`` that reads: one a
    "minimum" Write emptied does not, :func:`clear_from_card`)."""
    return card_manifest(image) is not None


def read_from_card(image, dst):
    """Copy the project bundle of card image *image* into folder *dst*; returns its manifest."""
    os.makedirs(dst, exist_ok=True)
    with _games_tree(image) as r:
        for name, node in _bundle_files(r):
            if name in ("", ".", "..") or "\\" in name or ":" in name:
                continue                                # PAD-1905 review: never a name outside dst
            if node["size"] == 0 and name != PB.MANIFEST:
                continue                                # a piece an earlier Write left, emptied
            with open(os.path.join(dst, name), "wb") as out:
                for _off, chunk in r.read_file_chunks(node):
                    out.write(chunk)
    return PB.read_manifest(dst)


def rebuild_original(built, bundle_dir, out_image, log=None, progress=None):
    """Make the card the author started from: a copy of *built* at *out_image* with the undo data of the bundle in
    *bundle_dir* put back (every file and patched range the Write changed). Raises :class:`PB.BundleError` when the
    bundle has no undo data (the official card image is needed instead).  *progress(done, total, words)* counts the
    copy of the card (PLAN-progress-bar.md PR 2: a whole card, minutes, used to show nothing)."""
    from ...core import ext4_grow
    from ...core import remote_send as RS
    log = log or (lambda *a, **k: None)
    man = PB.read_manifest(bundle_dir)
    undo = man.get("undo")
    if not undo:
        raise PB.BundleError("This card's project was written without the original card's bytes.")
    from ...core import sparse_card
    sparse_card.sparse_copy(
        built, out_image,
        progress=(lambda d, t: progress(d, t, "Copying the card: %d of %d MB" % (d >> 20, t >> 20)))
        if progress else None)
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


def offered(mfr):
    """Whether a Write of *mfr*'s picked era can put the project on the card."""
    # parity: dispatch, a Spike 1 card carries it as one file (core/project_carrier)
    return getattr(mfr, "key", "") == "stern" and getattr(mfr, "current_era", "spike2") in ("spike2", "spike3")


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
