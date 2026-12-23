"""PAD-2336 Translated callouts, spoken: Supertonic 3 (Supertone), one voice model for every language offered.

Run by onnxruntime in a process of its own, as the Voice studio's voice is (``core/voice_tts.py``).  About 400 MB, fetched
once.  Its weights are under the OpenRAIL-M licence, whose use restrictions the user takes on with the download.
There is no way in here to give it anybody else's voice: the voices are the ten stock ones, by name.
"""

import json
import os
import re
import sys
import threading
import unicodedata
import wave

from . import payloads, voice_tts
from .transcribe_worker import WhisperWorker, send_reply
from .voice_tts import VoiceError

LICENCE_URL = "https://huggingface.co/Supertone/supertonic-3/blob/main/LICENSE"
MAX_TEXT = 600
SPEEDS = (0.7, 1.6)
STEPS = 8               # rounds of refining; more is slower and sounds the same
_PIECE = 280            # characters it speaks in one go
_PAUSE = 0.25           # seconds between two pieces
_PACE = 1.05            # what the model's makers play it at

#: ``(id, name, what)``
VOICES = tuple(("M%d" % n, "Voice M%d" % n, "man") for n in range(1, 6)) + tuple(
    ("F%d" % n, "Voice F%d" % n, "woman") for n in range(1, 6))
DEFAULT_VOICE = "M1"

_MODELS = ("duration_predictor", "text_encoder", "vector_estimator", "vocoder")
_FILES = _MODELS + ("tts", "unicode_indexer")


def needed():
    out = [payloads.HOST_PAYLOADS["WorldVoice-" + k] for k in _FILES + tuple(v[0] for v in VOICES)]
    rt = voice_tts.runtime_payload()
    return out + ([rt] if rt else [])


def missing():
    return voice_tts.not_there(needed())


def fetch(progress=None, cancelled=None, log=None, opener=None):
    voice_tts.fetch(progress, cancelled, log, opener, todo=missing())


why_not = voice_tts.why_not


class _Worker(WhisperWorker):
    error_type = VoiceError
    name = "voice"


class Speaker(voice_tts.Speaker):
    """The voice, started at the first line and kept until :meth:`close`."""

    def _start(self):
        voice_tts.check(needed())
        cfg = {k: payloads.cache_path(payloads.HOST_PAYLOADS["WorldVoice-" + k]) for k in _FILES}
        cfg["voices"] = {v[0]: payloads.cache_path(payloads.HOST_PAYLOADS["WorldVoice-" + v[0]]) for v in VOICES}
        cfg["runtime"] = voice_tts.unpacked_runtime()
        return _Worker("pinball_decryptor.core.voice_world", "--voice-world-worker", json.dumps(cfg))

    def say(self, text, voice, speed, out, lang="de"):              # noqa: D102 (as the Voice studio's)
        text = " ".join((text or "").split())
        if not re.search(r"\w", text):
            raise VoiceError("There is nothing to say in that line.")
        if len(text) > MAX_TEXT:
            raise VoiceError("That line is too long. Keep it under %d characters." % MAX_TEXT)
        if voice not in {v[0] for v in VOICES}:
            raise VoiceError("Pick a voice first.")
        speed = min(SPEEDS[1], max(SPEEDS[0], float(speed or 1)))
        with self._lock:
            if self._closed:
                raise VoiceError("Speaking was stopped.")
            if self._worker is None:
                self._worker = self._start()
            try:
                got = self._worker.request({"text": text, "voice": voice, "speed": speed, "lang": lang, "out": out})
            except VoiceError:
                w, self._worker = self._worker, None
                w.close()
                raise
        if "error" in got:
            raise VoiceError(got["error"])
        return got


# -- the worker's side ------------------------------------------------------------

def pieces(text, most=_PIECE):
    """*text* in parts of at most *most* characters, cut after a sentence where there is one, else at a space."""
    out, cur = [], ""
    for part in re.findall(r"[^.!?]+[.!?]*\s*", text) or [text]:
        while len(part) > most:
            cut = part.rfind(" ", 1, most)
            cut = cut if cut > 0 else most
            if cur:
                out.append(cur)
                cur = ""
            out.append(part[:cut])
            part = part[cut:]
        if len(cur) + len(part) > most:
            out.append(cur)
            cur = ""
        cur += part
    out.append(cur)
    return [p.strip() for p in out if re.search(r"\w", p)]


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
        self.run = {k: onnxruntime.InferenceSession(cfg[k], opts, providers=["CPUExecutionProvider"]) for k in _MODELS}
        with open(cfg["tts"], encoding="utf-8") as f:
            spec = json.load(f)
        squeeze = spec["ttl"]["chunk_compress_factor"]
        self.rate = spec["ae"]["sample_rate"]
        self.chunk = spec["ae"]["base_chunk_size"] * squeeze
        self.depth = spec["ttl"]["latent_dim"] * squeeze
        with open(cfg["unicode_indexer"], encoding="utf-8") as f:
            self.index = json.load(f)
        self.styles = {}

    def _style(self, voice):
        if voice not in self.styles:
            np = self.np
            with open(self.cfg["voices"][voice], encoding="utf-8") as f:
                j = json.load(f)
            self.styles[voice] = [np.array(j[k]["data"], np.float32).reshape(j[k]["dims"]) for k in ("style_ttl", "style_dp")]
        return self.styles[voice]

    def _ids(self, text, lang):
        text = unicodedata.normalize("NFKD", text)
        if text[-1] not in ".!?":
            text += "."
        known = [self.index[ord(c)] for c in "<%s>%s</%s>" % (lang, text, lang) if ord(c) < len(self.index)]
        return self.np.array([[i for i in known if i >= 0]], self.np.int64)

    def _piece(self, text, voice, speed, lang):
        np, run = self.np, self.run
        ids = self._ids(text, lang)
        mask = np.ones((1, 1, ids.shape[1]), np.float32)
        style, pace = self._style(voice)
        took = float(run["duration_predictor"].run(
            None, {"text_ids": ids, "style_dp": pace, "text_mask": mask})[0].ravel()[0]) / (speed * _PACE)
        emb = run["text_encoder"].run(None, {"text_ids": ids, "style_ttl": style, "text_mask": mask})[0]
        n = max(1, int((took * self.rate + self.chunk - 1) // self.chunk))
        # the same words in the same voice always come out the same
        x = np.random.default_rng(1).standard_normal((1, self.depth, n)).astype(np.float32)
        here = np.ones((1, 1, n), np.float32)
        for i in range(STEPS):
            x = run["vector_estimator"].run(None, {
                "noisy_latent": x, "text_emb": emb, "style_ttl": style, "text_mask": mask, "latent_mask": here,
                "current_step": np.array([i], np.float32), "total_step": np.array([STEPS], np.float32)})[0]
        return run["vocoder"].run(None, {"latent": x})[0].reshape(-1)[:int(took * self.rate)]

    def speak(self, text, voice, speed, lang):
        np = self.np
        out = []
        for part in pieces(text):
            if out:
                out.append(np.zeros(int(_PAUSE * self.rate), np.float32))
            out.append(self._piece(part, voice, speed, lang))
        a = np.nan_to_num(np.concatenate(out))
        top = float(np.abs(a).max())
        if top > 0.98:
            a = a * (0.98 / top)
        return (a * 32767).astype("<i2")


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
            samples = voice.speak(ask["text"], ask["voice"], ask["speed"], ask["lang"])
            with wave.open(ask["out"], "wb") as w:
                w.setparams((1, 2, voice.rate, 0, "NONE", ""))
                w.writeframes(samples.tobytes())
            send_reply(seconds=len(samples) / float(voice.rate))
        except Exception as exc:                                # noqa: BLE001
            send_reply(error="The voice could not say that: %s" % exc)
    return 0


if __name__ == "__main__":
    # python -m pinball_decryptor.core.voice_world --voice-world-worker <settings>
    sys.exit(worker_main(sys.argv[2:]))
