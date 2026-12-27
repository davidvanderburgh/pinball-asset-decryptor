"""Stern's first Spike 1 card: Transformers The Pin (PAD-2516).

The 2012 home model came before the Spike 1 cards :mod:`.spike1` reads.  Its card has another partition layout, no
``<game>/image.bin`` and no ``/spk/index`` manifest: the game is a folder in ``/usr/local/games`` (``tf-elg``) with the
program (``gamer``; the ``game`` beside it is a debug build the machine never starts) and ``sounds/*.wav``, plain
16-bit files.  There is no dot display, so there are no pictures either.

* Extract copies the sounds out under the number the program plays each by (``audio/idx0191 - VOfx_OP_robot.wav``),
  read from the program's own loading calls: the numbers custom modes and the project's other lists use.
* Write puts the changed ones back into their own files, at their own length unless the project cuts them.
* Custom modes are grown into ``gamer`` (tools/padvm/s1/padvm_s1early.c, :mod:`.spike1_video_modes`).

:mod:`.spike1`'s functions hand an early card over to the ones here.
"""
import io
import os
import re
import struct
import sys
import tempfile
import wave

from ...core.longpath import ext as _lp

_REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
KEY = "transformers_pin"
ROOT_LBA = 80325
PROGRAM = "gamer"
#: why the tabs that read image.bin have nothing on this card (:func:`.spike1.locate_assets` says it)
NO_IMAGE_BIN = ("Transformers The Pin is Stern's first Spike 1 game. PAD changes its sounds and adds custom modes; it "
                "has no dot display, and PAD can't read its settings or text.")
#: the program's calls turned into the custom modes' own (tools/padvm/s1/padvm_s1early.c)
HOOKS = ("_Z10APP_Updatev:_Z11LAMP_Updatev=pad_lamp_update",
         "_Z9game_procv:_Z20SCORE_ResetAllScoresv=pad_score_reset",
         "_Z9game_procv:_Z19BonusIndicator_Initv=pad_ball_start",
         "_Z9game_procv:_Z21Shot_TurnOffAllLightsv=pad_ball_end",
         "_Z9game_procv:_Z23HISCORE_AddAnyNewScoresv=pad_game_end")
#: what tells this program from the later ones
NEEDS = ("_Z10APP_Updatev", "_Z9game_procv", "_Z18SWITCH_IsTurningOni", "_Z27SOUND_PlayOnAnySoundChannelPijff",
         "_Z8APP_Initj", "_Z12ModeLock_Getv", "g_smap3", "shotInfos")


def on_early(partitions):
    """Are these ``[(byte offset, size)]`` (:func:`.formats.spike1_linux_partitions`) an early card's?"""
    return any(off == ROOT_LBA * 512 for off, _size in partitions)


def is_early(path):
    """Is the card at *path* laid out as this one?"""
    from .formats import is_spike1_early_parts, parse_mbr_partitions
    return is_spike1_early_parts(parse_mbr_partitions(path))  # parity: dispatch, asks which layout it is


def is_early_program(names):
    """Do the symbols *names* say this is the early program?"""
    return all(n in names for n in NEEDS)


class Card:
    """The game on an open early card: ``reader``, ``folder`` (``tf-elg``), ``rel`` and ``node`` of its program, and
    ``waves`` ``{file name: (path on the card, inode)}``."""

    def __init__(self, disk, partitions):
        from .spike1 import Ext4Reader, Spike1Error
        self.disk = disk
        for off, size in partitions:
            try:
                files = list(Ext4Reader(disk, off, size).iter_regular_files(max_depth=8, min_size=1))
            except Exception:  # noqa: BLE001 - the second partition is empty
                continue
            for path, _ino, node in files:
                m = re.match(r"^(/usr/local/games/([^/]+)/)%s$" % PROGRAM, path)
                if m:
                    self.reader = Ext4Reader(disk, off, size)
                    self.folder, self.rel, self.node = m.group(2), path.lstrip("/"), node
                    root = m.group(1) + "sounds/"
                    self.waves = {p[len(root):]: (p.lstrip("/"), n) for p, _i, n in files
                                  if p.startswith(root) and p.lower().endswith(".wav")}
                    return
        raise Spike1Error("no %s game program found on the card: not a Transformers The Pin card?" % PROGRAM)

    def program(self):
        return self.reader.read_file_bytes(self.node)

    def sounds(self):
        """``{number: file name}`` of the sounds the program loads that are on the card."""
        return {idx: fn for idx, fn in sorted(wave_table(self.program()).items()) if fn in self.waves}


def growth(card, sounds):
    """:func:`.spike1_room.growth` for this *card*: ``[(bytes, name)]``, biggest first, of what each longer sound adds."""
    from .spike1 import resampled_len
    names, out = card.sounds(), []
    for s in sounds:
        if s.track or s.idx not in names:
            continue
        raw = card.reader.read_file_bytes(card.waves[names[s.idx]][1])
        with wave.open(io.BytesIO(raw)) as w:
            more = (resampled_len(s.frames, s.rate, w.getframerate()) - w.getnframes()) * w.getnchannels() * 2
        if more > 0:
            out.append((more, s.name))
    return sorted(out, reverse=True)


def _elf(raw):
    tools = os.path.join(_REPO, "tools", "spike1_emu")
    if tools not in sys.path:
        sys.path.insert(0, tools)
    import s1elf
    return s1elf._Elf(raw)


def _sym(elf, start):
    return next((k for k in elf.syms if k.startswith(start)), None)


def wave_table(raw):
    """``{number: file name}``: what the program loads each sound file as, read from its start-up routine's calls
    ``WAVE_LoadFile("sounds/<name>.wav", number)``."""
    elf = _elf(raw)
    at, load = elf.syms.get("_Z8APP_Initj"), elf.syms.get(_sym(elf, "_Z13WAVE_LoadFile"))
    if at is None or load is None:
        return {}
    reg, out = {}, {}
    for pc in range(at, at + 0x8000, 4):
        if pc != at and pc in _starts(elf):
            break
        w = elf.read_u32(pc)
        rd = (w >> 12) & 15
        if w & 0xFF7F0000 == 0xE51F0000:                     # ldr rd, [pc, #+-n]
            reg[rd] = elf.read_u32(pc + 8 + (w & 0xFFF) * (1 if w & 0x800000 else -1))
        elif w & 0xFFFF0000 == 0xE3A00000:                   # mov rd, #n
            rot = (w >> 8 & 15) * 2
            v = w & 0xFF
            reg[rd] = (v >> rot | v << (32 - rot)) & 0xFFFFFFFF if rot else v
        elif w >> 24 == 0xEB:                                # bl
            d = w & 0xFFFFFF
            to = pc + 8 + ((d - (1 << 24) if d & 0x800000 else d) << 2)
            if to == load and 0 in reg and 1 in reg:
                name = elf.read_cstr(reg[0], 128)
                if name and name.startswith("sounds/"):
                    out[reg[1]] = name[len("sounds/"):]
            reg = {}
    return out


def _starts(elf):
    got = getattr(elf, "_pad_starts", None)
    if got is None:
        got = elf._pad_starts = {v for k, v in elf.syms.items() if k.startswith("_Z")}
    return got


def switch_table(raw):
    """``[(number, name)]`` from the program's node map: ``{u32 byte, u8 mask, u8 flag, char name[48], ...}``, 0x38
    bytes an entry; the number is what ``SWITCH_IsTurningOn`` takes."""
    elf = _elf(raw)
    base, out = elf.syms["g_smap3"], []
    for k in range(64):
        rec = elf.read_vaddr(base + 0x38 * k, 0x36)
        name = rec[6:].split(b"\0")[0].decode("latin-1")
        byte, mask = struct.unpack("<I", rec[:4])[0], rec[4]
        if name.startswith("SWITCH_") and byte < 8 and mask and not mask & (mask - 1):
            out.append((byte * 8 + mask.bit_length() - 1, name[len("SWITCH_"):]))
    return out


def shot_lamps(raw):
    """``{lamp: name}`` for the lamps the program ties to something: its shots' (named for the shot's switch) and its
    lamp groups."""
    elf = _elf(raw)
    names, out = dict(switch_table(raw)), {}
    for k in range(6):
        b = elf.read_vaddr(elf.syms["shotInfos"] + 4 + 0x38 * k, 0x38)
        n_sw, n_lamp = struct.unpack("<I", b[:4])[0], b[16]
        sw = struct.unpack("<3I", b[4:16])[:n_sw]
        if not n_sw or n_lamp > 8:
            continue
        name = "MEGATRON" if n_sw > 1 else names.get(sw[0], "")
        for i, lamp in enumerate(b[17:17 + n_lamp]):
            if name:
                out[lamp] = "%s %d" % (name, i + 1) if n_lamp > 1 else name
    for sym, name in (("lamps_rollout", "ROLLOUT"), ("lamps_allspark_secret", "ALLSPARK"),
                      ("lamps_skillShotAutobot", "SKILL SHOT AUTOBOT"),
                      ("lamps_skillShotDecepticon", "SKILL SHOT DECEPTICON")):
        if sym in elf.syms:
            n = {"lamps_rollout": 2, "lamps_allspark_secret": 16}.get(sym, 1)
            for i, lamp in enumerate(elf.read_vaddr(elf.syms[sym], n)):
                out.setdefault(lamp, "%s %d" % (name, i + 1) if n > 1 else name)
    out.setdefault(8, "SHOOT AGAIN")
    return out


# ------------------------------------------------------------------ the sounds


def file_name(idx, name):
    return "idx%04d - %s" % (idx, name)


def _parts(path):
    from .formats import spike1_linux_partitions
    from .spike1 import Spike1Error
    parts = spike1_linux_partitions(path)
    if not parts:
        raise Spike1Error("no ext partitions found in the card image")
    return parts


def extract_all(image_path, partitions, output_dir, log, progress=None, cancel=None, phase=None, open_disk=None,
                feed=None):
    """The card's sounds to ``audio/``; the result :func:`.spike1.extract_all` gives."""
    from ...core.extract_feed import NO_FEED
    from .formats import open_card
    feed = feed or NO_FEED
    f = open_disk() if open_disk else open_card(image_path)
    try:
        card = Card(f, partitions)
        log("Game folder: %s (%d sound files)" % (card.folder, len(card.waves)))
        log("This game has no dot display, so there are no pictures to extract. PAD doesn't read its text yet.")
        audio = os.path.join(output_dir, "audio")
        os.makedirs(_lp(audio), exist_ok=True)
        if phase:
            phase(3)
        feed.begin()
        sounds, seconds, done = card.sounds(), 0.0, 0
        for idx, fn in sounds.items():
            if cancel and cancel():
                break
            data = card.reader.read_file_bytes(card.waves[fn][1])
            with wave.open(io.BytesIO(data)) as w:
                seconds += w.getnframes() / float(w.getframerate() or 1)
            name = file_name(idx, fn)
            path = os.path.join(audio, name)
            with open(_lp(path + ".part"), "wb") as out:
                out.write(data)
            os.replace(_lp(path + ".part"), _lp(path))
            feed.landed("audio/" + name, final=True)
            done += 1
            if progress:
                progress(done, len(sounds), "Copying sounds (%d/%d)" % (done, len(sounds)))
        log("Copied %d WAVs (%.1f minutes of audio)" % (done, seconds / 60.0))
        return {"sounds": len(sounds), "tracks": done, "seconds": seconds, "pictures": None}
    finally:
        f.close()


def _data_chunk(raw):
    """``(offset, length)`` of the samples in the WAV file *raw*."""
    at = 12
    while at + 8 <= len(raw):
        n = struct.unpack_from("<I", raw, at + 4)[0]
        if raw[at:at + 4] == b"data":
            return at + 8, min(n, len(raw) - at - 8)
        at += 8 + n + (n & 1)
    raise ValueError("no samples in the card's own file")


def _new_wave(raw, wav_path, gain_db, own, how):
    """The replacement *wav_path* as the card's file *raw* would hold it: its rate and channels, and its length unless
    *own*."""
    import numpy as np
    from . import spike1 as S
    with wave.open(io.BytesIO(raw)) as w:
        ch, rate, frames, width = w.getnchannels(), w.getframerate(), w.getnframes(), w.getsampwidth()
    if width != 2:
        raise ValueError("the card's own file is not 16-bit")
    rep, rep_rate = S._load_wav(wav_path)
    rep = S._mix_channels(S._resample(rep, rep_rate, rate), ch)
    if not own:
        rep = S._fit_frames(rep, frames)
    at, n = _data_chunk(raw)
    orig = np.frombuffer(raw[at:at + n // (2 * ch) * 2 * ch], dtype="<i2").astype(np.float32).reshape(-1, ch)
    limit = S._MATCH_GAIN_DB_MAX
    rep = S._match_level(rep, orig, max(min(gain_db, limit), -limit), how=how, rate=rate)
    body = np.rint(rep).astype("<i2").tobytes()
    if len(body) == n:
        return raw[:at] + body + raw[at + n:]
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(ch)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(body)
    return buf.getvalue()


def _put(disk, reader, node, data):
    """*data* over a file of the same length."""
    from .spike1 import _FileMap
    for disk_off, n in _FileMap(reader, node).ranges(0, len(data)):
        disk.seek(disk_off)
        disk.write(data[:n])
        data = data[n:]


def write_image(original_path, assets_dir, output_path, log, progress=None, cancel=None, phase=None, modes=False):
    """Copy the card and put the project's changed sounds in; :func:`.spike1.write_image`'s result and errors."""
    from . import spike1 as S
    from ...core import ext4_grow
    check = cancel or (lambda: False)
    changed, gains = S._select_changed_wavs(assets_dir, log), S._slot_gains(assets_dir)
    log("Changed sounds: %d" % len(changed))
    if not changed and not modes:
        log("  ! no sound changed since the extract: the build will be an unmodified copy of the original image",
            "warning")
    grow, build_db, how = S._grow_check(assets_dir), S._build_gain_db(), S._level_how(log)
    S._check_card(original_path, assets_dir, changed, grow, modes, log)
    parts, total = _parts(original_path), os.path.getsize(_lp(original_path))
    tmp = tempfile.TemporaryDirectory(prefix="pad_s1_early_")
    try:
        with open(_lp(original_path), "rb") as src, open(_lp(output_path), "wb") as dst:
            copied = 0
            for buf in iter(lambda: src.read(1 << 23), b""):
                if check():
                    raise S.Spike1Cancelled("cancelled")
                dst.write(buf)
                copied += len(buf)
                if progress:
                    progress(copied, total * 2, "Copying card image")
        from . import spike1_carry
        spike1_carry.clear(output_path, log)            # PAD-2533: an earlier build's project for PAD
        if phase:
            phase(2)
        patched, skipped, jobs = 0, [], []
        with open(_lp(output_path), "r+b") as disk:
            card = Card(disk, parts)
            part, sounds = card.reader.base, card.sounds()
            for n, ((idx, track), path) in enumerate(sorted(changed.items())):
                if check():
                    raise S.Spike1Cancelled("cancelled")
                name = os.path.basename(path)
                if track or idx not in sounds:
                    skipped.append(name)
                    log("  ! %s: no such sound on this card, so it is skipped" % name)
                    continue
                rel, node = card.waves[sounds[idx]]
                raw = card.reader.read_file_bytes(node)
                try:
                    new = _new_wave(raw, path, build_db + gains.get((idx, 0), 0.0), bool(grow and grow(path)), how)
                except Exception as e:  # noqa: BLE001 - one unreadable replacement keeps its original
                    skipped.append(name)
                    log("  ! %s could not be used (%s), so the original sound stays" % (name, e), "warning")
                    continue
                if len(new) == len(raw):
                    _put(disk, card.reader, node, new)
                else:
                    host = os.path.join(tmp.name, "%04d.wav" % idx)
                    with open(host, "wb") as f:
                        f.write(new)
                    jobs.append((rel, host))
                patched += 1
                log("  %s <- %s" % (sounds[idx], name))
                if progress:
                    progress(total + (n + 1) * total // len(changed), total * 2, "Encoding audio")
        if phase:
            phase(3)
        if jobs:
            try:
                ext4_grow.grow_files(output_path, part, jobs, log=log, cancel=check)
            except ext4_grow.Ext4GrowUnavailable as e:
                raise S.Spike1Error("%s\n\nTick \"Cut to the original's length\" for the replaced sounds to write the "
                                    "card without it." % e) from None
            except ext4_grow.Ext4GrowError as e:
                raise S.Spike1Error("the longer sounds did not go onto the card: %s" % e) from None
        return {"audio": patched, "text": 0, "images": 0, "skipped": skipped}
    except BaseException:
        try:
            os.remove(_lp(output_path))
        except OSError:
            pass
        raise
    finally:
        tmp.cleanup()


def revert_assets(source_path, assets_dir, rels, log, progress=None, cancel=None):
    """The card's own sounds back over the edited *rels*: ``(reverted, failed)``."""
    from .formats import open_card
    from .spike1 import parse_wav_stem
    reverted, failed = [], []
    with open_card(source_path) as disk:
        card = Card(disk, _parts(source_path))
        sounds = card.sounds()
        for n, rel in enumerate(rels):
            if cancel and cancel():
                break
            got = parse_wav_stem(os.path.splitext(os.path.basename(rel))[0])
            if not got or got[1] or got[0] not in sounds:
                failed.append(rel)
                log("  ! %s: no matching sound on the source card" % rel)
                continue
            data = card.reader.read_file_bytes(card.waves[sounds[got[0]]][1])
            with open(_lp(os.path.join(assets_dir, rel.replace("/", os.sep))), "wb") as f:
                f.write(data)
            reverted.append(rel)
            log("  restored %s" % rel)
            if progress:
                progress(n + 1, len(rels), "Restoring originals")
    return reverted, failed


# ------------------------------------------------------------------ the program


def build(out_dir, title, game_elf, rules, chain=None, log=None):
    """:func:`.spike1_video_modes.build` for this program: *rules* (padrules_data.h's text) grown into ``out_dir/game``."""
    from . import spike1_video_modes as V
    sys.path.insert(0, os.path.join(_REPO, "tools", "padvm"))
    import s1grow
    work = os.path.join(out_dir, "build")
    os.makedirs(work, exist_ok=True)
    os.makedirs(os.path.join(out_dir, "padvm"), exist_ok=True)
    with open(os.path.join(work, "padrules_data.h"), "w", encoding="utf-8", newline="\n") as f:
        f.write(rules)
    chain = chain or V._Chain()
    obj, blob = os.path.join(work, "padvm_s1early.o"), os.path.join(work, "padvm_s1early.elf")
    chain.cc(os.path.join(V.S1_DIR, "padvm_s1early.c"), obj, [work, V.PADVM])
    try:                                                    # s1grow says what it cannot do by SystemExit
        s1grow.link([obj], game_elf, s1grow.base_for(game_elf, V.BASE), blob, run=chain.ld, gnu=chain.kind == "gcc",
                    x=chain.x)
        r = s1grow.grow(game_elf, blob, list(HOOKS), os.path.join(out_dir, "game"))
    except SystemExit as e:
        raise V.Spike1VideoModeError(str(e).replace("s1grow: ", "")) from None
    if log:
        log("Custom modes: grown into %s's game program at %#x (%d bytes, built with %s); calls retargeted: %s"
            % (title, r["base"], r["size"], chain.kind, r["calls"]))
    r.update({"files": ["game"], "pack": b"", "rules": True, "pack_bytes": 0, "pictures": 0})
    return r


def card_program(card_path):
    """``(program bytes, game folder)``."""
    from .formats import open_card
    with open_card(card_path) as disk:
        card = Card(disk, _parts(card_path))
        return card.program(), card.folder


def write_program(card_path, grown, log):
    """The grown program over the card's own; this card has no manifest of its files to update.  Returns its size."""
    from .spike1_video_modes import Spike1VideoModeError
    from ...core import ext4_grow
    parts = _parts(card_path)
    with open(_lp(card_path), "rb") as disk:
        card = Card(disk, parts)
        part, rel = card.reader.base, card.rel
    ext4_grow.grow_files(card_path, part, [(rel, grown)], log=log)
    with open(grown, "rb") as f:
        want = f.read()
    if card_program(card_path)[0] != want:
        raise Spike1VideoModeError("the card's game program does not read back as the grown one")
    log("Custom modes: %s grown to %d bytes on the card" % (rel, len(want)))
    return len(want)
