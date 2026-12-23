"""PAD-2284 Voice studio: what happens to a take (a spoken or a recorded line) before it goes in a slot.

A take is a 16-bit mono WAV.  It is cut to the part the user kept, brought up to an ordinary level and saved in the
project's "Voice studio" folder; from there it is a replacement file like any other.  The build converts it to the
slot's own format and matches it to the stock sound's loudness, as it does with every replacement.
"""

import array
import os
import re
import sys
import wave

from .checksums import VOICE_STUDIO_DIR
from .voice_record import write_wav

SHORTEST = 0.05                 # seconds: less than this kept is a slip of the handles
_FADE = 0.004                   # seconds at each end, so a cut in the middle of a sound does not click
_PEAK = 0.89                    # what a take is brought up to: -1 dB
_MOST_GAIN = 31.6               # 30 dB: past that it would only be raising the room's noise


def read_wav(path):
    """``(samples, rate)`` of a take."""
    with wave.open(path, "rb") as w:
        if w.getsampwidth() != 2 or w.getnchannels() != 1:
            raise ValueError("not a take")
        a = array.array("h")
        a.frombytes(w.readframes(w.getnframes()))
        rate = w.getframerate()
    if sys.byteorder == "big":
        a.byteswap()
    return a, rate


def _peak(a):
    return max(max(a), -min(a)) if a else 0


def spoken_part(samples, rate):
    """``(start, end)`` seconds of what is said: the silence before and after it left out, with a little air kept."""
    step = max(1, rate // 100)
    peaks = [_peak(samples[i:i + step]) for i in range(0, len(samples), step)]
    whole = (0.0, len(samples) / float(rate))
    if not peaks or not max(peaks):
        return whole
    # over a fiftieth of the loudest, and clear of the room's own noise
    floor = sorted(peaks)[len(peaks) // 10]
    gate = max(max(peaks) * 0.02, min(floor * 3, max(peaks) * 0.25))
    # two steps in a row: a mouse click is one
    loud = [i for i in range(len(peaks)) if peaks[i] >= gate and (
        (i and peaks[i - 1] >= gate) or (i + 1 < len(peaks) and peaks[i + 1] >= gate))]
    if not loud:
        return whole
    return (max(0.0, loud[0] * 0.01 - 0.04), min(whole[1], (loud[-1] + 1) * 0.01 + 0.10))


def cut(samples, rate, start, end):
    """The kept part, with short fades, brought up (or down) to an ordinary level."""
    a = max(0, int(round(start * rate)))
    b = min(len(samples), int(round(end * rate)))
    if b - a < SHORTEST * rate:
        raise ValueError("There is nothing left between the two handles.")
    out = samples[a:b]
    top = _peak(out)
    gain = min(_MOST_GAIN, _PEAK * 32767 / top) if top else 1.0
    out = array.array("h", (int(v * gain) for v in out))
    n = min(int(_FADE * rate), len(out) // 2)
    for i in range(n):
        out[i] = int(out[i] * i / n)
        out[-1 - i] = int(out[-1 - i] * i / n)
    return out


def even_out(path):
    """Bring the whole take up to the level it is kept at, so that what is played before it is kept is what goes in.
    Returns what ``spoken_part`` says of it."""
    samples, rate = read_wav(path)
    start, end = spoken_part(samples, rate)
    top = _peak(samples[int(start * rate):int(end * rate)])
    gain = min(_MOST_GAIN, _PEAK * 32767 / top) if top else 1.0
    write_wav(path, array.array("h", (max(-32768, min(32767, int(v * gain))) for v in samples)), rate)
    return start, end


def _file_name(slot_name):
    """A name for the files of the sound *slot_name* that every system takes."""
    n = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', " ", slot_name)
    n = " ".join(n.split())[:80].strip(" .")
    if not n or re.fullmatch(r"(?i)(con|prn|aux|nul|com\d|lpt\d)(\..*)?", n):
        n = "Take " + n
    return n.strip()


def save(source, start, end, project, slot_name):
    """Cut the take *source* and keep it in *project*: the new file's path.  Every take gets a name of its own: a file
    already there may be in use by a slot, or be another project's by a hard link."""
    samples, rate = read_wav(source)
    kept = cut(samples, rate, start, end)
    folder = os.path.join(project, VOICE_STUDIO_DIR)
    os.makedirs(folder, exist_ok=True)
    base = _file_name(slot_name)
    n = 1
    while True:
        path = os.path.join(folder, "%s %d.wav" % (base, n))
        try:
            os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
            break
        except FileExistsError:
            n += 1
    try:
        write_wav(path + ".part", kept, rate)
        os.replace(path + ".part", path)
    except BaseException:
        for p in (path + ".part", path):
            try:
                os.remove(p)
            except OSError:
                pass
        raise
    return path
