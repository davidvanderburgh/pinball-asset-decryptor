"""PAD-2313 Use part of a song: a stretch of a song, saved as a sound of its own.

The song is decoded to a 16-bit WAV to work on, and the part kept is saved in the project's "Cut songs" folder at the
song's own rate and level.  From there it is a replacement file like any other: the build converts it to the slot's
format and matches its loudness.  An index in the folder says which song each cut came from, so that it can be moved
or made longer later.
"""

import json
import os
import re
import subprocess
import tempfile
import threading
import wave

from .checksums import CUT_SONGS_DIR

INDEX = ".cuts.json"
SHORTEST = 0.05                 # seconds: less than this kept is a slip of the handles
_FADE = 0.004                   # seconds at a cut end, so that it does not click


class CutError(Exception):
    """What went wrong, in a sentence for the window."""


def decode(src, dest, cancelled=lambda: False, rate=None, lacks="Using part of a song needs ffmpeg, and PAD cannot find it."):
    """The sound of *src* as a 16-bit mono or stereo WAV in the file *dest*: ``True``, or ``False`` when *cancelled*
    said to stop.  *rate*: samples a second, when not the sound's own.  *lacks*: what is said when ffmpeg is."""
    from .audio import _CREATE_FLAGS, find_ffmpeg
    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        raise CutError(lacks)
    with tempfile.TemporaryFile() as err:
        proc = subprocess.Popen(
            [ffmpeg, "-v", "error", "-nostdin", "-y", "-i", os.path.abspath(src), "-vn", "-map", "0:a:0?",
             "-af", "aformat=sample_fmts=s16:channel_layouts=stereo|mono", "-acodec", "pcm_s16le",
             *(["-ar", str(rate)] if rate else []), "-f", "wav", dest],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=err, creationflags=_CREATE_FLAGS)
        try:
            while True:
                try:
                    proc.wait(0.1)
                    break
                except subprocess.TimeoutExpired:
                    if cancelled():
                        return False
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
        err.seek(0)
        said = err.read().decode("utf-8", "replace").strip().splitlines()
    try:
        long_enough = seconds(dest) >= SHORTEST
    except (OSError, EOFError, wave.Error):
        long_enough = False
    if not long_enough:
        raise CutError("This file has no sound PAD can read.%s" % (" " + said[-1] if said else ""))
    return True


def seconds(path):
    with wave.open(path, "rb") as w:
        return w.getnframes() / float(w.getframerate())


def _faded(data, channels, fade_in, fade_out):
    """*data* (16-bit samples) with its first *fade_in* and last *fade_out* frames faded."""
    out = bytearray(data)
    size = 2 * channels
    frames = len(out) // size

    def scale(frame, k, n):
        for at in range(frame * size, (frame + 1) * size, 2):
            v = int.from_bytes(out[at:at + 2], "little", signed=True)
            out[at:at + 2] = int(v * k / n).to_bytes(2, "little", signed=True)
    for i in range(min(fade_in, frames)):
        scale(i, i, fade_in)
    for i in range(min(fade_out, frames)):
        scale(frames - 1 - i, i, fade_out)
    return bytes(out)


def part_name(source, blank="Song"):
    base = os.path.splitext(os.path.basename(source))[0]
    base = re.sub(r" \(part\)( \d+)?$", "", base)               # a part of a part
    base = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", base)[:120].strip(" .") or blank
    return base + " (part)"


def claim(folder, source, ext, blank="Song"):
    """A new, empty file in *folder* for a part of *source*: its path.  No file that is there already is touched."""
    os.makedirs(folder, exist_ok=True)
    base = part_name(source, blank)
    n = 1
    while True:
        path = os.path.join(folder, "%s%s%s" % (base, "" if n == 1 else " %d" % n, ext))
        try:
            os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
            return path
        except FileExistsError:
            n += 1


def save(song, start, end, project, source):
    """Keep *start* to *end* (seconds) of the decoded *song* in *project*: the new file's path.  *source* is the file
    the song was decoded from.  No file that is there already is touched: a slot may be using it."""
    with wave.open(song, "rb") as w:
        rate, channels, total = w.getframerate(), w.getnchannels(), w.getnframes()
        a = max(0, min(total, int(round(start * rate))))
        b = max(0, min(total, int(round(end * rate))))
        if b - a < SHORTEST * rate:
            raise CutError("There is nothing left between the two handles.")
        w.setpos(a)
        data = w.readframes(b - a)
    fade = min(int(_FADE * rate), (b - a) // 2)
    data = _faded(data, channels, fade if a > 0 else 0, fade if b < total else 0)
    path = claim(os.path.join(project, CUT_SONGS_DIR), source, ".wav")
    try:
        with wave.open(path + ".part", "wb") as w:
            w.setnchannels(channels)
            w.setsampwidth(2)
            w.setframerate(rate)
            w.writeframes(data)
        os.replace(path + ".part", path)
    except BaseException:
        for p in (path + ".part", path):
            try:
                os.remove(p)
            except OSError:
                pass
        raise
    try:
        remember(project, path, source, start, end)
    except OSError:                                             # the cut is saved; only going back to it is lost
        pass
    return path


# --------------------------------------------------------- what each cut came from
_index_lock = threading.Lock()  # a draft saves several cuts at once


def _index(folder):
    try:
        with open(os.path.join(folder, INDEX), encoding="utf-8") as f:
            cuts = json.load(f)["cuts"]
    except (OSError, ValueError, KeyError, TypeError):
        return {}
    return cuts if isinstance(cuts, dict) else {}


def _stamp(path):
    st = os.stat(path)
    return [st.st_size, st.st_mtime_ns]


def remember(project, path, source, start, end, **more):
    """Note in the index beside *path* what it was cut from; *more* goes in as it is."""
    folder = os.path.dirname(path)
    source = os.path.abspath(source)
    stamp = _stamp(source)
    try:
        inside = os.path.relpath(source, os.path.abspath(project))
    except ValueError:                                          # on another drive
        inside = os.pardir
    if not inside.startswith(os.pardir):                        # it moves along with the project
        source = inside.replace(os.sep, "/")
    with _index_lock:
        cuts = {k: v for k, v in _index(folder).items() if os.path.isfile(os.path.join(folder, k))}
        cuts[os.path.basename(path)] = {"source": source, "stamp": stamp, "start": start, "end": end, **more}
        tmp = os.path.join(folder, INDEX + ".tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"cuts": cuts}, f, indent=1, ensure_ascii=False)
        os.replace(tmp, os.path.join(folder, INDEX))


def recall(project, folder, path):
    """What :func:`remember` noted of *path*, a cut in *project*'s folder *folder*, or None when its source is not there
    as it was."""
    folder = os.path.join(project, folder)
    here = os.path.normcase(os.path.abspath(path))
    if os.path.dirname(here) != os.path.normcase(os.path.abspath(folder)):
        return None
    got = _index(folder).get(os.path.basename(path))
    try:
        source = os.path.normpath(os.path.join(project, got["source"]))
        if _stamp(source) != got["stamp"]:
            return None
        return {**got, "source": source}
    except (OSError, KeyError, TypeError, ValueError):
        return None


def find(project, path):
    """``{"source", "start", "end"}`` when *path* is a cut of *project* and its song is still there as it was, or
    None."""
    got = recall(project, CUT_SONGS_DIR, path)
    try:
        return {"source": got["source"], "start": float(got["start"]), "end": float(got["end"])}
    except (KeyError, TypeError, ValueError):
        return None
