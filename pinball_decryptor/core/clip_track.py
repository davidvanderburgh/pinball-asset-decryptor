"""PAD-2661: a replacement clip's own sound, played by the machine.

Some machines never play the sound inside a clip: the game starts a sound of its own next to the
picture. So the clip's sound has to take that sound's place. This module says which of a clip's
sounds takes it (:func:`plan`) and makes the files (:func:`make_track`, :func:`make_silence`); the
maker's plugin says which sounds the game plays with a clip, and the Video tab puts the files on
the Audio tab as ordinary replacements (:mod:`..webui.clip_own_sound`).

The files go in the project's :data:`~.checksums.CLIP_SOUNDS_DIR` folder under a name made from
what is in them, so taking a step back and doing it again finds the same file.
"""
import hashlib
import os
import re
import subprocess
import wave
from dataclasses import dataclass, field

from .checksums import CLIP_SOUNDS_DIR

#: sidecar keys: the box for every clip, a clip's own choice, the sound the user named for a clip,
#: and what was put on the Audio tab for each clip
BOX_KEY, SLOTS_KEY, LINKS_KEY, DONE_KEY = (
    "video_own_sound", "video_own_sound_slots", "video_sound_links", "video_own_sound_done")
KEYS = (BOX_KEY, SLOTS_KEY, LINKS_KEY, DONE_KEY)
RATE = 44100
SILENCE_MAX = 600.0


class TrackError(Exception):
    """What went wrong, in a sentence for the log."""


@dataclass
class Sound:
    """One sound the game plays with a clip, in the order it plays them."""
    files: list = field(default_factory=list)      # its audio slots (a sound can have several takes)
    others: list = field(default_factory=list)     # other clips the game plays it with
    text: str = ""


@dataclass
class Plan:
    """Where a clip's own sound goes: *track* gets it, *quiet* goes silent, *kept* still plays
    after it (other clips need it). *why* says why there is no place: "unknown" (the game's sound
    for the clip is not known), "nofile" (the extract has no file for it) or "shared"."""
    track: list = field(default_factory=list)
    quiet: list = field(default_factory=list)
    kept: list = field(default_factory=list)
    why: str = ""
    sound: Sound = None


def plan(sounds, in_turn):
    """The :class:`Plan` for a clip whose sounds are *sounds* ([:class:`Sound`], the one the game
    starts with the clip first). *in_turn*: the game plays them one after the other, so once the
    first holds the clip's whole track the rest would be heard after it."""
    if not sounds:
        return Plan(why="unknown")
    first = sounds[0]
    if not first.files:
        return Plan(why="nofile", sound=first)
    if first.others:
        return Plan(why="shared", sound=first)
    out = Plan(track=list(first.files), sound=first)
    for snd in sounds[1:] if in_turn else ():
        if snd.others or not snd.files:
            out.kept.append(snd)
        else:
            out.quiet += [f for f in snd.files if f not in out.track and f not in out.quiet]
    return out


def is_ours(path, project):
    """Whether *path* is a file this module made for *project*."""
    if not path or not project:
        return False
    home = os.path.normcase(os.path.abspath(os.path.join(project, CLIP_SOUNDS_DIR)))
    return os.path.dirname(os.path.normcase(os.path.abspath(path))) == home


def fit(choice, trim, mine, stock):
    """``(seconds, loop, speed)`` that give the sound the length the clip gets: *choice* is the
    clip's own length choice (:mod:`.video_slots`), *trim* the box for all, *mine* and *stock*
    the two clips' seconds. ``(0, False, 1.0)`` leaves it whole."""
    from .video_slots import LENGTH_FULL, LENGTH_LOOP, LENGTH_STRETCH, length_seconds
    asked = length_seconds(choice)
    if asked:
        return asked, False, 1.0
    if choice == LENGTH_FULL or (choice is None and not trim) or not stock or stock <= 0:
        return 0.0, False, 1.0
    if choice == LENGTH_LOOP:
        return stock, True, 1.0
    if choice == LENGTH_STRETCH and mine and mine > 0:
        return stock, False, mine / stock
    return stock, False, 1.0


def signature(src, spec):
    """A short name for the sound *spec* (:func:`fit`) makes of the file *src* as it is now, or
    "" when the file cannot be reached."""
    try:
        st = os.stat(src)
    except OSError:
        return ""
    text = "%s|%d|%d|%.3f|%d|%.5f" % (os.path.normcase(os.path.abspath(src)), st.st_size,
                                      int(st.st_mtime), spec[0], bool(spec[1]), spec[2])
    return hashlib.sha1(text.encode("utf-8", "surrogatepass")).hexdigest()[:8]


def track_path(project, src, sig):
    stem = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", os.path.splitext(os.path.basename(src))[0])
    return os.path.join(project, CLIP_SOUNDS_DIR,
                        "%s - own sound %s.wav" % (stem[:80].strip(" .") or "Clip", sig))


def silence_path(project, seconds):
    return os.path.join(project, CLIP_SOUNDS_DIR, "Silence %.2f s.wav" % seconds)


def _part(out):
    os.makedirs(os.path.dirname(out), exist_ok=True)
    return "%s.%d.part" % (out, os.getpid())


def make_track(src, out, spec=(0.0, False, 1.0)):
    """The sound of the clip *src* as a WAV at *out* (kept when it is there already), as long as
    *spec* (:func:`fit`) says. Starts with the picture, also where the clip's sound comes in late."""
    from .audio import _CREATE_FLAGS, find_ffmpeg
    from .video import atempo_chain
    if os.path.isfile(out):
        return out
    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        raise TrackError("ffmpeg is needed to take the sound out of a clip, and PAD cannot find it")
    seconds, loop, speed = spec
    chain = ["aresample=%d:async=1:first_pts=0" % RATE]
    if abs(speed - 1.0) > 1e-4:
        chain.append(atempo_chain(speed))
    chain.append("aformat=sample_fmts=s16:channel_layouts=stereo|mono")
    part = _part(out)
    cmd = [ffmpeg, "-v", "error", "-nostdin", "-y"] + (["-stream_loop", "-1"] if loop else []) + [
        "-i", os.path.abspath(src), "-vn", "-map", "0:a:0", "-af", ",".join(chain),
        "-acodec", "pcm_s16le"] + (["-t", "%.3f" % seconds] if seconds else []) + ["-f", "wav", part]
    try:
        got = subprocess.run(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.PIPE, creationflags=_CREATE_FLAGS, check=False)
        said = got.stderr.decode("utf-8", "replace").strip().splitlines()
        if got.returncode or not os.path.isfile(part) or os.path.getsize(part) <= 44:
            raise TrackError("the sound in %s could not be read%s" % (
                os.path.basename(src), " (%s)" % said[-1] if said else ""))
        os.replace(part, out)
    except OSError as e:
        raise TrackError("the sound file could not be made (%s)" % e) from e
    finally:
        try:
            os.remove(part)
        except OSError:
            pass
    return out


def wav_seconds(path):
    try:
        with wave.open(path, "rb") as w:
            return w.getnframes() / float(w.getframerate() or 1)
    except (OSError, EOFError, wave.Error):
        return 0.0


def make_silence(project, seconds):
    """A silent WAV of *seconds* in *project*'s folder: its path."""
    # rounded down: a silence a few samples longer than the sound would make the sound bank grow for it
    seconds = int(min(max(seconds or 1.0, 0.1), SILENCE_MAX) * 100 + 1e-6) / 100
    out = silence_path(project, seconds)
    if os.path.isfile(out):
        return out
    part = _part(out)
    try:
        with wave.open(part, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(RATE)
            w.writeframes(bytes(2 * int(RATE * seconds)))
        os.replace(part, out)
    except OSError as e:
        raise TrackError("the silent file could not be made (%s)" % e) from e
    return out
