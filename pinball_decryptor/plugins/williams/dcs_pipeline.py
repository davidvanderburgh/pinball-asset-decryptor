"""The sounds of a WPC game with the DCS sound board: out to WAVs, back into a
set of chip files (PAD-2668).

* Extract decodes every sound to ``<game>/audio/u<chip>_<offset>_track<first
  track>.wav`` (mono, 16-bit, 31250 Hz).  These are the single sounds the chips
  hold.  ``<game>/sounds/track_*.wav`` are whole tracks, which often mix
  several, and nothing can be put back from them.
* Write takes the WAVs that differ from the extract, gives each the length and
  loudness of the sound it replaces and writes the game's zip again with the
  changed chips in it.  The changed sounds share their own places and the
  unused space on the chips (:mod:`.dcs_chips`), all at one quality.
* The same Write puts changed pictures and words in the game ROM
  (:mod:`.wpc_project`, PAD-2782).  Every game has those; a game from before
  the DCS board has no sounds to change.
"""

import os
import zipfile

from ...core.longpath import ext as _lp
from ...core.pipeline_base import BasePipeline, PipelineError
from ...core.progress_plan import WRITE_STEPS
from ..pinball2000 import dcs95
from ..pinball2000.pipeline import (_decode, _levels, _pooled, _write_wav,
                                    changed_wavs, fitted, replace_in_zip)
from ..stern import spike1 as _wav      # its level matching
from . import dcs_chips, wpc_images, wpc_project
from .formats import detect_game, list_game_roms
from .games import GAME_DB

AUDIO_DIR = "audio"
WRITE_PHASES = ("Detect", "Compare", "Change the ROM", "Encode audio",
                "Write file")
REVERT_PHASES = ("Read source", "Restore")

#: More seconds of sound than this are encoded over several processes.
_LONG = 8.0


def key_of(name):
    """``(chip, offset)`` of a sound's file name (a name added behind it is
    fine), or None."""
    m = dcs_chips.STEM.match(os.path.basename(name.replace("\\", "/")))
    return (int(m.group(1)), int(m.group(2), 16)) if m else None


def audio_folders(assets_dir):
    """The audio folders of the project, ``/``-separated below it: one per
    game extracted into it."""
    found = [AUDIO_DIR] + ["%s/%s" % (key, AUDIO_DIR) for key in GAME_DB]
    return [rel for rel in found
            if os.path.isdir(_lp(os.path.join(assets_dir, *rel.split("/"))))]


def _folder_of(assets_dir, key):
    """The audio folder of the game *key* in the project, or None."""
    mine = ("%s/%s" % (key, AUDIO_DIR), AUDIO_DIR)
    return next((rel for rel in audio_folders(assets_dir) if rel in mine),
                None)


def _tail(chip_set, sound, ends):
    """The bytes of *sound*, up to the next one of its chip."""
    data = chip_set.chips[sound.chip].data
    return data[sound.offset:ends.get(sound.key, len(data))]


def _ends(sounds):
    return {a.key: b.offset for a, b in zip(sounds, sounds[1:])
            if a.chip == b.chip}


# -- extract ----------------------------------------------------------------

def extract_sounds(pipe, chip_set, game_dir):
    """Every sound of *chip_set* to a WAV below *game_dir*, for the running
    pipeline *pipe*.  The number written."""
    sounds = chip_set.sounds()
    ends, folder = _ends(sounds), os.path.join(game_dir, AUDIO_DIR)
    os.makedirs(_lp(folder), exist_ok=True)
    count = 0
    for n, (sound, result) in enumerate(_pooled(
            _decode, sounds, lambda s: (_tail(chip_set, s, ends),),
            pipe._check_cancel), 1):
        if isinstance(result, Exception):
            pipe._log("  %s can't be decoded (%s)" % (sound.stem, result),
                      "warning")
            continue
        _write_wav(os.path.join(folder, sound.stem + ".wav"), result[0])
        count += 1
        if n % 16 == 1 or n == len(sounds):
            pipe._progress(n, len(sounds), "Decoding sounds (%d/%d)"
                           % (n, len(sounds)))
    if chip_set.unread:
        pipe._log("  %d sound(s) are of a kind PAD can't read, so they are "
                  "left out." % chip_set.unread, "warning")
    pipe._log("  %d sounds you can replace -> %s/" % (count, AUDIO_DIR),
              "success")
    return count


# -- encoding ---------------------------------------------------------------

def _prepared(data, frames, wav, build_db, extra_db, how):
    pcm, seconds = fitted(data, frames * dcs95.FRAME, wav, build_db, extra_db,
                          how)
    return dcs95.prepare(pcm, frames), seconds


def _weigh(data, frames, *how):
    """``(bytes at each of PRICES, the sound at the first, seconds of the
    WAV)``."""
    choices, seconds = _prepared(data, frames, *how)
    return (dcs95.sizes(choices, dcs_chips.PRICES),
            dcs95.pack_at(choices, frames, dcs_chips.GOOD_PRICE), seconds)


def _squeeze(data, frames, room, *how):
    return dcs95.pack(_prepared(data, frames, *how)[0], frames, room)


# -- the room on the chips --------------------------------------------------

_curves, _sets = {}, {}


def _project_chips(folder):
    """The chips Extract kept in the project (``roms`` beside *folder*)."""
    roms = os.path.join(os.path.dirname(folder), "roms")
    files = sorted((n, os.path.getsize(os.path.join(top, n)),
                    os.path.join(top, n))
                   for top, _dirs, names in os.walk(_lp(roms)) for n in names)
    stamp = tuple((p, size, os.path.getmtime(_lp(p))) for _n, size, p in files)
    if stamp not in _sets:
        read = []
        for name, size, path in files:
            with open(_lp(path), "rb") as f:
                read.append((name, size, f.read()))
        chip_set = dcs_chips.read(read)
        chip_set.sounds()
        _sets.clear()
        _sets[stamp] = chip_set
    return _sets[stamp]


def room(assets_dir, assigned, levels, stop):
    """How much room the project's changed sounds leave on the chips, as
    :meth:`..core.registry.Manufacturer.audio_room` says, or None."""
    per_set = {}
    for rel in audio_folders(assets_dir):
        picked = {key_of(r): p for r, p in assigned.items()
                  if r.replace("\\", "/").rsplit("/", 1)[0] == rel}
        done = changed_wavs(assets_dir, lambda *_a: None, rel, key_of)
        per_set[rel] = {**done, **picked}
    if not per_set:
        return None
    # a project of two games: the one that is being changed
    rel = max(per_set, key=lambda k: len(per_set[k]))
    folder = os.path.join(assets_dir, *rel.split("/"))
    try:
        chip_set = _project_chips(folder)
        sounds = chip_set.sounds()
    except (dcs_chips.ChipError, OSError):
        return None
    by_key, ends = {s.key: s for s in sounds}, _ends(sounds)
    db = {key_of(r): v for r, v in levels.items()}
    build_db, how, curves = _wav._build_gain_db(), _wav._level_how(), {}
    for key, path in per_set[rel].items():
        if stop():
            return None
        sound = by_key.get(key)
        if sound is None:
            continue
        try:
            st = os.stat(_lp(path))
            job = (sound.frames, path, build_db, float(db.get(key) or 0), how)
            name = (key, id(chip_set), st.st_mtime_ns, st.st_size) + job
            if name not in _curves:
                choices = _prepared(_tail(chip_set, sound, ends), *job)[0]
                if len(_curves) > 2000:
                    _curves.clear()
                _curves[name] = dcs95.sizes(choices, dcs_chips.PRICES)
            curves[key] = _curves[name]
        except Exception:                                   # noqa: BLE001
            continue                    # Write says what is wrong with it
    return words(chip_set, dcs_chips.plan(chip_set, curves), curves)


def _kb(n):
    return "%.1f KB" % (n / 1024)


def words(chip_set, plan, curves):
    """The room left, in words for the Audio tab."""
    sounds, n = chip_set.sounds(), len(curves)
    rate = sum(s.size for s in sounds) / sum(s.seconds for s in sounds)
    lines = []
    if not plan.level:
        seconds = "about %.1f s of sound" % (plan.left / rate)
        if n:
            lines.append(
                "%s at the quality of the game's own sounds."
                % ("The changed sound fits" if n == 1
                   else "The %d changed sounds fit" % n))
        lines.append("%s is left on the sound chips, %s."
                     % (_kb(plan.left), seconds))
        return {"text": "Room left: %s (%s)" % (_kb(plan.left), seconds),
                "kind": "", "head": "Room on the sound chips", "lines": lines}
    over = sum(c[0] - c[plan.level] for c in curves.values())
    lines.append("At full quality the changed sounds need %s more than the "
                 "chips have. Write stores them at a lower quality, so they "
                 "fit." % _kb(over))
    lines.append("Put some of the original sounds back to raise the quality "
                 "of the others.")
    return {"text": "Chips full: %s over, stored at lower quality"
            % _kb(over), "kind": "warn", "head": "Room on the sound chips",
            "lines": lines}


# -- write and revert -------------------------------------------------------

class _Pipeline(BasePipeline):
    def _game(self, path, phase="Detect"):
        """Which game the zip *path* is."""
        key = detect_game(path)
        if key is None:
            raise PipelineError(phase, "Cannot tell which game %s is."
                                % os.path.basename(path))
        return key

    def _chips(self, path, key, phase="Detect"):
        """The sound chips of the zip *path*."""
        try:
            found = dcs_chips.read(path)
            found.sounds()
        except dcs_chips.ChipError as e:
            raise PipelineError(phase, str(e))
        self._log("%s: %d sound chips, %d sounds" % (
            GAME_DB[key]["display"], len(found.chips), len(found.sounds())),
            "success")
        return found

    @staticmethod
    def _rom(path, key, phase="Detect"):
        """``(name, bytes)`` of the game ROM in the zip *path*."""
        names = list_game_roms(path, key)[0]
        if not names:
            raise PipelineError(phase, "There is no game ROM in %s."
                                % os.path.basename(path))
        with zipfile.ZipFile(path) as z:
            return names[0], z.read(names[0])


def _size(data):
    n = len(data)
    return "1 MB" if n == 0x100000 else "%d KB" % (n >> 10)


def _count(n, one, many):
    return "%d %s" % (n, one if n == 1 else many)


class WritePipeline(_Pipeline):
    """The changed sounds, pictures and words into a copy of the game's
    zip."""

    PLAN_KIND = "williams-write"
    PLAN_BEFORE = WRITE_STEPS
    PLAN_PHASES = (
        ("Checking the game file", 3),
        ("Finding what you changed", 5),
        ("Putting in your pictures and words", 5),
        ("Encoding your sounds", 30),
        ("Writing the chip files", 5),
    )

    PHASES = WRITE_PHASES

    def __init__(self, original_path, assets_dir, output_path, log_cb,
                 phase_cb, progress_cb, done_cb):
        super().__init__(log_cb, phase_cb, progress_cb, done_cb)
        self.original_path, self.assets_dir = original_path, assets_dir
        self.output_path = output_path

    def _run(self):
        self._set_phase(0)
        key = self._game(self.original_path)
        rom_name, rom = self._rom(self.original_path, key)
        self._check_cancel()

        self._set_phase(1)
        folder = _folder_of(self.assets_dir, key)
        if folder is None and not os.path.isdir(_lp(os.path.join(
                self.assets_dir, key))):
            raise PipelineError(
                "Compare", "This project has nothing of %s in it. Extract "
                "the game again, then change it." % GAME_DB[key]["display"])
        if not os.path.isdir(_lp(os.path.join(self.assets_dir, key,
                                              wpc_project.PICTURES_DIR))):
            self._log("This project has no pictures to change. Extract the "
                      "game again to get them.", "info")
        changed, skipped, found = {}, 0, None
        if folder is not None:
            found = self._chips(self.original_path, key)
            sounds = found.sounds()
            ends, by_key = _ends(sounds), {s.key: s for s in sounds}
            changed = changed_wavs(self.assets_dir, self._log, folder, key_of)
            self._log("Changed sounds: %d" % len(changed), "info")
            for k in [k for k in changed if k not in by_key]:
                self._log("%s is left out: this file has no such sound."
                          % os.path.basename(changed.pop(k)), "warning")
                skipped += 1

        self._set_phase(2)
        try:
            new_rom, pictures, lines, left = wpc_project.new_rom(
                self.assets_dir, key, rom, self._log)
        except (ValueError, wpc_project.wpc_art.ArtError) as e:
            raise PipelineError("Change the ROM", str(e))
        skipped += left
        self._check_cancel()

        self._set_phase(3)
        packed, plan = {}, None
        if changed:
            packed, plan = self._encode(found, by_key, ends, changed)
            skipped += len(changed) - len(packed)
        self._check_cancel()

        self._set_phase(4)
        edited = {}
        if packed:
            try:
                edited = dcs_chips.build(found, plan, packed)
                self._verify(found, plan, packed, edited)
            except dcs_chips.ChipError as e:
                raise PipelineError("Write file", str(e))
        files = {found.chips[n].name: found.chips[n].file_bytes(d)
                 for n, d in sorted(edited.items())}
        burn = ["%s (%s)" % (os.path.basename(found.chips[n].name), _size(d))
                for n, d in sorted(edited.items())]
        if new_rom != rom:
            files[rom_name] = new_rom
            burn.insert(0, "%s (%s, the game ROM)" % (
                os.path.basename(rom_name), _size(new_rom)))
        try:
            replace_in_zip(self.original_path, files, self.output_path)
        except OSError as e:
            raise PipelineError("Write file", str(e))
        left_out = "  %d left out (see the log)." % skipped if skipped else ""
        what = [_count(n, *words) for n, words in (
            (len(packed), ("sound", "sounds")),
            (pictures, ("picture", "pictures")),
            (lines, ("line of text", "lines of text"))) if n]
        if not what:
            self._done(True, "No changes found. %s is a copy of the "
                       "original.%s" % (self.output_path, left_out))
            return
        names = ", ".join(burn) or "none"
        self._log("Chips that changed: %s" % names, "success")
        self._done(True, "Replaced %s in %s.%s  Chips to burn: %s."
                   % (" and ".join([", ".join(what[:-1])] * (len(what) > 1)
                                   + what[-1:]),
                      self.output_path, left_out, names))

    def _encode(self, found, by_key, ends, changed):
        """``({sound key: its new bytes}, the plan they go by)``."""
        levels = _levels(self.assets_dir, key_of)
        build_db, how = _wav._build_gain_db(), _wav._level_how(self._log)

        def job(k):
            return (_tail(found, by_key[k], ends), by_key[k].frames)

        def rest(k):
            return changed[k], build_db, levels.get(k, 0.0), how
        least = 2 if sum(by_key[k].seconds for k in changed) > _LONG else 16
        curves, packed, notes = {}, {}, {}
        for n, (k, result) in enumerate(_pooled(
                _weigh, sorted(changed), lambda k: job(k) + rest(k),
                self._check_cancel, least), 1):
            if isinstance(result, Exception):
                self._log("%s could not be encoded (%s). The original sound "
                          "stays." % (os.path.basename(changed[k]), result),
                          "warning")
                continue
            curves[k], packed[k], seconds = result
            want, notes[k] = by_key[k].seconds, ""
            if abs(seconds - want) > 0.05:
                notes[k] = (", cut from %.1f s" if seconds > want
                            else ", silence after %.1f s") % seconds
            self._progress(n, len(changed), "Encoding audio")
        if not curves:
            return {}, None
        try:
            plan = dcs_chips.plan(found, curves)
        except dcs_chips.ChipError as e:
            raise PipelineError("Encode audio", str(e))
        tight = [k for k in curves if len(packed[k]) > plan.places[k][2]]
        if plan.level:
            self._log("The changed sounds need more room than the chips have. "
                      "They are stored at a lower quality, so they fit.",
                      "warning")
        for n, (k, result) in enumerate(_pooled(
                _squeeze, tight,
                lambda k: job(k) + (plan.places[k][2],) + rest(k),
                self._check_cancel, min(least, max(2, len(tight)))), 1):
            if isinstance(result, Exception):
                raise PipelineError("Encode audio", "%s: %s" % (
                    os.path.basename(changed[k]), result))
            packed[k] = result
            self._progress(n, len(tight), "Fitting audio to the room")
        for k in sorted(packed):
            self._log("  %s (%.1f s%s)" % (os.path.basename(changed[k]),
                                           by_key[k].seconds, notes[k]),
                      "info")
        if not plan.level:
            self._log("Room left on the chips: %s" % _kb(plan.left), "info")
        return packed, plan

    @staticmethod
    def _verify(found, plan, packed, edited):
        """Read the new chips as the sound program would: every sound is where
        its tracks look for it, and the unchanged ones are as they were."""
        again = dcs_chips.read([(c.name, len(c.data), edited.get(n, c.data))
                                for n, c in found.chips.items()])
        now = {s.key: s for s in again.sounds()}
        for s in found.sounds():
            chip, at = plan.places[s.key][:2] if s.key in packed else s.key
            new = now.pop((chip, at), None)
            want = packed.get(s.key) or found.chips[s.chip].data[
                s.offset:s.offset + s.size]
            if (new is None or new.refs != s.refs or new.frames != s.frames
                    or again.chips[chip].data[at:at + len(want)] != want):
                raise dcs_chips.ChipError(
                    "A sound (%s) did not read back right from the new chips."
                    % s.stem)
        if now:
            raise dcs_chips.ChipError("The new chips hold a sound too many.")


class RevertPipeline(_Pipeline):
    """Decode the originals of some sounds and pictures again."""

    PHASES = REVERT_PHASES

    def __init__(self, source, assets_dir, rels, log_cb, phase_cb,
                 progress_cb, done_cb):
        super().__init__(log_cb, phase_cb, progress_cb, done_cb)
        self.source, self.assets_dir = source, assets_dir
        self.rels = list(rels)

    def _run(self):
        self._set_phase(0)
        key = self._game(self.source, "Read source")
        drawn = key + "/" + wpc_project.PICTURES_DIR
        pictures = [r for r in self.rels if r.replace("\\", "/").startswith(
            drawn + "/") and wpc_images.name_of(r)]
        rest = [r for r in self.rels if r not in pictures]
        done = 0
        if rest:
            found = self._chips(self.source, key, "Read source")
            sounds = found.sounds()
            ends, by_key = _ends(sounds), {s.key: s for s in sounds}
        self._set_phase(1)
        if pictures:
            try:
                back = wpc_images.revert(
                    self._rom(self.source, key, "Read source")[1],
                    self.assets_dir, drawn, pictures)
            except wpc_project.wpc_art.ArtError as e:
                raise PipelineError("Restore", str(e))
            for rel in set(pictures) - set(back):
                self._log("%s is not in the source file." % rel, "warning")
            done += len(back)
        for n, rel in enumerate(rest, 1):
            self._check_cancel()
            sound = by_key.get(key_of(rel))
            if sound is None:
                self._log("%s is not in the source file." % rel, "warning")
                continue
            _write_wav(os.path.join(self.assets_dir, *rel.replace(
                "\\", "/").split("/")), _decode(_tail(found, sound, ends))[0])
            done += 1
            self._progress(n, len(rest), "Restoring")
        text = "Restored %d original file(s)." % done
        if done < len(self.rels):
            text += "  %d could not be restored." % (len(self.rels) - done)
        self._done(True, text)
