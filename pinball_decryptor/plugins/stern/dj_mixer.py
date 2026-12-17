"""Song names from the game's own DJ Mixer (Jukebox) lists (PAD-2118).

Most Spike 2 and Spike 3 titles carry a DJ Mixer: a Free Play adjustment that
lets the player pick the music, by name, from one or more song lists (ALL
SONGS plus playlists).  The lists are plain data in the game program, so the
names can be read without running anything:

* a song record is 16 bytes, ``<HHIII``: the sound request it plays, the text
  id of its name, a zero word and two fade times in ms (0..a few thousand);
* a list is a run of such records ended by an all-zero record, at least one
  of them with a fade time set and all its requests within one block;
* a text id counts back FROM THE END of the game's text table (the same
  reversed numbering the Sound Test uses).  Spike 2's table is 24-byte
  entries of 5 language pointers + 0; Spike 3's is 48-byte entries of 5
  relocated pointers + 0, its strings UTF-8 or Latin-1 ("POKÉMON THEME");
* the newer Spike 3 framework (Pokemon) keeps one list of ``<HHIQ>`` records
  instead: request, text id, a zero word and a relocated pointer to the name
  of the video the mixer shows behind the song.  It has no fade times and no
  all-zero end: the list stops at the first record that is not a song.

:func:`names_from_program` returns ``{request: name}`` for either platform,
``{}`` for a title without a DJ Mixer (Beatles, Deadpool) or an unreadable
program.  Names the game itself marks as placeholders ("UNUSED 3") are left
out.  Lists overlap; a request named in several keeps the name its longest
list gives it.
"""

import os
import re
import struct

#: Fewest records a song list may have (shorter runs are chance matches).
MIN_SONGS = 3
#: Highest fade time accepted in a song record, ms.
MAX_FADE_MS = 60000
#: Widest gap between a list's lowest and highest request (real lists keep
#: their songs in one block: Venom's 64 span 63).
MAX_SPREAD = 255

_UNUSED = re.compile(r"^\s*UNUSED\b", re.I)


def _clean(s):
    s = (s or "").strip()
    if not s or not s.isprintable() or len(s) > 80:
        return None
    return s


# ---- text tables -----------------------------------------------------------

def spike2_text(raw):
    """``(count, text_of)`` for a 32-bit ARM Spike 2 game program: the longest
    run of 24-byte text entries in its data segments, *text_of(id)* the first
    language's string of entry *id* counted from the end.  ``(0, None)`` when
    none is found."""
    from .spike2.elf import parse_elf
    segs, _ = parse_elf(raw)

    def v2o(v):
        for va, off, fs, _ms in segs:
            if va <= v < va + fs:
                return off + v - va
        return None

    best = None
    for _va, off, fs, _ms in segs[1:]:
        end = min(off + fs, len(raw))
        a, run, start = off - off % 4, 0, None
        while a + 24 <= end:
            w = struct.unpack_from("<6I", raw, a)
            if w[5] == 0 and all(w[:5]) and \
                    all(v2o(x) is not None for x in w[:5]):
                if not run:
                    start = a
                run += 1
                a += 24
                continue
            if run and (best is None or run > best[1]):
                best = (start, run)
            run = 0
            a += 4
        if run and (best is None or run > best[1]):
            best = (start, run)
    if best is None or best[1] < 200:
        return 0, None
    last = best[0] + (best[1] - 1) * 24

    def text_of(i):
        if not 0 <= i < best[1]:
            return None
        o = v2o(struct.unpack_from("<I", raw, last - i * 24)[0])
        if o is None:
            return None
        e = raw.find(b"\0", o, o + 256)
        return raw[o:e].decode("latin-1") if e > o else None
    return best[1], text_of


def spike3_text(prog):
    """``(count, text_of)`` for a Spike 3 :class:`.spike3_requests.Program`:
    the longest run of 48-byte entries whose five pointer slots are all
    relocated and whose sixth is a plain zero.  Translated entries point at
    five different strings, so the slots are not required to match."""
    rel = prog.rel
    starts = sorted(va for va in rel
                    if all((va + 8 * k) in rel for k in range(1, 5))
                    and (va + 40) not in rel and prog.u64(va + 40) == 0)
    ok = set(starts)
    best = None
    for va in starts:
        if va - 48 in ok:
            continue                        # not the start of a run
        n = 1
        while va + 48 * n in ok:
            n += 1
        if best is None or n > best[1]:
            best = (va, n)
    if best is None or best[1] < 200:
        return 0, None
    last = best[0] + (best[1] - 1) * 48

    def text_of(i):
        if not 0 <= i < best[1]:
            return None
        p = rel.get(last - i * 48)
        return _utf8(prog, p) if p else None
    return best[1], text_of


def _utf8(prog, va, limit=96):
    """The NUL-ended string at *va* of *prog*: UTF-8, else Latin-1 (Pokemon's
    "POK\xc9MON" is one Latin-1 byte).  ``None``: not a string."""
    o = prog.off(va)
    if o is None:
        return None
    end = prog.raw.find(b"\x00", o, o + limit)
    if end <= o:
        return None
    s = prog.raw[o:end]
    try:
        return s.decode("utf-8")
    except UnicodeDecodeError:
        return s.decode("latin-1")


# ---- song lists ------------------------------------------------------------

def song_lists(raw, count, text_of):
    """Every DJ Mixer song list in *raw*: ``[[(request, name), ...], ...]``,
    found at every 4-byte alignment.  *count* / *text_of* from
    :func:`spike2_text` or :func:`spike3_text`."""
    import numpy as np
    out = []
    usable = len(raw) - len(raw) % 16
    for ph in range(0, 16, 4):
        n = (usable - ph) // 16
        if n <= MIN_SONGS:
            continue
        a = np.frombuffer(raw, dtype="<u4", count=n * 4, offset=ph)
        a = a.reshape(n, 4)
        req, txt = a[:, 0] & 0xFFFF, a[:, 0] >> 16
        ok = ((req > 0) & (txt > 0) & (txt < count) & (a[:, 1] == 0)
              & (a[:, 2] < MAX_FADE_MS) & (a[:, 3] < MAX_FADE_MS))
        zero = ~a.any(axis=1)
        edges = np.flatnonzero(np.diff(np.concatenate(
            ([0], ok.astype(np.int8), [0]))))
        for s, e in zip(edges[::2], edges[1::2]):
            if e >= n or not zero[e]:
                continue                    # a list ends in an all-zero record
            songs, s = [], int(s)
            # walk back from the terminator while the records name songs
            for j in range(int(e) - 1, s - 1, -1):
                name = _clean(text_of(int(txt[j])))
                if name is None:
                    break
                songs.append((int(req[j]), name))
            songs.reverse()
            k = len(songs)
            if k < MIN_SONGS:
                continue
            rows = a[e - k:e]
            reqs = [r for r, _ in songs]
            # a song list sets fade times; wire and lamp tables of the same
            # shape leave them all 0, and their requests are scattered
            if len(set(txt[e - k:e].tolist())) == k and len(set(reqs)) == k \
                    and rows[:, 2:].any() \
                    and max(reqs) - min(reqs) <= MAX_SPREAD:
                out.append(songs)
    return out


def spike3_song_lists(prog, count, text_of):
    """The newer Spike 3 framework's song lists in *prog*: ``[[(request, name), ...]]``
    from runs of 16-byte ``<HHIQ>`` records whose pointer is relocated to a clip
    name.  A run ends at the first record that is not a song."""
    rel, raw = prog.rel, prog.raw

    def song(va):
        p = rel.get(va + 8)
        o = prog.off(va)
        if p is None or o is None or o + 16 > len(raw):
            return None
        req, txt, zero = struct.unpack_from("<HHI", raw, o)
        if not req or zero or not 0 < txt < count or not prog.cstr(p):
            return None
        name = _clean(text_of(txt))
        return (req, txt, name) if name else None
    found = {}
    for slot in rel:
        s = song(slot - 8)
        if s:
            found[slot - 8] = s
    out = []
    for va in sorted(found):
        if va - 16 in found:
            continue                        # not the start of a run
        run = []
        while va in found:
            run.append(found[va])
            va += 16
        reqs = [r for r, _t, _n in run]
        if len(run) >= MIN_SONGS and len(set(reqs)) == len(run) \
                and len({t for _r, t, _n in run}) == len(run) \
                and max(reqs) - min(reqs) <= MAX_SPREAD:
            out.append([(r, n) for r, _t, n in run])
    return out


def merge_lists(lists, max_request=None):
    """``{request: name}`` from :func:`song_lists`; the longest list's name
    wins, placeholders ("UNUSED n") and requests past *max_request* dropped."""
    names = {}
    for songs in sorted(lists, key=len, reverse=True):
        for r, name in songs:
            if _UNUSED.match(name) or r in names:
                continue
            if max_request is not None and r >= max_request:
                continue
            names[r] = name
    return names


#: The extract's list of the sounds DJ Mixer songs play (``request idx name``), at the
#: project root beside ``sound_requests.tsv``: the Audio tab files them under Music.
SONGS_TSV = "dj_mixer_songs.tsv"


def write_songs(output_dir, songs):
    """Write :data:`SONGS_TSV` from *songs* ``[(request, idx, name)]``; with none, remove
    an earlier extract's.  Never raises."""
    path = os.path.join(output_dir, SONGS_TSV)
    try:
        if not songs:
            if os.path.exists(path):
                os.remove(path)
            return
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write("# The game's DJ Mixer songs and the sound each plays (audio/idxNNNN.wav).\n"
                    "# Written by Extract; the Audio tab files these sounds under Music.\n"
                    "request\tidx\tname\n")
            for req, idx, name in sorted(songs):
                f.write("%d\t%d\t%s\n" % (req, idx, name.replace("\t", " ")))
    except OSError:
        pass


def song_sounds(assets_dir):
    """``{idx}`` of the sounds :data:`SONGS_TSV` lists (empty without one)."""
    out = set()
    try:
        with open(os.path.join(assets_dir, SONGS_TSV), encoding="utf-8") as f:
            for line in f:
                cols = line.split("\t")
                if len(cols) >= 2 and cols[0].isdigit() and cols[1].isdigit():
                    out.add(int(cols[1]))
    except OSError:
        pass
    return out


def names_from_program(raw, max_request=None):
    """``{request: DJ Mixer song name}`` for a Spike 2 (32-bit ARM) or Spike 3
    (aarch64) game program; ``{}`` when it has none.  Never raises."""
    try:
        if len(raw) < 20 or raw[:4] != b"\x7fELF":
            return {}
        newer = []
        if raw[4] == 2:                     # ELFCLASS64: Spike 3
            from .spike3_requests import Program
            prog = Program(raw)
            count, text_of = spike3_text(prog)
            if count:
                newer = spike3_song_lists(prog, count, text_of)
        else:
            count, text_of = spike2_text(raw)
        if not count:
            return {}
        return merge_lists(song_lists(raw, count, text_of) + newer, max_request)
    except Exception:                                               # noqa: BLE001
        return {}


# ---- an existing project (PAD-2172) ----------------------------------------------------------
class CardMismatch(ValueError):
    """The card picked for a project is another game or build than it came from."""


def project_program(project, card=None):
    """The game program of the card *project* was extracted from, as ``(elf bytes, card)``:
    the card its extract recorded, or *card* (one the user picked because that one is not on
    this computer any more).  ``None`` when the recorded card is not here and no *card* is
    given.  Raises :class:`.title_reader.TitleReadError` for a card it cannot read and
    :class:`CardMismatch` for one that is another game or build than the project's."""
    from .mode_project import project_card, version_key
    from .title_reader import game_program
    rec = project_card(project)
    if card is None:
        if rec is None or not rec.image or not os.path.isfile(rec.image):
            return None
        card = rec.image
    game, version, elf = game_program(card)
    if rec is not None and rec.game_dir and game and (
            game != rec.game_dir or (rec.version and version
                                     and version_key(version) != version_key(rec.version))):
        raise CardMismatch(
            "%s holds %s %s, but this project was extracted from %s %s. Pick the card the "
            "project came from." % (os.path.basename(card), game, version or "",
                                    rec.game_dir, rec.version or ""))
    return elf, card


def needs_request_map(project):
    """True when *project* has decoded sounds but no usable ``sound_requests.tsv`` (an extract
    made before Extract wrote one, PAD-455 / PAD-635): :func:`build_request_map` reads it off
    the card then, so the songs can be matched to their files without extracting again."""
    from .clip_sounds import audio_files, sound_uses
    return bool(audio_files(project)) and sound_uses(project) is None


def build_request_map(project, card, log=None):
    """PAD-2172: write *project*'s ``sound_requests.tsv`` from *card* (the one it was
    extracted from), as Extract writes it: Spike 2 through the codec emulator
    (:func:`.engine.write_card_requests`), Spike 3 off its program and ``image.bin``
    (:func:`.spike3_requests.map_sounds`).  Only the map goes into the project: the DJ Mixer
    songs file is written after the user agrees to the renames.  Returns the number of
    requests mapped; 0 leaves the project as it was."""
    import shutil
    from ...core import pad_temp
    from . import spike3
    from .clip_sounds import REQUESTS_TSV
    tmp = pad_temp.mkdtemp(prefix="pad_reqmap_")
    try:
        # parity: dispatch, each era has its own request-map reader
        if spike3.is_spike3_card(card):
            n = _spike3_request_map(card, tmp, log)
        else:
            from . import engine
            n = engine.write_card_requests(card, tmp, log)
        src = os.path.join(tmp, REQUESTS_TSV)
        if not n or not os.path.isfile(src):
            return 0
        shutil.copyfile(src, os.path.join(project, REQUESTS_TSV))
        return n
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _spike3_request_map(card, out_dir, log):
    from . import mode_write as MW, spike3_card, spike3_modes as S3M, spike3_requests as S3R
    from .ext4 import Ext4Reader
    vol = spike3_card.open_games(card)
    try:
        reader = Ext4Reader(vol, 0, vol.size)
        _state, target = S3M.card_state(reader)
        node = S3M.game_program(reader, target) if target else None
        if node is None:
            return 0
        game_dir = os.path.dirname(target[len("/games/"):] if target.startswith("/games/")
                                   else target.lstrip("/"))
        img = MW.lookup(reader, "%s/image.bin" % game_dir if game_dir else "image.bin")
        if img is None:
            return 0
        return S3R.map_sounds(bytes(reader.read_file_bytes(node)), S3M._NodeFile(reader, img),
                              out_dir, log=log)[0]
    finally:
        vol.close()


def project_songs(project, raw):
    """The DJ Mixer songs of the game program *raw* that *project*'s sounds play, for an
    extract made before PAD-2118 named them: ``(names, songs)`` with *names*
    ``{request: song name}`` and *songs* ``[(request, idx, name)]`` (the first sound each
    plays, as :func:`write_songs` takes them).  The request-to-sound map is the project's own
    ``sound_requests.tsv``, so nothing is decoded again.  ``None`` when the project has no
    such map (an extract too old, or one that could not resolve it)."""
    from .clip_sounds import read_requests
    reqs = read_requests(project)
    if not any(r["idx"] for r in reqs.values()):
        return None
    names = names_from_program(raw, max_request=max(reqs) + 1)
    songs = [(r, reqs[r]["idx"][0], n) for r, n in sorted(names.items())
             if r in reqs and reqs[r]["idx"]]
    return names, songs


def fill_request_names(project, names):
    """Give the requests of *project*'s ``sound_requests.tsv`` that have no Sound Test name
    the DJ Mixer name in *names* ``{request: name}``, as an extract does.  Returns how many
    rows it named; never raises (0 when the file cannot be read or written)."""
    from .clip_sounds import REQUESTS_TSV
    path = os.path.join(project, REQUESTS_TSV)
    try:
        with open(path, encoding="utf-8", newline="") as f:
            lines = f.read().split("\n")
    except OSError:
        return 0
    filled = 0
    for i, line in enumerate(lines):
        cols = line.rstrip("\r").split("\t")
        if line.startswith("#") or len(cols) < 4 or not cols[0].isdigit():
            continue
        name = names.get(int(cols[0]))
        if name and not cols[3]:
            cols[3] = name.replace("\t", " ")
            lines[i] = "\t".join(cols) + ("\r" if line.endswith("\r") else "")
            filled += 1
    if filled:
        try:
            tmp = path + ".tmp"
            with open(tmp, "w", encoding="utf-8", newline="") as f:
                f.write("\n".join(lines))
            os.replace(tmp, path)
        except OSError:
            return 0
    return filled



def placeholder_labels(project):
    """``{"audio/idxNNNN": label}`` (lower case) of the names Auto-name guessed for
    *project*'s sounds from words it heard (``callouts.csv``'s text).  With the bare "music"
    tag it gives what it hears as music, these are the names a DJ Mixer song gives way to;
    any other name (the game's Sound Test, a music ID title, one the user typed) stays."""
    from ...core.name_memory import sanitize_label, split_decode_name
    from ...core.transcribe import CALLOUTS_CSV, CalloutsFile
    out = {}
    try:
        callouts = CalloutsFile(os.path.join(project, CALLOUTS_CSV))
    except Exception:                                               # noqa: BLE001
        return out
    for row in callouts.rows:
        parts = split_decode_name(callouts.get(row, "file") or "")
        text = sanitize_label(callouts.get(row, "text") or "")
        if parts and text:
            folder = (callouts.get(row, "folder") or "").replace("\\", "/").strip("/")
            out["%s/%s" % (folder.lower(), parts[0].lower())] = text.lower()
    return out


def is_placeholder(rel, label, guesses):
    """True when sound *rel* (``audio/idxNNNN - <label>.wav``) has no real name: no *label*,
    Auto-name's "music" tag, or the words it guessed (*guesses*, :func:`placeholder_labels`)."""
    from ...core.name_memory import split_decode_name
    if not label or label.strip().lower() == "music":
        return True
    folder, _s, base = rel.replace("\\", "/").rpartition("/")
    parts = split_decode_name(base)
    return bool(parts) and guesses.get("%s/%s" % (folder.lower(), parts[0].lower())) \
        == label.lower()
