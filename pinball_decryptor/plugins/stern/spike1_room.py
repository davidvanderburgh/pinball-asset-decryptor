"""PAD-2515: is this the right Spike 1 card, and will the build fit it, asked before the card is copied.

A replacement longer than its original goes on at its own length (PAD-2161), which grows the card's ``image.bin``. PAD does
not grow a Spike 1 card's partitions, so the room is what Stern left free: 51 MB on WWE WrestleMania LE 1.35, 1.7 GB and up
on the others measured. A build that needed more used to have every longer sound cut to its original's length, said only
in the log.

Asked twice, with the same words: by the Build's first step (``manufacturer._spike1_preflight``), from the assigned files
before they are converted, and by :func:`.spike1.write_image`, from the WAVs that go on, before it copies the card.
"""

from __future__ import annotations

import os
from collections import namedtuple

from . import card_size as _cs
from . import spike1 as S
from . import spike1_early as E
from ...core.project_carrier import NAME as PROJECT
from .spike3_room import _size_on_card, free_bytes

#: how many of the biggest sounds a refusal names
_NAMED = 5

#: room kept for the modes, which grow the game program after the sounds are on: the program they add is tens to a
#: few hundred KB, known only once it is compiled
MODES_ROOM = 1 << 20

#: a replacement: the slot it is for, its file's name, its own length in frames and rate
Sound = namedtuple("Sound", "idx track name frames rate")

#: game folders whose name none of SPIKE1_GAME_DB's file name hints match
_FOLDERS = {"wn": "whoa_nellie"}
_EDITIONS = ("le", "pro", "premium", "ce", "se", "ve", "home")


def _plain(title):
    return title.replace(" (Spike 1)", "")


def _game(name):
    """``(key, known)`` for a game folder, a ``.sidx`` or a card file's name: the same key for every version and edition
    of one game. *known*: it is one of the games PAD has a title for."""
    from .formats import SPIKE1_GAME_DB, _filename_hint
    stem = os.path.basename(name.replace("\\", "/")).split("-", 1)[0].lower()
    for key in SPIKE1_GAME_DB:
        if _filename_hint(stem + "-", key, SPIKE1_GAME_DB):
            return key, True
    if stem in _FOLDERS:
        return _FOLDERS[stem], True
    head, _, last = stem.rpartition("_")
    return (head if head and last in _EDITIONS else stem), False


def _project_game(assets_dir):
    """The name the project's own game goes by, or ``""`` when it can't be told: the validation list of the card it was
    extracted from, else that card's file name when it names a game PAD knows (anyone may rename a file)."""
    from ...core import extract_source, lineage
    sidx = str(((lineage.read_lineage(assets_dir) or {}).get("stock") or {}).get("sidx") or "")
    if sidx:
        return os.path.splitext(os.path.basename(sidx))[0].split("-", 1)[0]
    name = str((extract_source.read_extract_source(assets_dir) or {}).get("input_name") or "")
    stem = os.path.basename(name.replace("\\", "/")).split("-", 1)[0]
    return stem if stem and _game(stem)[1] else ""


def other_game(assets_dir, game_dir):
    """The refusal for a card whose game folder *game_dir* is another game than the project's, or ``""``: the numbered
    sounds and pictures of one game are different ones in another. Another version or edition of the same game is not
    refused here (the app asks about that one), nor is a project whose game can't be told."""
    from .formats import SPIKE1_GAME_DB, spike1_folder_title
    mine = _project_game(assets_dir) if assets_dir else ""
    if not mine or not game_dir or _game(mine)[0] == _game(game_dir)[0]:
        return ""

    def title(folder):
        key = _game(folder)[0]
        if folder.lower() in _FOLDERS:
            return _plain(SPIKE1_GAME_DB[key]["display"])
        return _plain(spike1_folder_title(folder))
    return ("This project is for %s, but the card picked is %s. The replacements would land on the wrong sounds and "
            "pictures. Pick a %s card image, or open a project made from this card."
            % (title(mine), title(game_dir), title(mine)))


def is_other_game(card, assets_dir):
    """Is the card image *card* another game's than the project's? False when it can't be told."""
    from .formats import open_card, spike1_linux_partitions
    try:
        parts = spike1_linux_partitions(card)
        with open_card(card) as disk:
            folder = E.KEY if E.on_early(parts) else S.locate_assets(disk, parts)[1]
            return bool(other_game(assets_dir, folder))
    except Exception:  # noqa: BLE001 - the build's own check says what is wrong
        return False


def body_bytes(ch, frames):
    """What a longer sound adds to image.bin: its header and samples, padded as :func:`.spike1._grow_image_bin` does."""
    return -(-(8 + 2 * ch * frames) // 8) * 8


def growth(master, sounds):
    """``[(bytes, name)]``, biggest first: what each of *sounds* adds to a card with this *master* directory. One no
    longer than its original, or that keeps the original's length whatever its own is, adds nothing."""
    records = {r["idx"]: r for r in master["records"]}
    refs = S.body_refs(master)
    out = []
    for s in sounds:
        rec = records.get(s.idx)
        if rec is None or s.track >= len(rec["tracks"]) or S.length_is_fixed(rec, s.track, refs):
            continue
        _off, frames, ch, div = rec["tracks"][s.track]
        n = S.resampled_len(s.frames, s.rate, S._BASE_RATE // div)
        if n > frames:
            out.append((body_bytes(ch, n), s.name))
    return sorted(out, reverse=True)


def refusal(need, free, items, modes=False, at_least=False):
    """The sentence for a build that adds *need* bytes where *free* are left. *at_least*: some files could not be
    measured, so the need is a floor."""
    w, least = _cs.size_words, "at least " if at_least else ""
    what = " and ".join((["longer sounds"] if items else []) + (["your modes"] if modes else []))
    text = ("This build does not fit the card. It adds %s%s (%s) and the card has %s free, so it is %s%s too big. "
            % (least, w(need), what, w(free), least, w(need - free)))
    if items:
        text += ("Use shorter or fewer sounds, or tick \"Cut to the original's length\" on the Audio tab. ")
    else:
        text += "Build onto the original card image from Stern, which has more room. "
    text += "A bigger SD card does not help, because PAD can't enlarge a Spike 1 card's partitions."
    if items:
        text += " Biggest: %s." % ", ".join("%s (+%s)" % (name, w(n)) for n, name in items[:_NAMED])
    return text


def check(card, assets_dir, sounds=(), modes=False, at_least=False):
    """``""`` when the build may go on the card image *card*, else the refusal: no Spike 1 game on it, another game than
    the project's, or not enough room for *sounds* (:data:`Sound`) and *modes*. Reads directories only, unless the
    sounds could be too much: then the card's own sound list, for what each one really adds."""
    from .formats import open_card, spike1_linux_partitions
    parts, early = spike1_linux_partitions(card), None
    with open_card(card) as disk:
        try:
            if E.on_early(parts):               # parity: its sounds are files of their own, not one image.bin
                early = E.Card(disk, parts)
                reader, game_dir, node = early.reader, E.KEY, None
            else:
                reader, game_dir, node, _sp, _sn = S.locate_assets(disk, parts)
        except S.Spike1Error:
            return ("%s has no Spike 1 game on it that PAD can change. Pick the game's SD card image."
                    % os.path.basename(card))
        why = other_game(assets_dir, game_dir)
        if why:
            return why
        # an earlier build's project for PAD comes off before anything goes on (spike1_carry)
        free, extra = free_bytes(reader) + _size_on_card(reader, PROJECT), MODES_ROOM if modes else 0
        # with every sound new, stereo and at the full rate it fits: no need to read the card's list
        if extra + sum(body_bytes(2, S.resampled_len(s.frames, s.rate, S._BASE_RATE)) for s in sounds) <= free:
            return ""
        items = []
        if early:
            items = E.growth(early, sounds)
        elif sounds:
            imap = S._FileMap(reader, node)
            items = growth(S.parse_master(S._CardWindow(disk, imap), imap.size), sounds)
    need = extra + sum(n for n, _name in items)
    return refusal(need, free, items, modes, at_least) if need > free else ""


def can_grow():
    """Whether this computer can put a longer sound on a card at all. Without it the Write cuts them to length, so
    nothing is too big. Starts WSL on Windows: asked only once a build would be refused for room."""
    from ...core import ext4_grow
    try:
        return bool(ext4_grow.available()[0])
    except Exception:  # noqa: BLE001 - unknown: the Write finds out
        return False


def too_big(why):
    """Is *why* (a :func:`check` answer) the one about room?"""
    return why.startswith("This build does not fit")


def _wav_sound(slot, path):
    """The :data:`Sound` of a WAV that goes on as it is, from its header, or ``None`` for one the Write would skip."""
    import wave
    try:
        with wave.open(S._lp(path), "rb") as w:
            frame = w.getnchannels() * w.getsampwidth()
            rate = w.getframerate()
            # a cut-off file has fewer frames than its header says
            frames = min(w.getnframes(), os.path.getsize(S._lp(path)) // max(1, frame))
    except (wave.Error, EOFError, OSError, ValueError):
        return None
    return Sound(slot[0], slot[1], os.path.basename(path), frames, rate) if rate > 0 else None


def staged_sounds(changed, grow):
    """The :data:`Sound` list of a build's changed WAVs (``{(idx, track): path}``) that may go on longer: *grow* is
    :func:`.spike1._grow_check`'s answer."""
    if grow is None:
        return []
    return [s for s in (_wav_sound(slot, p) for slot, p in sorted(changed.items()) if grow(p)) if s]


def _source_sound(slot, rel, path):
    """The :data:`Sound` of an assigned file before it is converted, or ``None`` when it can't be measured."""
    from ...core import audio
    try:
        info = audio.detect_audio_info(path) if path.lower().endswith(".wav") else None
        secs = info.duration if info else audio.probe_duration(path) * 0.99    # a compressed file's own figure is rough
    except Exception:  # noqa: BLE001 - counts as not measured
        secs = 0
    if not secs or secs <= 0:
        return None
    return Sound(slot[0], slot[1], os.path.basename(rel), int(secs * S._BASE_RATE), S._BASE_RATE)


def assigned_sounds(assets_dir):
    """``(sounds, unmeasured)`` of a project before its assigned sounds are converted: those, at the length of the file
    picked, and the WAVs in the project changed since the extract (by date: the Write itself compares them)."""
    from ...core import checksums, staged_changes
    from ...core.audio_slots import audio_workers
    grow = S._grow_check(assets_dir)
    if grow is None:
        return [], 0
    folder = os.path.join(assets_dir, "audio")
    found, jobs, unmeasured = {}, [], 0
    for rel, src in (staged_changes.load(assets_dir).get("audio") or {}).items():
        slot = S.parse_wav_stem(os.path.splitext(os.path.basename(rel))[0])
        own = os.path.join(assets_dir, *rel.replace("\\", "/").split("/"))
        if slot is not None and isinstance(src, str) and os.path.isfile(src) and os.path.isfile(S._lp(own)) and grow(own):
            jobs.append((slot, rel, src))
        elif slot is not None:
            found[slot] = None
    if jobs:
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=max(1, audio_workers(len(jobs)))) as pool:
            for (slot, _r, _s), snd in zip(jobs, pool.map(lambda j: _source_sound(*j), jobs)):
                found[slot] = snd
                unmeasured += snd is None
    try:
        since = os.path.getmtime(os.path.join(assets_dir, checksums.CHECKSUMS_FILE))
        entries = list(os.scandir(folder))
    except OSError:
        entries = []
    for e in entries:
        stem, ext = os.path.splitext(e.name)
        if ext.lower() != ".wav" or ".stage." in e.name or e.stat().st_mtime <= since or not grow(e.path):
            continue
        slot = S.parse_wav_stem(stem)
        if slot is not None and slot not in found:
            found[slot] = _wav_sound(slot, e.path)
    return [s for s in found.values() if s], unmeasured
