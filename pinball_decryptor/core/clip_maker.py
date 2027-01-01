"""Make a moving clip from words, or from a picture and words, on this PC
(PAD-2719).

The program is the one that paints for Make a picture
(:mod:`core.picture_maker`), and FastWan2.2 5B makes the frames in three
steps.  It always runs on the processor: it has never run on a graphics card
in this app.  The files are fetched once, on first use; after that nothing
goes over the network, and the words never do.

A clip is made at about 270,000 pixels a frame, in the slot's shape, and is
then fitted to the slot like any other clip."""

import collections
import json
import math
import os
import re
import subprocess
import sys
import time

from . import payloads, picture_maker, stem_split, still_clip, video
from .checksums import STILL_CLIPS_DIR
from .picture_maker import (Cancelled, MakeError, _memory, _SEXUAL, _system,
                            _UNDRESS, _write, as_words, keep_as, plain)

#: Seconds a clip can be: what the model was made for.
SHORTEST, LONGEST = 3.0, 5.0
#: Frames a second the model makes, and its steps.
FPS, STEPS = 24, 3
SIGMAS = "1.0,0.757,0.522,0.0"
#: Pixels of a frame as it is made, and the shortest and longest side.
PIXELS, LEAST_SIDE, MOST_SIDE = 270_000, 192, 1280
#: A slot nobody knows the size of.
ANY = (704, 384)

#: Seconds on the measured PC (eight threads): reading the words, one step for
#: each piece of the clip (32 x 32 pixels of four frames), and turning a piece
#: into pixels.
READ, A_STEP, A_PIECE = 7.0, 0.0078, 0.0028
#: Seconds that PC takes for the sum in :func:`_sum`, and how time grows with
#: fewer threads.
SUM, SPREAD = 0.0026, 0.7
#: What a PC that made no clip yet is given on top.
MARGIN = 1.5

#: Bytes: what a clip takes while it is made, and the least a PC can have.
NEEDS, LEAST = 8.6e9, 11.5e9

Files = collections.namedtuple("Files", "program words painter decoder")


def offered(mfr):
    """Whether *mfr* has clips to replace."""
    return bool(getattr(getattr(mfr, "capabilities", None), "replace_video",
                        False))


def problem():
    """Why this PC cannot do it, or ""."""
    why = picture_maker.problem()
    if why:
        # the same program, so the same systems
        why = why.replace("Making pictures", "Making clips")
        if "8 GB of memory" not in why:
            return why
    total = _memory()[0]
    if total and total < LEAST:
        return "Making clips needs a computer with 12 GB of memory or " \
               "more. This one has %.0f GB." % (total / 1024 ** 3)
    return why


def free_short():
    """GB of memory that are free, when that is too little for a clip; else
    0."""
    free = _memory()[1]
    return max(0.1, round(free / 1e9, 1)) if free and free < NEEDS else 0


def refusal(description, still=False):
    """Why *description* is not made, or "".  *still*: it moves a picture,
    which can be a photo of somebody."""
    s = plain(description)
    if _SEXUAL.search(s):
        return "Sexual clips are not made here. Describe something else."
    if still and _UNDRESS.search(s):
        return "Make a clip does not undress anybody. Describe something else."
    return ""


# ---------------------------------------------------------------- the download
def _rows():
    return [payloads.HOST_PAYLOADS["clip-maker-" + n]
            for n in ("words", "painter", "decoder")]


def download_size():
    """Bytes still to download; 0 once everything is here."""
    key = _system()
    if key is None:
        return 0
    size = sum(picture_maker._to_come(p) for p in _rows()
               if not stem_split._sized(payloads.cache_path(p), p.size))
    if not os.path.isfile(picture_maker._program()):
        size += picture_maker._to_come(picture_maker._pin("program-" + key))
    return size


def ensure(progress=None, cancel=None, log=None):
    """The :data:`Files`, exactly the pinned ones, downloading what is
    missing.  *progress* gets ``(done, total)`` bytes."""
    if _system() is None:
        raise MakeError(problem())
    with picture_maker.Fetch("The clip maker", download_size(), progress,
                             cancel, log) as fetch:
        program = fetch.program()
        fetch.rows(_rows())
    # whole paths: the program runs in a folder of its own
    return Files(*(os.path.abspath(p) for p in (
        program, *(payloads.cache_path(p) for p in _rows()))))


# ------------------------------------------------------------ size and length
def plan_size(w, h):
    """What a frame for a *w* x *h* slot is made at, in 32s: as near the
    slot's shape as it can."""
    w, h = (w, h) if w > 0 and h > 0 else ANY
    shape, best = w / h, None
    sides = range(LEAST_SIDE, MOST_SIDE + 1, 32)
    for pw in sides:
        for ph in sides:
            size = pw * ph / PIXELS
            if not 0.75 <= size <= 1.1:
                continue
            lost = 1 - min(pw / ph / shape, shape * ph / pw)
            score = (lost + 0.15 * abs(size - 1), pw, ph)
            if best is None or score < best:
                best = score
    return best[1], best[2]


def clamp(seconds):
    return min(LONGEST, max(SHORTEST, float(seconds)))


def frames(seconds):
    """How many frames are made for *seconds*: four at a time and one."""
    return 4 * math.ceil((clamp(seconds) * FPS - 1) / 4) + 1


def _pieces(size, count):
    return (size[0] // 32) * (size[1] // 32) * ((count - 1) // 4 + 1)


# -------------------------------------------------------------------- the time
def _pace_path():
    return os.path.join(picture_maker._folder(), "clip-pace.json")


_sum_took = None


def _sum():
    """Seconds this PC takes for a sum like the model's, at its best."""
    global _sum_took
    if _sum_took is None:
        import numpy as np
        a = np.linspace(0, 1, 1024 * 1024, dtype=np.float32).reshape(1024, -1)
        took = []
        for _ in range(6):
            t = time.perf_counter()
            a @ a
            took.append(time.perf_counter() - t)
        _sum_took = min(took)
    return _sum_took


def _pace():
    """How much longer than the measured PC this one takes: ``(times,
    whether a clip said so)``."""
    try:
        with open(_pace_path(), encoding="utf-8") as f:
            pace = json.load(f)["pace"]
        if isinstance(pace, (int, float)) and 0.05 < pace < 200:
            return float(pace), True
    except (OSError, ValueError, KeyError, TypeError):
        pass
    # the slower of the two: a Mac has a part for sums that the program does
    # not use
    return max((8 / stem_split._threads()) ** SPREAD, _sum() / SUM), False


def _learn(pace):
    """This clip's steps took *pace* times the measured PC's.  A quicker clip
    than the ones before counts at once.  A slower one counts a quarter: a
    busy PC is not a slow one."""
    was, known = _pace()
    if known and pace > was:
        pace = was + (pace - was) / 4
    try:
        _write(_pace_path(), {"pace": round(pace, 3)})
    except OSError:
        pass


def _parts(size, seconds):
    """Seconds each part of the work takes here: reading, every step, and
    the pixels."""
    pace, known = _pace()
    pace *= 1.1 if known else MARGIN
    n = _pieces(size, frames(seconds))
    return [READ * pace] + [A_STEP * n * pace] * STEPS + [A_PIECE * n * pace]


def estimate(slot, seconds):
    """About how many seconds a clip of *seconds* takes here, without the
    download."""
    return sum(_parts(plan_size(*slot), seconds))


class _Clock:
    """How far the work is, by the clock; each part that ends puts it
    right."""

    def __init__(self, parts, progress):
        self.parts, self.progress = list(parts), progress
        self.at, self.since = 0, time.monotonic()
        self.steps_began = None
        self.sampled = 0                # seconds all the steps took

    def heard(self, line):
        now = time.monotonic()
        if b"sampling started" in line:
            self.steps_began = now
            self._go(1, now)
        elif b"sample completed" in line and self.steps_began:
            self.sampled = now - self.steps_began
            self._go(STEPS + 1, now)
        elif self.steps_began:
            m = re.search(rb"\| *(\d+)/(\d+) - ", line)
            # opening the files counts up too
            if m and int(m[2]) == STEPS and 0 < int(m[1]) < STEPS \
                    and int(m[1]) >= self.at:
                took = (now - self.steps_began) / int(m[1])
                self.parts[1:STEPS + 1] = [took] * STEPS
                self._go(int(m[1]) + 1, now)

    def _go(self, at, now):
        if at > self.at:
            self.at, self.since = at, now

    def tick(self):
        if not self.progress:
            return
        part = time.monotonic() - self.since
        # one that takes longer than thought: so will the steps after it
        if part > 0.95 * self.parts[self.at]:
            longer = part / 0.95
            for i in range(self.at, STEPS + 1 if 0 < self.at <= STEPS
                           else self.at + 1):
                self.parts[i] = max(self.parts[i], longer)
        gone, whole = sum(self.parts[:self.at]) + part, sum(self.parts)
        self.progress(min(0.99, gone / whole), max(0, whole - gone),
                      "read" if not self.at else
                      "make" if self.at <= STEPS else "finish")


# ------------------------------------------------------------------ the making
def start_picture(path, size, out):
    """The picture *path* as the clip's first frame: cut from its middle to
    the shape of *size*, see-through parts black."""
    from PIL import Image
    try:
        im = still_clip.read(path)
    except still_clip.StillError as e:
        raise MakeError(str(e)) from e
    flat = Image.new("RGBA", im.size, "black")
    flat.alpha_composite(im.convert("RGBA"))
    picture_maker.fit(flat, *size).save(out)


def _command(files, description, size, count, seed, start=None):
    cmd = [files.program, "-M", "vid_gen",
           "--diffusion-model", files.painter, "--t5xxl", files.words,
           "--tae", files.decoder, "--cfg-scale", "1.0",
           "--steps", str(STEPS), "--sigmas", SIGMAS,
           "--sampling-method", "euler", "--flow-shift", "5.0",
           "-W", str(size[0]), "-H", str(size[1]),
           "--video-frames", str(count), "--fps", str(FPS), "-s", str(seed),
           "--backend", "cpu", "-t", str(stem_split._threads()),
           "--params-backend", "disk",
           # the pixels in tiles of the picture: tiles in time show a jump
           "--vae-tiling", "--vae-tile-size", "384x384", "-v",
           "-p", as_words(description) or "clip", "-o", "frame-%03d.png"]
    return cmd + (["-i", start] if start else [])


def _ffmpeg(args, cancel=None):
    """Run ffmpeg; what it complained of, or ""."""
    tool = video.find_ffmpeg()
    if not tool:
        raise MakeError("Making a clip needs ffmpeg, and PAD cannot find it.")
    proc = subprocess.Popen(
        [tool, "-v", "error", "-nostdin", "-y"] + args,
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE, creationflags=video._CREATE_FLAGS)
    while True:
        try:
            _out, err = proc.communicate(timeout=0.1)
            break
        except subprocess.TimeoutExpired:
            if cancel and cancel():
                proc.kill()
                proc.communicate()
                raise Cancelled() from None
    if not proc.returncode:
        return ""
    said = err.decode("utf-8", "replace").strip().splitlines()
    return said[-1] if said else "exit code %s" % proc.returncode


def _fitted(folder, slot, fps, seconds, size, out, cancel):
    """The frames in *folder* as one clip at the slot's size and speed."""
    w, h, rate, n = still_clip.shape(slot, fps, seconds, size)
    scale, codecs = still_clip.mp4(h)
    why = _ffmpeg(
        ["-framerate", str(FPS), "-start_number", "0",
         # a % in the folder's own name is not a number to fill in
         "-i", os.path.join(folder.replace("%", "%%"), "frame-%03d.png"),
         "-an", "-vf",
         "scale=%d:%d:force_original_aspect_ratio=increase:%s,crop=%d:%d,"
         "fps=%d/%d,format=yuv420p" % (w, h, scale, w, h, rate.numerator,
                                       rate.denominator),
         "-frames:v", str(n)] + codecs + [out], cancel)
    if why or not video.probe_video_duration(out):
        raise MakeError(("The clip could not be saved. " + why).strip())


def make(description, slot, fps, seconds, folder, files, seed, still=None,
         progress=None, cancel=None):
    """A clip of *description* for a slot of *slot* ``(w, h)`` pixels and
    *fps* frames a second, *seconds* long, in the empty folder *folder*: its
    path.  It starts from the picture *still* when there is one.
    ``progress(share, seconds left, "read", "make" or "finish")``."""
    why = refusal(description, bool(still))
    if why:
        raise MakeError(why)
    if not description.strip():
        raise MakeError("Describe the clip first.")
    if not video.find_ffmpeg():
        raise MakeError("Making a clip needs ffmpeg, and PAD cannot find it.")
    seconds, folder = clamp(seconds), os.path.abspath(folder)
    size, count = plan_size(*slot), frames(seconds)
    if still:
        # a name of its own, so no path has to go through the program
        start_picture(still, size, os.path.join(folder, "start.png"))
    clock = _Clock(_parts(size, seconds), progress)
    code, text, _hung = picture_maker.run(
        _command(files, description, size, count, seed % (1 << 31),
                 "start.png" if still else None),
        clock.heard, cancel, None, folder, clock.tick)
    if cancel and cancel():
        raise Cancelled()
    made = sorted(n for n in os.listdir(folder)
                  if re.fullmatch(r"frame-\d+\.png", n))
    if code or len(made) < count:
        if picture_maker.short_of_memory(code, text):
            raise MakeError(
                "The clip maker stopped before it was done. This PC may be "
                "short of memory: close other programs and try again.")
        raise MakeError("The clip could not be made: %s"
                        % (picture_maker._reason(text)
                           or "exit code %s" % code))
    if clock.sampled:
        _learn(clock.sampled / (A_STEP * STEPS * _pieces(size, count)))
    if all(picture_maker._blank(os.path.join(folder, made[i]))
           for i in (len(made) // 2, -1)):
        raise MakeError("The clip came out empty. Try other words.")
    for i, n in enumerate(made):                # ffmpeg counts them from 0
        if n != "frame-%03d.png" % i:
            os.replace(os.path.join(folder, n),
                       os.path.join(folder, "frame-%03d.png" % i))
    out = os.path.join(folder, "clip.mp4")
    _fitted(folder, slot, fps, seconds, size, out, cancel)
    for n in os.listdir(folder):
        if n.startswith("frame-"):
            os.remove(os.path.join(folder, n))
    return out


def keep(path, project, description, sound=None):
    """Copy a made clip into the project's "Moving pictures" folder, named
    after its words; its path there.  *sound*: a clip whose sound it gets."""
    folder, part = os.path.join(project, STILL_CLIPS_DIR), None
    try:
        if sound:
            part = path + ".sound.mp4"
            long = video.probe_video_duration(path)
            why = _ffmpeg(["-i", path, "-i", os.path.abspath(sound),
                           "-map", "0:v:0", "-map", "1:a:0?",
                           "-map_metadata", "-1", "-c:v", "copy",
                           "-c:a", "aac", "-b:a", "256k",
                           "-t", "%.6f" % long, "-movflags", "+faststart",
                           part])
            if why:
                raise MakeError("The clip could not be saved. " + why)
        return keep_as(part or path, folder, description, "clip", ".mp4")
    except OSError as e:
        raise MakeError("The clip could not be saved: %s" % e) from e
    finally:
        if part:
            try:
                os.remove(part)
            except OSError:
                pass
