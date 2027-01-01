"""PAD-2284 Voice studio: record a callout from the microphone.

In Python rather than in the page, so it is one path for the app's window, a browser and all three systems.
``sounddevice`` (PortAudio) does it; a Linux desktop without PortAudio falls back to ``parecord`` or ``arecord``.
"""

import array
import contextlib
import shutil
import subprocess
import sys
import threading
import wave

RATE = 48000
MAX_SECONDS = 120
_TICKS = 20                     # level reports a second
_SILENT = 3                     # a peak (of 32767) no real microphone stays under, not even in a quiet room


class RecordError(RuntimeError):
    """Nothing was recorded; the text is a sentence for the user."""


def _privacy():
    """Where this system lets apps use the microphone."""
    if sys.platform == "win32":
        return ("Check that the microphone is not muted, and that Windows Settings > Privacy & security > Microphone "
                "lets desktop apps use it.")
    if sys.platform == "darwin":
        return ("Check that the microphone is not muted, and that System Settings > Privacy & Security > Microphone "
                "allows this app.")
    return "Check that the microphone is not muted in the system's sound settings."


def _sounddevice():
    try:
        import sounddevice
        return sounddevice
    except (ImportError, OSError):      # OSError: the package without the PortAudio library
        return None


@contextlib.contextmanager
def _sound_thread():
    """Windows' sound system works only on a thread that has said it uses COM; PortAudio says so for the first one
    alone.  (Without this a microphone opens or not by which thread listed it.)"""
    ole = None
    # parity: COM is Windows' own
    if sys.platform == "win32":
        import ctypes
        ole = ctypes.windll.ole32
        if ole.CoInitializeEx(None, 0) < 0:                     # this thread is set up already, another way
            ole = None
    try:
        yield
    finally:
        if ole is not None:
            ole.CoUninitialize()


def _command():
    """The Linux recorder that writes raw samples to stdout, or None."""
    if not sys.platform.startswith("linux"):
        return None
    if shutil.which("parecord"):
        return ["parecord", "--raw", "--format=s16le", "--rate=%d" % RATE, "--channels=1", "--latency-msec=50"]
    if shutil.which("arecord"):
        return ["arecord", "-q", "-t", "raw", "-f", "S16_LE", "-r", str(RATE), "-c", "1"]
    return None


def why_not():
    """Why this computer cannot record, or ''."""
    if _sounddevice() or _command():
        return ""
    if sys.platform.startswith("linux"):
        return "Recording needs parecord or arecord. Install pulseaudio-utils or alsa-utils."
    return "Recording needs the Python package sounddevice, which is not installed here."


_WANTED_API = {"win32": "Windows WASAPI", "darwin": "Core Audio"}


def _devices(sd):
    """``(input devices of the one sound system we list, the default's name)``; every device once, not once per
    Windows sound system."""
    apis = sd.query_hostapis()
    devs = sd.query_devices()
    want = _WANTED_API.get(sys.platform)
    api = next((a for a in apis if a["name"] == want and a["devices"]), None)
    if api is None:
        i = sd.default.hostapi if sd.default.hostapi >= 0 else 0
        api = apis[i] if apis else {"devices": [], "default_input_device": -1}
    out = [devs[i] for i in api["devices"] if devs[i]["max_input_channels"] > 0]
    d = api.get("default_input_device", -1)
    return out, (devs[d]["name"] if d is not None and d >= 0 else "")


def inputs(refresh=True):
    """The microphones to pick from, by name.  The empty pick is the system's own choice, and always works."""
    sd = _sounddevice()
    if sd is None:
        return []
    try:
        with _sound_thread():
            return _inputs(sd, refresh)
    except Exception:                                           # noqa: BLE001 (PortAudioError, and its own bugs)
        return []


def _inputs(sd, refresh):
    if refresh:                     # PortAudio lists devices once: a microphone plugged in since is not there
        sd._terminate()
        sd._initialize()
    names = []
    for d in _devices(sd)[0]:
        n = " ".join(d["name"].split())
        if n not in names:
            names.append(n)
    return names


def _openings(sd, name):
    """Ways to open microphone *name* ('' the default), best first: ``(device, rate, channels, extra settings)``."""
    devs, default = _devices(sd)
    pick = next((d for d in devs if " ".join(d["name"].split()) == name), None) if name else None
    if name and pick is None:
        raise RecordError("%s is not connected any more. Pick another microphone." % name)
    if pick is None:
        pick = next((d for d in devs if d["name"] == default), None)
    out = []
    if pick is not None:
        extra = None
        # parity: WASAPI is Windows' sound system; the others convert the rate themselves
        if sys.platform == "win32" and hasattr(sd, "WasapiSettings"):
            try:
                extra = sd.WasapiSettings(auto_convert=True)
            except TypeError:                                   # an older sounddevice
                extra = None
        native = (int(pick["default_samplerate"] or RATE), pick["max_input_channels"])
        out.append((pick["index"], RATE, 1, extra))
        out.append((pick["index"], native[0], native[1], None))
    if not name:
        out.append((None, RATE, 1, None))
        out.append((None, None, None, None))
    return out


def _mono(raw, channels):
    a = array.array("h")
    a.frombytes(raw[:len(raw) // 2 * 2])
    if sys.byteorder == "big":
        a.byteswap()
    if channels == 1:
        return a
    n = len(a) // channels
    return array.array("h", (sum(a[i * channels:(i + 1) * channels]) // channels for i in range(n)))


class Recorder:
    """One recording.  *on_level* ``(peak 0..1, seconds so far)`` runs about twenty times a second, on another thread;
    *on_full* once, when the longest take (*longest* seconds) is reached (the caller then calls :meth:`stop`).
    Without *keep* it only listens: the levels come, no sound is kept and it is never full."""

    def __init__(self, name="", on_level=None, on_full=None, longest=None, keep=True):
        self._level, self._full = on_level, on_full
        self._longest, self._keep = longest or MAX_SECONDS, keep
        self._samples = array.array("h")
        self._lock = threading.Lock()
        self._done = False
        self._stream = self._proc = None
        self.rate, self._channels = RATE, 1
        sd = _sounddevice()
        if sd is not None:
            with _sound_thread():
                self._open(sd, name)
        else:
            self._run_command()

    def _open(self, sd, name):
        last = None
        try:
            ways = _openings(sd, name)
        except RecordError:
            raise
        except Exception as exc:                                # noqa: BLE001
            ways, last = [], exc
        for device, rate, channels, extra in ways:
            try:
                if rate is None:
                    d = sd.query_devices(kind="input")
                    rate, channels = int(d["default_samplerate"]), d["max_input_channels"]
                self.rate, self._channels = rate, channels
                s = sd.RawInputStream(samplerate=rate, blocksize=rate // _TICKS, device=device, channels=channels,
                                      dtype="int16", extra_settings=extra,
                                      callback=lambda data, _n, _t, _s: self.feed(bytes(data)))
                try:
                    s.start()
                except Exception:
                    s.close()
                    raise
                self._stream = s
                return
            except Exception as exc:                            # noqa: BLE001
                last = exc
        why = " (%s)" % last if last else ""
        raise RecordError("The microphone could not be opened%s. Check that one is connected. %s" % (why, _privacy()))

    def _run_command(self):
        cmd = _command()
        if not cmd:
            raise RecordError(why_not())
        try:
            self._proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        except OSError as exc:
            raise RecordError("The microphone could not be opened (%s)." % exc) from exc
        block = RATE // _TICKS * 2

        def pump(out=self._proc.stdout):
            while True:
                raw = out.read(block)
                if not raw:
                    return
                self.feed(raw)
        self._pump = threading.Thread(target=pump, daemon=True, name="pad-voice-record")
        self._pump.start()

    def feed(self, raw):
        """One block of samples as the sound system gave it."""
        got = _mono(raw, self._channels)
        if not got:
            return
        with self._lock:
            if self._done:
                return
            room = self.rate * self._longest - len(self._samples)
            if self._keep:
                self._samples.extend(got[:room] if len(got) > room else got)
            seconds = len(self._samples) / float(self.rate)
            full = self._keep and len(got) >= room
            self._done = full
        if self._level:
            self._level(min(1.0, max(max(got), -min(got)) / 32767.0), seconds)
        if full and self._full:
            self._full()

    def _shut(self):
        with self._lock:
            self._done = True
        s, self._stream = self._stream, None
        if s is not None:
            try:
                with _sound_thread():
                    s.stop()
                    s.close()
            except Exception:                                   # noqa: BLE001 (the microphone was unplugged)
                pass
        p, self._proc = self._proc, None
        if p is not None:
            p.terminate()
            try:
                p.wait(timeout=3)
            except subprocess.TimeoutExpired:
                p.kill()
                p.wait()
            self._pump.join(timeout=3)
            p.stdout.close()

    def cancel(self):
        self._shut()

    def stop(self, path):
        """End it and write the WAV *path*: ``{"seconds", "clipped"}``."""
        self._shut()
        a = self._samples
        if len(a) < self.rate // 10:
            raise RecordError("Nothing was recorded. %s" % _privacy())
        if max(a) <= _SILENT and min(a) >= -_SILENT:
            raise RecordError("The recording is silent. %s" % _privacy())
        clipped = sum(1 for v in a if v >= 32766 or v <= -32767) >= 8
        write_wav(path, a, self.rate)
        return {"seconds": len(a) / float(self.rate), "clipped": clipped}


def write_wav(path, samples, rate):
    """16-bit mono."""
    if sys.byteorder == "big":
        samples = array.array("h", samples)
        samples.byteswap()
    with wave.open(path, "wb") as w:
        w.setparams((1, 2, int(rate), 0, "NONE", ""))
        w.writeframes(samples.tobytes())
