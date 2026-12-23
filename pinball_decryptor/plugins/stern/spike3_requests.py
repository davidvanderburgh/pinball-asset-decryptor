"""Stern **Spike 3**: the game's sound REQUESTS and the sounds each plays (PAD-1244).

The Audio tab's Requests column (PAD-635) reads :data:`.clip_sounds.REQUESTS_TSV`, which a
Spike 2 extract writes by booting the 32-bit game firmware and asking its own
``get_asset_descriptor`` what every sound id plays.  A Spike 3 game is a 64-bit (aarch64)
position-independent program, but the tables it is built from are Spike 2's, so the whole map
is read statically here, no emulator:

* **The request table.**  The same generated registry of ``{table, count, record size}``
  triples, now three u64s; the request table's records are 32 bytes with the sid-list pointer
  at +16, and as on Spike 2 the last record points at the table's own end (the sid lists start
  right after it).  Every pointer of a PIE is zero-relocated: its value is the addend of an
  ``R_AARCH64_RELATIVE`` entry in ``.rela.dyn`` (:func:`relocations`).  Fallout LE 0.82: 2298
  requests whose lists reach 2870 of its 2873 sound ids.
* **The Sound Test names.**  Spike 2's menu shape too: name groups (five equal pointers to the
  entry's name, then a zero; 48 bytes) and an array of ``{group, node id}`` (16 bytes) whose
  node id is the request id.
* **Sound id -> recording.**  On Spike 2 the descriptors are whitened and only the firmware
  finds them; on Spike 3 they are plaintext in ``image.bin``: the header's u64 at ``0x20`` ends
  a table of five equal u64 pointers per sound id (``5 * fragments``), each at the sound's
  descriptor in the block between the last PCM body and the master directory.  A descriptor
  names each recording it plays with Spike 2's op-11 marker (``0b 00 xx 00``) followed by the
  record's own ``flags_lo`` and ``param`` words (the master directory's +0x08/+0x0c), unique per
  record.  Fallout LE 0.82: 2864 of 2873 sound ids name a recording, all 2870 recordings named.

Best-effort throughout: anything off-pattern gives nothing, and the Audio tab then says why it
has no Requests column.
"""

from __future__ import annotations

import os
import re
import struct

#: ``R_AARCH64_RELATIVE``
_R_RELATIVE = 1027
#: request-table record sizes worth trying (Spike 3 builds use 32)
_REC_SIZES = (24, 32, 40, 48)
_MIN_REQUESTS = 8
_MAX_REQUESTS = 1 << 20
#: share of the sound ids a genuine request table reaches by itself. Spike 2's bound
#: (sound_requests.py) is 9/10, and Fallout, Pokemon, both Star Wars 2025 and ELG reach 96-100%;
#: Transformers LE 0.96's 1545 requests reach 66% of its 4945 sound ids (PAD-1359: 1490 of them
#: name a recording).
_SPAN_NUM, _SPAN_DEN = 1, 2
#: a table reaching less is still the request table when it reaches at least a tenth of the sound
#: ids and DOMINATES: :data:`_DOMINANCE` times the reach of every other registry table. Walking
#: Dead Remastered LE 0.92's 817 requests reach 1344 of its 7836 sound ids (17%; 746 of them name
#: a recording), the next table 9. No other registry table of any card reaches 2%.
_FLOOR_NUM, _FLOOR_DEN = 1, 10
_DOMINANCE = 3
LIST_MAX = 1 << 16
#: name groups: five equal pointers to the entry's name (then a zero), 48 bytes apart
_GROUP_PTRS = 5
#: ``image.bin``: the u64 that ends the sound-id pointer table, and pointers per sound id
_DESC_TABLE_END = 0x20
_PTRS_PER_SID = 5
_OP11_ANY = re.compile(rb"\x0b\x00.\x00", re.S)


class Program:
    """A 64-bit little-endian ELF game program: its bytes, file offsets of virtual
    addresses, and the relocated value of every pointer slot."""

    def __init__(self, raw):
        self.raw = raw
        if raw[:4] != b"\x7fELF" or raw[4] != 2 or raw[5] != 1:
            raise ValueError("not a 64-bit little-endian ELF")
        phoff = struct.unpack_from("<Q", raw, 0x20)[0]
        phentsize, phnum = struct.unpack_from("<HH", raw, 0x36)
        self.segs = []
        for i in range(phnum):
            p_type, _fl, off, vaddr, _pa, filesz, _memsz, _al = struct.unpack_from(
                "<IIQQQQQQ", raw, phoff + i * phentsize)
            if p_type == 1 and filesz:
                self.segs.append((vaddr, off, filesz))
        self.rel = relocations(raw)

    def off(self, va):
        for vaddr, foff, filesz in self.segs:
            if vaddr <= va < vaddr + filesz:
                return foff + va - vaddr
        return None

    def u64(self, va):
        o = self.off(va)
        if o is None or o + 8 > len(self.raw):
            return None
        return struct.unpack_from("<Q", self.raw, o)[0]

    def ptr(self, va):
        """The pointer stored at *va* once loaded (``None``: not a relocated slot)."""
        return self.rel.get(va)

    def cstr(self, va, limit=96):
        o = self.off(va)
        if o is None:
            return None
        end = self.raw.find(b"\x00", o, o + limit)
        if end <= o:
            return None
        s = self.raw[o:end]
        if not all(32 <= c < 127 for c in s):
            return None
        return s.decode("latin1")


def relocations(raw):
    """``{slot VA: value}`` of every ``R_AARCH64_RELATIVE`` relocation (``.rela.dyn``, found
    through the dynamic section's ``DT_RELA``/``DT_RELASZ``, else the section headers)."""
    shoff = struct.unpack_from("<Q", raw, 0x28)[0]
    shentsize, shnum, shstrndx = struct.unpack_from("<HHH", raw, 0x3a)
    rela = []
    if shoff and shnum and shoff + shnum * shentsize <= len(raw):
        secs = [struct.unpack_from("<IIQQQQIIQQ", raw, shoff + i * shentsize)
                for i in range(shnum)]
        for s in secs:
            if s[1] == 4 and s[9] == 24:                     # SHT_RELA, Elf64_Rela
                rela.append((s[4], s[5]))
    out = {}
    for off, size in rela:
        end = min(off + size, len(raw))
        for o in range(off, end - 23, 24):
            r_off, r_info, r_add = struct.unpack_from("<QQq", raw, o)
            if r_info & 0xffffffff == _R_RELATIVE:
                out[r_off] = r_add
    return out


def _read_list(prog, va):
    sids = []
    o = prog.off(va)
    if o is None:
        return sids
    raw = prog.raw
    for i in range(LIST_MAX):
        if o + 4 * i + 4 > len(raw):
            break
        s = struct.unpack_from("<I", raw, o + 4 * i)[0]
        if s == 0:
            break
        sids.append(s)
    return sids


def request_table(prog, fragments):
    """``[[sid, ...] per request]`` of the game program, or ``[]`` (:func:`request_table_at`)."""
    return request_table_at(prog, fragments)[0]


def request_table_at(prog, fragments):
    """``(lists, table VA, registry triple VA)``: :func:`request_table`'s ``[[sid, ...] per
    request]`` and where the table and its registry triple are (PAD-2000: the code that makes
    either address is the sound worker's, :mod:`.clip_sounds64`), or ``([], None, None)``.

    A registry triple ``{table, count, size}`` is a candidate only when its table's last record
    points at the table's own end. The one whose lists reach the most of the card's *fragments*
    sound ids is taken when it reaches half of them, or a tenth and :data:`_DOMINANCE` times any
    other candidate (the meaning test that tells the table from the generator's other tables)."""
    if not fragments:
        return [], None, None
    found = []
    for a, table in prog.rel.items():
        count = prog.u64(a + 8)
        size = prog.u64(a + 16)
        if size not in _REC_SIZES or not count or not _MIN_REQUESTS <= count < _MAX_REQUESTS:
            continue
        end = table + count * size
        last = table + (count - 1) * size
        field = next((f for f in range(0, size, 8) if prog.ptr(last + f) == end), None)
        if field is None:
            continue
        lists = []
        for r in range(count):
            p = prog.ptr(table + r * size + field)
            lists.append(_read_list(prog, p) if p else [])
        reach = len({s for li in lists for s in li if s < fragments})
        if reach:
            found.append((reach, count, lists, table, a))
    if not found:
        return [], None, None
    found.sort(key=lambda f: (f[0], f[1]), reverse=True)
    reach, _count, lists, table, reg = found[0]
    runner_up = found[1][0] if len(found) > 1 else 0
    if reach * _SPAN_DEN >= fragments * _SPAN_NUM:
        return lists, table, reg
    if reach * _FLOOR_DEN >= fragments * _FLOOR_NUM and reach >= _DOMINANCE * runner_up:
        return lists, table, reg
    return [], None, None


def menu_entries(prog, lists):
    """``[(request, Sound Test name)]`` in the menu's own order: the longest ``{group, node id}``
    array of the program, an entry kept where its node id is a request, it names a sound (not
    ``INVALID``), and it is not left on a placeholder sound (Spike 2's rules,
    :mod:`.spike2.sfx_names`)."""
    from .spike2 import sfx_names as SN
    n = len(lists)
    if not n:
        return []
    rel = prog.rel

    def group_name(va):
        p = rel.get(va)
        if p is None or any(rel.get(va + 8 * k) != p for k in range(1, _GROUP_PTRS)):
            return None
        return prog.cstr(p)

    entries = {}                                   # array slot VA -> (group VA, node id, name)
    for a, g in rel.items():
        nid = prog.u64(a + 8)
        if nid is None or nid >= n:
            continue
        name = group_name(g)
        if name is not None:
            entries[a] = (g, nid, name)
    run, best = [], []
    for a in sorted(entries):
        if run and a - run[-1] != 16:
            run = []
        run.append(a)
        if len(run) > len(best):
            best = list(run)
    found = []
    for g, nid, name in sorted(entries[a] for a in best):
        if SN._is_sound_entry(name) and lists[nid]:
            found.append((nid, lists[nid][-1], name.strip()))
    parked = SN._placeholder_sids([(sid, name) for _n, sid, name in found])
    return [(nid, name) for nid, sid, name in found if sid not in parked]


def menu_names(prog, lists):
    """``{request: Sound Test name}`` (:func:`menu_entries`)."""
    return dict(menu_entries(prog, lists))


def sound_names(entries, lists, parts, seconds_by_idx, log=None):
    """``{idx: Sound Test name}`` for the decoded sounds the menu names: each entry's sound is
    the first part of the last sound id its request plays (the menu's own pick, Spike 2's
    ``locate_menu_sids``), the earlier entry wins a shared sound, music-length sounds keep
    their idx names unless the entry is music, and the map has to pass Spike 2's check of the
    names against the audio (:func:`.spike2.sfx_names.validate_name_map`)."""
    from .spike2 import sfx_names as SN
    picked = []
    for nid, name in entries:
        sid = lists[nid][-1]
        p = parts.get(sid)
        if p:
            picked.append((sid, name, p[0]))
    result = SN._select_names(picked, seconds_by_idx)
    if not result:
        return {}
    ok, report = SN.validate_name_map(result, seconds_by_idx)
    if not ok:
        if log:
            log("Sound Test names didn't match the audio on this card (%s), so the sounds "
                "keep their idx names." % report, "info")
        return {}
    return result


_ILLEGAL_FN = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_BARE_WAV = re.compile(r"^(?:\d+m\d+s\d+ - )?idx0*(\d+)\.wav$", re.IGNORECASE)  # PAD-1998: length-prefixed too


def named_file(fn, name_map):
    """What the bare ``idxNNNN.wav`` *fn* is called with its name from *name_map*
    (``idxNNNN - <NAME>.wav``), or ``None`` when the map does not name it."""
    m = _BARE_WAV.match(fn)
    name = name_map.get(int(m.group(1))) if m else None
    if not name:
        return None
    safe = _ILLEGAL_FN.sub("", name).strip().rstrip(".")[:80] or "sound"
    return fn[:-4] + " - " + safe + ".wav"


def apply_names(audio_dir, name_map, log=None):
    """Rename each bare ``idxNNNN.wav`` the map names to ``idxNNNN - <NAME>.wav`` (as Spike 2's
    menu-named files are).  Returns the count renamed."""
    if not name_map or not os.path.isdir(audio_dir):
        return 0
    renamed = 0
    for fn in sorted(os.listdir(audio_dir)):
        named = named_file(fn, name_map)
        if not named:
            continue
        try:
            os.replace(os.path.join(audio_dir, fn), os.path.join(audio_dir, named))
            renamed += 1
        except OSError:
            pass
    if renamed and log:
        log("Named %d sounds with the names the game gives them." % renamed, "success")
    return renamed


def sound_parts(image_path, levels=None):
    """``{sid: [idx, ...]}``: the master-directory records (Extract's ``idxNNNN.wav``) each sound
    id of the plaintext Spike 3 ``image.bin`` at *image_path* plays, its first part first.
    ``{}`` when the container's descriptor table is not where its header says. *image_path* may
    be an open binary file (PAD-1296: one read off a card's volume).

    PAD-1379: a music bank ``image-scNN.bin`` too (docs/plans/spike3_modes.md "Music modes for bank
    songs"): its header's 0x20 is 0 and its own descriptor table runs from 0x28 to 0x48, the sound-id
    count at 0x5c and the records at 0x60; its sound id ``n`` is the game's ``NN << 16 | n``, and the
    indices are the bank's records (Extract's ``music_catNN_NNNN``).

    PAD-2289: *levels*, a dict, is filled with ``{sid: steps}``, how far under full level the descriptor plays the
    sound, in the codec's 1/3 dB steps (its op 2: AC/DC 0.87's request 50 says 80, and measured 25 dB down)."""
    import contextlib
    from .info import container_counts
    opened = (open(image_path, "rb") if isinstance(image_path, (str, bytes, os.PathLike))
              else contextlib.nullcontext(image_path))
    with opened as f:
        f.seek(0)
        head = f.read(0x100)
        if len(head) < 0x68:
            return {}
        md = struct.unpack_from("<Q", head, 0x40)[0]
        if struct.unpack_from("<Q", head, _DESC_TABLE_END)[0] == 0:          # a music bank
            tstart, tend = struct.unpack_from("<Q", head, 0x28)[0], struct.unpack_from("<Q", head, 0x48)[0]
            fragments, count = struct.unpack_from("<II", head, 0x5c)
            if not (0 < fragments < 500_000 and 0 < count < 500_000) \
                    or tend - tstart != 8 * _PTRS_PER_SID * fragments:
                return {}
            low = 0x68
        else:
            fragments, count = container_counts(head)
            if not fragments or not count:
                return {}
            tend = struct.unpack_from("<Q", head, _DESC_TABLE_END)[0]
            tstart = tend - 8 * _PTRS_PER_SID * fragments
            low = 0x80
        size = f.seek(0, 2)
        if not low <= tstart < tend <= md or md + 24 * count > size:
            return {}
        f.seek(tstart)
        t = f.read(tend - tstart)
        f.seek(md)
        dd = f.read(24 * count)
        ptrs = [struct.unpack_from("<Q", t, 8 * _PTRS_PER_SID * s)[0] for s in range(fragments)]
        lo = min(ptrs)
        if not tend <= lo < md:
            return {}
        f.seek(lo)
        block = f.read(md - lo)
    key = {}
    for i in range(count):
        k = struct.unpack_from("<Q", dd, i * 24 + 8)[0]          # flags_lo | param << 32
        key.setdefault(k, i)
    starts = sorted(set(ptrs))
    extent = {a: b - a for a, b in zip(starts, starts[1:] + [md])}
    out = {}
    for sid, a in enumerate(ptrs):
        d = block[a - lo:a - lo + extent[a]]
        if not d or d[0] != 5:
            continue
        if levels is not None and d[7:9] == b"\x02\x00" and len(d) > 9:
            levels[sid] = d[9]
        parts = []
        for m in _OP11_ANY.finditer(d, 9):
            p = m.start()
            if p + 12 > len(d):
                break
            i = key.get(struct.unpack_from("<Q", d, p + 4)[0])
            if i is not None and i not in parts:
                parts.append(i)
        if parts:
            out[sid] = parts
    return out


def song_plays(image, banks=None):
    """PAD-1379: ``{sid: [slot, ...]}`` - every sound id of the card the records it plays, first part first, as
    the project's song slots name them: ``image.bin``'s (*image*, a path or an open file) by their idx, a music
    bank's (*banks*, ``{NN: path or file}`` of ``image-scNN.bin``) as ``NN << 16 | n`` playing
    :func:`.sound_modes.bank_slot_key` of its records. What :func:`.cab_shows.sids_for_slot` reads a show's
    song's sound ids from (engine._sound_id_plays' shape on Spike 2)."""
    from .sound_modes import bank_slot_key
    out = dict(sound_parts(image)) if image is not None else {}
    for nn, f in sorted((banks or {}).items()):
        for n, recs in sound_parts(f).items():
            if 0 <= n <= 0xFFFF:
                out[(int(nn) << 16) | n] = [bank_slot_key(nn, r) for r in recs]
    return out


def resolve(lists, parts):
    """``(idx_of, also)`` as :func:`.clip_sounds.resolve_requests` gives them: each request's
    sounds by its sound ids' first parts, and the later parts it plays besides."""
    idx_of, also = {}, {}
    for req, sids in enumerate(lists):
        got, more = [], []
        for sid in sids:
            p = parts.get(sid, ())
            if p and p[0] not in got:
                got.append(p[0])
            more.extend(i for i in p[1:] if i not in more)
        if got:
            idx_of[req] = got
        more = [i for i in more if i not in got]
        if more:
            also[req] = more
    return idx_of, also


def seconds_by_idx(image_path):
    """``{idx: seconds}`` of the container's recordings (44100 Hz frames).  *image_path* may be
    an open binary file."""
    from .spike3_sound import ImageSound
    img = (ImageSound.from_file(image_path) if hasattr(image_path, "read")
           else ImageSound(image_path))
    return {r.index: r.duration_s for r in img.records}


def map_sounds(game_raw, image_path, output_dir, audio_dir=None, log=None, names=None):
    """From the Spike 3 game program's bytes *game_raw* and its ``image.bin`` at *image_path*:
    write :data:`.clip_sounds.REQUESTS_TSV` into *output_dir* (the Audio tab's Requests column;
    ``None``: no map; *image_path* may be an open binary file) and,
    with *audio_dir* (the folder its ``idxNNNN.wav`` were decoded to), name the sounds the
    game's Sound Test names, as a Spike 2 extract does, and the music its DJ Mixer names
    (:mod:`.dj_mixer`; a Sound Test name wins).  Returns ``(requests mapped, sounds
    named)``; ``(0, 0)`` writes nothing, and the Audio tab then says it could not be read.
    ``PINBALL_SOUND_REQUESTS=0`` / ``PINBALL_SFX_NAMES=0`` turn either off (Spike 2's).
    With the dict *names* the sounds are not written yet (PAD-2280): it gets ``{idx: name}``
    for :func:`named_file` and no file is renamed."""
    from . import clip_sounds as _cs
    from .info import container_counts
    mapped = named = 0
    try:
        if hasattr(image_path, "read"):          # PAD-2172: one open on a card's volume
            image_path.seek(0)
            fragments = container_counts(image_path.read(0x100))[0]
        else:
            with open(image_path, "rb") as f:
                fragments = container_counts(f.read(0x100))[0]
        prog = Program(game_raw)
        lists = request_table(prog, fragments)
        if not lists:
            if log and output_dir:
                log("The game's sound request table wasn't found, so the sounds keep their "
                    "idx names and the Audio tab has no Requests column for this card.", "info")
            elif log:
                log("%s: its program has no Sound Test, so these sounds keep their idx names."
                    % os.path.basename(os.path.normpath(audio_dir or "")), "info")
            return 0, 0
        parts = sound_parts(image_path)
        entries = menu_entries(prog, lists)
        idx_of, also = resolve(lists, parts)
        # PAD-2118: a request the Sound Test leaves unnamed takes its DJ Mixer song name
        from . import dj_mixer
        req_names = dict(entries)
        songs = {}
        mixer = dj_mixer.names_from_program(game_raw, max_request=len(lists))
        for req, song in mixer.items():
            if not req_names.get(req):
                req_names[req] = song
                if idx_of.get(req):
                    songs.setdefault(idx_of[req][0], song)
        if mixer and log and output_dir:
            log("Found %d song names in the game's DJ Mixer." % len(mixer), "info")
        if output_dir:
            dj_mixer.write_songs(output_dir, [(r, idx_of[r][0], s) for r, s in mixer.items()
                                              if idx_of.get(r)])
        if output_dir and os.environ.get("PINBALL_SOUND_REQUESTS") != "0":
            if idx_of:
                _cs.write_requests(os.path.join(output_dir, _cs.REQUESTS_TSV), lists, idx_of,
                                   req_names, also=also)
                mapped = len(idx_of)
                if log:
                    log("Mapped %d of the game's %d sound requests to their sounds (%s)."
                        % (mapped, len(lists), _cs.REQUESTS_TSV), "info")
            elif log:
                log("The game's sound requests couldn't be matched to its sounds.", "info")
        if audio_dir and os.environ.get("PINBALL_SFX_NAMES") != "0":
            found = {**songs, **sound_names(entries, lists, parts,
                                            seconds_by_idx(image_path), log)}
            if names is None:
                named = apply_names(audio_dir, found, log)
            else:
                names.update(found)
                named = len(found)
    except Exception as e:                                   # noqa: BLE001
        if log:
            log("The sound request map couldn't be written (%s)." % e, "info")
    return mapped, named
