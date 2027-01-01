"""The sounds of a Data East, Sega or Whitestar game: out to WAVs, back into a
set of chip files (PAD-2712).

* Extract writes every recording to ``audio/sounds/u<chip>_<offset>.wav`` (the
  notes only songs play go to ``audio/instruments/``) and every song, played
  from its score, to ``audio/songs/song_<command>.wav``.
  ``audio/sounds.csv`` lists the commands that play each.  The sound chips are
  kept in ``roms/``: the Audio tab needs them to tell the room that is left.
* Write takes the WAVs that differ from the extract, fits them
  (:mod:`.sound_fit`) and writes the game's zip again with the changed chips.
"""

import csv
import os
import re
import wave

import numpy as np

from ...core.audio_cut import cut_check
from ...core.checksums import generate_checksums
from ...core.longpath import ext as _lp
from ...core.pipeline_base import BasePipeline, PipelineError
from ...core.progress_plan import WRITE_STEPS
from ...core.staged_originals import discard as discard_snapshots
from ..pinball2000.pipeline import _levels, _pooled, changed_wavs, write_zip
from ..stern import spike1 as _wav      # its WAV reading and level matching
from . import capture as _capture, sound_chips as chips, sound_fit as fit

SONGS, SOUNDS, NOTES = "audio/songs", "audio/sounds", "audio/instruments"
FOLDERS = (SONGS, SOUNDS, NOTES)
KEPT = "roms"
CSV = "audio/sounds.csv"

EXTRACT_PHASES = ("Detect", "Decode audio", "Checksums")
COMBINED_PHASES = ("Detect", "Decode audio") + _capture.PHASES[1:]
#: what the makers of these boards say in the app
BASIC_LABEL = "Basic extract (every sound and song, as WAVs)"
LENGTH_NOTE = ("A song can be as long as the free room on the sound chips. "
               "Every other sound keeps its original length: a longer "
               "replacement is cut, and a shorter one ends in silence.")
INSTALL_HELP = ("Writes a zip of the game's ROMs with your sounds in it. The "
                "log names the sound chips that changed. Burn those and swap "
                "them on the sound board, each in the socket it came from.")


def capture_help(basic, capture):
    if basic and capture:
        return ("Both: turns every sound and song on the sound chips into a "
                "WAV (audio/), then runs the game in attract mode under "
                "PinMAME and records its DMD animations as MP4s, into the "
                "same project folder.  Capture requires libpinmame.")
    if capture:
        return ("Capture only: runs the game in attract mode under PinMAME "
                "and records its DMD animations + audio as MP4s.  Requires "
                "libpinmame.")
    return ("Basic only: turns every sound and song on the sound chips into "
            "a WAV (audio/), ready for Replace Audio.  Tick \"Use PinMAME\" "
            "too to ALSO record the DMD animations as they play, as MP4s.")


WRITE_PHASES = ("Detect", "Compare", "Encode audio", "Write file")
REVERT_PHASES = ("Read source", "Restore")

_NAME = re.compile(r"(?:song_([0-9a-f]{3})|u(\d\d)_([0-9a-f]{6}))"
                   r"(?=[^0-9a-f]|$)", re.I)


def key_of(name):
    """``("song", command)`` or ``(chip, offset)`` of a file name (a name
    added behind it is fine), or None."""
    m = _NAME.match(os.path.basename(name.replace("\\", "/")))
    if not m:
        return None
    if m.group(1):
        return "song", int(m.group(1), 16)
    return int(m.group(2)), int(m.group(3), 16)


def is_song(rel):
    key = key_of(rel or "")
    return bool(key) and key[0] == "song"


def audio_folders(assets_dir):
    return [rel for rel in FOLDERS
            if os.path.isdir(_lp(os.path.join(assets_dir, *rel.split("/"))))]


# -- WAVs -------------------------------------------------------------------

def write_wav(path, pcm, rate):
    with open(_lp(path + ".part"), "wb") as f, wave.open(f, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(int(round(rate)))
        w.writeframes(np.asarray(pcm).astype("<i2").tobytes())
    os.replace(_lp(path + ".part"), _lp(path))


def resample(x, count, loops=False):
    """*x* (mono) as *count* samples of the same length of time.  Sound the new
    speed cannot hold is taken out instead of folding back as noise."""
    x = np.asarray(x, np.float64).ravel()
    if count <= 0 or not len(x) or count == len(x):
        return x[:max(0, count)].copy()
    edge = 0
    if not loops:                   # or the end would ring into the start
        edge = max(1, int(round(256 * len(x) / count)))
        more = int(round(edge * count / len(x)))
        x = np.concatenate((x, np.zeros(edge)))
        whole = count + more
    else:
        whole = count
    spectrum = np.fft.rfft(x)
    keep = whole // 2 + 1
    if keep < len(spectrum):
        spectrum = spectrum[:keep]
        soft = max(1, keep // 25)
        spectrum[-soft:] *= np.linspace(1, 0, soft)
    return (np.fft.irfft(spectrum, whole) * (whole / len(x)))[:count]


def _mono(path):
    """``(samples, rate)`` of a WAV."""
    rep, rate = _wav._load_wav(path)
    return _wav._mix_channels(rep, 1)[:, 0], rate


def _db(build_db, extra_db):
    top = _wav._MATCH_GAIN_DB_MAX
    return max(min(build_db + extra_db, top), -top)


def fit_sound(fmt, raw, rate, path, build_db, extra_db, how):
    """``(bytes, seconds of the WAV)``: the WAV *path* at the length, speed and
    loudness of the recording *raw*."""
    rep, had = _mono(path)
    seconds, frames = len(rep) / had, chips.samples_in(fmt, len(raw))
    want = max(1, int(round(seconds * rate)))
    rep = _wav._fit_frames(resample(rep, want).astype(
        np.float32).reshape(-1, 1), frames)
    original = chips.decode(fmt, raw).astype(np.float32).reshape(-1, 1)
    rep = _wav._match_level(rep, original, _db(build_db, extra_db), how=how,
                            rate=int(round(rate)))
    new = chips.encode(fmt, np.asarray(rep)[:, 0])
    return (new + bytes(len(raw)))[:len(raw)], seconds


_board = {}


def _board_of(chip_set):
    """A worker reads the chips once."""
    key = tuple((n, hash(c.data)) for n, c in sorted(chip_set.items()))
    if key not in _board:
        _board.clear()
        _board[key] = chips.board_of(chip_set)
    return _board[key]


def _song_of(board, number):
    return next(e for e in board.songs() if e.number == number)


def render(chip_set, number):
    """``(16-bit samples, loops)`` of a song, for its WAV."""
    out, loops = chips.play(*(lambda b: (b, _song_of(b, number)))(
        _board_of(chip_set)))
    peak = float(np.max(np.abs(out))) if len(out) else 0.0
    return np.round(out * min(0.5, 0.89 / max(peak, 1e-6)) * 32767).astype(
        np.int16), loops


def fit_song(chip_set, number, path, count, rate, cut, build_db, extra_db,
             how):
    """``(samples where 1.0 is one voice at full scale, loops)``: the WAV
    *path* as *count* samples at *rate*, as loud as the song it replaces.
    *cut*: the seconds of it to use, or None for all."""
    board = _board_of(chip_set)
    original, loops = chips.play(board, _song_of(board, number))
    rep, had = _mono(path)
    if cut is not None and len(rep) > cut * had:
        rep = _wav._fit_frames(rep.reshape(-1, 1), int(cut * had))[:, 0]
    rep = resample(rep, count, loops)
    if not loops:
        fade = min(len(rep), max(1, int(rate * 0.01)))
        rep[-fade:] *= np.linspace(1, 0, fade)
    top = float(board.volumes[0]) or 1.0
    original = resample(original, max(1, int(
        len(original) * rate / chips.MIX_RATE))) * (32767 / top)
    rep = _wav._match_level(rep.reshape(-1, 1), original.reshape(-1, 1),
                            _db(build_db, extra_db), how=how,
                            rate=int(round(rate)))
    return np.asarray(rep)[:, 0] * (top / 32767), loops


# -- the room ---------------------------------------------------------------

_kept = {}


def _project_board(assets_dir):
    folder = os.path.join(assets_dir, KEPT)
    files = sorted(os.path.join(folder, n) for n in os.listdir(_lp(folder)))
    stamp = tuple((p, os.path.getsize(_lp(p)), os.path.getmtime(_lp(p)))
                  for p in files)
    if stamp not in _kept:
        read = []
        for p in files:
            with open(_lp(p), "rb") as f:
                read.append((os.path.basename(p), f.read()))
        board = chips.read_board(read)
        _kept.clear()
        _kept[stamp] = board
    return _kept[stamp]


def _wav_seconds(path):
    from ...core.audio import detect_audio_info, probe_duration
    info = detect_audio_info(path)
    return (info.duration if info else 0.0) or probe_duration(path) or 0.0


def _all_changed(assets_dir, log):
    """``{key: (rel, path)}`` of every WAV that differs from the extract."""
    out = {}
    for folder in audio_folders(assets_dir):
        for key, path in changed_wavs(assets_dir, log, folder,
                                      key_of).items():
            out[key] = folder + "/" + os.path.basename(path), path
    return out


def _song_seconds(board, entry, rel, path, cuts):
    """``(seconds the new song takes, where it is cut or None)``."""
    have = _wav_seconds(path)
    if cuts(rel):
        own = chips.length(board, entry)[0]
        if have > own:
            return own, own
    return have, None


def _many(n, one, more):
    return one if n == 1 else more % n


def _khz(rate):
    return "%g kHz" % (round(rate / 500) / 2)


def room(assets_dir, assigned, levels, stop):
    """How much room the project's changed songs leave on the chips, as
    :meth:`..core.registry.Manufacturer.audio_room` says, or None."""
    try:
        board = _project_board(assets_dir)
    except (chips.SoundChipError, OSError):
        return None
    picked = _all_changed(assets_dir, lambda *_a: None)
    picked.update({key_of(r): (r, p) for r, p in assigned.items()
                   if key_of(r)})
    songs_by = {("song", e.number): e for e in board.songs()}
    cuts = cut_check(assets_dir)
    songs, long, kept = {}, 0, []
    for key, (rel, path) in picked.items():
        if stop():
            return None
        try:
            if key in songs_by:
                songs[songs_by[key]] = _song_seconds(
                    board, songs_by[key], rel, path, cuts)[0]
            elif key in board.recordings:
                kept.append(key)
                long += _wav_seconds(path) \
                    > board.recordings[key].seconds + 0.05
        except Exception:                                   # noqa: BLE001
            continue                    # Write says what is wrong with it
    return words(board, songs, kept, long)


def words(board, songs, kept=(), long=0):
    """The room, in words for the Audio tab.  *songs*: ``{entry: seconds}``,
    *long*: how many sounds are longer than the ones they replace."""
    head, lines, kind = "Room on the sound chips", [], ""
    if long:
        kind = "warn"
        lines.append(_many(
            long, "1 changed sound is longer than the original. Write cuts "
            "it to the original's length.",
            "%d changed sounds are longer than the originals. Write cuts "
            "them to the originals' length."))
    cut_note = _many(long, "1 sound will be cut", "%d sounds will be cut")
    if not songs:
        most = _room_for_all(board, tuple(kept))
        lines.append("A new song goes where the old one's instruments were. "
                     "Each song you replace makes some room.")
        lines.append(
            "With every song replaced, the chips hold about %s of music."
            % fit.seconds(most) if most >= 1 else
            "On this game that is too little for a new song: its songs share "
            "their instruments with other sounds.")
        text = "Room for new songs: up to %s" % fit.seconds(most) \
            if most >= 1 else "No room for new songs"
        return {"text": cut_note if long else text, "kind": kind,
                "head": head, "lines": lines}
    try:
        plan = fit.plan(board, songs, kept)
    except fit.TooLong as e:
        return {"text": "Too long: %s of songs, %s of room" % (
            fit.seconds(e.need, up=True), fit.seconds(e.free))
            if e.free >= fit.NO_ROOM else "No room for %s" % (
                "this song" if len(songs) == 1 else "these songs"),
            "kind": "err", "head": head,
            "lines": [str(e), "Write stops until the songs fit."] + lines}
    lines.insert(0, "%s, stored at %s. The original instruments play at up to "
                 "24 kHz." % (_many(len(songs), "The new song fits",
                                    "The %d new songs fit"),
                              _khz(plan.rate)))
    if plan.note != fit.NOTES[0]:
        lines.insert(1, "Shorter songs sound better: they can be stored at a "
                     "higher speed.")
    return {"text": cut_note if long else "Songs fit at %s, %s left" % (
        _khz(plan.rate), fit.seconds(plan.left)), "kind": kind, "head": head,
        "lines": lines}


_most = {}


def _room_for_all(board, kept):
    """Seconds of song the chips hold at most, with every song replaced."""
    key = board, kept
    if key not in _most:
        _most.clear()
        songs = {e: 1e5 for e in board.songs()}
        try:
            fit.plan(board, songs, kept)
            _most[key] = 0.0
        except fit.TooLong as e:
            _most[key] = e.free
    return _most[key]


# -- extract ----------------------------------------------------------------

def _names(board):
    """``{rel: Recording}``: a sound one command plays has the command in its
    name, and what only songs play is an instrument."""
    out = {}
    for r in board.sounds():
        effects = [e for e in r.entries if not e.is_song]
        name = r.stem
        commands = [c for e in effects for c in e.commands]
        if len(commands) == 1:
            name += "_cmd%s" % chips.command_name(*commands[0])
        out["%s/%s.wav" % (SOUNDS if effects else NOTES, name)] = r
    return out


def _decode(fmt, raw):
    return chips.decode(fmt, raw).tobytes()


def _work(kind, *job):
    return render(*job) if kind == "song" else _decode(*job)


def _write_csv(output_dir, board, names, songs):
    path = os.path.join(output_dir, *CSV.split("/"))
    with open(_lp(path), "w", encoding="utf-8", newline="") as f:
        out = csv.writer(f)
        out.writerow(("file", "seconds", "samples a second",
                      "played by commands", "played by songs"))
        for rel, (e, seconds) in songs.items():
            out.writerow((rel[len("audio/"):], "%.2f" % seconds, "",
                          " ".join(chips.command_name(*c)
                                   for c in e.commands), ""))
        for rel, r in names.items():
            commands = sorted({c for e in r.entries if not e.is_song
                               for c in e.commands})
            used = sorted({e.number for e in r.entries if e.is_song})
            out.writerow((rel[len("audio/"):], "%.2f" % r.seconds,
                          "%d" % r.rate,
                          " ".join(chips.command_name(*c) for c in commands),
                          " ".join("%03x" % n for n in used)))


def extract_sounds(pipe, board, output_dir):
    """Every sound and song of *board* to WAVs below *output_dir*, for the
    running pipeline *pipe*.  A line that sums it up."""
    names = _names(board)
    songs = {"%s/%s.wav" % (SONGS, e.stem): (e, chips.length(board, e)[0])
             for e in board.songs()}
    for folder in FOLDERS + (KEPT,):
        os.makedirs(_lp(os.path.join(output_dir, *folder.split("/"))),
                    exist_ok=True)
    pipe.feed.begin()
    pipe.feed.expect("audio", [(rel, s, 0) for rel, (_e, s) in songs.items()]
                     + [(rel, r.seconds, 0) for rel, r in names.items()])
    rels, bad = list(songs) + list(names), 0

    def job(rel):
        if rel in songs:
            return "song", board.chips, songs[rel][0].number
        r = names[rel]
        return "sound", r.fmt, board.raw(r)
    for n, (rel, result) in enumerate(_pooled(
            _work, pipe.feed.in_order(rels, lambda rel: rel), job,
            pipe._check_cancel), 1):
        if isinstance(result, Exception):
            bad += 1
            pipe._log("%s can't be decoded (%s)" % (rel, result), "warning")
            continue
        path = os.path.join(output_dir, *rel.split("/"))
        if rel in songs:
            write_wav(path, result[0], chips.MIX_RATE)
        else:
            write_wav(path, np.frombuffer(result, np.int16), names[rel].rate)
        pipe.feed.landed(rel, final=True)
        if n % 16 == 1 or n == len(rels):
            pipe._progress(n, len(rels), "Decoding audio (%d/%d)"
                           % (n, len(rels)))
    _write_csv(output_dir, board, names, songs)
    for chip in board.chips.values():
        with open(_lp(os.path.join(output_dir, KEPT, os.path.basename(
                chip.name.replace("\\", "/")))), "wb") as f:
            f.write(chip.data)
    text = "%d songs and %d sounds, in audio/" % (len(songs), len(names))
    if bad:
        text += ". %d could not be decoded (see the log)" % bad
    return text + "."


class _Pipeline(BasePipeline):
    """*detect*: ``path -> the game's name``, or None when it is no game of
    this maker."""

    detect = None

    def _read(self, path, phase="Detect"):
        """``(name, Board)`` of the zip *path*."""
        name = self.detect(path) if self.detect else None
        if self.detect and name is None:
            raise PipelineError(phase, "Cannot tell which game %s is."
                                % os.path.basename(path))
        name = name or os.path.basename(path)
        try:
            board = chips.read_board(path)
        except chips.SoundChipError as e:
            raise PipelineError(phase, "%s: %s" % (name, e))
        self._log("%s: %d songs, %d sounds" % (
            name, len(board.songs()), len(board.sounds())), "success")
        return name, board


class ExtractPipeline(_Pipeline):
    """Every sound and song to a WAV; no PinMAME needed."""

    PLAN_KIND = "classic-extract"
    PLAN_PHASES = (
        ("Checking the game file", 3),
        ("Decoding the sounds", 20),
        ("Taking checksums", 10),
    )

    PHASES = EXTRACT_PHASES

    def __init__(self, input_path, output_dir, log_cb, phase_cb, progress_cb,
                 done_cb, detect=None):
        super().__init__(log_cb, phase_cb, progress_cb, done_cb)
        self.input_path, self.output_dir = input_path, output_dir
        self.detect = detect

    def _run(self):
        self._set_phase(0)
        name, board = self._read(self.input_path)
        self._check_cancel()
        self._set_phase(1)
        line = extract_sounds(self, board, self.output_dir)
        self._check_cancel()
        self._set_phase(2)
        discard_snapshots(self.output_dir)
        generate_checksums(self.output_dir, log_cb=self._log,
                           progress_cb=self._progress,
                           cancel=lambda: self._cancelled)
        self._check_cancel()
        self._done(True, "%s: %s\n\nOutput: %s"
                   % (name, line, self.output_dir))


class ExtractPlusCapturePipeline(_Pipeline):
    """The sounds, then the PinMAME capture into the same folder.  A game
    whose sound chips cannot be read still gets the capture."""

    PLAN_KIND = "classic-extract-capture"
    PLAN_PHASES = (
        ("Checking the game file", 3),
        ("Decoding the sounds", 20),
        ("Starting PinMAME", 5),
        ("Recording the game", 180),
        ("Making the clips", 60),
        ("Taking checksums", 10),
    )

    PHASES = COMBINED_PHASES

    def __init__(self, input_path, output_dir, log_cb, phase_cb, progress_cb,
                 done_cb, detect=None, make_capture=None):
        super().__init__(log_cb, phase_cb, progress_cb, done_cb)
        self.input_path, self.output_dir = input_path, output_dir
        self.detect, self.make_capture = detect, make_capture
        self._inner = None

    def cancel(self):
        super().cancel()
        if self._inner is not None:
            self._inner.cancel()

    # run(), not _run(): the capture pipeline fires the one done_cb.
    def run(self):
        self.begin_plan()
        try:
            self._set_phase(0)
            name, board = self._read(self.input_path)
            self._set_phase(1)
            head = "%s: %s" % (name, extract_sounds(self, board,
                                                    self.output_dir))
        except PipelineError as e:
            if self._cancelled:
                self._done(False, e.message)
                return
            self._log(e.message, "warning")
            head = e.message
        except Exception as e:                          # noqa: BLE001
            self._done(False, "Unexpected error: %s" % e)
            return

        def remap(i):
            # the capture's Detect is ours; its later phases follow ours
            if i:
                self._set_phase(i + 1)

        def done(ok, msg):
            # the sounds are good without the capture
            discard_snapshots(self.output_dir)
            generate_checksums(self.output_dir, log_cb=self._log,
                               progress_cb=self._progress)
            self._done(ok, head + "\n\n" + msg)

        cap = self.make_capture(self.input_path, self.output_dir, self._log,
                                remap, self._progress, done)
        cap.plan_progress = False           # part of this run's bar
        self._inner = cap
        if self._cancelled:
            cap.cancel()
        cap.run()


# -- write and revert -------------------------------------------------------

class _ZipChip:
    """A chip as :func:`write_zip` wants it."""

    def __init__(self, chip):
        self.name, self.data = chip.name, chip.data

    def file_bytes(self, data=None):
        return self.data if data is None else data


class _ZipSet:
    def __init__(self, board):
        self.chips = {n: _ZipChip(c) for n, c in board.chips.items()}


class WritePipeline(_Pipeline):
    """The changed WAVs into a copy of the game's zip."""

    PLAN_KIND = "classic-write"
    PLAN_BEFORE = WRITE_STEPS
    PLAN_PHASES = (
        ("Checking the game file", 3),
        ("Finding what you changed", 5),
        ("Encoding your sounds", 15),
        ("Writing the chip files", 5),
    )

    PHASES = WRITE_PHASES

    def __init__(self, original_path, assets_dir, output_path, log_cb,
                 phase_cb, progress_cb, done_cb, detect=None, cpu_chip=None):
        """*cpu_chip*: PAD-2756's ``(zip, game) -> (chip's name, bytes)`` when the CPU chip changes too, or None."""
        super().__init__(log_cb, phase_cb, progress_cb, done_cb)
        self.original_path, self.assets_dir = original_path, assets_dir
        self.output_path, self.detect = output_path, detect
        self.cpu_chip = cpu_chip

    def _run(self):
        self._set_phase(0)
        game, board = self._read(self.original_path)
        cpu = None
        if self.cpu_chip:
            try:
                cpu = self.cpu_chip(self.original_path, game)
            except ValueError as e:
                raise PipelineError("Write file", str(e))
        self._check_cancel()

        self._set_phase(1)
        if not cpu and not audio_folders(self.assets_dir):
            raise PipelineError(
                "Compare", "This project has no audio folder with the sounds "
                "of the game. Extract the game again with \"Basic extract\" "
                "ticked, then change its sounds.")
        changed = _all_changed(self.assets_dir, self._log)
        self._log("Changed sounds: %d" % len(changed), "info")
        by_song = {("song", e.number): e for e in board.songs()}
        skipped = 0
        for key in [k for k in changed
                    if k not in by_song and k not in board.recordings]:
            self._log("%s is left out: this file has no such sound."
                      % changed.pop(key)[0], "warning")
            skipped += 1
        songs = {by_song[k]: v for k, v in changed.items() if k in by_song}
        sounds = {k: v for k, v in changed.items() if k in board.recordings}
        self._check_cancel()

        self._set_phase(2)
        levels = _levels(self.assets_dir, key_of)
        how = _wav._build_gain_db(), _wav._level_how(self._log)
        plan, songs, bad = self._plan(board, songs, sounds)
        skipped += bad
        packed = self._sounds(board, sounds, levels, how)
        skipped += len(sounds) - len(packed)
        played = self._songs(board, plan, songs, levels, how) if plan else {}
        self._check_cancel()

        self._set_phase(3)
        try:
            edited = fit.build(board, packed, plan, played)
            fit.check(board, edited, packed, played)
        except chips.SoundChipError as e:
            raise PipelineError("Write file", str(e))
        try:
            files = _ZipSet(board)
            if cpu:
                files.chips["cpu"] = _ZipChip(chips.Chip(*cpu))
            write_zip(self.original_path, files,
                      dict(edited, cpu=cpu[1]) if cpu else edited,
                      self.output_path)
        except OSError as e:
            raise PipelineError("Write file", str(e))
        left_out = "  %d left out (see the log)." % skipped if skipped else ""
        count = len(packed) + len(played)
        if cpu:
            feed = "%s (U210, %d KB)" % (os.path.basename(cpu[0]),
                                         len(cpu[1]) >> 10)
            self._log("Score feed: in the CPU chip, %s" % feed, "success")
            if not count:
                self._done(True, "The score feed is in %s.%s  Chip to burn: "
                           "%s." % (self.output_path, left_out, feed))
                return
        if not count:
            self._done(True, "No changed sounds found. %s is a copy of the "
                       "original.%s" % (self.output_path, left_out))
            return
        names = ", ".join("%s (%s)" % (
            os.path.basename(board.chips[n].name),
            "%d MB" % (len(d) >> 20) if len(d) >= 0x100000
            else "%d KB" % (len(d) >> 10))
            for n, d in sorted(edited.items()))
        if cpu:
            names = ", ".join(filter(None, (feed, names)))
        self._log("Chips that changed: %s" % (names or "none"), "success")
        self._done(True, "Replaced %d sound(s) in %s.%s  Chips to burn: %s."
                   % (count, self.output_path, left_out, names or "none"))

    def _plan(self, board, songs, sounds):
        """``(Plan or None, {entry: (rel, path, cut)}, songs left out)``.
        Songs that do not fit stop the Write here, with nothing written."""
        cuts, good, lengths = cut_check(self.assets_dir), {}, {}
        for e, (rel, path) in songs.items():
            try:
                rep, rate = _wav._load_wav(path)
                if not len(rep):
                    raise ValueError("it is empty")
            except Exception as err:                        # noqa: BLE001
                self._log("%s could not be read (%s). The original song "
                          "stays." % (rel, err), "warning")
                continue
            seconds, cut = _song_seconds(board, e, rel, path, cuts)
            good[e], lengths[e] = (rel, path, cut), seconds
        if not good:
            return None, {}, len(songs)
        try:
            plan = fit.plan(board, lengths, sounds)
        except chips.SoundChipError as e:
            raise PipelineError("Encode audio", str(e))
        self._log("%s stored at %s. Room for %s more."
                  % (_many(len(good), "The song is", "The %d songs are"),
                     _khz(plan.rate), fit.seconds(plan.left)), "info")
        return plan, good, len(songs) - len(good)

    def _sounds(self, board, sounds, levels, how):
        out = {}

        def job(k):
            r = board.recordings[k]
            return (r.fmt, board.raw(r), r.rate, sounds[k][1], how[0],
                    levels.get(k, 0.0), how[1])
        for n, (k, result) in enumerate(_pooled(
                fit_sound, sorted(sounds), job, self._check_cancel), 1):
            rel = sounds[k][0]
            if isinstance(result, Exception):
                self._log("%s could not be encoded (%s). The original sound "
                          "stays." % (rel, result), "warning")
                continue
            out[k], seconds = result
            want, note = board.recordings[k].seconds, ""
            if abs(seconds - want) > 0.05:
                note = (", cut from %.1f s" if seconds > want
                        else ", silence after %.1f s") % seconds
            self._log("  %s (%.1f s%s)" % (rel, want, note), "info")
            self._progress(n, len(sounds), "Encoding audio")
        return out

    def _songs(self, board, plan, songs, levels, how):
        out = {}

        def job(e):
            _rel, path, cut = songs[e]
            return (board.chips, e.number, path, fit.song_samples(board, plan, e),
                    plan.rate, cut, how[0],
                    levels.get(("song", e.number), 0.0), how[1])
        for n, (e, result) in enumerate(_pooled(
                fit_song, sorted(songs, key=lambda e: e.number), job,
                self._check_cancel, 4), 1):
            if isinstance(result, Exception):
                raise PipelineError("Encode audio", "%s: %s"
                                    % (songs[e][0], result))
            out[e] = result
            self._log("  %s (%s%s)" % (
                songs[e][0], fit.seconds(len(result[0]) / plan.rate),
                ", starts over at the end" if result[1] else ""), "info")
            self._progress(n, len(songs), "Encoding songs")
        return out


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
        _name, board = self._read(self.source, "Read source")
        numbers = {e.number for e in board.songs()}
        self._set_phase(1)
        done = 0
        for n, rel in enumerate(self.rels, 1):
            self._check_cancel()
            key = key_of(rel)
            path = os.path.join(self.assets_dir, *rel.replace(
                "\\", "/").split("/"))
            if key and key[0] == "song" and key[1] in numbers:
                write_wav(path, render(board.chips, key[1])[0],
                          chips.MIX_RATE)
            elif key in board.recordings:
                r = board.recordings[key]
                write_wav(path, chips.decode(r.fmt, board.raw(r)), r.rate)
            else:
                self._log("%s is not in the source file." % rel, "warning")
                continue
            done += 1
            self._progress(n, len(self.rels), "Restoring")
        text = "Restored %d original sound(s)." % done
        if done < len(self.rels):
            text += "  %d could not be restored." % (len(self.rels) - done)
        self._done(True, text)
