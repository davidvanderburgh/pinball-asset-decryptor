"""Extract, Write and Revert for the Pinball 2000 sound chips (PAD-2571).

* Extract decodes every sound to ``audio/<chip>_<offset>.wav`` (mono, 16-bit,
  31250 Hz).
* Write takes the WAVs that differ from the extract, gives each the length and
  loudness of the sound it replaces, packs it into that sound's bytes and
  writes a zip like the one the project came from.  A chip with no edit in it
  keeps every byte.
"""

import os
import re
import wave
import zipfile

import numpy as np

from ...core import checksums, staged_changes
from ...core.checksums import generate_checksums
from ...core.longpath import ext as _lp
from ...core.pipeline_base import BasePipeline, PipelineError
from ...core.progress_plan import WRITE_STEPS
from ...core.staged_originals import discard as discard_snapshots
from ..stern import spike1 as _wav      # its WAV reading and level matching
from . import chips, dcs95

AUDIO_DIR = "audio"
EXTRACT_PHASES = ("Detect", "Decode audio", "Checksums")
WRITE_PHASES = ("Detect", "Compare", "Encode audio", "Write file")
REVERT_PHASES = ("Read source", "Restore")

_STEM = re.compile(r"(flash|u109|u110)_([0-9a-f]{6})(?![0-9a-f])", re.I)
_MOST_PROCESSES = 8
_PROCESS_MEMORY = 200 << 20


def key_of(name):
    """``(chip, offset)`` of a sound's file name (a name added behind it is
    fine), or None."""
    m = _STEM.match(os.path.basename(name))
    return (m.group(1).lower(), int(m.group(2), 16)) if m else None


def _processes(jobs):
    from ..stern.spike2.parallel import decode_cores, emulators_that_fit
    return emulators_that_fit(_PROCESS_MEMORY,
                              min(decode_cores(), _MOST_PROCESSES))


def _pooled(work, items, job, check, least=16):
    """``(item, work(*job(item)))`` for each of *items*, as they finish, over
    several processes when there are *least* of them.  An exception of *work*
    comes back in the place of its result.  Processes that cannot start or that
    die leave the rest to this one."""
    from concurrent.futures import FIRST_COMPLETED, ProcessPoolExecutor, wait
    from concurrent.futures.process import BrokenProcessPool
    items = list(items)
    workers = _processes(len(items)) if len(items) >= least else 1
    rest, left = iter(items), list(items)
    if workers > 1:
        import multiprocessing as mp
        pool = ProcessPoolExecutor(workers, mp_context=mp.get_context("spawn"))
        going = {}
        try:
            while left:
                while len(going) < 2 * workers:
                    item = next(rest, None)
                    if item is None:
                        break
                    going[pool.submit(work, *job(item))] = item
                check()
                for f in wait(going, timeout=0.25,
                              return_when=FIRST_COMPLETED).done:
                    error = f.exception()
                    if isinstance(error, (BrokenProcessPool, OSError)):
                        raise error
                    item = going.pop(f)
                    left.remove(item)
                    yield item, error or f.result()
        except (BrokenProcessPool, OSError):
            pass
        finally:
            pool.shutdown(wait=True, cancel_futures=True)
    for item in list(left):
        check()
        try:
            result = work(*job(item))
        except Exception as e:                              # noqa: BLE001
            result = e
        yield item, result


def _decode(data):
    pcm, good = dcs95.decode_part(data)
    return pcm.tobytes(), good


def _ends_early(sound, good):
    """Is what *sound* has no data for (all but its *good* frames) only a
    moment at its end?"""
    lost = (sound.frames - good) * dcs95.FRAME / dcs95.RATE
    return lost <= max(0.25, 0.1 * sound.seconds)


def fitted(data, frames, wav_path, build_db, extra_db, how):
    """``(PCM, seconds the WAV has)``: the WAV at the length (*frames*
    samples) and loudness of the sound *data* starts with."""
    rep, rate = _wav._load_wav(wav_path)
    seconds = len(rep) / rate
    rep = _wav._mix_channels(_wav._resample(rep, rate, dcs95.RATE), 1)
    if len(rep) > frames:
        rep = _wav._fit_frames(rep, frames)
    original = dcs95.decode(data).astype(np.float32).reshape(-1, 1)
    top = _wav._MATCH_GAIN_DB_MAX
    rep = _wav._match_level(rep, original,
                            max(min(build_db + extra_db, top), -top),
                            how=how, rate=dcs95.RATE)
    return rep[:, 0], seconds


def _encode(data, sound, wav_path, build_db, extra_db, how):
    """The bytes *sound* becomes with the WAV in it.  *data*: its chip from
    the sound's start on."""
    pcm, seconds = fitted(data, sound.frames * dcs95.FRAME, wav_path, build_db,
                          extra_db, how)
    chip = bytearray(data)
    chips.replace(chip, chips.Sound(sound.kind, 0, sound.frames), pcm)
    return bytes(chip[:dcs95.size_of(data)]), seconds


def _tail(chip_set, sound, sounds_after):
    """The bytes of *sound*, up to the next one of its chip."""
    data = chip_set.chips[sound.kind].data
    return data[sound.offset:sounds_after.get((sound.kind, sound.offset),
                                              len(data))]


def _ends(sounds):
    """``{(chip, offset): where the next sound of the chip starts}``."""
    return {(a.kind, a.offset): b.offset for a, b in zip(sounds, sounds[1:])
            if a.kind == b.kind}


def _write_wav(path, pcm):
    with open(_lp(path + ".part"), "wb") as f, wave.open(f, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(dcs95.RATE)
        w.writeframes(pcm)
    os.replace(_lp(path + ".part"), _lp(path))


class _Pipeline(BasePipeline):
    def _read(self, path, phase="Detect"):
        try:
            found = chips.read(path)
        except chips.ChipError as e:
            raise PipelineError(phase, str(e))
        self._log("%s: %s" % (found.display, ", ".join(
            "%s (%s)" % (kind, found.chips[kind].name)
            for kind in chips.BASES if kind in found.chips)), "success")
        return found


class ExtractPipeline(_Pipeline):
    """Every sound of the chips to a WAV."""

    PLAN_KIND = "pinball2000-extract"
    PLAN_PHASES = (
        ("Checking the game file", 2),
        ("Decoding the sounds", 60),
        ("Taking checksums", 15),
    )

    PHASES = EXTRACT_PHASES

    def __init__(self, input_path, output_dir, log_cb, phase_cb, progress_cb,
                 done_cb):
        super().__init__(log_cb, phase_cb, progress_cb, done_cb)
        self.input_path, self.output_dir = input_path, output_dir

    def _run(self):
        self._set_phase(0)
        found = self._read(self.input_path)
        for kind in (chips.U109, chips.U110):
            if kind not in found.chips:
                self._log("The %s chip is not here, so its sounds are left "
                          "out." % kind.upper(), "warning")
        if chips.FLASH not in found.chips:
            self._log("The flash is not here, so the sounds in it are left "
                      "out.", "info")
        sounds = found.sounds()
        ends, total = _ends(sounds), len(sounds)
        by_rel = {"%s/%s.wav" % (AUDIO_DIR, s.stem): s for s in sounds}
        self._check_cancel()

        self._set_phase(1)
        os.makedirs(_lp(os.path.join(self.output_dir, AUDIO_DIR)),
                    exist_ok=True)
        self.feed.begin()
        self.feed.expect("audio", [(rel, s.seconds, 0)
                                   for rel, s in by_rel.items()])
        bad, short, seconds = 0, 0, 0.0
        for n, (rel, result) in enumerate(_pooled(
                _decode, self.feed.in_order(list(by_rel), lambda rel: rel),
                lambda rel: (_tail(found, by_rel[rel], ends),),
                self._check_cancel), 1):
            sound = by_rel[rel]
            if isinstance(result, Exception):
                bad += 1
                self._log("%s can't be decoded (%s)" % (rel, result),
                          "warning")
                continue
            pcm, good = result
            if not _ends_early(sound, good):
                self._log("%s: only the first %.1f of its %.1f seconds can be "
                          "read. The rest is silence." % (
                              rel, good * dcs95.FRAME / dcs95.RATE,
                              sound.seconds), "warning")
            elif good < sound.frames:
                short += 1
            _write_wav(os.path.join(self.output_dir, *rel.split("/")), pcm)
            seconds += sound.seconds
            self.feed.landed(rel, final=True)
            if n % 16 == 1 or n == total:
                self._progress(n, total, "Decoding audio (%d/%d)" % (n, total))
        self._check_cancel()
        if short:
            self._log("%s before the length the chip gives. The missing "
                      "moment is silence." % (
                          "1 sound ends just" if short == 1
                          else "%d sounds end just" % short), "info")

        self._set_phase(2)
        discard_snapshots(self.output_dir)
        self._progress(0, 0, "Generating checksums...")
        generate_checksums(self.output_dir, log_cb=self._log,
                           progress_cb=self._progress,
                           cancel=lambda: self._cancelled)
        self._check_cancel()
        text = ("%s: %d sounds, %.1f minutes, in %s."
                % (found.display, total - bad, seconds / 60,
                   os.path.join(self.output_dir, AUDIO_DIR)))
        if bad:
            text += "  %d could not be decoded (see the log)." % bad
        self._done(True, text)


def changed_wavs(assets_dir, log, audio=AUDIO_DIR, key_of=key_of):
    """``{(chip, offset): path}`` of the WAVs in the folder *audio* that differ
    from the extract."""
    baseline, out = checksums.read_checksums(assets_dir), {}
    folder = os.path.join(assets_dir, *audio.split("/"))
    if not os.path.isdir(_lp(folder)):
        return out
    for name in sorted(os.listdir(_lp(folder))):
        key = key_of(name)
        if key is None or not name.lower().endswith(".wav") \
                or ".stage." in name:
            continue
        path = os.path.join(folder, name)
        if baseline.get(audio + "/" + name) == checksums.md5_file(path):
            continue
        if key in out:
            log("%s and %s are the same sound. Using %s."
                % (os.path.basename(out[key]), name,
                   os.path.basename(out[key])), "warning")
            continue
        out[key] = path
    return out


def _levels(assets_dir, key_of=key_of):
    """``{(chip, offset): dB}`` picked per sound on the Audio tab."""
    out = {}
    for rel, db in (staged_changes.load(assets_dir).get("audio_levels")
                    or {}).items():
        try:
            out[key_of(rel)] = float(db)
        except (TypeError, ValueError):
            pass
    return out


def write_zip(source, chip_set, changed, output):
    """*output*: the zip *source* with the chips of *changed* (``{kind:
    bytes}``) in it, or a new one of the chips when *source* is no zip."""
    files = {chip_set.chips[kind].name: chip_set.chips[kind].file_bytes(data)
             for kind, data in changed.items()}
    replace_in_zip(source, files, output, chip_set)


def replace_in_zip(source, files, output, chip_set=None):
    """*output*: the zip *source* with *files* ``{name: bytes}`` in the place
    of its own, or a new one of the chips of *chip_set* when it is no zip."""
    part = output + ".part"
    try:
        with zipfile.ZipFile(_lp(part), "w", zipfile.ZIP_DEFLATED) as out:
            if zipfile.is_zipfile(source):
                with zipfile.ZipFile(source) as z:
                    for info in z.infolist():
                        if not info.is_dir():
                            out.writestr(info.filename, files.get(
                                info.filename) or z.read(info))
            else:
                for chip in chip_set.chips.values():
                    out.writestr(chip.name,
                                 files.get(chip.name) or chip.file_bytes())
        os.replace(_lp(part), _lp(output))
    finally:
        if os.path.exists(_lp(part)):
            os.remove(_lp(part))


class WritePipeline(_Pipeline):
    """The changed WAVs into a copy of the chips."""

    PLAN_KIND = "pinball2000-write"
    PLAN_BEFORE = WRITE_STEPS
    PLAN_PHASES = (
        ("Checking the game file", 2),
        ("Finding what you changed", 10),
        ("Encoding your sounds", 20),
        ("Writing the file", 5),
    )

    PHASES = WRITE_PHASES

    def __init__(self, original_path, assets_dir, output_path, log_cb,
                 phase_cb, progress_cb, done_cb):
        super().__init__(log_cb, phase_cb, progress_cb, done_cb)
        self.original_path, self.assets_dir = original_path, assets_dir
        self.output_path = output_path

    def _run(self):
        self._set_phase(0)
        found = self._read(self.original_path)
        sounds = found.sounds()
        ends = _ends(sounds)
        by_key = {(s.kind, s.offset): s for s in sounds}
        self._check_cancel()

        self._set_phase(1)
        changed = changed_wavs(self.assets_dir, self._log)
        levels, skipped = _levels(self.assets_dir), 0
        self._log("Changed sounds: %d" % len(changed), "info")
        for key in [k for k in changed if k not in by_key]:
            self._log("%s is left out: this file has no such sound."
                      % os.path.basename(changed.pop(key)), "warning")
            skipped += 1
        build_db = _wav._build_gain_db()
        how = _wav._level_how(self._log)

        self._set_phase(2)
        edited, count = {}, 0
        for n, (key, result) in enumerate(_pooled(
                _encode, sorted(changed),
                lambda key: (_tail(found, by_key[key], ends), by_key[key],
                             changed[key], build_db, levels.get(key, 0.0),
                             how), self._check_cancel), 1):
            sound, name = by_key[key], os.path.basename(changed[key])
            if isinstance(result, Exception):
                self._log("%s could not be encoded (%s). The original sound "
                          "stays." % (name, result), "warning")
                skipped += 1
                continue
            packed, seconds = result
            data = edited.setdefault(
                sound.kind, bytearray(found.chips[sound.kind].data))
            data[sound.offset:sound.offset + len(packed)] = packed
            count += 1
            note = ""
            if abs(seconds - sound.seconds) > 0.05:
                note = (", cut from %.1f s" if seconds > sound.seconds
                        else ", silence after %.1f s") % seconds
            self._log("  %s (%.1f s%s)" % (name, sound.seconds, note), "info")
            self._progress(n, len(changed), "Encoding audio")
        self._check_cancel()

        self._set_phase(3)
        for kind, data in edited.items():
            if chips.sums(data) != chips.sums(found.chips[kind].data):
                raise PipelineError("Write file", "The checksum of the %s "
                                    "chip came out wrong." % kind.upper())
        try:
            write_zip(self.original_path, found, edited, self.output_path)
        except OSError as e:
            raise PipelineError("Write file", str(e))
        left_out = "  %d left out (see the log)." % skipped if skipped else ""
        if not count:
            self._done(True, "No changed sounds found. %s is a copy of the "
                       "original.%s" % (self.output_path, left_out))
            return
        names = ", ".join(found.chips[k].name for k in chips.BASES
                          if k in edited)
        self._done(True, "Replaced %d sound(s) in %s.%s  Chips to burn: %s."
                   % (count, self.output_path, left_out, names))


class RevertPipeline(_Pipeline):
    """Decode the originals of some sounds again."""

    PHASES = REVERT_PHASES

    def __init__(self, source, assets_dir, rels, log_cb, phase_cb,
                 progress_cb, done_cb):
        super().__init__(log_cb, phase_cb, progress_cb, done_cb)
        self.source, self.assets_dir = source, assets_dir
        self.rels = list(rels)

    def _run(self):
        self._set_phase(0)
        found = self._read(self.source, "Read source")
        sounds = found.sounds()
        ends = _ends(sounds)
        by_key = {(s.kind, s.offset): s for s in sounds}
        self._set_phase(1)
        done = 0
        for n, rel in enumerate(self.rels, 1):
            self._check_cancel()
            sound = by_key.get(key_of(rel))
            if sound is None:
                self._log("%s is not in the source file." % rel, "warning")
                continue
            _write_wav(os.path.join(self.assets_dir, *rel.replace(
                "\\", "/").split("/")), _decode(_tail(found, sound, ends))[0])
            done += 1
            self._progress(n, len(self.rels), "Restoring")
        text = "Restored %d original sound(s)." % done
        if done < len(self.rels):
            text += "  %d could not be restored." % (len(self.rels) - done)
        self._done(True, text)
