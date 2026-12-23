"""PAD-2336 The translation model: Opus-MT (Helsinki-NLP), run by onnxruntime in a process of its own.

One model a language, about 110 to 140 MB, fetched the first time somebody translates into it.  The word splitter is the
model's own Unigram table read with a few lines of Python: the ``tokenizers`` package cannot read these files.
"""

import json
import math
import os
import re
import sys
import threading
import unicodedata

from . import payloads, voice_tts
from .transcribe_worker import WhisperWorker, WhisperWorkerError, send_reply

BEAM = 4
MOST_IDS = 200          # pieces of a line the model takes
_PARTS = ("encoder", "decoder", "tokenizer")


class TranslateError(WhisperWorkerError):
    pass


def needed(lang):
    """The payloads translating into *lang* needs on this computer."""
    out = [payloads.HOST_PAYLOADS["Translate-%s-%s" % (lang, part)] for part in _PARTS]
    rt = voice_tts.runtime_payload()
    return out + ([rt] if rt else [])


def missing(lang):
    return voice_tts.not_there(needed(lang))


def fetch(lang, progress=None, cancelled=None, log=None, opener=None):
    voice_tts.fetch(progress, cancelled, log, opener, todo=missing(lang))


class _Worker(WhisperWorker):
    error_type = TranslateError
    name = "translation"


class Translator:
    """The model of one language, started at the first line and kept until :meth:`close`."""

    def __init__(self, lang):
        self.lang = lang
        self._lock = threading.Lock()
        self._worker = None
        self._closed = False

    def _start(self):
        voice_tts.check(needed(self.lang), TranslateError)
        cfg = {part: payloads.cache_path(payloads.HOST_PAYLOADS["Translate-%s-%s" % (self.lang, part)])
               for part in _PARTS}
        cfg["runtime"] = voice_tts.unpacked_runtime()
        return _Worker("pinball_decryptor.core.translate_model", "--translate-worker", json.dumps(cfg))

    def __call__(self, text):
        """*text* translated: ``(words, how sure)``, the second the model's own mean log-probability a piece (0 is
        certain, -1 is a guess)."""
        with self._lock:
            if self._closed:
                raise TranslateError("The translation was stopped.")
            if self._worker is None:
                self._worker = self._start()
            try:
                got = self._worker.request({"text": text})
            except TranslateError:
                w, self._worker = self._worker, None
                w.close()
                raise
        if "error" in got:
            raise TranslateError(got["error"])
        return got["text"], got["score"]

    def close(self):
        """End the model's process, now, also in the middle of a line."""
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

class Pieces:
    """The model's Unigram word splitter, out of its ``tokenizer.json``."""

    END, UNKNOWN = 0, 1

    def __init__(self, spec):
        self.words = spec["model"]["vocab"]
        self.pad = next(i for i in range(len(self.words) - 1, -1, -1) if self.words[i][0] == "<pad>")
        self._ids = {}
        for i, (piece, score) in enumerate(self.words):
            if i > self.UNKNOWN and i != self.pad:
                self._ids.setdefault(piece, (i, score))
        self._longest = max(map(len, self._ids))

    def encode(self, text):
        out = []
        for word in unicodedata.normalize("NFKC", text).split():
            word = "\u2581" + word
            n = len(word)
            best = [(0.0, 0, 0)] + [(-math.inf, 0, 0)] * n
            for i in range(n):
                for j in range(i + 1, min(n, i + self._longest) + 1):
                    got = self._ids.get(word[i:j])
                    if got is None:
                        if j > i + 1:
                            continue
                        got = (self.UNKNOWN, -100.0)
                    total = best[i][0] + got[1]
                    if total > best[j][0]:
                        best[j] = (total, i, got[0])
            ids, j = [], n
            while j:
                ids.append(best[j][2])
                j = best[j][1]
            out += ids[::-1]
        return out[:MOST_IDS] + [self.END]

    def decode(self, ids):
        text = "".join(self.words[i][0] for i in ids if i not in (self.END, self.UNKNOWN, self.pad))
        return " ".join(text.replace("\u2581", " ").split())


class _Model:
    def __init__(self, cfg):
        if cfg.get("runtime"):
            sys.path.append(cfg["runtime"])
        import numpy
        import onnxruntime
        self.np = numpy
        with open(cfg["tokenizer"], encoding="utf-8") as f:
            self.pieces = Pieces(json.load(f))
        opts = onnxruntime.SessionOptions()
        opts.intra_op_num_threads = max(1, min(4, (os.cpu_count() or 2) - 1))
        opts.log_severity_level = 3
        self.encoder, self.decoder = (
            onnxruntime.InferenceSession(cfg[part], opts, providers=["CPUExecutionProvider"])
            for part in ("encoder", "decoder"))

    def translate(self, text):
        np, pad, end = self.np, self.pieces.pad, self.pieces.END
        ids = self.pieces.encode(text)
        x = np.array([ids], np.int64)
        mask = np.ones_like(x)
        hidden = self.encoder.run(None, {"input_ids": x, "attention_mask": mask})[0]
        beams, done = [([pad], 0.0)], []
        for _step in range(3 * len(ids) + 10):
            n = len(beams)
            logits = self.decoder.run(["logits"], {
                "input_ids": np.array([b for b, _s in beams], np.int64),
                "encoder_hidden_states": np.repeat(hidden, n, 0),
                "encoder_attention_mask": np.repeat(mask, n, 0)})[0][:, -1].astype(np.float64)
            logits[:, pad] = -1e9
            top = logits.max(1, keepdims=True)
            logp = logits - top - np.log(np.exp(logits - top).sum(1, keepdims=True))
            nxt = []
            for i, (seq, score) in enumerate(beams):
                for t in np.argsort(-logp[i])[:BEAM]:
                    nxt.append((seq + [int(t)], score + float(logp[i, t])))
            nxt.sort(key=lambda b: -b[1])
            beams = []
            for seq, score in nxt[:BEAM]:
                (done if seq[-1] == end else beams).append((seq, score))
            if len(done) >= BEAM or not beams:
                break
        seq, score = max(done or beams, key=lambda b: b[1] / len(b[0]))
        return self.pieces.decode(seq), score / max(1, len(seq) - 1)


def worker_main(args):
    try:
        model = _Model(json.loads(args[0]))
    except ImportError as exc:
        send_reply(fatal="The translation could not start: %s" % exc)
        return 1
    except Exception as exc:                                    # noqa: BLE001
        send_reply(fatal="The translation could not be loaded: %s" % exc)
        return 1
    send_reply(ready=True)
    for line in sys.stdin:
        try:
            text = json.loads(line)["text"]
            if not re.search(r"\w", text):
                send_reply(text=text, score=0.0)
                continue
            words, score = model.translate(text)
            send_reply(text=words, score=score)
        except Exception as exc:                                # noqa: BLE001
            send_reply(error="That line could not be translated: %s" % exc)
    return 0


if __name__ == "__main__":
    # python -m pinball_decryptor.core.translate_model --translate-worker <settings>
    sys.exit(worker_main(sys.argv[2:]))
