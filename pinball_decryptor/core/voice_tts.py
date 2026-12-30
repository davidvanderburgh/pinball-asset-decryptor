"""PAD-2284 Voice studio: a typed line spoken by a voice on this computer.

The voice is Kokoro-82M v1.0 (Apache-2.0), run by onnxruntime in a process of its own: half a gigabyte of model that
goes away when the dialog closes, and nothing of it is loaded into the app.  The model, its stock voices and the word
lists are pinned payloads (``core/payloads.py``), fetched when somebody asks for the voice the first time.

There is no way in here to give it anybody else's voice: the voices are the nine stock ones, by name.
"""

import importlib.util
import io
import json
import os
import shutil
import sys
import threading
import wave
import zipfile

from . import payloads
from .transcribe_worker import WhisperWorker, WhisperWorkerError, send_reply

RATE = 24000                    # what the model speaks at
MAX_IDS = 510                   # the most sounds it takes at once (its style table has this many rows)
MAX_TEXT = 600                  # characters: a callout, not a book
SPEEDS = (0.5, 2.0)

#: ``(id, name, accent)`` of the voices offered, the best graded of the model's own.  Voices that share a name with a
#: real person or another company's voice are left out.
VOICES = (
    ("af_heart", "Heart", "American, woman"),
    ("af_bella", "Bella", "American, woman"),
    ("af_nicole", "Nicole", "American, woman, whispers"),
    ("am_fenrir", "Fenrir", "American, man"),
    ("am_michael", "Michael", "American, man"),
    ("am_puck", "Puck", "American, man"),
    ("bf_emma", "Emma", "British, woman"),
    ("bf_isabella", "Isabella", "British, woman"),
    ("bm_george", "George", "British, man"),
)
DEFAULT_VOICE = "am_michael"

#: PAD-2695: the half-precision model overflows on about one line in nine (any voice, the same line every time) and
#: gives not-a-number for all of it, which used to be saved as silence.  A speed this little off gives the line.
NUDGES = (1.0,) + tuple(1 + s * n / 100 for n in range(1, 11) for s in (1, -1))
NO_SOUND = "The voice gave no sound for that line. Try another voice, or change the words a little."

#: the model's own numbering of the sounds (its tokenizer.json), as runs of ``first number, sounds``
_IDS = (
    (0, "$;:,.!?"), (9, "\u2014\u2026\"()\u201c\u201d \u0303\u02a3\u02a5\u02a6\u02a8\u1d5d\uab67AI"),
    (31, "O"), (33, "Q"), (35, "ST"), (39, "W"), (41, "Y\u1d4aabcdef"), (50, "hijklmnopqrstuvwxyz\u0251\u0250\u0252\u00e6"),
    (75, "\u03b2\u0254\u0255\u00e7"), (80, "\u0256\u00f0\u02a4\u0259"), (85, "\u025a\u025b\u025c"), (90, "\u025f"),
    (92, "\u0261"), (99, "\u0265"), (101, "\u0268\u026a\u029d"), (110, "\u026f\u0270\u014b\u0273\u0272\u0274\u00f8"),
    (118, "\u0278\u03b8\u0153"), (123, "\u0279"), (125, "\u027e\u027b"), (128, "\u0281\u027d\u0282\u0283\u0288\u02a7"),
    (135, "\u028a\u028b"), (138, "\u028c"), (139, "\u0263\u0264"), (142, "\u03c7\u028e"), (147, "\u0292\u0294"),
    (156, "\u02c8\u02cc\u02d0"), (162, "\u02b0"), (164, "\u02b2"), (169, "\u2193"), (171, "\u2192\u2197\u2198"),
    (177, "\u1d7b"),
)
VOCAB = {ch: first + i for first, run in _IDS for i, ch in enumerate(run)}


class VoiceError(WhisperWorkerError):
    """The voice cannot speak; the text is a sentence for the user."""


# -- what has to be here first ------------------------------------------------

def _has_runtime():
    """True when this Python can import onnxruntime itself."""
    try:
        return importlib.util.find_spec("onnxruntime") is not None
    except (ImportError, ValueError):
        return False


def runtime_payload():
    """The pinned onnxruntime, where it is wanted and fits this Python; else None."""
    if _has_runtime():
        return None
    # parity: the Mac and Linux builds carry onnxruntime inside them; this wheel is the Windows app's Python
    if sys.platform == "win32" and sys.version_info[:2] == (3, 12) and sys.maxsize > 2 ** 32:
        return payloads.HOST_PAYLOADS["VoiceRuntime"]
    return None


def why_not():
    """Why no voice can speak on this computer whatever is downloaded, or ''."""
    if _has_runtime() or runtime_payload():
        return ""
    return ("Typed lines need the Python package onnxruntime, which is not installed here. "
            "Install it with: pip install onnxruntime")


def needed():
    """The payloads the voice needs on this computer."""
    keys = ["KokoroModel", "VoiceWords"] + ["KokoroVoice-" + v[0] for v in VOICES]
    out = [payloads.HOST_PAYLOADS[k] for k in keys]
    rt = runtime_payload()
    return out + ([rt] if rt else [])


def _there(p):
    """Cheap: the right name and size (the name carries the hash it was checked against)."""
    try:
        return os.path.getsize(payloads.cache_path(p)) == p.size
    except OSError:
        return False


def not_there(wanted):
    return [p for p in wanted if not _there(p)]


def missing():
    return not_there(needed())


def fetch(progress=None, cancelled=None, log=None, opener=None, todo=None):
    """Download what is missing.  *progress* ``(done, total)`` counts the lot as one; *cancelled* is asked as it goes,
    and stops it (``payloads.DownloadCancelled``).  Files that finished are kept, so a retry carries on from there.
    *todo*: these payloads instead of the voice's."""
    todo = missing() if todo is None else todo
    total = sum(p.size for p in todo)
    before = 0
    for p in todo:
        def tick(done, _size, before=before):
            if cancelled and cancelled():
                raise payloads.DownloadCancelled()
            if progress:
                progress(before + done, total)
        tick(0, 0)
        payloads.ensure_cached(p, log=log, progress=tick, opener=opener)
        before += p.size


def unpacked_runtime():
    """The folder onnxruntime is imported from when it is the downloaded one ('' when it is not needed)."""
    p = runtime_payload()
    if not p:
        return ""
    root = os.path.join(os.path.dirname(payloads.cache_root()), "voice-runtime", p.sha256[:12])
    if os.path.isfile(os.path.join(root, "onnxruntime", "__init__.py")):
        return root
    tmp = root + ".new"
    shutil.rmtree(tmp, ignore_errors=True)
    os.makedirs(tmp)
    with zipfile.ZipFile(payloads.cache_path(p)) as z:
        z.extractall(tmp, [n for n in z.namelist() if n.startswith("onnxruntime")])
    shutil.rmtree(root, ignore_errors=True)
    os.replace(tmp, root)
    return root


def check(wanted, error=VoiceError):
    """Raise *error* when one of the downloaded payloads *wanted* is not the file it should be."""
    for p in wanted:
        ok, why = payloads.verify(payloads.cache_path(p), p)
        if not ok:                      # fetch() gets it again: a wrong file must not look like a present one
            try:
                os.remove(payloads.cache_path(p))
            except OSError:
                pass
            raise error("The voice download is damaged (%s: %s). Download it again." % (p.filename, why))


# -- the app's side -------------------------------------------------------------

class _Worker(WhisperWorker):
    error_type = VoiceError
    name = "voice"


class Speaker:
    """The voice, started at the first line and kept until :meth:`close`."""

    def __init__(self):
        self._lock = threading.Lock()
        self._worker = None
        self._closed = False

    def _start(self):
        check(needed())
        cfg = {"model": payloads.cache_path(payloads.HOST_PAYLOADS["KokoroModel"]),
               "words": payloads.cache_path(payloads.HOST_PAYLOADS["VoiceWords"]),
               "voices": {v[0]: payloads.cache_path(payloads.HOST_PAYLOADS["KokoroVoice-" + v[0]]) for v in VOICES},
               "runtime": unpacked_runtime()}
        return _Worker("pinball_decryptor.core.voice_tts", "--voice-worker", json.dumps(cfg))

    def say(self, text, voice, speed, out):
        """Speak *text* into the WAV *out*: ``{"seconds", "guessed": [words it had to guess]}``."""
        text = (text or "").strip()
        if not text:
            raise VoiceError("Type a line first.")
        if len(text) > MAX_TEXT:
            raise VoiceError("That line is too long. Keep it under %d characters." % MAX_TEXT)
        if voice not in {v[0] for v in VOICES}:
            raise VoiceError("Pick a voice first.")
        speed = min(SPEEDS[1], max(SPEEDS[0], float(speed or 1)))
        with self._lock:
            if self._closed:
                raise VoiceError("The Voice studio was closed.")
            if self._worker is None:
                self._worker = self._start()
            try:
                got = self._worker.request({"text": text, "voice": voice, "speed": speed, "out": out})
            except VoiceError:
                w, self._worker = self._worker, None
                w.close()
                raise
        if "error" in got:
            raise VoiceError(got["error"])
        return got

    def close(self):
        """End the voice's process, now, also in the middle of a line."""
        self._closed = True
        w = self._worker
        if w is not None:
            try:
                w.process.kill()
            except OSError:
                pass
        with self._lock:
            if self._worker is not None:
                self._worker.close()
                self._worker = None


# -- the worker's side ------------------------------------------------------------

def load_words(path, gb):
    """The word lists out of the misaki wheel, as a :class:`voice_text.Lexicon`."""
    from .voice_text import Lexicon
    side = "gb" if gb else "us"
    with zipfile.ZipFile(path) as z:
        gold, silver = (json.load(io.TextIOWrapper(z.open("misaki/data/%s_%s.json" % (side, k)), "utf-8"))
                        for k in ("gold", "silver"))
    return Lexicon(gold, silver, gb)


class _Voice:
    def __init__(self, cfg):
        if cfg.get("runtime"):
            sys.path.append(cfg["runtime"])
        import numpy
        import onnxruntime
        self.np, self.cfg = numpy, cfg
        opts = onnxruntime.SessionOptions()
        opts.intra_op_num_threads = max(1, min(4, (os.cpu_count() or 2) - 1))
        opts.log_severity_level = 3
        self.session = onnxruntime.InferenceSession(cfg["model"], opts, providers=["CPUExecutionProvider"])
        self.words, self.styles = {}, {}

    def speak(self, text, voice, speed):
        """``(int16 samples, guessed words)``."""
        from .voice_text import to_phonemes
        np = self.np
        gb = voice.startswith("b")
        if gb not in self.words:
            self.words[gb] = load_words(self.cfg["words"], gb)
        if voice not in self.styles:
            self.styles[voice] = np.fromfile(self.cfg["voices"][voice], np.float32).reshape(-1, 1, 256)
        pieces, guessed = to_phonemes(text, self.words[gb])
        out = []
        for piece in pieces:
            ids = [VOCAB[c] for c in piece if c in VOCAB][:MAX_IDS - 1]
            if not ids:
                continue
            style = self.styles[voice][len(ids)]
            out.append(self._sound(ids, style, speed))
        if not out:
            return None, guessed
        a = np.concatenate(out)
        top = float(np.abs(a).max())
        if top > 0.98:                  # it now and then speaks past full scale
            a = a * (0.98 / top)
        return (a * 32767).astype("<i2"), guessed

    def _sound(self, ids, style, speed):
        """The model's samples for *ids*, at the nearest speed that gives any (see :data:`NUDGES`)."""
        np = self.np
        for nudge in NUDGES:
            got = self.session.run(None, {"input_ids": np.array([[0, *ids, 0]], np.int64), "style": style,
                                          "speed": np.array([speed * nudge], np.float32)})[0].ravel()
            if np.isfinite(got).all():
                return got
        raise VoiceError(NO_SOUND)


def _write(path, samples):
    with wave.open(path, "wb") as w:
        w.setparams((1, 2, RATE, 0, "NONE", ""))
        w.writeframes(samples.tobytes())


def worker_main(args):
    try:
        voice = _Voice(json.loads(args[0]))
    except ImportError as exc:
        send_reply(fatal="The voice could not start: %s" % exc)
        return 1
    except Exception as exc:                                    # noqa: BLE001
        send_reply(fatal="The voice could not be loaded: %s" % exc)
        return 1
    send_reply(ready=True)
    for line in sys.stdin:
        try:
            ask = json.loads(line)
            samples, guessed = voice.speak(ask["text"], ask["voice"], ask["speed"])
            if samples is None:
                send_reply(error="There is nothing to say in that line. Type some words.")
                continue
            _write(ask["out"], samples)
            send_reply(seconds=len(samples) / float(RATE), guessed=guessed)
        except VoiceError as exc:
            send_reply(error=str(exc))
        except Exception as exc:                                # noqa: BLE001
            send_reply(error="The voice could not say that: %s" % exc)
    return 0


if __name__ == "__main__":
    # python -m pinball_decryptor.core.voice_tts --voice-worker <settings>
    sys.exit(worker_main(sys.argv[2:]))
