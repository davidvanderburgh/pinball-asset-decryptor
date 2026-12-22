"""A sound's waveform and its level over time, read ahead from the file (PAD-2302).

The page draws a waveform with a playhead and level bars that follow the sound. Both come from here, so nothing sits
between the player and the speakers: a preview plays the same whether or not this could read the file.
"""

import array
import base64
import math
import subprocess
import sys
import wave

FLOOR_DB = -60.0        # a level byte: 0 is this or quieter, 255 is full scale
_RATE = 22050           # what ffmpeg is asked for: enough for a peak level, and quick on a long song


def _wav(path):
    """(samples, channels, rate) of a plain 16-bit mono or stereo WAV, or None."""
    try:
        with wave.open(path, "rb") as w:
            ch, rate = w.getnchannels(), w.getframerate()
            if w.getsampwidth() != 2 or ch not in (1, 2) or rate <= 0:
                return None
            raw = w.readframes(w.getnframes())
    except (wave.Error, EOFError, OSError):
        return None
    return _s16(raw, ch), ch, rate


def _s16(raw, ch):
    out = array.array("h")
    out.frombytes(raw[:len(raw) // (2 * ch) * (2 * ch)])
    if sys.byteorder == "big":
        out.byteswap()
    return out


def _channels(ffmpeg, path, flags):
    """1 for a mono file, else 2: ffmpeg's own description of its first sound."""
    r = subprocess.run([ffmpeg, "-hide_banner", "-i", path], capture_output=True, timeout=60, creationflags=flags)
    for line in r.stderr.decode("utf-8", "replace").splitlines():
        if "Audio:" in line:
            return 1 if ", mono" in line else 2
    return 2


def _decoded(path):
    from . import audio
    ffmpeg = audio.find_ffmpeg()
    if not ffmpeg:
        return None
    flags = getattr(audio, "_CREATE_FLAGS", 0)
    try:
        ch = _channels(ffmpeg, path, flags)
        r = subprocess.run([ffmpeg, "-v", "error", "-i", path, "-vn", "-ac", str(ch), "-ar", str(_RATE),
                            "-f", "s16le", "-"], capture_output=True, timeout=300, creationflags=flags)
    except (OSError, subprocess.SubprocessError):
        return None
    return (_s16(r.stdout, ch), ch, _RATE) if r.stdout else None


def _byte(peak):
    if peak <= 0:
        return 0
    db = 20.0 * math.log10(min(1.0, peak / 32767.0))
    return max(0, min(255, int(round(255.0 * (db - FLOOR_DB) / -FLOOR_DB))))


def _peak(seg):
    return max(max(seg), -min(seg)) if seg else 0


def levels(path, columns=800, rate=30):
    """What the page draws for *path*, or None when it cannot be read:

    ``seconds``, ``channels`` (1 or 2), ``rate`` (level frames a second), ``peaks`` (up to *columns* ``[min, max]``
    pairs, -1..1, all channels together) and ``levels`` (base64: one byte per channel per frame, its peak on a scale of
    FLOOR_DB..0 dB)."""
    got = _wav(path) or _decoded(path)
    if not got or not got[0]:
        return None
    samples, ch, hz = got
    frames = len(samples) // ch
    n = max(1, min(int(columns), frames))
    peaks = []
    for i in range(n):
        seg = samples[i * frames // n * ch:max(i * frames // n + 1, (i + 1) * frames // n) * ch]
        peaks.append([round(min(seg) / 32768.0, 3), round(max(seg) / 32768.0, 3)])
    sides = [samples[c::ch] for c in range(ch)]
    out = bytearray()
    for i in range(math.ceil(frames * rate / hz)):
        a, b = int(i * hz / rate), int((i + 1) * hz / rate)
        out += bytes(_byte(_peak(side[a:b])) for side in sides)
    return {"seconds": frames / float(hz), "channels": ch, "rate": rate, "peaks": peaks,
            "levels": base64.b64encode(bytes(out)).decode("ascii")}
