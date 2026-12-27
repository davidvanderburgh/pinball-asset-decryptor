"""PAD-2565: when each word of a callout is said, so its caption can come up word by word.

The words are known already (transcribed or typed), only their places in the recording are not. A small speech model
(wav2vec2 base, Apache-2.0) says for every fiftieth of a second how likely each letter is, and :func:`place` finds the
one way through those that spells the words. On 124 words of known timing 98% came within a tenth of a second; asking
Whisper for the times gave 65 to 88%.

It runs on the processor, in helper processes of its own as :mod:`.cutout`'s does. A recording's times are kept by its
md5 and its words (:func:`store_path`), so changed words or a replaced sound are timed again and nothing else is.

Times are whole ms from the start of the recording, one for each space-separated word, never going back. ``[]``: the
words do not fit what is said, or cannot be timed; such a caption shows whole."""

import hashlib
import json
import os
import re
import subprocess
import sys
import threading
import unicodedata

from . import payloads, stem_split

MODEL = "word-times-model"
RATE = 16000
STEP_MS = 20                    # the model's answers are this far apart
LEAN_MS = 46                    # it hears a word this much after it starts (measured)
LONGEST = 60                    # seconds: its memory grows with the square of the length
POOR = -1.3                     # a mean log-probability under this: other words are said (see the tests)
KEPT = 60000                    # recordings remembered
_BLANK = 0
_BETWEEN = 4
#: the model's letters
LETTERS = {c: i for i, c in enumerate("|ETAONIHSRDLUMWCFGYPBVK'XJQZ", 4)}
_SAID = {"&": "and", "+": "plus", "@": "at", "%": "percent", "=": "equals", "#": "number", "$": "dollars"}

Cancelled = stem_split.Cancelled


class WordTimesError(RuntimeError):
    """The words cannot be timed on this computer now; the text is for the user."""


# ------------------------------------------------------------------ the words
def letters(word):
    """*word* as the model's letters: numbers and signs spelled out ("2X" is "TWOX"), accents off, the rest left out."""
    from .voice_text import number_words
    out = []
    for tok in re.findall(r"\d+(?:,\d{3})*|[^\d]", word):
        if tok[0].isdigit():
            n = tok.replace(",", "")
            out.append(number_words(n) if len(n) < 16 else "")
        else:
            out.append(_SAID.get(tok, tok))
    s = unicodedata.normalize("NFKD", "".join(out).replace("\u2019", "'")).upper()
    s = "".join(c for c in s if c in LETTERS and c != "|")
    return s if s.strip("'") else ""


def place(lp, ids):
    """The likeliest way through *lp* (steps x letters, log-probabilities) that spells *ids*: ``([the step each letter
    starts at], mean log-probability a step)``, or ``(None, fit)`` when there are too few steps for them."""
    import numpy as np
    n, steps = len(ids), len(lp)
    ids = np.asarray(ids, int)
    if not n or steps < n + int((ids[1:] == ids[:-1]).sum()):
        return None, float("-inf")
    size = 2 * n + 1                                    # every letter with a blank on either side
    state = np.full(size, _BLANK)
    state[1::2] = ids
    skip = np.zeros(size, bool)                         # letter to letter without a blank: not between two the same
    skip[3::2] = ids[1:] != ids[:-1]
    low = -1e9
    best = np.full(size, low)
    best[0], best[1] = lp[0, _BLANK], lp[0, ids[0]]
    back = np.zeros((steps, size), np.int8)
    for t in range(1, steps):
        ways = np.stack([best, np.r_[low, best[:-1]], np.where(skip, np.r_[low, low, best[:-2]], low)])
        back[t] = ways.argmax(0)
        best = ways[back[t], np.arange(size)] + lp[t, state]
    s = size - 1 if best[-1] >= best[-2] else size - 2
    fit = float(best[s] / steps)
    starts = [0] * n
    for t in range(steps - 1, -1, -1):
        if s % 2:
            starts[s // 2] = t
        s -= int(back[t, s])
    return starts, fit


def _after_pause(quiet, at, until):
    """*at* (ms), or the end of the last pause (80 ms or more) before *until*: the model may hear a word's first letter
    before the pause in front of it."""
    a, run, end = int(at // 10), 0, None
    for j, q in enumerate(quiet[max(0, a):max(0, int(until // 10))]):
        run = run + 1 if q else 0
        if run >= 8:
            end = j + 1
    return at if end is None else (max(0, a) + end) * 10


def times_of(lp, samples, words):
    """``([ms each of words starts at], fit)`` from the model's answers *lp* for *samples* (mono, :data:`RATE`)."""
    import numpy as np
    ids, first = [], []
    for w in words:
        said = letters(w)
        if said and ids:
            ids.append(_BETWEEN)
        first.append(len(ids) if said else None)
        ids += [LETTERS[c] for c in said]
    starts, fit = place(lp, ids)
    if starts is None or fit < POOR:
        return [], fit
    k = RATE // 100
    loud = np.sqrt((samples[:len(samples) // k * k].reshape(-1, k) ** 2).mean(1))
    quiet = loud < loud.max() * 0.03 if len(loud) else loud
    ends = [f for f in first if f is not None] + [len(ids) + 1]
    out, last, n = [], 0, 0
    for f in first:
        if f is None:                                   # nothing to say ("-"): with the word before it
            out.append(None if not out else out[-1])
            continue
        at = max(0, starts[f] * STEP_MS - LEAN_MS)
        n += 1
        if f + 1 < min(len(ids), ends[n] - 1):          # it has a second letter
            at = _after_pause(quiet, at, starts[f + 1] * STEP_MS - LEAN_MS)
        last = max(last, int(at))
        out.append(last)
    lead = next((t for t in out if t is not None), 0)
    return [lead if t is None else t for t in out], fit


# -------------------------------------------------------------- the recording
def read_mono(path):
    """A wav file (whole-number samples of 8 to 32 bits, or float) as mono float32 at :data:`RATE`."""
    import struct
    import numpy as np
    with open(path, "rb") as f:
        raw = f.read()
    if raw[:4] != b"RIFF" or raw[8:12] != b"WAVE":
        raise ValueError("not a wav file")
    at, fmt, data = 12, None, None
    while at + 8 <= len(raw) and data is None:
        name, size = raw[at:at + 4], struct.unpack("<I", raw[at + 4:at + 8])[0]
        body = raw[at + 8:at + 8 + size]
        if name == b"fmt ":
            fmt = struct.unpack("<HHIIHH", body[:16])
            if fmt[0] == 0xFFFE and len(body) >= 26:
                fmt = struct.unpack("<H", body[24:26]) + fmt[1:]
        elif name == b"data":
            data = body
        at += 8 + size + (size & 1)
    if not fmt or data is None or not fmt[1] or not fmt[2]:
        raise ValueError("not a wav file")
    kind, ch, rate, bits = fmt[0], fmt[1], fmt[2], fmt[5]
    wide = bits // 8
    if kind not in (1, 3) or wide not in ((1, 2, 3, 4) if kind == 1 else (4, 8)):
        raise ValueError("a kind of wav file that cannot be read")
    data = data[:len(data) // (wide * ch) * (wide * ch)]
    if kind == 3:
        a = np.frombuffer(data, "<f%d" % wide).astype(np.float32)
    elif wide == 1:
        a = (np.frombuffer(data, np.uint8).astype(np.float32) - 128) / 128
    elif wide == 3:
        b = np.frombuffer(data, np.uint8).reshape(-1, 3)
        a = (b[:, 1].astype(np.float32) + b[:, 2].astype(np.int8).astype(np.float32) * 256) / 32768
    else:
        a = np.frombuffer(data, "<i%d" % wide).astype(np.float32) / (1 << (bits - 1))
    a = a.reshape(-1, ch).mean(1)
    n = int(len(a) * RATE / rate)
    return np.interp(np.arange(n) * rate / RATE, np.arange(len(a)), a).astype(np.float32) if n else a[:0]


def _steps(samples):
    """How many answers the model gives for so many samples (its seven layers' widths and strides)."""
    for wide, stride in ((10, 5), (3, 2), (3, 2), (3, 2), (3, 2), (2, 2), (2, 2)):
        samples = (samples - wide) // stride + 1
    return samples


def listen(model, path, words):
    """The times of *words* in the recording *path*."""
    import numpy as np
    a = read_mono(path)
    steps = _steps(len(a))
    if steps < 1 or len(a) > LONGEST * RATE or not np.isfinite(a).all() or not a.any():
        return []
    x = (a - a.mean()) / np.sqrt(a.var() + 1e-7)
    got = model.infer(b"input_values", x[None].astype(np.float32), b"logits", (1, steps, 32))[0]
    got = got - got.max(1, keepdims=True)
    return times_of(got - np.log(np.exp(got).sum(1, keepdims=True)), a, words)[0]


# ---------------------------------------------------------------- the download
def problem():
    """Why this computer cannot do it, or ``""``."""
    key = stem_split.platform_key()
    if key is None:
        return "Timing the words does not work on this kind of computer."
    if key.startswith("mac") and stem_split.mac_too_old():
        return "Timing the words needs macOS %d.%d or newer." % stem_split.MAC_MIN
    return ""


def download_size():
    """Bytes the first use would download; 0 once everything is here."""
    key = stem_split.platform_key()
    if key is None:
        return 0
    model = payloads.HOST_PAYLOADS[MODEL]
    size = 0 if stem_split._sized(payloads.cache_path(model), model.size) else model.size
    if not stem_split._sized(stem_split.library_path(key), stem_split.LIBRARIES[key][1]):
        size += payloads.HOST_PAYLOADS["onnxruntime-" + key].size
    return size


def ensure(progress=None, cancel=None, log=None):
    """``(library, model)``, exactly the pinned files, downloading what is missing."""
    why = problem()
    if why:
        raise WordTimesError(why)
    try:
        lib, models = stem_split.fetch([payloads.HOST_PAYLOADS[MODEL]], stem_split.platform_key(), "word timer",
                                       progress, cancel, log)
    except stem_split.Cancelled as e:
        raise Cancelled() from e
    except stem_split.SplitError as e:
        raise WordTimesError(str(e)) from e
    return lib, models[0]


# ------------------------------------------------------------------ what is kept
_lock = threading.Lock()
_store = {"path": None, "stamp": None, "times": {}}
_md5s = {}                      # path: (size, time, md5), so a file is read once


def store_path():
    return os.path.join(payloads.cache_root(), "word_times.json")


def _load():
    """The kept times (hold :data:`_lock`): read again when another PAD window wrote them."""
    path = store_path()
    try:
        st = os.stat(path)
        stamp = (st.st_size, st.st_mtime_ns)
    except OSError:
        stamp = None
    if _store["path"] != path or _store["stamp"] != stamp:
        times = {}
        try:
            with open(path, encoding="utf-8") as f:
                raw = json.load(f)
            if raw.get("v") == 1 and isinstance(raw.get("times"), dict):
                times = {k: v for k, v in raw["times"].items() if isinstance(v, list)}
        except (OSError, ValueError, AttributeError):
            pass
        _store.update(path=path, stamp=stamp, times=times)
    return _store["times"]


def _keep(new):
    with _lock:
        times = dict(_load())
        for k, v in new.items():
            times.pop(k, None)
            times[k] = v
        times = dict(list(times.items())[-KEPT:])
        path = store_path()
        part = "%s.%d.part" % (path, os.getpid())
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(part, "w", encoding="utf-8") as f:
                json.dump({"v": 1, "times": times}, f, separators=(",", ":"))
            os.replace(part, path)
            st = os.stat(path)
            stamp = (st.st_size, st.st_mtime_ns)
        except OSError:                                 # not kept: timed again next time
            return
        _store.update(path=path, stamp=stamp, times=times)


def _key(path, words):
    from .name_memory import file_md5
    try:
        st = os.stat(path)
    except OSError:
        return None
    was = _md5s.get(path)
    if not was or was[:2] != (st.st_size, st.st_mtime_ns):
        was = _md5s[path] = (st.st_size, st.st_mtime_ns, file_md5(path))
    return was[2] and "%s-%s" % (was[2], hashlib.md5(" ".join(words).encode("utf-8")).hexdigest()[:12])


def known(path, text):
    """The kept times of the words *text* in the recording *path*, or None when it was not timed yet."""
    words = text.split()
    key = _key(path, words)
    with _lock:
        got = _load().get(key) if key else None
    return got if got is None or len(got) in (0, len(words)) else None


# ------------------------------------------------------------------ the helpers
def _worker_command():
    cmd, cwd = stem_split._worker_command()
    if cmd[-1] == "--stem-worker":
        return cmd[:-1] + ["--word-times-worker"], cwd
    return cmd[:-1] + ["pinball_decryptor.core.word_times"], cwd


class Helper:
    """A process the model runs in. Not for two threads at once, but :meth:`stop` may come from any."""

    def __init__(self, files, threads=2):
        flags = 0
        if sys.platform == "win32":
            flags = subprocess.CREATE_NO_WINDOW | subprocess.BELOW_NORMAL_PRIORITY_CLASS
        cmd, cwd = _worker_command()
        self.stopped = False
        try:
            self.proc = subprocess.Popen(cmd + list(files) + [str(threads)], stdin=subprocess.PIPE,
                                         stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, cwd=cwd,
                                         creationflags=flags)
        except OSError as e:
            raise WordTimesError("The word timer did not start: %s" % e) from e

    def times(self, path, words):
        """The times of *words*; ``[]`` for a recording that cannot be timed."""
        try:
            self.proc.stdin.write(json.dumps({"path": path, "words": words}).encode("ascii") + b"\n")
            self.proc.stdin.flush()
            line = self.proc.stdout.readline()
            while line and not line.startswith(b"{"):       # a library said hello
                line = self.proc.stdout.readline()
            reply = json.loads(line) if line else {}
            if "error" in reply:
                raise WordTimesError(reply["error"])
            return [int(t) for t in reply["times"]]
        except (OSError, ValueError, KeyError) as e:
            if self.stopped:
                raise Cancelled() from e
            raise WordTimesError("The word timer stopped before it was done.") from e

    def stop(self):
        self.stopped = True
        try:
            self.proc.kill()
        except OSError:
            pass

    def close(self):
        self.stop()
        self.proc.wait()
        for f in (self.proc.stdin, self.proc.stdout):
            try:
                f.close()
            except (OSError, ValueError):
                pass


def worker_main(argv):
    """The helper process: ``library model threads``. A line of JSON for each recording, answered with one; ends when
    the app closes our stdin, or goes away."""
    out = os.fdopen(os.dup(1), "wb")            # the answers get a stdout of their own: libraries print
    os.dup2(2, 1)
    library, path, threads = argv
    if hasattr(os, "nice"):
        try:
            os.nice(5)
        except OSError:
            pass
    model = None
    for line in iter(sys.stdin.buffer.readline, b""):
        ask = json.loads(line)
        try:
            if model is None:
                model = stem_split._Ort(library, path, int(threads))
        except Exception as e:                              # noqa: BLE001 - every recording would fail the same way
            reply = {"error": "The word timer could not start: %s" % e}
        else:
            try:
                reply = {"times": listen(model, ask["path"], ask["words"])}
            except Exception:                               # noqa: BLE001 - this recording only: its caption shows whole
                reply = {"times": []}
        out.write(json.dumps(reply).encode("ascii") + b"\n")
        out.flush()
    return 0


def workers():
    """How many helpers time a whole game: two threads each, and half the computer left to its user."""
    return max(1, min(4, (os.cpu_count() or 2) // 4))


def time_all(items, progress=None, cancel=None, log=None, files=None):
    """The times of every ``(wav path, text)`` of *items*, in order, timing the ones that are not kept yet.
    ``progress(done, total)`` counts those. :class:`Cancelled` when *cancel* says so, :class:`WordTimesError` when this
    computer cannot do it; what was timed by then is kept either way."""
    items = [(p, " ".join(t.split())) for p, t in items]
    todo = [it for it in dict.fromkeys(items) if known(*it) is None and os.path.isfile(it[0])]
    if todo:
        files = files or ensure(cancel=cancel, log=log)
        _run(todo, files, progress, cancel)
    return [known(*it) or [] for it in items]


def _run(todo, files, progress, cancel):
    over, state = threading.Event(), {"next": 0, "done": 0, "error": None}
    helpers, new, turn = [], {}, threading.Lock()
    # the longest last would leave one helper working alone; the bigger file is the longer one
    todo = sorted(todo, key=lambda it: -os.path.getsize(it[0]) if os.path.isfile(it[0]) else 0)

    def _work(helper):
        try:
            while not over.is_set():
                with turn:
                    if state["next"] >= len(todo):
                        return
                    path, text = todo[state["next"]]
                    state["next"] += 1
                words = text.split()
                key, got = _key(path, words), helper.times(path, words)
                with turn:
                    state["done"] += 1
                    if key:
                        new[key] = got
        except Exception as e:                              # noqa: BLE001 - said by the caller's thread
            if not over.is_set():
                state["error"] = e
                over.set()

    threads = []
    try:
        for _ in range(min(workers(), len(todo))):
            helpers.append(Helper(files))
            threads.append(threading.Thread(target=_work, args=(helpers[-1],), daemon=True, name="pad-word-times"))
            threads[-1].start()
        while any(t.is_alive() for t in threads):
            if cancel is not None and cancel():
                raise Cancelled()
            if progress:
                progress(state["done"], len(todo))
            if len(new) >= 200:                             # a long job closed half-way starts from here
                with turn:
                    batch, new = new, {}
                _keep(batch)
            next((t for t in threads if t.is_alive()), threads[0]).join(0.1)
        if state["error"]:
            raise state["error"]
        if progress:
            progress(len(todo), len(todo))
    finally:
        over.set()
        for h in helpers:
            h.close()
        for t in threads:
            t.join(5)
        if new:
            _keep(new)


class Ahead:
    """The words of the callouts a page shows, timed by one helper kept running: :meth:`ask` waits for the one being
    played, :meth:`later` queues the ones in sight. It never downloads; :meth:`close` ends the helper."""

    def __init__(self, make=None):
        self._make = make or (lambda: Helper(ensure()))
        self._turn, self._more = threading.Lock(), threading.Condition()
        self._helper, self._queue, self._thread, self._closed = None, [], None, False
        self._asked = 0                                 # callers waiting: the queue lets them go first

    def ask(self, path, text):
        """The times of *text* in *path*: a list, ``[]`` when it can only show whole."""
        got = known(path, text)
        if got is not None:
            return got
        with self._more:
            self._asked += 1
        try:
            return self._ask(path, text)
        finally:
            with self._more:
                self._asked -= 1
                self._more.notify_all()

    def _ask(self, path, text):
        with self._turn:
            got = known(path, text)
            if got is not None or self._closed:
                return got or []
            words = text.split()
            key = _key(path, words)
            if not key or download_size():
                return []
            try:
                if self._helper is None:
                    self._helper = self._make()
                got = self._helper.times(path, words)
            except (WordTimesError, Cancelled):
                if self._helper is not None:            # the next one gets a new helper
                    self._helper.close()
                    self._helper = None
                return []
            _keep({key: got})
            return got

    def later(self, items):
        """Time the ``(path, text)`` of *items* in the background, in place of the ones asked for before."""
        with self._more:
            self._queue = list(items)
            if self._thread is None and self._queue and not self._closed:
                self._thread = threading.Thread(target=self._work, daemon=True, name="pad-word-times-ahead")
                self._thread.start()

    def _work(self):
        while True:
            with self._more:
                while self._asked and not self._closed:
                    self._more.wait(0.5)
                if self._closed or not self._queue:
                    self._thread = None
                    return
                item = self._queue.pop(0)
            if known(*item) is None:
                self._ask(*item)

    def close(self):
        with self._more:
            self._closed, self._queue = True, []
        helper = self._helper
        if helper is not None:
            helper.stop()                               # an answer being waited for ends now
        with self._turn:
            if self._helper is not None:
                self._helper.close()
                self._helper = None


if __name__ == "__main__":
    sys.exit(worker_main(sys.argv[1:]))
