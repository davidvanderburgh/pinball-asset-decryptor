"""PAD-2336 The translation model: Opus-MT (Helsinki-NLP), run by onnxruntime in a process of its own.

One model a language, about 110 to 140 MB, fetched the first time somebody translates into it.  The word splitter is the
model's own Unigram table read with a few lines of Python: the ``tokenizers`` package cannot read these files.
"""

import json
import math
import re
import sys
import unicodedata

from . import many_lines, payloads, voice_tts
from .transcribe_worker import WhisperWorkerError, send_reply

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


class _Worker(many_lines.LinesWorker):
    error_type = TranslateError
    name = "translation"


class Translator:
    """The model of one language, started at the first line and kept until :meth:`close`.  Several threads may ask it at once."""

    def __init__(self, lang):
        self.lang = lang
        self._lines = many_lines.Lines(self._start, TranslateError, "The translation was stopped.")

    def _start(self):
        voice_tts.check(needed(self.lang), TranslateError)
        cfg = {part: payloads.cache_path(payloads.HOST_PAYLOADS["Translate-%s-%s" % (self.lang, part)])
               for part in _PARTS}
        cfg["runtime"] = voice_tts.unpacked_runtime()
        return _Worker("pinball_decryptor.core.translate_model", "--translate-worker", json.dumps(cfg))

    def __call__(self, text):
        """*text* translated: ``(words, how sure)``, the second the model's own mean log-probability a piece (0 is
        certain, -1 is a guess)."""
        got = self._lines.ask({"text": text})
        if "error" in got:
            raise TranslateError(got["error"])
        return got["text"], got["score"]

    def close(self):
        """End the model's process, now, also in the middle of a line."""
        self._lines.close()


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


def _best(np, row):
    """``argsort(-row)[:BEAM]`` without sorting the whole vocabulary."""
    top = np.argpartition(-row, BEAM)[:BEAM + 1]
    top = top[np.argsort(-row[top])]
    if (np.diff(row[top]) == 0).any():                          # which of two equals comes first is the full sort's say
        top = np.argsort(-row)
    return top[:BEAM]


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
        opts.intra_op_num_threads = many_lines.lanes()[1]
        opts.log_severity_level = 3
        if tuple(int(n) for n in onnxruntime.__version__.split(".")[:2]) < (1, 26):
            # These unpack the 30 MB word table to 120 MB again at every step of every line, and lines side by side then
            # wait for the memory.  This has it done once, at loading.  1.26 works on the packed table.
            opts.add_session_config_entry("session.disable_quant_qdq", "1")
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
                for t in _best(np, logp[i]):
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

    def answer(ask):
        text = ask["text"]
        if not re.search(r"\w", text):
            return {"text": text, "score": 0.0}
        words, score = model.translate(text)
        return {"text": words, "score": score}
    many_lines.answer_lines(answer, "That line could not be translated: %s")
    return 0


if __name__ == "__main__":
    # python -m pinball_decryptor.core.translate_model --translate-worker <settings>
    sys.exit(worker_main(sys.argv[2:]))
