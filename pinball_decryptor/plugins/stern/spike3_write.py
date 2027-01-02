"""Stern **Spike 3** Write: put a project's replaced sounds, videos, images,
scenes and text onto a copy of the secure SD card (PAD-1186).

A Spike 3 card's games volume (p6, LUKS2 over ext4) carries Spike 2's own
asset tree, so everything but the sounds goes through the Spike 2 write core
(:func:`.engine._compute_patches`) over the decrypted volume
(:class:`.spike3_card.GamesVolume`): the same diff against the Extract
baseline, the same video / image / scene / text / colour work and the same
``.sidx`` validation-record refresh.  Its writes are plaintext offsets in the
volume; the output card's volume takes them and encrypts them back under the
card's own master key, sector by sector, so the rest of the card is the
original's bytes.

Sounds are plain 16-bit PCM in ``image.bin`` (:mod:`.spike3_sound`), one
container per sound set (the game's, and the service menu's under
``spike3/spike_menu``).  A replacement that fits its sound's slot is written
over the body in place, padded with silence (its record unchanged); a longer
one is appended in front of the directory, its record re-pointed, the
directory's CRC (the trailer's first word) and the header's two tail pointers
moved, and the container goes onto the card whole.

The Godot game's pictures and clips (Pokemon's, PAD-1621) are files of its
resource pack: a changed one rebuilds the pack (:mod:`.spike3_godot`), which
goes onto the card whole.

A file that has to grow (a longer sound's container, a video larger than its
slot) is copied over the card's own file through the Linux kernel's ext4
driver on the volume opened with dm-crypt (:func:`.ext4_grow.grow_files`,
``luks``), as Spike 2's grown files are without the encryption.
"""

from __future__ import annotations

import os
import re
import struct
import time
import zlib

from ...core.pipeline_base import BasePipeline, PipelineError
from ...core.progress_plan import WRITE_STEPS
from . import spike3_card, spike3_sound

PHASES = ("Detect", "Stage", "Encode", "Write card")

#: the project folder of the game's own sounds (the Spike 2 layout's)
GAME_SOUNDS = "audio"


def _np():
    import numpy as np
    return np


# --------------------------------------------------------------------------
# The sound containers and their project folders
# --------------------------------------------------------------------------

def sound_containers(reader):
    """``[(card_path, node), ...]`` for every sound container on the volume:
    each ``image.bin`` and its ``image-scNN.bin`` music banks (the same
    format, PAD-1185), the game's own first (the one beside the game's
    assets), a folder's banks after its ``image.bin`` in number order."""
    from .spike3_extract import is_sound_container, _container_order
    main_ino, _fw = reader.find_spike_assets()
    main_dirs = set()
    found = []
    for path, ino, node in reader.iter_regular_files(min_size=0x80,
                                                     max_depth=12):
        if not is_sound_container(os.path.basename(path)):
            continue
        if ino == main_ino:
            main_dirs.add(os.path.dirname(path))
        found.append((path, node))
    out = [(0 if os.path.dirname(p) in main_dirs else 1,
            _container_order(p), p, n) for p, n in found]
    out.sort(key=lambda t: (t[0], t[1]))
    return [(p, n) for _k, _o, p, n in out]


def sound_dir(card_path, main):
    """The project folder a container's WAVs live in: ``audio`` for the
    game's own, ``audio_<folder>`` for another (``audio_spike_menu``: the
    service menu's), so the two sets never share a name.  A music bank's
    folder is its ``image.bin``'s."""
    if main:
        return GAME_SOUNDS
    parent = os.path.basename(os.path.dirname(card_path.rstrip("/"))) or "other"
    return "audio_" + parent


def project_sound_dirs(reader):
    """``[(card_path, node, project_dir, stem), ...]`` for the volume.
    *stem* is ``None`` for an ``image.bin`` (its WAVs are ``idxNNNN``) and
    ``music_catNN`` for bank NN (``music_catNN_NNNN``)."""
    from .spike3_extract import _sound_stem
    conts = sound_containers(reader)
    main_dir = os.path.dirname(conts[0][0]) if conts else None
    return [(p, n, sound_dir(p, i == 0 or os.path.dirname(p) == main_dir),
             _sound_stem(os.path.basename(p)))
            for i, (p, n) in enumerate(conts)]


# --------------------------------------------------------------------------
# One container's plan
# --------------------------------------------------------------------------

class SoundPlan:
    """The sound edits for one container: in place, or the file whole."""

    def __init__(self, card_path, node, folder, stem=None):
        self.card_path = card_path
        self.node = node
        self.folder = folder
        self.stem = stem           # None: image.bin; "music_catNN": a bank
        self.inplace = []          # [(file_off, bytes)]
        self.staged = None         # path of the whole file, when it grows
        self.n_fit = 0
        self.n_grown = 0
        self.padded = []           # idx shorter than their slot
        self.grown = []            # idx longer than their slot
        self.appended = []         # idx of the records added (PAD-1296)


_MUSIC_STEM_RE = re.compile(r"\bmusic_cat0*(\d+)_0*(\d+)", re.IGNORECASE)


def _wav_index(stem, name_stem):
    """The sound number a WAV name *name_stem* gives in the container whose
    WAV stem is *stem* (``None``: ``idxNNNN``; ``music_catNN``: that bank's
    ``music_catNN_NNNN``), or ``None`` when the WAV is another container's."""
    from . import engine
    if stem is None:
        if _MUSIC_STEM_RE.search(name_stem):
            return None
        return engine._wav_idx(name_stem)
    m = _MUSIC_STEM_RE.search(name_stem)
    if not m or "music_cat%02d" % int(m.group(1)) != stem.lower():
        return None
    return int(m.group(2))


def _changed_wavs(assets_dir, folder, baseline, stem=None):
    """``{idx: path}`` of the WAVs in *folder* whose bytes differ from the
    Extract baseline (``idxNNNN.wav``, or a renamed ``idxNNNN - name.wav``;
    with *stem* a music bank's ``music_catNN_NNNN[ - name].wav``).  PAD-2693:
    with two files for one sound, the edited one (:func:`.engine._edited_twin`)."""
    from . import engine
    base = os.path.join(assets_dir, folder)
    if not os.path.isdir(base):
        return {}
    by_idx, known = {}, {}
    for fn in sorted(os.listdir(base)):
        if not fn.lower().endswith(".wav"):
            continue
        idx = _wav_index(stem, os.path.splitext(fn)[0])
        if idx is not None:
            by_idx.setdefault(idx, []).append(os.path.join(base, fn))
    lead = os.path.relpath(base, assets_dir).replace(os.sep, "/") + "/"
    for rel, md5 in baseline.items():
        if rel.startswith(lead) and "/" not in rel[len(lead):] and rel.lower().endswith(".wav"):
            idx = _wav_index(stem, os.path.splitext(rel[len(lead):])[0])
            if idx is not None:
                known.setdefault(idx, set()).add(md5)
    out = {idx: engine._edited_twin(assets_dir, paths, baseline, known.get(idx, ()))
           for idx, paths in by_idx.items()}
    return {idx: path for idx, path in out.items() if path}


def _pcm(path, rec, np):
    """The WAV at *path* as the record's 16-bit PCM (its channel count,
    44.1 kHz), as an int16 array of frames x channels."""
    from . import engine
    a = engine._load_wav(path, rec.channels == 2, np)
    a = np.clip(np.asarray(a, np.int64), -32768, 32767).astype(np.int16)
    return a.reshape(-1, rec.channels)


def _new_pcm(nr, np):
    """A :class:`NewRecord`'s PCM: its WAV, or, for a mode's music (*loop_frames*), the WAV made a seamless loop and
    repeated whole until it is at least that long (:func:`.mode_sounds.loop_wav`, as a Spike 2 card's is)."""
    if not nr.loop_frames:
        return _pcm(nr.wav, nr, np)
    import tempfile
    from . import mode_sounds as MS
    with tempfile.TemporaryDirectory(prefix="spike3_loop_") as tmp:
        tiled = os.path.join(tmp, "loop.wav")
        try:
            MS.loop_wav(nr.wav, tiled, nr.loop_frames, edge_ms=MS.BED_EDGE_MS, floor_frames=nr.floor_frames)
        except MS.ModeSoundError:               # under half a second: there is no loop to make of it
            return _pcm(nr.wav, nr, np)
        return _pcm(tiled, nr, np)


def _fit_frames(a, frames, np):
    """*a* (frames x ch int16) trimmed / silence-padded to *frames*, with the
    engine's fade at the edges of the real audio."""
    from . import engine
    cols = [engine._fit(a[:, c].astype(np.int64), frames, np)
            for c in range(a.shape[1])]
    return np.clip(np.stack(cols, 1), -32768, 32767).astype("<i2")


def read_container(reader, node):
    """``(header bytes, ImageSound view)`` of the container *node*, read off
    the volume (header, directory and trailer only)."""
    hdr = reader.read_range(node, 0, spike3_sound.HEADER_SIZE)
    md_off = struct.unpack_from("<Q", hdr, spike3_sound.MD_OFF_FIELD)[0]
    count = struct.unpack_from("<I", hdr, spike3_sound.COUNT_FIELD)[0]
    d = reader.read_range(node, md_off, spike3_sound.RECORD_SIZE * count)
    img = spike3_sound.ImageSound.from_parts(hdr, d, node["size"])
    return hdr, img


def record_keys(records):
    """``[{"idx", "findkey"}]`` of an ``image.bin``'s *records*: the 8 bytes the game finds each sound by, which a
    replaced sound keeps. As the engine's Spike 2 sound table has them (:func:`.clip_sounds.write_keys`)."""
    return [{"idx": r.index, "findkey": struct.pack("<II", r.flags_lo, r.param)} for r in records]


def game_sound_keys(reader):
    """PAD-2399: :func:`record_keys` of the game's own ``image.bin`` on the card, ``[]`` when it has none."""
    for _path, node, folder, stem in project_sound_dirs(reader):
        if stem is None and folder == GAME_SOUNDS:
            return record_keys(read_container(reader, node)[1].records)
    return []


def plan_sounds(reader, assets_dir, baseline, work_dir, log, cancel=None,
                adds=None, own_db=None):
    """The :class:`SoundPlan` of every container with an edited sound, or
    with records to append (*adds*: ``{card_path: [NewRecord, ...]}``, the
    modes' own sounds, PAD-1296).

    Every replacement plays at its own length, as on Spike 2: one no longer
    than its sound goes over that body in place with its record's frame
    count cut to it (the directory and its CRC rewritten in place too); a
    longer one is appended and the container goes on whole
    (:func:`_stage_grown`).  A record's other words - the ids the game
    finds a sound by - are never changed.  An appended record (*adds*) is a
    new one after the last, its body after the old body region: the
    container goes on whole.

    PAD-1741: with the Audio tab's "Cut to the original's length" ticked a longer one is cut
    to its sound's length instead, and goes over that body in place; so is one the project
    asks to cut on its own (right-click on the Audio tab).

    PAD-1909: *own_db* ``{(folder, stem, idx): dB}`` (:func:`.spike3_music.own_key`), MODE 1 LOUDNESS's default and room for mode 1's files (the
    replacements on the slots the music modes change), built into them here."""
    from .engine import _CUT_ONE_WHY, _CUT_WHY, _cut_idxs, _cut_rels, _cut_to_original
    np = _np()
    rs = spike3_sound.RECORD_SIZE
    plans = []
    levels, said_loud = slot_levels(assets_dir), False  # PAD-1998: the Audio tab's Level column
    if levels:
        log("Per-clip loudness set on %d sound(s): %s." % (
            len(levels), ", ".join("%s %+.1f dB" % (os.path.basename(r), db)
                                   for r, db in sorted(levels.items()))), "info")
    cut_on, cut, cut_one = _cut_to_original(assets_dir), [], []
    one_rels = set() if cut_on else _cut_rels(assets_dir)   # ... or one replacement at a time
    for card_path, node, folder, stem in project_sound_dirs(reader):
        edits = _changed_wavs(assets_dir, folder, baseline, stem)
        news = list((adds or {}).get(card_path) or ())
        if not edits and not news:
            continue
        if edits and not said_loud:                     # PAD-1998: as Spike 2's build log
            from .engine import _loudness_log_phrase
            log("Replacement loudness: %s." % _loudness_log_phrase(), "info")
            said_loud = True
        hdr, img = read_container(reader, node)
        dir_len = spike3_sound._align16(rs * img.count)
        d = bytearray(reader.read_range(node, img.md_off, dir_len))
        trailer = bytearray(reader.read_range(node, img.md_off + dir_len, 8))
        plan = SoundPlan(card_path, node, folder, stem)
        grows = []
        ones = _cut_idxs(assets_dir, edits, one_rels) if one_rels else set()
        for idx in sorted(edits):
            if cancel:
                cancel()
            if idx >= img.count:
                log("%s: %s names sound %d, but this card's container has "
                    "only %d; left out." % (folder, os.path.basename(edits[idx]),
                                            idx, img.count), "warning")
                continue
            rec = img.records[idx]
            a = _pcm(edits[idx], rec, np)
            # PAD-1998: matched to the loudness of the sound it replaces, plus the build-wide
            # "Replacement loudness" and the sound's own Level, as on Spike 2
            a = _level_to_stock(a, reader.read_range(node, rec.offset, rec.body_bytes), rec, np,
                                _slot_level(levels, assets_dir, edits[idx]))
            db = (own_db or {}).get((folder.replace(os.sep, "/").strip("/"), stem.lower() if stem else None, idx))
            if db:                                      # PAD-1909: MODE 1 LOUDNESS's default and room
                a = np.clip(np.rint(a.astype(np.float64) * 10 ** (db / 20.0)), -32768, 32767).astype(a.dtype)
            n = max(len(a), 1)
            if (cut_on or idx in ones) and n > rec.frames:
                (cut if cut_on else cut_one).append("%s %d (%.2f s cut to %.2f s)" % (
                    folder, idx, n / float(spike3_sound.SAMPLE_RATE), rec.frames / float(spike3_sound.SAMPLE_RATE)))
                n = rec.frames
            body = _fit_frames(a, n, np).tobytes()
            if n <= rec.frames:
                plan.inplace.append((rec.offset, body))
                plan.n_fit += 1
                if n < rec.frames:
                    struct.pack_into("<I", d, idx * rs + 0x10, n)
                    plan.padded.append(idx)
            else:
                grows.append((rec, body, n))
        appended = []
        for nr in news:
            if cancel:
                cancel()
            a = _new_pcm(nr, np)
            n = max(len(a), 1)
            appended.append((nr, _fit_frames(a, n, np).tobytes(), n))
        if grows or appended:
            plan.staged = os.path.join(
                work_dir, "%s_%s" % (folder.replace("/", "_"),
                                     os.path.basename(card_path)))
            _stage_grown(reader, node, hdr, img, d, trailer, plan.inplace,
                         grows, plan.staged, cancel, adds=appended)
            plan.n_grown = len(grows)
            plan.grown = [r.index for r, _b, _n in grows]
            plan.appended = [img.count + k for k in range(len(appended))]
        elif plan.padded:
            struct.pack_into("<I", trailer, 0, dir_crc(d, img.count))
            plan.inplace.append((img.md_off, bytes(d)))
            plan.inplace.append((img.md_off + dir_len, bytes(trailer[:4])))
        plans.append(plan)
    if cut:
        log("%d replacement(s) run past their original sound's length and are cut to it: %s. "
            "Cut: %s." % (len(cut), _CUT_WHY, ", ".join(cut)), "info")
    if cut_one:
        log("%d replacement(s) run past their original sound's length and are cut to it: %s. "
            "Cut: %s." % (len(cut_one), _CUT_ONE_WHY, ", ".join(cut_one)), "info")
    return plans


def slot_levels(assets_dir):
    """PAD-1998: ``{rel: dB}`` the Replace Audio tab's Level column set (``audio_levels`` in
    ``.staged_changes.json``), the non-zero ones."""
    from ...core import staged_changes
    out = {}
    for rel, db in ((staged_changes.load(assets_dir) or {}).get("audio_levels") or {}).items():
        try:
            db = float(db)
        except (TypeError, ValueError):
            continue
        if db:
            out[str(rel).replace("\\", "/")] = db
    return out


def _slot_key(rel):
    """``(folder, sound)`` of a project WAV's *rel*: its idx, or ``(bank, idx)`` of a music-bank
    song, so a level set before an Auto-transcribe rename still finds its sound."""
    from . import engine
    folder, stem = os.path.split(os.path.splitext(rel.replace("\\", "/"))[0])
    m = _MUSIC_STEM_RE.search(stem)
    return (folder, (int(m.group(1)), int(m.group(2))) if m else engine._wav_idx(stem))


def _slot_level(levels, assets_dir, path):
    """The Level (dB) set on the project WAV at *path*, or ``None``."""
    if not levels:
        return None
    rel = os.path.relpath(path, assets_dir).replace(os.sep, "/")
    if rel in levels:
        return levels[rel]
    key = _slot_key(rel)
    for r, db in levels.items():
        if key[1] is not None and _slot_key(r) == key:
            return db
    return None


def _level_to_stock(a, stock, rec, np, slot_db=None):
    """The replacement *a* (frames x ch int16) gained to the loudness of *stock* (the sound
    it replaces, the record's PCM body), the build-wide "Replacement loudness" and the sound's
    own Level (*slot_db*) on top, soft-limited: Spike 2's :func:`engine._fit_level`, on 16-bit
    PCM. A silent or unreadable stock sound falls back to Spike 2's fixed peak cap, the
    offsets still on top."""
    from . import engine
    if not a.size:
        return a
    _fade, headroom = engine._declick_params()
    gain = engine._slot_gain_db(slot_db) if slot_db else None
    if not engine._match_loudness_enabled():           # Advanced: "Replacement loudness" off
        stock = None
    ref = np.frombuffer(bytes(stock or b""), "<i2")
    ref = (ref[:len(ref) - len(ref) % rec.channels].reshape(-1, rec.channels).astype(np.int64)
           if ref.size else None)
    x = a.astype(np.int64)
    if rec.channels == 1:
        y = engine._fit_level(x[:, 0], None if ref is None else ref[:, 0], 32767, np, headroom,
                              gain_db=gain).reshape(-1, 1)
    else:
        y = engine._fit_level(x, ref, 32767, np, headroom, gain_db=gain)
    return np.clip(y, -32768, 32767).astype(np.int16)


def dir_crc(d, count):
    """The CRC32 a container's trailer opens with: of its whole directory,
    ``align16(24 * count)`` bytes with the padding (Pokemon LE 0.82.0's:
    0x199a2999; measured on the game's and the service menu's containers of
    four titles, odd counts among them)."""
    return zlib.crc32(bytes(
        d[:spike3_sound._align16(spike3_sound.RECORD_SIZE * count)]))


def _stage_grown(reader, node, hdr, img, d, trailer, inplace, grows,
                 out_path, cancel, adds=()):
    """Write the whole container to *out_path* with the longer bodies
    appended after the old body region and the directory moved past them.

    Layout kept: ``[0, md_off)`` as on the card (the bodies that fit
    replaced in place), then the appended bodies, then the directory *d*
    (already carrying the in-place sounds' lengths) with the grown records
    re-pointed, then the 8-byte trailer with its first word the directory's
    CRC32 (as on every card).  The header words that point at the tail (the
    directory at 0x40, the trailer's second word at 0x38) move with it.

    *adds* (PAD-1296): ``[(NewRecord, body, frames)]`` - records of their
    own after the last (a mode's own sounds), their bodies after the grown
    ones; the directory grows by a record each and the header's count with
    it."""
    old_md, count = img.md_off, img.count
    bodies, d, tr, h, moved = _tail(hdr, img, d, trailer, grows, adds)
    with open(out_path, "wb") as out:
        for off, chunk in reader.read_file_chunks(node):
            if off >= old_md:
                break
            if cancel:
                cancel()
            out.write(chunk[:old_md - off])
        for off, body in inplace:
            out.seek(off)
            out.write(body)
        out.seek(old_md)
        for body in bodies:
            out.write(body)
        out.write(d)
        out.write(tr)
        out.seek(0)
        out.write(h)
    _check_grown(out_path, count, moved, adds)


def _tail(hdr, img, d, trailer, grows, adds):
    """The grown container's new tail: ``(bodies, directory, trailer, header,
    moved)`` - the bodies in order from the old directory's offset, the
    directory with the grown records re-pointed and the added ones after the
    last, the trailer (its first word the directory's CRC32), the header
    with the tail words and the count moved, and ``{idx: (offset, frames)}``
    of the grown records."""
    old_md = img.md_off
    count = img.count
    rs = spike3_sound.RECORD_SIZE
    dir_len = spike3_sound._align16(rs * count)
    new_count = count + len(adds)
    new_dir_len = spike3_sound._align16(rs * new_count)
    d = bytearray(d[:rs * count]) + bytearray(new_dir_len - rs * count)
    pos = old_md
    moved, bodies = {}, []
    for rec, body, frames in grows:
        bodies.append(body)
        moved[rec.index] = (pos, frames)
        pos += len(body)
    for k, (nr, body, frames) in enumerate(adds):
        bodies.append(body)
        struct.pack_into("<QIIII", d, (count + k) * rs, pos, nr.flags_lo,
                         nr.param, frames, nr.param2)
        pos += len(body)
    for idx, (off, frames) in moved.items():
        struct.pack_into("<Q", d, idx * rs, off)
        struct.pack_into("<I", d, idx * rs + 0x10, frames)
    tr = bytearray(trailer)
    struct.pack_into("<I", tr, 0, dir_crc(d, new_count))
    h = bytearray(hdr)
    tail_word = old_md + dir_len + 4
    new_md = pos
    for at in range(0, spike3_sound.HEADER_SIZE - 7, 8):
        v = struct.unpack_from("<Q", h, at)[0]
        if at == spike3_sound.COUNT_FIELD:
            continue
        if v == old_md:
            struct.pack_into("<Q", h, at, new_md)
        elif v == tail_word:
            struct.pack_into("<Q", h, at, new_md + new_dir_len + 4)
    struct.pack_into("<I", h, spike3_sound.COUNT_FIELD, new_count)
    return bodies, bytes(d), bytes(tr), bytes(h), moved


def stage_tail(reader, node, adds, out_dir, name):
    """PAD-1296: Try it's own sounds on the Spike 3 rig - the container
    *node* with the records *adds* (``[NewRecord]``) appended, as a PATCH of
    the card's own file rather than the whole file: ``(cut, head, tail)``,
    the file is the card's cut at *cut* (its old directory's offset), then
    the bytes of *tail*, with its first 0x80 bytes those of *head*
    (``<name>.head`` / ``<name>.tail`` in *out_dir*). s3run.sh builds it in
    the rig slot's /games overlay from the store's copy (PAD_S3_MODE_FILES's
    ``games.patch``)."""
    np = _np()
    hdr, img = read_container(reader, node)
    dir_len = spike3_sound._align16(spike3_sound.RECORD_SIZE * img.count)
    d = reader.read_range(node, img.md_off, dir_len)
    trailer = reader.read_range(node, img.md_off + dir_len, 8)
    appended = []
    for nr in adds:
        a = _new_pcm(nr, np)
        n = max(len(a), 1)
        appended.append((nr, _fit_frames(a, n, np).tobytes(), n))
    bodies, d, tr, h, _moved = _tail(hdr, img, d, trailer, [], appended)
    os.makedirs(out_dir, exist_ok=True)
    head, tail = os.path.join(out_dir, name + ".head"), os.path.join(out_dir, name + ".tail")
    with open(tail, "wb") as f:
        for body in bodies:
            f.write(body)
        f.write(d)
        f.write(tr)
    with open(head, "wb") as f:
        f.write(h)
    # the patched header and directory read back as the grown container
    size = img.md_off + os.path.getsize(tail)
    chk = spike3_sound.ImageSound.from_parts(h, d, size)
    for k, (nr, _b, frames) in enumerate(appended):
        r = chk.records[img.count + k]
        if (r.flags_lo, r.param, r.frames) != (nr.flags_lo, nr.param, frames):
            raise RuntimeError("the sound container's patch did not read back "
                               "(added sound %d)" % (img.count + k))
    return img.md_off, head, tail


def _check_grown(out_path, count, moved, adds):
    # the result reads back as a container, every body inside the body region
    chk = spike3_sound.ImageSound(out_path)
    chk.validate()
    for idx, (off, frames) in moved.items():
        r = chk.records[idx]
        if r.offset != off or r.frames != frames:
            raise RuntimeError("the grown sound container did not read back "
                               "(sound %d)" % idx)
    if chk.count != count + len(adds):
        raise RuntimeError("the grown sound container did not read back "
                           "(%d records, not %d)" % (chk.count, count + len(adds)))
    for k, (nr, _body, frames) in enumerate(adds):
        r = chk.records[count + k]
        if (r.flags_lo, r.param, r.frames) != (nr.flags_lo, nr.param, frames):
            raise RuntimeError("the grown sound container did not read back "
                               "(added sound %d)" % (count + k))


# --------------------------------------------------------------------------
# Records of their own (PAD-1296: a mode's own sounds)
# --------------------------------------------------------------------------

class NewRecord:
    """A record appended to a container: *wav* as *channels* (1 or 2), under
    the key ``flags_lo | param << 32`` - the 8 bytes the game's record lookup
    finds it by (a sound id's descriptor names its recordings by them;
    :func:`.spike3_requests.sound_parts`) - and *param2* (an id, unique per
    record on every card).

    PAD-2505: a mode's music is repeated to *loop_frames* at least (0 = as the WAV is), *floor_frames*
    being the record it stands in for: the game holds a channel for that record's length, and some
    titles play the new one once and then nothing (Transformers 1.00: a 6 s tune under a 44 s record)."""

    def __init__(self, wav, channels, flags_lo, param, param2, loop_frames=0, floor_frames=0):
        self.wav = wav
        self.channels = int(channels)
        self.flags_lo = int(flags_lo) & 0xFFFFFFFF
        self.param = int(param) & 0xFFFFFFFF
        self.param2 = int(param2) & 0xFFFFFFFF
        self.loop_frames = int(loop_frames)
        self.floor_frames = int(floor_frames)

    @property
    def key(self):
        """The record key as the lookup reads it (its 8 bytes in order)."""
        return struct.pack("<II", self.flags_lo, self.param)


def free_key(records, flags_lo, param, taken=(), like=None, keep=0x3):
    """``(flags_lo, param)`` for a new record shaped like the record keyed
    *flags_lo* / *param* (a carrier's): the same flags word (its channel bit
    and the rest), and the param nearest *param* that no record of the
    container (*records*) nor one already handed out (*taken*, pairs) has
    with it.  Only the param bits some record already varies change, never
    bits 0-1 (Star Wars ELG 1.10: the 0x100000 steps and the top bits), so
    the key reads like the card's own.

    PAD-1358: *like* (records) reads the varying bits off other records than
    *records* (a music bank of one song varies none: every bank's), and
    *keep* the bits never changed (a bank's number is in its params' low 12
    bits, Fallout LE 0.82: ``0x82600008`` in image-sc02.bin)."""
    used = {(r.flags_lo, r.param) for r in records} | {tuple(t) for t in taken}
    var = 0
    for r in (records if like is None else like):
        var |= r.param ^ param
    var &= ~keep
    bits = [b for b in range(32) if var >> b & 1][:16]
    best = None
    for m in range(1, 1 << len(bits)):
        v = param
        for i, b in enumerate(bits):
            if m >> i & 1:
                v ^= 1 << b
        if (flags_lo, v) in used:
            continue
        cand = (bin(v ^ param).count("1"), abs(v - param), v)
        if best is None or cand < best:
            best = cand
    if best is None:
        raise RuntimeError("no free record key beside %08x %08x" % (flags_lo, param))
    return flags_lo, best[2]


def free_param2(records, seed, taken=()):
    """A *param2* no record of the container has (nor *taken*), from the
    bytes *seed*."""
    used = {r.param2 for r in records} | set(taken)
    v = zlib.crc32(seed) & 0xFFFFFFFF
    while v in used or v == 0:
        v = (v * 1103515245 + 12345) & 0xFFFFFFFF
    return v


# --------------------------------------------------------------------------
# The Write
# --------------------------------------------------------------------------

def _sidx_refresh(vol, reader, card_path, node, staged, log):
    """Refresh the ``.sidx`` record of the file *card_path* from what the
    card now holds (*staged*: its new whole content, a file on disk)."""
    from . import sidx
    sidx_path, sidx_node = sidx.find_sidx(reader)
    if sidx_node is None:
        return False
    data = reader.read_file_bytes(sidx_node)
    recs, _crc, fmt = sidx.parse_records(data)
    po = recs.get(card_path.lstrip("/"))
    if po is None:
        log("  .sidx has no record for %s - left stale." % card_path, "warning")
        return False
    if staged:
        hm, md = sidx.digests_file(staged)
        size = os.path.getsize(staged)
    else:
        import hashlib
        import hmac as _hmac
        h = _hmac.new(sidx.SIDX_KEY, digestmod=hashlib.sha1)
        m = hashlib.md5()
        for _off, chunk in reader.read_file_chunks(node):
            h.update(chunk)
            m.update(chunk)
        hm, md, size = h.digest(), m.digest(), None
    for foff, b in sidx.record_field_writes(po, hm, md, fmt, size=size):
        for d, n in reader.disk_ranges(sidx_node, foff, len(b)):
            vol.seek(d)
            vol.write(b[:n])
            b = b[n:]
    return True


def _sidx_new_files(reader, jobs, work, log):
    """PAD-1284: the files of *jobs* (``[(card rel, source)]``) the card's ``.sidx`` manifest has
    no record of - a mode's clip, a new file on the card - and the manifest with a record of
    each appended (:func:`.mode_write.compose_manifest`, as Spike 2's mode Write does: a file
    the manifest does not list fails Stern's SD validation), staged in *work* as a whole-file
    job. Returns ``(new rels, job or None)``; ``([], None)`` when every file has a record, or
    the card has no manifest this app can read (the existing refresh says so)."""
    from . import mode_write as MW, sidx
    log = log or (lambda *a, **k: None)
    if not jobs:
        return [], None
    sidx_path, sidx_node = sidx.find_sidx(reader)
    if sidx_node is None:
        return [], None
    stock = bytes(reader.read_file_bytes(sidx_node))
    recs, _crc, _fmt = sidx.parse_records(stock)
    if not recs:
        return [], None
    new = [(rel.lstrip("/"), src) for rel, src in jobs if rel.lstrip("/") not in recs]
    if not new:
        return [], None
    try:
        man = MW.compose_manifest(stock, new=new)
    except MW.ModeWriteError as e:
        raise PipelineError("Write card", "the SD-validation manifest could not take the new "
                                          "file(s): %s" % e) from None
    staged = os.path.join(work, "sidx", os.path.basename(sidx_path))
    os.makedirs(os.path.dirname(staged), exist_ok=True)
    with open(staged, "wb") as f:
        f.write(man)
    log("Added %d new file(s) to the SD-validation manifest: %s."
        % (len(new), ", ".join(os.path.basename(r) for r, _s in new)), "info")
    return [r for r, _s in new], (sidx_path.lstrip("/"), staged)


def _plan_modes(assets_dir, reader, work, log, coop_setting=0, coop_ok=True, hand_setting=0, saved_setting=0,
                cvd_setting=0, spk_setting=0, diff_setting=0, coop_rows=None, comp_setting=0, video_setting=0,
                history_setting=0, shared_cfg="", boot_cfg="", practice=None, online_setting=0,
                scene_sets=None, image_setting=0, theme_setting=0, scene_helps=(), battle_rows=None, cap_setting=0,
                look_settings=None, quiet_setting=0, play_setting=0, race_setting=0,
                start_rows=None, progress=None, cancel=None):
    """PAD-1272: ``(plan, remove)`` - the project's modes for this card, and its score
    feed (:func:`.spike3_modes.plan`, or None), and whether the card carries an
    earlier build's modes that this build, with none, takes off.  A mode that
    cannot be built stops the Write before anything is copied."""
    from . import mode_write as MW, spike3_modes
    try:
        mplan = spike3_modes.plan(assets_dir, reader, os.path.join(work, "modes"),
                                  log, coop_setting=coop_setting, coop_ok=coop_ok,
                                  hand_setting=hand_setting, saved_setting=saved_setting,
                                  cvd_setting=cvd_setting, spk_setting=spk_setting,    # PAD-1607
                                  diff_setting=diff_setting,                          # PAD-2061
                                  coop_rows=coop_rows, comp_setting=comp_setting,     # PAD-2141
                                  video_setting=video_setting, history_setting=history_setting,
                                  shared_cfg=shared_cfg, boot_cfg=boot_cfg, practice=practice,
                                  online_setting=online_setting,                      # PAD-2142
                                  scene_sets=scene_sets, image_setting=image_setting,   # PAD-2144
                                  theme_setting=theme_setting,                        # PAD-2377
                                  scene_helps=scene_helps,                            # PAD-2846
                                  battle_rows=battle_rows,                            # PAD-2251
                                  cap_setting=cap_setting,                            # PAD-2399
                                  look_settings=look_settings,                        # PAD-2410
                                  quiet_setting=quiet_setting,                        # PAD-2415
                                  play_setting=play_setting,                          # PAD-2470
                                  race_setting=race_setting,                          # PAD-2531
                                  start_rows=start_rows,                              # PAD-2371
                                  progress=progress, cancel=cancel)                   # PAD-2565
    except MW.ModeWriteError as e:
        raise PipelineError("Encode", "Modes: %s. Nothing was written." % e) from None
    if mplan is not None:
        for line in mplan.lines:
            # PAD-1297: the score feed's line names itself (PAD-1323: and the random clips' and screen times')
            if line.startswith("co-op play: "):         # PAD-1326: co-op's lines under its own name
                line = "Co-op play: " + line[len("co-op play: "):]
            elif line.startswith(("handicaps: ", "handicap ")):   # and the handicaps'
                line = "Handicaps: " + line[len("handicaps: "):] if line.startswith("handicaps: ") else "H" + line[1:]
            log(line if line.startswith(("Score feed:", "Random clips:", "Screen times:", "Co-op play:", "Handicap",
                                        "Prolonged Competition:", "Records on the high scores:",   # PAD-1327
                                        "Color-blind inserts:", "Spoken scores:", "Captions:",     # PAD-1607
                                        "Video modes:", "Game history:", "Practice mode:",       # PAD-2141
                                        "Start menu:",                                             # PAD-2371
                                        "Quiet hours:", "Play times:",                                      # PAD-2415
                                        "Image sets:"))                                            # PAD-2144
                else "Modes: %s" % line,
                "info")
        return mplan, False
    try:
        state, _target = spike3_modes.card_state(reader)
    except Exception:                                   # noqa: BLE001 - no link read: stock
        state = ""
    return None, state == "modes"


def _stock_words(output_path, original_path, assets_dir, log, key_source, vol=None, whole=None, dex_carried=False):
    """PAD-2001: the numbers the Modes tab staged in the game's own modes, written into the
    finished card's game program(s) in place (:func:`.spike3_settings.stock_words`).
    PAD-2115: *vol*/*whole* - an override set's copy-on-write volume and its whole files.
    PAD-2177: *dex_carried* - the card has Pokemon's ``dex.cfg`` (the modes plan's), else the encounters leave out
    the species only the card's runtime can name and keep."""
    from . import engine, spike3_settings, pokemon_dex
    words = engine._stock_mode_managed(assets_dir)
    pools = pokemon_dex.load(assets_dir) is not None      # PAD-2177: Pokemon's encounters
    if not (words or pools):
        return 0
    if key_source is None:
        from . import spike3_card
        from .spike3_keys import Spike3KeySource
        key_source = Spike3KeySource.discover(
            image_path=original_path, image_id=spike3_card.image_id(original_path))
    n = 0
    if words:
        try:
            n = spike3_settings.stock_words(output_path, assets_dir, log=log,
                                            key_source=key_source, vol=vol, whole=whole)
        except (OSError, ValueError) as e:
            raise PipelineError("Write card", "The game's own modes: %s, so this card is not "
                                "complete." % e) from None
    if pools:
        try:
            pokemon_dex.write(output_path, assets_dir, log=log, key_source=key_source,
                              vol=vol, whole=whole, carried=dex_carried)
        except (OSError, ValueError) as e:
            raise PipelineError("Write card", "Encounter pools: %s, so this card is not "
                                "complete." % e) from None
    return n


def _colour_pass(output_path, original_path, assets_dir, log, key_source, vol=None, whole=None):
    """PAD-2149: the project's color profile written into the card's game program(s), the way a
    Spike 2 Write patches its drawing shaders (:func:`.spike3_settings.colour`).  Nothing when
    no profile is staged (or an Emulate run holds it off)."""
    from . import engine, spike3_settings
    prof = engine._shader_colour_profile(assets_dir)
    if prof is None:
        return None
    if key_source is None and vol is None:
        from . import spike3_card
        from .spike3_keys import Spike3KeySource
        key_source = Spike3KeySource.discover(
            image_path=original_path, image_id=spike3_card.image_id(original_path))
    try:
        return spike3_settings.colour(output_path, prof, log=log, key_source=key_source,
                                      vol=vol, whole=whole)
    except (OSError, ValueError) as e:
        raise PipelineError("Write card", "Color profile: %s, so this card is not complete."
                            % e) from None


def _text_pass(output_path, original_path, edits, log, key_source, vol=None, whole=None):
    """PAD-2732: the Text tab's game-program lines, written into every copy of the game program on
    the finished card (:func:`.spike3_settings.text`).  Last, so the menu rows, the modes and the
    rest are planned on the game's own words.  Returns how many lines went in."""
    from . import engine, spike3_settings
    if not edits:
        return 0
    off = engine._text_grow_off()
    if key_source is None and vol is None:
        from . import spike3_card
        from .spike3_keys import Spike3KeySource
        key_source = Spike3KeySource.discover(
            image_path=original_path, image_id=spike3_card.image_id(original_path))
    try:
        return spike3_settings.text(output_path, edits, log=log, key_source=key_source, vol=vol,
                                    whole=whole, longer=not off,
                                    why=engine.TEXT_GROW_OFF_WHY if off else "")
    except (OSError, ValueError) as e:
        raise PipelineError("Write card", "Game program text: %s, so this card is not complete."
                            % e) from None


def _count_text(output_path, n_text):
    """Put the number of text lines in *output_path*'s build record, which is written before the
    game program's lines go in (a missing record is left missing)."""
    from . import engine
    rec = engine.read_build_manifest(output_path)
    if rec is None or not isinstance(rec.get("counts"), dict):
        return
    rec["counts"]["text"] = n_text
    try:
        engine._write_build_manifest(output_path, rec)
    except OSError:
        pass


def _refused(step, why):
    """The :class:`PipelineError` for a build too big for its card; the app offers the bigger SD
    card its *refusal* names."""
    err = PipelineError(step, why)
    err.refusal = getattr(why, "refusal", None)
    return err


def _grow_card(output_path, original_path, key_source, log, cancel):
    """PAD-2509: make the copied card the SD card size the build is for, if that is bigger than
    its own. A copy that could not be grown is thrown away. Returns the size, or ``None``."""
    from . import spike3_card_size as S
    try:
        size = S.target_for(original_path)
        if size:
            S.expand_image(output_path, size, key_source, log, cancel)
        return size
    except S.Cancelled:
        raise _Cancelled() from None
    except S.CardSizeError as e:
        _discard(output_path)
        raise PipelineError("Write card", str(e)) from None


def _check_room(reader, grow_jobs, godot, menu, sounds, mplan, mremove, original=None):
    """PAD-2380: refuse a build that can't fit the card, before the card (62 GB) is copied."""
    from . import spike3_modes, spike3_room
    jobs = list(grow_jobs or [])
    if godot is not None:
        jobs += godot.jobs
    if mplan is not None:
        jobs += mplan.jobs
    if menu is not None:
        jobs.append(menu.job)
    jobs += [(p.card_path, p.staged) for p in sounds if p.staged]
    if not jobs and mplan is None:
        return
    why = spike3_room.check_build(
        reader, jobs, mplan.files() if mplan is not None else (),
        spike3_modes.MODE_DIR if mplan is not None or mremove else "", original=original)
    if why:
        raise _refused("Encode", why)


def write_card(original_path, assets_dir, output_path, log=None,
               progress=None, cancel=None, phase=None, key_source=None, allow_empty=False,
               _set=None):
    """Build *output_path* from the Spike 3 card *original_path* with the
    project's edits.  Returns ``(n_audio, n_video, n_image, n_text)``.

    PAD-2115: *_set* (a dict, :func:`write_overrides`) builds no card: the same steps
    run over a copy-on-write view of *original_path* (nothing copied, nothing written
    to it), and *_set* is filled with what they would change - ``whole`` ``{path in
    /games: host file}``, ``ranges`` ``{path in /games: [(file offset, bytes)]}`` and
    the modes' plan ``mplan`` - for the caller to stage before *work* is removed."""
    from ...core.checksums import read_checksums
    from ...core import ext4_grow
    from . import engine
    from .ext4 import Ext4Reader

    log = log or (lambda *a, **k: None)
    cancel_fn = cancel or (lambda: False)
    phase = phase or (lambda i: None)

    def check():
        if cancel_fn():
            raise _Cancelled()

    t0 = time.monotonic()
    phase(1)  # Stage
    # the original's key opens the copy too (no key file sits beside it)
    from .spike3_keys import Spike3KeySource
    key_source = key_source or Spike3KeySource.discover(
        image_path=original_path, image_id=spike3_card.image_id(original_path))
    src = spike3_card.open_games(original_path, key_source=key_source)
    work = engine._work_dir(None, base="spike3_write_")
    grow_plan = copier = None
    scene_dir = engine.spike3_scene_sets()[1]           # PAD-2144: an earlier run's on this thread, never used
    if scene_dir:
        engine._rmtree(scene_dir)
    scene_dir = ""
    try:
        reader = Ext4Reader(src, 0, src.size)
        baseline = read_checksums(assets_dir)
        phase(2)  # Encode
        try:
            writes, counts, grow_plan, _am, _vp = engine._compute_patches(
                src, spike3_card.volume_parts(src), assets_dir, log, progress,
                cancel_fn)
        except engine.NothingToWrite:
            writes, counts, grow_plan = [], (0, 0, 0, 0), None
        except FileNotFoundError:
            writes, counts, grow_plan = [], (0, 0, 0, 0), None
        if writes is None:
            raise _Cancelled()
        writes = engine._as_write_list(writes)
        # PAD-2144: the image sets (each theme's scene files) the engine built for this card, for spike3_modes
        scene_sets, scene_dir = engine.spike3_scene_sets()
        # PAD-1272: the project's modes, onto the games partition (spike3_modes); a card an
        # earlier build put modes on, written with none now, has them taken off. Planned
        # before the sounds: PAD-1296's own sounds are records appended to image.bin.
        # PAD-1325: our operator-menu rows (EDITION; PAD-1326: CO-OP PLAY): the game program grown,
        # put on whole. Planned first: coop.cfg names the CO-OP PLAY row's live value.
        from . import menu_settings as MS, spike3_menu
        if progress:
            progress(0, 0, "Planning the operator menu, modes and sounds...")
        menu = spike3_menu.plan(assets_dir, reader, os.path.join(work, "menu"), log,
                                image_names=(spike3_menu.image_row_asked(assets_dir)
                                             if scene_sets else ()),
                                theme_names=(spike3_menu.themes_row_asked(assets_dir)
                                             if scene_sets else ()))
        coop_setting = menu.live(MS.COOP_PLAY) if menu is not None else 0
        coop_ok = bool(coop_setting) or not spike3_menu.coop_row_asked(assets_dir)
        hand_setting = menu.live(MS.HANDICAP) if menu is not None else 0
        diff_setting = menu.live(MS.DIFFICULTY) if menu is not None else 0        # PAD-2061
        saved_setting = menu.live(MS.SAVED_PROGRESS) if menu is not None else 0     # PAD-1402
        cvd_setting = menu.live(MS.COLOUR_BLIND) if menu is not None else 0        # PAD-1607
        spk_setting = menu.live(MS.SPOKEN_SCORES) if menu is not None else 0
        cap_setting = menu.live(MS.CAPTIONS) if menu is not None else 0            # PAD-2399
        look_settings = spike3_menu.look_live(menu.live) if menu is not None else {}    # PAD-2410
        # PAD-2141: the co-op rows (coop.cfg), PROLONGED COMPETITION (comp.cfg), VIDEO MODES and GAME HISTORY
        coop_rows = ({k: menu.live(k) for k in (MS.ALT_AVAIL, MS.ALT_STYLE, MS.ALT_PICK, MS.COOP_AWARDS,
                                                MS.COOP_PICK_TIME) if menu.live(k)} if menu is not None else {})
        comp_setting = menu.live(MS.PROLONGED_COMP) if menu is not None else 0
        video_setting = menu.live(MS.VIDEO_MODES) if menu is not None else 0
        history_setting = menu.live(MS.GAME_HISTORY) if menu is not None else 0
        quiet_setting = menu.live(MS.QUIET_HOURS) if menu is not None else 0       # PAD-2415: quiet.cfg
        play_setting = menu.live(MS.PLAY_TIMES) if menu is not None else 0         # PAD-2470: playtimes.cfg
        race_setting = menu.live(MS.RACE_BEST) if menu is not None else 0          # PAD-2531: race.cfg
        shared_cfg = MS.shared_cfg_text(menu.settings) if menu is not None else ""   # PAD-2141: settings.cfg
        boot_cfg = spike3_menu.boot_cfg_text(menu.settings) if menu is not None else ""   # PAD-2141: padmenu.cfg
        # PAD-2141: PRACTICE MODE and its two rows (modeselect.cfg)
        practice = ({k: menu.live(k) for k in (MS.MODE_SELECT, MS.PRACTICE_SAVE, MS.PRACTICE_IDLE) if menu.live(k)}
                    if menu is not None and menu.live(MS.MODE_SELECT) else {})
        # PAD-2371: CUSTOM START MENUS and MENU COUNTDOWN (startmenu.cfg)
        start_rows = ({k: menu.live(k) for k in (MS.CUSTOM_MENUS, MS.MENU_COUNTDOWN) if menu.live(k)}
                      if menu is not None else {})
        image_setting = menu.live(MS.IMAGE_SET) if menu is not None else 0          # PAD-2144
        theme_setting = menu.live(MS.THEMES) if menu is not None else 0             # PAD-2377
        online_setting = menu.live(MS.ONLINE_COOP) if menu is not None else 0      # PAD-2142
        battle_rows = spike3_menu.battle_live(menu)                                 # PAD-2251
        mplan, mremove = _plan_modes(assets_dir, reader, work, log, coop_setting=coop_setting,
                                     coop_ok=coop_ok, hand_setting=hand_setting, saved_setting=saved_setting,
                                     cvd_setting=cvd_setting, spk_setting=spk_setting, diff_setting=diff_setting,
                                     coop_rows=coop_rows, comp_setting=comp_setting, video_setting=video_setting,
                                     history_setting=history_setting, shared_cfg=shared_cfg, boot_cfg=boot_cfg,
                                     practice=practice, online_setting=online_setting,
                                     scene_sets=scene_sets, image_setting=image_setting, theme_setting=theme_setting,
                                     scene_helps=menu.settings if menu is not None else (),
                                     battle_rows=battle_rows, cap_setting=cap_setting,
                                     look_settings=look_settings, quiet_setting=quiet_setting, play_setting=play_setting,
                                     race_setting=race_setting,
                                     start_rows=start_rows, progress=progress, cancel=cancel_fn)
        sounds = plan_sounds(reader, assets_dir, baseline, work, log, check,
                             adds=mplan.sound_adds if mplan is not None else None,
                             own_db=getattr(mplan, "own_db", None))
        # PAD-1621: the Godot game's changed pictures and clips, its pack rebuilt
        from . import godot_pck, spike3_godot
        try:
            # PAD-2166: it says how far it is (the last step's words stayed up
            # through it), and an emulator set takes the quicker settings
            if progress:
                progress(0, 0, "Checking the Godot game's pictures...")
            godot = spike3_godot.plan_write(assets_dir, reader, baseline,
                                            os.path.join(work, "godot"), log,
                                            cancel_fn, progress=progress,
                                            fast=_set is not None)
        except godot_pck.PckError as e:
            raise PipelineError("Encode", "Godot game: %s" % e) from None
        check()
        n_audio = sum(p.n_fit + p.n_grown for p in sounds)
        for p in sounds:
            if p.padded:
                log("%s: %d replacement(s) shorter than the sound they replace "
                    "play at their own length." % (p.folder, len(p.padded)),
                    "info")
            if p.grown:
                log("%s: %d replacement(s) longer than their sound; the sound "
                    "container goes onto the card whole with them added."
                    % (p.folder, len(p.grown)), "info")
            if p.appended:
                log("%s: the modes' %d own sound(s) added to the sound container "
                    "(records %s); it goes onto the card whole."
                    % (p.folder, len(p.appended),
                       ", ".join(str(i) for i in p.appended)), "info")
        n_audio_c, n_video, n_image, n_text = tuple(counts)[:4]
        text_edits = engine.spike3_program_edits(assets_dir)      # PAD-2732: the game program's lines
        if godot is not None:
            n_video += godot.n_video
            n_image += godot.n_image
        n_project = godot.n_project if godot is not None else 0
        from . import clip_modes
        own_recs = clip_modes.records(assets_dir)       # PAD-2000: modes' own copies of shared clips
        from . import clip_full_frame
        full_job = clip_full_frame.job(assets_dir, log)     # PAD-2508: the clips shown without the game's zoom
        if full_job is not None and not full_job.names and not _full_frame_on_card(reader, menu):
            full_job = None             # nothing ticked, and nothing of ours on the card to take off
        from . import pokemon_dex
        pools = pokemon_dex.load(assets_dir)            # PAD-2177: they go into the program
        if not writes and not sounds and not (grow_plan or {}).get("jobs") and not own_recs \
                and full_job is None \
                and godot is None and mplan is None and not mremove and menu is None \
                and not pools and not text_edits and not allow_empty \
                and engine._shader_colour_profile(assets_dir) is None:
            raise engine.NothingToWrite(
                "Nothing to write: no sound, video, image, scene or text in "
                "this project differs from the card it was extracted from.")
        check()
        if _set is None:
            _check_room(reader, (grow_plan or {}).get("jobs"), godot, menu, sounds, mplan, mremove,
                        original_path)
            # the card is copied with the OS's own copy, on a thread of its own
            _write_record(output_path, original_path, complete=False)
            copier = _Copier(original_path, output_path, key_source)

        phase(3)  # Write card
        if _set is None:
            copier.wait(log, progress, check)
            card_size = _grow_card(output_path, original_path, key_source, log, cancel_fn)
            out = spike3_card.open_games(output_path, writable=True,
                                         key_source=key_source)
        else:
            out = spike3_card.open_games(original_path, key_source=key_source, cow=True)
        try:
            for off, b in writes:
                out.seek(off)
                out.write(b)
            out_reader = Ext4Reader(out, 0, out.size)
            jobs = list((grow_plan or {}).get("jobs") or [])
            if godot is not None:
                jobs += godot.jobs        # PAD-1621: rebuilt Godot packs, whole
            if mplan is not None:
                jobs += mplan.jobs        # the title's scenes the modes' screens and clips rewrite
            if menu is not None:
                jobs.append(menu.job)     # PAD-1325: the game program, its menu grown
            if own_recs or full_job is not None:
                # PAD-2508: the Full frame clips' list goes in the same program
                # PAD-2000: a mode's own copy of a clip it shares - its references in the game
                # program (menu-grown or stock) moved to the copy's name, the copy in the bank
                try:
                    own_jobs = own_clip_jobs(out_reader, assets_dir, own_recs, menu, mplan,
                                             (grow_plan or {}).get("jobs") or [],
                                             os.path.join(work, "own_clips"), log, full=full_job)
                except RuntimeError as e:
                    raise PipelineError("Write card", str(e)) from None
                if full_job is not None:
                    _full_frame_music(mplan, full_job)
                for rel, own_src in own_jobs:
                    jobs = [j for j in jobs if j[0].lstrip("/") != rel.lstrip("/")] + [(rel, own_src)]
            for p in sounds:
                if p.staged:
                    jobs.append((p.card_path.lstrip("/"), p.staged))
                else:
                    for off, body in p.inplace:
                        for d, n in out_reader.disk_ranges(p.node, off,
                                                           len(body)):
                            out.seek(d)
                            out.write(body[:n])
                            body = body[n:]
            out.flush()
            if _set is not None:
                # PAD-2115: no hook on the rig - the music modes' program (MUSIC MODE and the
                # menu rows) runs in the stock program's place, as Try it puts it (s3run.sh)
                prog, tgt = getattr(mplan, "program", ""), getattr(mplan, "target", "")
                if prog and tgt:
                    rel = tgt[len("/games/"):] if tgt.startswith("/games/") else tgt.lstrip("/")
                    jobs = [j for j in jobs if j[0].lstrip("/") != rel] + [(rel, prog)]
                # the Modes tab's numbers in the game's own modes, before the .sidx records
                # below are read off the programs they change
                _stock_words(None, original_path, assets_dir, log, key_source, vol=out,
                             whole={r.lstrip("/"): w for r, w in jobs},
                             dex_carried=bool(getattr(mplan, "dex_file", "")))
                # PAD-2149: the color profile in the same programs, same pass
                _colour_pass(None, original_path, assets_dir, log, key_source, vol=out,
                             whole={r.lstrip("/"): w for r, w in jobs})
                n_text += _text_pass(None, original_path, text_edits, log, key_source, vol=out,
                                     whole={r.lstrip("/"): w for r, w in jobs})
            # .sidx records: an in-place sound container's from the card; a
            # file that goes on whole (a grown container, and the engine's
            # grown videos and scenes, whose records the Spike 2 core leaves
            # to its validator bypass - which a Spike 3 game program has no
            # counterpart of) from the file it will be, size included
            n_rec = 0
            for p in sounds:
                if not p.staged:
                    n_rec += _sidx_refresh(out, out_reader, p.card_path,
                                           p.node, None, log)
            # PAD-1284: a file new on the card (a mode's clip) has no record to
            # refresh: the manifest, with one appended, goes on whole after them
            fresh, man_job = _sidx_new_files(out_reader, jobs, work, None)
            for rel, whole in jobs:
                if rel.lstrip("/") in fresh:
                    continue
                n_rec += _sidx_refresh(out, out_reader, "/" + rel.lstrip("/"),
                                       None, whole, log)
            if man_job is not None:
                out.flush()
                # the in-place refreshes above are in the card's manifest: rebuilt from it
                _fresh, man_job = _sidx_new_files(Ext4Reader(out, 0, out.size), jobs, work, log)
                jobs.append(man_job)
            if n_rec:
                log("Refreshed %d more SD-validation manifest record(s) for "
                    "the files written whole or in the sound containers."
                    % n_rec, "info")
            out.flush()
            if _set is not None:
                rr = Ext4Reader(out, 0, out.size)
                _set["whole"] = {r.lstrip("/"): w for r, w in jobs}
                _set["reader"] = rr
                _set["ranges"] = _set_ranges(rr, out.written, _set["whole"],
                                             full=bool(_set.get("full")))
                _set["mplan"] = mplan
                _set["counts"] = (n_audio, n_video, n_image, n_text)
                _set["sink"](_set)     # staged now: *work* (the whole files) goes below
                return (n_audio, n_video, n_image, n_text)
            luks = {"key": out.master_key, "offset": out.segment_offset,
                    "sector_size": out._sector,
                    "cipher": out.header.segment("0")["encryption"]}
            poff, psize = out.part_offset, out.part["sectors"] * 512
            written = getattr(out, "written", None) or []
            send_ranges = written_by_file(Ext4Reader(out, 0, out.size), written) if written else {}
        finally:
            out.close()
        if jobs:
            log("Copying %d file(s) whole onto the card through its "
                "encrypted volume..." % len(jobs), "info")
            try:
                grown = ext4_grow.grow_files(output_path, poff, jobs, log=log,
                                             cancel=cancel_fn, luks=luks,
                                             part_size=psize)
            except ext4_grow.Ext4GrowUnavailable as e:
                log(str(e), "error")
                grown = 0
            except ext4_grow.Ext4GrowNoSpace as e:
                # PAD-2380: _check_room measures the same files before the copy; what it can't
                # see yet (a mode's own copy of a shared clip) can still run out of room here
                from . import spike3_room
                if e.need is None or e.avail is None:
                    raise PipelineError("Write card", str(e)) from None
                raise _refused("Write card", spike3_room.refusal(
                    e.need, e.avail, sorted(e.items, reverse=True), reader=reader,
                    original=original_path)) from None
            if grown < len(jobs):
                raise PipelineError(
                    "Write card",
                    "%d of %d file(s) that had to grow could not be copied "
                    "onto the card (see the log), so this card is not "
                    "complete." % (len(jobs) - grown, len(jobs)))
        if mplan is not None or mremove:
            from . import mode_write as MW, spike3_modes
            vol = dict(luks, part_offset=poff, part_size=psize)
            try:
                if mplan is not None:
                    spike3_modes.install(output_path, vol, mplan, log)
                else:
                    spike3_modes.remove(output_path, vol, log)
            except MW.ModeWriteError as e:
                raise PipelineError("Write card", "Modes: %s, so this card is not complete."
                                    % e) from None
        _write_record(output_path, original_path, complete=True,
                      counts=(n_audio, n_video, n_image, n_text), send_ranges=send_ranges,
                      card_size=card_size)
        _stock_words(output_path, original_path, assets_dir, log, key_source,
                     dex_carried=bool(getattr(mplan, "dex_file", "")))
        _colour_pass(output_path, original_path, assets_dir, log, key_source)      # PAD-2149
        n_prog = _text_pass(output_path, original_path, text_edits, log, key_source)      # PAD-2732
        if n_prog:
            n_text += n_prog
            _count_text(output_path, n_text)
        log("Wrote the Spike 3 card in %.0f s: %s (%d sound(s), %d video(s), "
            "%d image(s), %d display string(s)%s)."
            % (time.monotonic() - t0, output_path, n_audio, n_video, n_image,
               n_text, ", %d Godot project file(s)" % n_project if n_project else ""),
            "success")
        return (n_audio, n_video, n_image, n_text)
    except BaseException:
        if copier is not None:
            copier.join()              # never remove a file still being written
        raise
    finally:
        src.close()
        engine._rmtree(work)
        engine._rmtree_grow_plan(grow_plan)
        if scene_dir:
            engine._rmtree(scene_dir)


#: PAD-2115: a ``ranges`` patch file of an override set is records of ``<offset u64><length u32>``
#: then that many bytes, little-endian (s3run.sh applies them over the store's copy of the file)
RANGE_REC = "<QI"
#: the override set's own record (beside ``files``, so it never reaches the rig's /dump)
SET_MANIFEST = "overrides.json"


def _set_ranges(reader, written, whole, full=False):
    """``{path in /games: [(file offset, bytes)]}`` - what the copy-on-write *written*
    ``[(volume offset, n)]`` changed in each file, read back through *reader* (which sees the
    writes), for every file not in *whole* (a file that goes on whole carries them anyway).
    *full*: ``{path in /games: inode}`` instead, each such file to go on whole."""
    by_file = written_by_file(reader, written)
    want = {p[len("/games/"):]: rr for p, rr in by_file.items()
            if p[len("/games/"):] not in whole}
    if not want:
        return {}
    out = {}
    for path, _ino, node in reader.iter_regular_files(max_depth=32, min_size=1):
        rel = path.lstrip("/")
        rr = want.get(rel)
        if rr is None:
            continue
        out[rel] = node if full else [(int(off), bytes(reader.read_range(node, off, n)))
                                      for off, n in rr]
    return out


def write_overrides(original_path, assets_dir, out_dir, log=None, progress=None, cancel=None,
                    phase=None, key_source=None, whole_files=False):
    """PAD-2115: the Emulate tab's Spike 3 OVERRIDE SET - what a Write of *assets_dir* would
    change on *original_path*, without building a card.  The Write's own steps run over a
    copy-on-write view of the card (:func:`write_card`), and their result is staged in
    *out_dir* (emptied first) the way Try it hands files to the rig:

    * ``files/games.patch/patches`` - one ``<path in /games>|whole|<file>|`` line per file that
      goes on whole (a grown sound container, a rebuilt Godot pack, a scene, the menu-grown
      game program) and one ``<path in /games>|ranges|<file>|`` line per file changed in place
      (:data:`RANGE_REC` records); s3run.sh builds each in the rig slot's /games overlay from
      the card store's copy, and takes them away at the next run's start.
    * with modes, ``mode.so`` (preloaded by s3run.sh) and the mode files in ``files`` (copied
      to the rig's /dump), as Try it does.

    *whole_files*: every changed file goes on whole, none as ranges - for a run on a card
    other than *original_path* (one PAD built, whose files may have grown and moved), where
    the card's own copy of a file is not the one the ranges were measured on.

    Returns ``{"counts", "whole", "ranges", "mode_so", "files", "modes"}`` (paths in /games
    for whole and ranges), or None when canceled.  Raises ``engine.NothingToWrite`` when the
    project changes nothing."""
    import shutil
    import struct
    from . import spike3_modes
    from .spike3_music import PROGRAM_NAME
    files = os.path.join(out_dir, "files")
    gp = os.path.join(files, spike3_modes.GAMES_PATCH)
    shutil.rmtree(out_dir, ignore_errors=True)
    staged = {}

    def sink(st):
        os.makedirs(gp, exist_ok=True)
        lines = []
        for k, (rel, src) in enumerate(sorted(st["whole"].items())):
            name = "w%d" % k
            shutil.copyfile(src, os.path.join(gp, name))
            lines.append("%s|whole|%s|" % (rel, name))
        if whole_files:
            n0 = len(lines)
            for k, (rel, node) in enumerate(sorted(st["ranges"].items())):
                name = "w%d" % (n0 + k)
                with open(os.path.join(gp, name), "wb") as f:
                    for _off, body in st["reader"].read_file_chunks(node):
                        f.write(body)
                lines.append("%s|whole|%s|" % (rel, name))
            st = dict(st, whole=dict(st["whole"], **{r: "" for r in st["ranges"]}), ranges={})
        for k, (rel, runs) in enumerate(sorted(st["ranges"].items())):
            name = "r%d" % k
            with open(os.path.join(gp, name), "wb") as f:
                for off, body in runs:
                    f.write(struct.pack(RANGE_REC, off, len(body)))
                    f.write(body)
            lines.append("%s|ranges|%s|" % (rel, name))
        with open(os.path.join(gp, "patches"), "w", encoding="utf-8", newline="\n") as f:
            f.write("".join(l + "\n" for l in lines))
        mplan = st.get("mplan")
        mode_so, names = None, []
        if mplan is not None:
            mode_so = os.path.join(out_dir, "mode.so")
            shutil.copyfile(mplan.payload["so"], mode_so)
            for name, src, _mode in mplan.files():
                if name not in ("mode.so", PROGRAM_NAME):      # the program is in games.patch
                    shutil.copyfile(src, os.path.join(files, name))
            names = list(mplan.names)
        staged.update(counts=tuple(st["counts"]), whole=sorted(st["whole"]),
                      ranges=sorted(st["ranges"]), mode_so=mode_so, files=files, modes=names)

    try:
        write_card(original_path, assets_dir, None, log=log, progress=progress, cancel=cancel,
                   phase=phase, key_source=key_source, _set={"sink": sink, "full": whole_files})
    except _Cancelled:
        shutil.rmtree(out_dir, ignore_errors=True)
        return None
    except BaseException:
        shutil.rmtree(out_dir, ignore_errors=True)
        raise
    return staged


def _program_of(reader, menu):
    """``(path under /games, bytes)`` of the game program a Write puts on the card: *menu*'s
    grown one, else the card's. ``(None, None)`` when it can't be read."""
    from . import spike3_modes
    if menu is not None:
        with open(menu.staged, "rb") as f:
            return menu.rel, f.read()
    try:
        state, target = spike3_modes.card_state(reader)
        node = (spike3_modes.game_program(reader, target)
                if target and state in ("stock", "modes") else None)
    except Exception:                                   # noqa: BLE001 - an unreadable link
        node = None
    if node is None:
        return None, None
    rel = target[len("/games/"):] if target.startswith("/games/") else target.lstrip("/")
    return rel, bytes(reader.read_file_bytes(node))


def _full_frame_on_card(reader, menu):
    """PAD-2508: does the card's program already carry a list of clips shown without their zoom
    (:mod:`.clip_full_frame`, a card this app built)?"""
    from . import clip_full_frame as CFF
    raw = _program_of(reader, menu)[1]
    try:
        return raw is not None and CFF.find(raw).patched
    except CFF.FullFrameError:
        return False


def _program_lists(raw, job, full):
    """The game program *raw* with *job*'s own clip names (PAD-2000) and *full*'s Full frame list
    (PAD-2508), both in ONE read-only segment: a program has room for two at most, and the
    operator menu's rows may have taken one. ``None`` when nothing changed. Either may be None;
    one that can't go in says why and leaves the other alone."""
    from . import clip_full_frame as CFF, menu_settings as MS
    buf, blob, base_va, changed = bytearray(raw), b"", None, False
    try:
        base_va = MS._wide_append_segment(bytearray(raw), b"\0")       # where the names will be
    except Exception as e:                                  # noqa: BLE001 - never fail a Write over it
        no_room = "the game program could not be changed for them (%s)" % e
    if job is not None:
        if base_va is None:
            job.fail(no_room)
        else:
            try:
                plan = job.plan_program(raw, base_va)
                for off, b in plan.writes:
                    buf[off:off + len(b)] = b
                blob, changed = bytes(plan.blob or b""), bool(plan.writes)
            except Exception as e:                          # noqa: BLE001 - as above
                job.fail("the game program could not be changed for them (%s)" % e)
                buf = bytearray(raw)
    if full is not None:
        if base_va is None and full.names:
            full.fail(no_room)
        else:
            blob += bytes(-len(blob) % 4)
            try:
                writes, mine = CFF.plan(bytes(buf), full.names, (base_va or 0) + len(blob))
            except CFF.FullFrameError as e:
                full.fail(str(e))
            else:
                for off, b in writes:
                    buf[off:off + len(b)] = b
                blob, changed = blob + mine, changed or bool(writes)
                full.done(bool(writes))
    if not changed:
        return None
    if blob and MS._wide_append_segment(buf, blob) != base_va:
        raise RuntimeError("the game program's added segment moved")
    return bytes(buf)


def _full_frame_music(mplan, full):
    """PAD-2508: *full*'s list in the music modes' program too, which runs in the stock one's place."""
    from . import clip_full_frame as CFF
    path = getattr(mplan, "program", "")
    if not path or not full.ok:
        return
    with open(path, "rb") as f:
        raw = f.read()
    mine = CFF.Job(full.names, lambda text, level="info": full.log(text, level) if level == "warning" else None)
    new = _program_lists(raw, None, mine)
    if new is not None:
        with open(path, "wb") as f:
            f.write(new)


def own_clip_jobs(reader, assets_dir, records, menu, mplan, grow_jobs, work, log, full=None):
    """PAD-2000: the files a Spike 3 Write puts on whole for the modes' own copies of shared
    clips (*records*, :func:`.clip_modes.records`): the game program (*menu*'s grown one, else
    the card's) with each copy's mode pointed at its name, the new names in a read-only segment,
    then each bank that gains a copy and the copy's file. PAD-2508: *full*, the Full frame clips'
    :class:`.clip_full_frame.Job`, goes in the same program. ``[]`` when nothing can be made (the
    log says why). Raises RuntimeError when a copy whose program part is planned can't get its
    bank entry, so no mode names a clip the card lacks."""
    from types import SimpleNamespace
    from . import engine
    job = engine._own_clip_job(reader, assets_dir, records, log) if records else None
    if job is None and full is None:
        return []
    rel, raw = _program_of(reader, menu)
    out = []
    if raw is None:
        for j in (job, full):
            if j is not None:
                j.fail("the card's game program could not be read")
    else:
        new = _program_lists(raw, job, full)
        if new is not None:
            os.makedirs(work, exist_ok=True)
            staged = os.path.join(work, "game_program")
            with open(staged, "wb") as f:
                f.write(new)
            out.append((rel, staged))
    if job is None:
        return out
    modes = SimpleNamespace(replaced=[(r.lstrip("/"), s) for r, s in (mplan.jobs if mplan else [])
                                      if r.endswith("/scene.radium")])
    files = engine._own_clip_files(reader, job, assets_dir, work, modes, {}, list(grow_jobs), log)
    if files is None:
        return out              # no copy was made: the program has the Full frame list, or is not here
    return out + list(files["replaced"]) + list(files["new"])


class _Cancelled(Exception):
    pass


def written_by_file(reader, written):
    """PAD-1397: the games volume's in-place *written* ``[(offset, n)]`` as ``{"/games/<path>": [[file_off, n]]}``,
    merged, for the files they landed in.  A Send to a machine patches exactly these ranges rather than uploading a
    sound container or the game's image files whole.  Writes outside any file (a directory block, the
    filesystem's own bookkeeping) are not file changes and are left out; files copied whole afterwards are found
    by their changed inodes."""
    import bisect
    from . import engine
    if not written:
        return {}
    index = []
    for path, _ino, node in reader.iter_regular_files(max_depth=32, min_size=1):
        try:
            runs = reader.mapped_ranges(node)
        except Exception:                               # noqa: BLE001 - an inode the reader can't map
            continue
        for f_off, disk, n in runs:
            index.append((disk, disk + n, path, f_off))
    index.sort()
    starts = [e[0] for e in index]
    out = {}
    for off, n in written:
        pos = off
        while pos < off + n:
            i = bisect.bisect_right(starts, pos) - 1
            if i < 0 or not (index[i][0] <= pos < index[i][1]):
                nxt = bisect.bisect_right(starts, pos)
                if nxt >= len(index) or index[nxt][0] >= off + n:
                    break
                pos = index[nxt][0]
                continue
            d0, d1, path, f_off = index[i]
            take = min(d1, off + n) - pos
            out.setdefault("/games/" + path.lstrip("/"), []).append((f_off + pos - d0, take))
            pos += take
    return {p: [[int(a), int(b)] for a, b in engine._merge_ranges(rr)] for p, rr in sorted(out.items())}


def _write_record(output_path, original_path, complete, counts=None, send_ranges=None,
                  card_size=None):
    """The build record beside the card (engine.BUILD_MANIFEST_SUFFIX).  Its
    fresh ``build_id`` is what tells the Spike 3 card store this card from
    the last build under the same name (tools/spike3_emu/s3store.py
    card_id): the Write changes files in place, past the bytes the store
    fingerprints."""
    import uuid
    from . import engine
    rec = {"spike3": True, "build_id": uuid.uuid4().hex,
           "original": os.path.basename(original_path),
           "source_path": os.path.abspath(original_path),
           "complete": bool(complete)}
    try:
        rec["original_size"] = os.path.getsize(original_path)    # PAD-2146: names the original a restore asks for
    except OSError:
        pass
    if counts is not None:
        rec["counts"] = dict(zip(("audio", "video", "image", "text"), counts))
    if send_ranges is not None:
        rec["send_ranges"] = send_ranges
    if card_size:
        rec["card_size"] = card_size            # PAD-2509: grown for a bigger SD card
    try:
        engine._write_build_manifest(output_path, rec)
    except OSError:
        pass


class _Copier:
    """The card image copied to the output on a thread of its own while the
    edits are worked out - :func:`write_card` waits for it before the first
    write.

    PAD-1507: the copy is SPARSE (core.sparse_card.sparse_copy).  A Spike 3
    card is the whole 64 GB card and only 3-4 GB of it is data; the OS's
    own copy (CopyFileEx) wrote all 62 GB back out, zeros and all, so every
    build took 62 GB of the user's drive and minutes of writing.  Now only
    the source's allocated ranges are read (a compact library card is read
    in seconds) and only blocks with data are written; the build reads the
    same bytes either way.  The destination is full length from the start,
    so progress is the copy's own count, not the file's size.

    PAD-2333: a dump straight off an SD card has no holes, so all 62 GB of it
    was still read.  The blocks the card's own filesystems call free are left
    out now (spike3_card.copy_ranges) and read as zeros in the built card."""

    def __init__(self, src, dst, key_source=None):
        import threading
        self.src, self.dst = src, dst
        self.key_source = key_source
        self.error = None
        self.total = os.path.getsize(src)
        self.done = 0
        self.t0 = time.monotonic()
        self.thread = threading.Thread(target=self._run, daemon=True,
                                       name="spike3-card-copy")
        self.thread.start()

    def _progress(self, done, total):
        self.done = done

    def _run(self):
        from pinball_decryptor.core import sparse_card
        try:
            try:
                wanted = spike3_card.copy_ranges(self.src, self.key_source)
            except Exception:               # noqa: BLE001 - only a shortcut: copy all of it
                wanted = None
            sparse_card.sparse_copy(self.src, self.dst,
                                    progress=self._progress, wanted=wanted)
        except BaseException as e:          # noqa: BLE001 - raised by wait()
            self.error = e

    def join(self):
        self.thread.join()

    def wait(self, log, progress, check):
        if self.thread.is_alive():
            log("Waiting for the card image copy to finish (%.1f GB)..."
                % (self.total / 1e9), "info")
        while self.thread.is_alive():
            check()
            if progress:
                done = min(self.done, self.total)
                progress(done, self.total,
                         "Copying the card %d%%"
                         % (done * 100 // max(self.total, 1)))
            self.thread.join(1.0)
        if self.error is not None:
            raise OSError("Could not copy the card image to the build's "
                          "destination:\n\n    %s\n\n%s"
                          % (self.dst, self.error)) from self.error
        log("Copied the card image in %.0f s." % (time.monotonic() - self.t0),
            "info")


def _defaults_staged(assets_dir):
    """PAD-2112: True when the Defaults tab staged changes for *assets_dir*: the app bakes them into the card once it
    is built, so a Write with nothing else to change still builds it."""
    try:
        from ...core import staged_changes
        return bool(staged_changes.defaults_staged(assets_dir))
    except Exception:                                   # noqa: BLE001 - no record, no Defaults
        return False


class Spike3WritePipeline(BasePipeline):
    """The Write tab's job for a Spike 3 card."""

    PLAN_KIND = "stern-spike3-write"
    PLAN_BEFORE = WRITE_STEPS
    PLAN_PHASES = (
        ("Detecting the card", 5),
        ("Finding what you changed", 30),
        ("Encoding your files", 120),
        ("Writing the card", 240),
    )

    PHASES = PHASES

    def __init__(self, original_path, assets_dir, output_path,
                 log_cb, phase_cb, progress_cb, done_cb, update=None,
                 key_source=None):
        super().__init__(log_cb, phase_cb, progress_cb, done_cb)
        self.original_path = original_path
        self.assets_dir = assets_dir
        self.output_path = output_path
        self.key_source = key_source
        self.card_size_refusal = None

    def _run(self):
        from . import spike3, engine
        from .spike3_keys import Spike3KeyError
        from ...core import bluetooth_card, offline_insider, remote_buttons, ssh_card
        from ...core.card_extras import ExtrasError
        self._set_phase(0)  # Detect
        try:
            config = ssh_card.validate_request(self.original_path, self.assets_dir, key_source=self.key_source)
            recovering = ssh_card.pending_marker(self.output_path).exists()
            if config is not None or recovering:
                ssh_card.validate_output(self.original_path, self.output_path)
        except ExtrasError as e:
            raise PipelineError('Remote access', str(e)) from e
        try:
            # PAD-1554: the Bluetooth headphones plugin goes on the system partition the same checked way,
            # and is refused here, before anything is built, when it is ticked and cannot go on
            bt_config = bluetooth_card.validate_request(self.original_path, self.assets_dir,
                                                        key_source=self.key_source)
            if bt_config is not None:
                ssh_card.validate_output(self.original_path, self.output_path)
        except ExtrasError as e:
            raise PipelineError('Bluetooth headphones', str(e)) from e
        try:
            # PAD-2091: Offline Insider, Insider Connected answered on the machine (core/offline_insider.py)
            ins_config = offline_insider.validate_request(self.original_path, self.assets_dir,
                                                          key_source=self.key_source)
            if ins_config is not None:
                ssh_card.validate_output(self.original_path, self.output_path)
        except ExtrasError as e:
            raise PipelineError('Offline Insider', str(e)) from e
        try:
            # PAD-2380: the project's remote-buttons choice (core/remote_buttons.py), which a Spike 3 build dropped
            btn_config = remote_buttons.validate_request(self.original_path, self.assets_dir,
                                                         key_source=self.key_source)
            if btn_config is not None:
                ssh_card.validate_output(self.original_path, self.output_path)
        except ExtrasError as e:
            raise PipelineError('Remote buttons', str(e)) from e
        # parity: dispatch, this pipeline only writes Spike 3 cards
        if not spike3.is_spike3_card(self.original_path):
            raise PipelineError("Detect", "The original is not a Stern Spike 3 "
                                "secure SD-card image.")
        # PAD-1531: say who the card lets in over the network, before anything is built
        ssh_card.say_who_gets_in(self.original_path, config, self._log, key_source=self.key_source)
        try:
            # PAD-2509: a bigger SD card this card or this computer can't do, said before the work
            from . import spike3_card_size
            spike3_card_size.preflight(self.original_path, None)
        except spike3_card_size.CardSizeError as e:
            raise PipelineError("Detect", str(e)) from None
        self._check_cancel()
        try:
            counts = write_card(self.original_path, self.assets_dir,
                                self.output_path, log=self._log,
                                progress=self._progress,
                                cancel=lambda: self._cancelled,
                                phase=self._set_phase,
                                key_source=self.key_source,
                                **({'allow_empty': True} if config is not None or bt_config is not None
                                   or ins_config is not None or btn_config is not None or recovering
                                   or _defaults_staged(self.assets_dir) else {}))
        except _Cancelled:
            _discard(self.output_path)
            self._check_cancel()
            raise PipelineError("Write card", "Cancelled.")
        except PipelineError as e:
            self.card_size_refusal = getattr(e, "refusal", None)
            raise
        except Spike3KeyError as e:
            raise PipelineError("Stage", str(e))
        except engine.NothingToWrite as e:
            raise PipelineError("Stage", str(e))
        except RuntimeError as e:
            _discard(self.output_path)
            raise PipelineError("Encode", str(e))
        n_audio, n_video, n_image, n_text = counts
        bits = []
        for n, word in ((n_audio, "sound"), (n_video, "video"),
                        (n_image, "image"), (n_text, "display string")):
            if n:
                bits.append("%d %s%s" % (n, word, "" if n == 1 else "s"))
        marker = ssh_card.pending_marker(self.output_path)
        note = bt_note = ins_note = btn_note = ''
        if any(c is not None for c in (config, bt_config, ins_config, btn_config)):
            step = 'Remote access'
            try:
                marker.write_text('Incomplete SSH preparation; do not flash.\n')
                if config is not None:
                    note = ssh_card.apply_to_build(self.original_path, self.output_path, config,
                        log=self._log, cancel=lambda: self._cancelled, key_source=self.key_source)
                    self._check_cancel()
                if bt_config is not None:
                    step = 'Bluetooth headphones'
                    bt_note = bluetooth_card.apply_to_build(
                        self.original_path, self.output_path, bt_config,
                        log=self._log, cancel=lambda: self._cancelled, key_source=self.key_source)
                    self._check_cancel()
                if ins_config is not None:
                    step = 'Offline Insider'
                    ins_note = offline_insider.apply_to_build(
                        self.original_path, self.output_path, ins_config,
                        log=self._log, cancel=lambda: self._cancelled, key_source=self.key_source)
                    self._check_cancel()
                if btn_config is not None:
                    step = 'Remote buttons'
                    btn_note = remote_buttons.apply_to_build(
                        self.original_path, self.output_path, btn_config,
                        log=self._log, cancel=lambda: self._cancelled, key_source=self.key_source)
                    self._check_cancel()
                ssh_card.note_build(self.output_path, self.assets_dir)
                marker.unlink(missing_ok=True)
            except Exception as e:
                if os.path.isfile(self.output_path):
                    try:
                        os.replace(self.output_path, self.output_path + '.ssh-incomplete')
                    except OSError:
                        pass
                raise PipelineError(step, str(e)) from e
        elif recovering:
            self._check_cancel()
            if not engine.read_build_manifest(self.output_path).get('complete'):
                raise PipelineError('Remote access', 'The rebuild did not record a complete image; its failure marker was retained.')
            marker.unlink(missing_ok=True)
        guard_note = '' if self._cancelled else self._guard_updater(marker)
        named = ' and '.join(n for n, said in (('remote access (SSH)', note), ('Bluetooth headphones', bt_note),
                                               ('Offline Insider', ins_note), ('remote buttons', btn_note)) if said)
        # PAD-2112: a Write for the Defaults tab's changes alone; the app puts them in once this is done
        dflt_note = ('The settings staged on the Defaults tab go in next.'
                     if not bits and _defaults_staged(self.assets_dir) else '')
        # PAD-2146: the card carries the project it was built from, last, so nothing changes the card after it
        project_note = '' if self._cancelled else self._put_project()
        if project_note:
            project_note = 'The card carries %s.' % project_note
        notes = '\n'.join(n for n in (note, bt_note, ins_note, btn_note, guard_note, project_note, dflt_note) if n)
        self._done(True, "Wrote %s to %s%s" % (", ".join(bits) or named or 'the card',
                       self.output_path, ('\n' + notes) if notes else ''))

    def _put_project(self):
        """PAD-2146 (Simon's ask on Spike 2, 2026-12-04): the project this card was built from, on the card
        (plugins/stern/project_on_card.py) at the level the Write tab names; at "minimum" a project the starting card
        carried is taken off. A project that cannot go on is said; the card is written and good without it."""
        from . import engine, project_on_card as POC
        out = self.output_path
        if not out or not os.path.isfile(out) or not (engine.read_build_manifest(out) or {}).get('complete'):
            return ''
        POC.remember_keys(out, self.key_source)
        try:
            if POC.wanted(self.assets_dir):
                return POC.put_on_card(out, self.assets_dir, log=self._log, cancel=lambda: self._cancelled)
            from ...core import kept_bundle
            kept_bundle.drop(self.assets_dir)
            POC.clear_from_card(out, log=self._log)
        except Exception as e:                          # noqa: BLE001 - the card itself is written and good
            self._log("The project could not be put on the card (%s). The card is written without it." % e,
                      "warning")
        return ''

    def _guard_updater(self, marker):
        """PAD-1585: Stern's own updater guarded on the built image (core/update_guard.py), as on Spike 2: a Stern
        update on a USB stick or from Insider Connected is never installed over this card. Opened with the
        card's keys; a failure part way quarantines the image like the add-ons. -> the summary's line or ''."""
        from . import engine
        from ...core import ssh_spike3, update_guard
        from ...core.card_extras import ExtrasError
        out = self.output_path
        if not out or not os.path.isfile(out) or os.path.islink(out):
            return ''
        try:
            keys = ssh_spike3.key_for(self.original_path, self.key_source)
            before = update_guard.state(out, keys)
        except (ExtrasError, OSError, ValueError) as e:
            self._log("Stern's updater could not be read on this image (%s), so it was left as it is." % e,
                      'warning')
            return ''
        if before != 'open':
            return update_guard.apply_to_spike3_build(self.original_path, out, keys, log=self._log)
        try:
            marker.write_text('Incomplete system partition preparation; do not flash.' + chr(10))
            text = update_guard.apply_to_spike3_build(self.original_path, out, keys, log=self._log,
                                                      cancel=lambda: self._cancelled)
            rec = engine.read_build_manifest(out)
            if rec:
                rec['output'] = engine._file_stamp(out)
                engine._write_build_manifest(out, rec)
            marker.unlink(missing_ok=True)
            return text
        except Exception as e:
            try:
                os.replace(out, out + '.ssh-incomplete')
            except OSError:
                pass
            raise PipelineError('Update guard', str(e)) from e


def _discard(path):
    try:
        os.remove(path)
    except OSError:
        pass
