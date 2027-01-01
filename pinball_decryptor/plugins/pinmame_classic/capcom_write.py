"""Capcom Write (PAD-2712): changed sounds back onto the sound chips.

The format is :mod:`.capcom_sound`'s.  A sound is a list of 144-byte MPEG
frames, and nothing but the frames changes: a new sound is made exactly as
many frames long as the old one, and each goes where the old one was, with the
old frame's own header.  So every table, playlist and command script stays as
it is (the scripts can name runs of a sound's frames).  No two sounds of the
games share a frame; one that did would be left alone.
The only other change is the sum in the chip's header (:func:`chip_sum`).
"""

import os
import re
import subprocess
import zipfile

import numpy as np

from ...core.longpath import ext as _lp
from ...core.pipeline_base import BasePipeline, PipelineError
from ...core.progress_plan import WRITE_STEPS
from ..pinball2000.pipeline import _levels, _pooled, changed_wavs, write_zip
from ..stern import spike1 as _wav      # its WAV reading and level matching
from . import capcom_sound as cap
from .sound_pipeline import _ZipSet, _db, _mono, resample

AUDIO = "audio"
WRITE_PHASES = ("Detect", "Compare", "Encode audio", "Write file")
REVERT_PHASES = ("Read source", "Restore")
LENGTH_NOTE = ("Every sound keeps its original length. A longer replacement "
               "is cut, and a shorter one ends in silence.")
SAMPLES = 1152                          # a frame
#: how much later than its input ffmpeg's encoder comes out, in samples
_LATE = 481
#: where a chip has its sum, 24 bits, high byte first
_SUM_AT = 0x57
_NAME = re.compile(r"(u28|u29|u30|u31)_(\d{3})(?=\D|$)", re.I)


def key_of(rel):
    """``(chip, number)`` of a sound's WAV, or None."""
    m = _NAME.match(os.path.basename((rel or "").replace("\\", "/")))
    return ({v: k for k, v in cap.CHIPS.items()}[m.group(1).lower()],
            int(m.group(2))) if m else None


class _Chip:
    def __init__(self, name, data):
        self.name, self.data = name, data


def read_named(path):
    """``{chip: chip with its name in the zip}`` of a ROM zip."""
    out, data = {}, cap.read_chips(path)
    with zipfile.ZipFile(_lp(path)) as z:
        for info in z.infolist():
            base = os.path.basename(info.filename).lower()
            for n, prefix in cap.CHIPS.items():
                if base.startswith(prefix) and n not in out and n in data:
                    out[n] = _Chip(info.filename, data[n])
    return out


class _Set:
    def __init__(self, chips):
        self.chips = chips


def _run(ffmpeg, args, data):
    p = subprocess.run(
        [ffmpeg, "-v", "error", *args], input=data, stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if p.returncode:
        raise cap.CapcomSoundError("ffmpeg could not encode it: %s" % (
            p.stderr.decode("utf-8", "replace").strip()[-300:]))
    return p.stdout


def encode(ffmpeg, pcm, headers):
    """16-bit samples at 32 kHz as ``len(headers)`` frames with those
    headers."""
    count = len(headers)
    pcm = np.asarray(pcm, np.float64)[:count * SAMPLES]
    # one frame of lead-in, so the sound starts on time in the second; and
    # one more behind it, or the encoder keeps the end to itself
    whole = np.zeros((count + 2) * SAMPLES)
    whole[SAMPLES - _LATE:SAMPLES - _LATE + len(pcm)] = pcm
    out = _run(ffmpeg, [
        "-f", "s16le", "-ar", str(cap.RATE), "-ac", "1", "-i", "pipe:0",
        "-c:a", "mp2", "-b:a", "32k", "-ar", str(cap.RATE), "-ac", "1",
        "-f", "mp2", "pipe:1"],
        np.clip(np.round(whole), -32768, 32767).astype("<i2").tobytes())
    size = cap.FRAME_BYTES
    frames = [out[(i + 1) * size:(i + 2) * size] for i in range(count)]
    for f in frames:
        # MPEG-1 Layer II, no checksum, 32 kbit/s, 32 kHz, one channel
        if len(f) != size or f[:2] != b"\xff\xfd" or f[2] & 0xFE != 0x18 \
                or f[3] & 0xF0 != 0xC0:
            raise cap.CapcomSoundError("ffmpeg did not make the frames the "
                                       "sound board plays")
    return [h + f[4:] for h, f in zip(headers, frames)]


def original_pcm(ffmpeg, frames):
    """The samples of the MPEG *frames*, 1.0 = one step of 16 bits."""
    data = b"".join(frames)
    out = _run(ffmpeg, ["-f", "mp3", "-i", "pipe:0", "-f", "s16le", "-ar",
                        str(cap.RATE), "-ac", "1", "pipe:1"],
               data + frames[-1])
    return np.frombuffer(out, "<i2")[:len(frames) * SAMPLES]


def fit(ffmpeg, frames, path, build_db, extra_db, how):
    """``(new frames, seconds of the WAV)`` for the sound *frames*."""
    rep, had = _mono(path)
    if not len(rep):
        raise cap.CapcomSoundError("it is empty")
    seconds = len(rep) / had
    rep = _wav._fit_frames(resample(rep, max(1, int(round(
        seconds * cap.RATE)))).astype(np.float32).reshape(-1, 1),
        len(frames) * SAMPLES)
    old = original_pcm(ffmpeg, frames).astype(np.float32).reshape(-1, 1)
    rep = _wav._match_level(rep, old, _db(build_db, extra_db), how=how,
                            rate=cap.RATE)
    return encode(ffmpeg, np.asarray(rep)[:, 0],
                  [f[:4] for f in frames]), seconds


def frames_of(chips, sound):
    return [chips[c][at:at + cap.FRAME_BYTES] for c, at in sound.frames]


def shared(sounds):
    """The keys of the sounds with a frame that another one plays too, or
    that they play twice."""
    owner, out = {}, set()
    for s in sounds:
        for f in s.frames:
            first = owner.setdefault(f, (s.chip, s.number))
            if first != (s.chip, s.number):
                out |= {first, (s.chip, s.number)}
        if len(set(s.frames)) < len(s.frames):
            out.add((s.chip, s.number))
    return out


def chip_sum(chip):
    """The sum the sound board makes of a chip at power-up: every 201st byte
    of its 32 KB banks (their number is at 0x41).  At 0x57 is what it must
    be; when it is not, the board plays nothing but a steady 1 kHz tone."""
    at, bank, total = _SUM_AT + 3, 0, 0
    while bank < chip[0x41] and bank * 0x8000 + at < len(chip):
        total += chip[bank * 0x8000 + at]
        at += 0xC9
        if at >= 0x8000:
            at, bank = at - 0x8000, bank + 1
    return total & 0xFFFFFF


def put(chips, sounds, new):
    """``{chip: bytes}`` of the chips that change when the sounds *new*
    (``{key: frames}``) go in."""
    data = {n: bytearray(d) for n, d in chips.items()}
    for key, frames in new.items():
        where = sounds[key].frames
        if len(where) != len(frames):
            raise cap.CapcomSoundError("%s has the wrong length."
                                       % sounds[key].name)
        for (chip, at), frame in zip(where, frames):
            data[chip][at:at + cap.FRAME_BYTES] = frame
    for d in data.values():
        d[_SUM_AT:_SUM_AT + 3] = chip_sum(d).to_bytes(3, "big")
    return {n: bytes(d) for n, d in data.items() if d != chips[n]}


def check(chips, changed, new):
    """The new chips, read again as the game does: only the sounds *new* are
    different."""
    again = {**chips, **changed}
    if any(int.from_bytes(d[_SUM_AT:_SUM_AT + 3], "big") != chip_sum(d)
           for d in changed.values()):
        raise cap.CapcomSoundError("The sum of a new chip is wrong.")
    before, after = cap.read_sounds(chips), cap.read_sounds(again)
    if [(s.name, s.flag, s.frames) for s in before] != \
            [(s.name, s.flag, s.frames) for s in after]:
        raise cap.CapcomSoundError("The new chips did not read back right.")
    for s in after:
        key = s.chip, s.number
        want = new[key] if key in new else frames_of(chips, s)
        if frames_of(again, s) != want:
            raise cap.CapcomSoundError("%s did not read back right from the "
                                       "new chips." % s.name)


class _Pipeline(BasePipeline):
    detect = None

    def _read(self, path, phase):
        """``({chip: named chip}, {chip: bytes}, {key: sound}, ffmpeg)``"""
        from ...core.audio import find_ffmpeg
        base = os.path.basename(path)
        name = self.detect(path) if self.detect else base
        if name is None:
            raise PipelineError(phase, "Cannot identify a Capcom game from "
                                "%s." % base)
        ffmpeg = find_ffmpeg()
        if not ffmpeg:
            raise PipelineError(phase, "ffmpeg is needed for Capcom's MPEG "
                                "sounds and was not found.")
        try:
            named = read_named(path)
            chips = {n: c.data for n, c in named.items()}
            sounds = {(s.chip, s.number): s for s in cap.read_sounds(chips)}
        except (OSError, zipfile.BadZipFile, cap.CapcomSoundError) as e:
            raise PipelineError(phase, "%s: %s" % (base, e))
        self._log("%s: %d sounds" % (name, len(sounds)), "success")
        return named, chips, sounds, ffmpeg


class WritePipeline(_Pipeline):
    """The changed WAVs into a copy of the game's zip."""

    PLAN_KIND = "capcom-write"
    PLAN_BEFORE = WRITE_STEPS
    PLAN_PHASES = (
        ("Checking the game file", 3),
        ("Finding what you changed", 5),
        ("Encoding your sounds", 15),
        ("Writing the chip files", 5),
    )
    PHASES = WRITE_PHASES

    def __init__(self, original_path, assets_dir, output_path, log_cb,
                 phase_cb, progress_cb, done_cb, detect=None):
        super().__init__(log_cb, phase_cb, progress_cb, done_cb)
        self.original_path, self.assets_dir = original_path, assets_dir
        self.output_path, self.detect = output_path, detect

    def _run(self):
        self._set_phase(0)
        named, chips, sounds, ffmpeg = self._read(self.original_path,
                                                  "Detect")
        self._check_cancel()

        self._set_phase(1)
        if not os.path.isdir(_lp(os.path.join(self.assets_dir, AUDIO))):
            raise PipelineError(
                "Compare", "This project has no audio folder with the sounds "
                "of the game. Extract the game again with \"Basic extract\" "
                "ticked, then change its sounds.")
        changed = changed_wavs(self.assets_dir, self._log, AUDIO, key_of)
        self._log("Changed sounds: %d" % len(changed), "info")
        skipped, twice = 0, shared(sounds.values())
        for key in sorted(changed):
            why = "this file has no such sound" if key not in sounds else \
                "another sound plays a part of it" if key in twice else None
            if why:
                self._log("%s is left out: %s." % (os.path.basename(
                    changed.pop(key)), why), "warning")
                skipped += 1
        self._check_cancel()

        self._set_phase(2)
        levels = _levels(self.assets_dir, key_of)
        how, new = (_wav._build_gain_db(), _wav._level_how(self._log)), {}

        def job(key):
            return (ffmpeg, frames_of(chips, sounds[key]), changed[key],
                    how[0], levels.get(key, 0.0), how[1])
        for n, (key, result) in enumerate(_pooled(
                fit, sorted(changed), job, self._check_cancel), 1):
            rel = AUDIO + "/" + os.path.basename(changed[key])
            if isinstance(result, Exception):
                self._log("%s could not be encoded (%s). The original sound "
                          "stays." % (rel, result), "warning")
                skipped += 1
                continue
            new[key], seconds = result
            want, note = sounds[key].seconds, ""
            if abs(seconds - want) > 0.05:
                note = (", cut from %.1f s" if seconds > want
                        else ", silence after %.1f s") % seconds
            self._log("  %s (%.1f s%s)" % (rel, want, note), "info")
            self._progress(n, len(changed), "Encoding audio")
        self._check_cancel()

        self._set_phase(3)
        try:
            edited = put(chips, sounds, new)
            check(chips, edited, new)
            write_zip(self.original_path, _ZipSet(_Set(named)), edited,
                      self.output_path)
        except (OSError, cap.CapcomSoundError) as e:
            raise PipelineError("Write file", str(e))
        left = "  %d left out (see the log)." % skipped if skipped else ""
        if not new:
            self._done(True, "No changed sounds found. %s is a copy of the "
                       "original.%s" % (self.output_path, left))
            return
        names = ", ".join("%s (%d KB)" % (
            os.path.basename(named[n].name), len(d) >> 10)
            for n, d in sorted(edited.items())) or "none"
        self._log("Chips that changed: %s" % names, "success")
        self._done(True, "Replaced %d sound(s) in %s.%s  Chips to burn: %s."
                   % (len(new), self.output_path, left, names))


class RevertPipeline(_Pipeline):
    """Decode the originals of some sounds again."""

    PHASES = REVERT_PHASES

    def __init__(self, source, assets_dir, rels, log_cb, phase_cb,
                 progress_cb, done_cb, detect=None):
        super().__init__(log_cb, phase_cb, progress_cb, done_cb)
        self.source, self.assets_dir = source, assets_dir
        self.rels, self.detect = list(rels), detect

    def _run(self):
        self._set_phase(0)
        _named, chips, sounds, ffmpeg = self._read(self.source, "Read source")
        self._set_phase(1)
        done = 0
        for n, rel in enumerate(self.rels, 1):
            self._check_cancel()
            sound = sounds.get(key_of(rel))
            if sound is None:
                self._log("%s is not in the source file." % rel, "warning")
                continue
            try:
                cap.decode(chips, sound, ffmpeg, os.path.join(
                    self.assets_dir, *rel.replace("\\", "/").split("/")))
            except (OSError, cap.CapcomSoundError) as e:
                raise PipelineError("Restore", str(e))
            done += 1
            self._progress(n, len(self.rels), "Restoring")
        text = "Restored %d original sound(s)." % done
        if done < len(self.rels):
            text += "  %d could not be restored." % (len(self.rels) - done)
        self._done(True, text)
