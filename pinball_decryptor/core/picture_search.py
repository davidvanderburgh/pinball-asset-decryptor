"""Search pictures and clips by what they show (PAD-2285).

A small local model (SigLIP) turns every picture, and a few frames of every
clip, into 768 numbers, once per extract; they are kept in the project
(:data:`INDEX_NAME`).  A search turns the typed words into 768 numbers the
same way and compares.  Nothing leaves the PC; the model is downloaded the
first time (:func:`ensure`) and runs in the song splitter's onnxruntime
(``core.stem_split``), in a helper process so its memory goes back.

Every maker with an Images or a Video tab gets it: nothing here knows a game.
"""
import collections
import hashlib
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor

from . import payloads, stem_split

#: The index file, at the top of the project folder.
INDEX_NAME = ".picsearch.npz"
FORMAT = 1
DIM = 768
SIZE = 224
_PIXELS = SIZE * SIZE * 3
TOKENS = 64
#: What stands behind a see-through picture, and beside one that is not square.
GREY = 110
MODELS = ("picture-model", "picture-words", "picture-tokenizer")
#: Pictures handed to the helper at a time.
BATCH = 8
#: Files between two saves of an index that is being made.
SAVE_EVERY = 200

# A picture is a hit when the typed words fit it clearly better than everyday
# words do: LINE standard deviations over that picture's own average.  Plain
# scores can't be compared between words, these can.
LINE = 2.5
FLOOR = 0.03
EVERYDAY = (
    "dog|cat|tree|house|person|man|woman|child|car|boat|airplane|building|city"
    "|mountain|ocean|sky|fire|water|food|flower|bird|fish|horse|book|chair"
    "|table|phone|computer|clock|ball|sword|gun|star|moon|sun|heart|arrow"
    "|circle|square|line|number|letter|text|logo|button|icon|map|flag|robot"
    "|monster|animal|face|hand|eye|shoe|hat|road|bridge|train|ship|money|music"
    "|light|smoke|cloud|snow|rain|glass|wood|metal|stone|paper|pattern|shadow"
    "|gradient|blur|background|frame|border|screen|toy|tool|fruit|grass|desert"
    "|forest|room|door|window|bottle|cup|bag|box|wheel|crown|ring|mask"
    "|skeleton|dragon").split("|")

Cancelled = stem_split.Cancelled


class SearchError(RuntimeError):
    """Searching by content cannot go on; the text is for the user."""


def offered(mfr):
    """Whether *mfr* has pictures or clips to search."""
    caps = getattr(mfr, "capabilities", None)
    return bool(getattr(caps, "replace_image", False)
                or getattr(caps, "replace_video", False))


def problem():
    """Why this PC cannot do it, or ""."""
    key = stem_split.platform_key()
    if key is None:
        return "Searching by content does not work on this kind of computer."
    if key.startswith("mac") and stem_split.mac_too_old():
        return "Searching by content needs macOS %d.%d or newer." \
            % stem_split.MAC_MIN
    return ""


# ---------------------------------------------------------------- the download
def download_size(models=MODELS):
    """Bytes the first use would download; 0 once everything is here."""
    key = stem_split.platform_key()
    if key is None:
        return 0
    size = sum(p.size for p in map(payloads.HOST_PAYLOADS.get, models)
               if not stem_split._sized(payloads.cache_path(p), p.size))
    if not stem_split._sized(stem_split.library_path(key),
                             stem_split.LIBRARIES[key][1]):
        size += payloads.HOST_PAYLOADS["onnxruntime-" + key].size
    return size


def ensure(progress=None, cancel=None, log=None, models=MODELS,
           what="picture search"):
    """The files :class:`Helper` needs, exactly the pinned ones, downloading
    what is missing: ``(library, picture model, word model, tokenizer)``."""
    key = stem_split.platform_key()
    if key is None:
        raise SearchError(problem())
    try:
        lib, paths = stem_split.fetch(
            [payloads.HOST_PAYLOADS[k] for k in models], key,
            what, progress, cancel, log)
    except stem_split.SplitError as e:
        raise SearchError(str(e)) from e
    return (lib,) + tuple(paths)


# -------------------------------------------------------- what the model reads
def prepare(im):
    """A PIL picture as the model wants it: uint8 (224, 224, 3), the whole
    picture on a grey square."""
    import numpy as np
    from PIL import Image
    if im.mode != "RGBA":
        im = im.convert("RGBA")
    w, h = im.size
    k = SIZE / max(w, h)
    im = im.resize((max(1, round(w * k)), max(1, round(h * k))),
                   Image.BICUBIC)
    out = Image.new("RGBA", (SIZE, SIZE), (GREY, GREY, GREY, 255))
    out.alpha_composite(im, ((SIZE - im.width) // 2, (SIZE - im.height) // 2))
    return np.asarray(out.convert("RGB"), np.uint8)


def frame_times(seconds):
    """Where to look at a clip: three places, one every 10 s in a long one."""
    if not seconds or seconds <= 0:
        return [0.0]
    n = 3 if seconds <= 30 else min(12, int(seconds // 10))
    if n == 3:
        return [seconds * p for p in (0.2, 0.5, 0.8)]
    return [seconds * (i + 0.5) / n for i in range(n)]


def look(path, kind):
    """The prepared picture, or a clip's frames, of the file *path*; [] when
    it cannot be read."""
    from PIL import Image
    try:
        if kind != "video":
            with Image.open(path) as im:
                return [prepare(im)]
        from .video import extract_frames_png, probe_video_duration
        out = []
        for png in extract_frames_png(
                path, frame_times(probe_video_duration(path)), SIZE, SIZE):
            with Image.open(io.BytesIO(png)) as im:
                out.append(prepare(im))
        return out
    except Exception:                                       # noqa: BLE001
        return []       # a damaged or foreign file: it is only found by name


# ------------------------------------------------------------------- the words
def searchable(query):
    """Whether *query* reads like words, not like part of a file name."""
    q = query.strip()
    if len(q) < 3 or re.search(r"[/\\_]|\.\w", q):
        return False
    if " " not in q and re.search(r"\d", q):
        return False
    return bool(re.search(r"[^\W\d_]{2}", q))


class Tokenizer:
    """SigLIP's own word cutter (a unigram SentencePiece model)."""

    def __init__(self, path):
        with open(path, encoding="utf-8") as f:
            vocab = json.load(f)["model"]["vocab"]
        self.pieces = {t: (i, s) for i, (t, s) in enumerate(vocab)}
        self.lowest = min(s for _t, s in vocab) - 10

    def ids(self, text):
        import string
        import unicodedata
        s = unicodedata.normalize("NFKC", text).lower()
        s = " ".join(s.translate(
            str.maketrans("", "", string.punctuation)).split())
        if not s:
            return [1]
        s = "\u2581" + s.replace(" ", "\u2581")
        n = len(s)
        best = [(0.0, 0, None)] + [(-1e9, 0, None)] * n
        for i in range(n):
            for j in range(i + 1, min(n, i + 24) + 1):
                got = self.pieces.get(s[i:j])
                if got is None and j > i + 1:
                    continue
                score = best[i][0] + (got[1] if got else self.lowest)
                if score > best[j][0]:
                    best[j] = (score, i, got[0] if got else 2)
        out, j = [], n
        while j > 0:
            out.append(best[j][2])
            j = best[j][1]
        ids = []
        for x in reversed(out):
            if not (x == 2 and ids and ids[-1] == 2):
                ids.append(x)
        return ids + [1]

    def row(self, text):
        ids = self.ids(text)[:TOKENS]
        ids[-1] = 1
        return ids + [1] * (TOKENS - len(ids))


def phrase(query):
    return "a picture of " + " ".join(query.lower().split())


def word_vector(helper, key):
    """The numbers of a :func:`phrase`."""
    return helper.words([key])[0]


# ------------------------------------------------------------------- the index
def _key(size, mtime):
    return "%d-%d" % (size, mtime)


def content_hash(path, size):
    """Tells two files apart; three pieces are enough of a big clip."""
    h = hashlib.sha1(b"%d" % size)
    with open(path, "rb") as f:
        if size <= 8 << 20:
            h.update(f.read())
        else:
            for at in (0, size // 2, size - (1 << 20)):
                f.seek(at)
                h.update(f.read(1 << 20))
    return h.hexdigest()


class Index:
    """The numbers of a project's pictures and clips: ``files`` is
    ``{rel_path: (stamp, hash, vectors)}``, vectors float16 (n, 768).

    ``core.sound_search`` keeps its own kind of numbers in one of these."""

    NAME = INDEX_NAME
    DIM = DIM
    MODEL = MODELS[0]
    WHAT = "picture"

    def __init__(self, project):
        self.project = project
        self.path = os.path.join(project, self.NAME)
        self.files = {}
        self.lock = threading.Lock()
        self._flat = None

    @classmethod
    def _model(cls):
        return payloads.HOST_PAYLOADS[cls.MODEL].sha256[:12]

    def load(self):
        """Read the kept index; a damaged or older one starts empty."""
        import numpy as np
        try:
            with np.load(self.path, allow_pickle=False) as z:
                head = json.loads(z["head"].tobytes().decode("utf-8"))
                vecs = z["vecs"]
            if (head["format"], head["model"]) != (FORMAT, self._model()) \
                    or vecs.ndim != 2 or vecs.shape[1] != self.DIM \
                    or vecs.dtype != np.float16:
                return self
            files, at = {}, 0
            for rel, stamp, sha, n in head["files"]:
                files[rel] = (stamp, sha, vecs[at:at + n])
                at += n
            if at == len(vecs):
                self.files = files
        except Exception:                                   # noqa: BLE001
            pass                # zip, json and numpy each fail their own way
        self._flat = None
        return self

    def save(self):
        import numpy as np
        from .audio_slots import replace_with_retry
        with self.lock:
            items = sorted(self.files.items())
        head = json.dumps({
            "format": FORMAT, "model": self._model(),
            "files": [[rel, s, sha, len(v)] for rel, (s, sha, v) in items]})
        vecs = [v for _r, (_s, _h, v) in items if len(v)]
        tmp = self.path + ".tmp"
        try:
            with open(tmp, "wb") as f:
                np.savez(f, head=np.frombuffer(head.encode("utf-8"), np.uint8),
                         vecs=np.concatenate(vecs) if vecs
                         else np.zeros((0, self.DIM), np.float16))
            replace_with_retry(tmp, self.path)
        except OSError as e:
            try:
                os.remove(tmp)
            except OSError:
                pass
            raise SearchError("The %s index could not be saved in the "
                              "project: %s" % (self.WHAT, e)) from e

    def put(self, rel, stamp, sha, vecs):
        with self.lock:
            self.files[rel] = (stamp, sha, vecs)
            self._flat = None

    def _table(self, everyday):
        """All vectors in one table, whose file each is, and how each scores
        on everyday words."""
        import numpy as np
        with self.lock:
            if self._flat is None:
                items = [(r, v) for r, (_s, _h, v) in self.files.items()
                         if len(v)]
                rels = [r for r, _v in items]
                owner = np.repeat(np.arange(len(items)),
                                  [len(v) for _r, v in items])
                vecs = np.concatenate([v for _r, v in items]).astype(
                    np.float32) if items else np.zeros((0, self.DIM), np.float32)
                base = vecs @ everyday.T
                self._flat = (rels, owner, vecs, base.mean(1),
                              np.maximum(base.std(1), 1e-6))
            return self._flat

    def search(self, words, everyday):
        """``{rel_path: how clearly}`` for the files that show *words* (its
        vector); *everyday* is the table of :data:`EVERYDAY` vectors."""
        import numpy as np
        rels, owner, vecs, mean, sd = self._table(everyday)
        if not rels:
            return {}
        score = vecs @ words
        z = (score - mean) / sd
        out = {}
        for i in np.nonzero((z > LINE) & (score > FLOOR))[0]:
            rel = rels[owner[i]]
            out[rel] = max(out.get(rel, 0.0), float(z[i]))
        return out


def update(index, files, embed, progress=None, cancel=None, workers=None,
           read=None, batch=BATCH):
    """Bring *index* up to date with *files*, ``[(rel, path, kind)]``.

    *embed(pictures)* turns uint8 (n, 224, 224, 3) into float32 (n, 768).
    Only files that are new or changed are looked at, and one that is a copy
    of a known file (or was only renamed or touched) is not looked at again.
    *progress(done, total)* counts the files that needed something.  *read*
    is what turns a file into what *embed* takes, :func:`look` unless given.
    Returns how many files the model looked at."""
    import numpy as np
    todo = []
    for rel, path, kind in files:
        try:
            st = os.stat(path)
        except OSError:
            continue
        stamp = _key(st.st_size, st.st_mtime_ns)
        had = index.files.get(rel)
        if had is None or had[0] != stamp:
            todo.append((rel, path, kind, stamp, st.st_size))
    here = {rel for rel, _p, _k in files}
    gone = [rel for rel in index.files if rel not in here
            and not os.path.exists(os.path.join(index.project, rel))]
    known = {sha: v for _s, sha, v in index.files.values() if sha}
    with index.lock:
        for rel in gone:
            del index.files[rel]
        if gone:
            index._flat = None
    if not todo:
        if gone:
            index.save()
        return 0

    def _read(rel, path, kind, stamp, size):
        if cancel and cancel():
            return None
        try:
            sha = content_hash(path, size)
        except OSError:
            return None
        return sha, None if sha in known else (read or look)(path, kind)

    looked = done = unsaved = 0
    waiting = []                    # [(rel, stamp, sha, pictures)]
    empty = np.zeros((0, index.DIM), np.float16)

    def _flush():
        nonlocal looked
        pics = [p for w in waiting for p in w[3]]
        got = [embed(np.stack(pics[i:i + batch]))
               for i in range(0, len(pics), batch)]
        table = np.concatenate(got).astype(np.float16) if got else empty
        at = 0
        for rel, stamp, sha, mine in waiting:
            vecs = table[at:at + len(mine)]
            at += len(mine)
            known[sha] = vecs
            index.put(rel, stamp, sha, vecs)
            looked += bool(mine)
        waiting.clear()

    pool = ThreadPoolExecutor(workers or min(8, os.cpu_count() or 2),
                              thread_name_prefix="pad-picsearch")
    ahead, left = collections.deque(), iter(todo)
    try:
        while True:
            if cancel and cancel():
                raise Cancelled()
            while len(ahead) < 48:
                item = next(left, None)
                if item is None:
                    break
                ahead.append((item, pool.submit(_read, *item)))
            if not ahead:
                break
            (rel, _p, _k, stamp, _n), job = ahead.popleft()
            got = job.result()
            done += 1
            unsaved += 1
            if got is not None:
                sha, pics = got
                if pics is None:
                    index.put(rel, stamp, sha, known[sha])
                else:
                    waiting.append((rel, stamp, sha, pics))
                    if sum(len(w[3]) for w in waiting) >= batch:
                        _flush()
            if unsaved >= SAVE_EVERY:
                _flush()
                index.save()
                unsaved = 0
            if progress:
                progress(done, len(todo))
        _flush()
    finally:
        for _item, job in ahead:
            job.cancel()
        pool.shutdown(wait=True)
        if index.files:
            index.save()
    return looked


# ------------------------------------------------------------------ the helper
def _worker_command():
    cmd, cwd = stem_split._worker_command()
    if cmd[-1] == "--stem-worker":
        return cmd[:-1] + ["--picture-worker"], cwd
    return cmd[:-1] + ["pinball_decryptor.core.picture_search"], cwd


class Helper:
    """The process the model runs in.  Not for two threads at once, but
    :meth:`close` may come from any."""

    DIM = DIM
    WHAT = "picture"

    @staticmethod
    def _command():
        return _worker_command()

    def __init__(self, files):
        flags = 0
        if sys.platform == "win32":
            flags = (subprocess.CREATE_NO_WINDOW
                     | subprocess.BELOW_NORMAL_PRIORITY_CLASS)
        cmd, cwd = self._command()
        self.err = tempfile.TemporaryFile()
        try:
            self.proc = subprocess.Popen(
                cmd + list(files), stdin=subprocess.PIPE,
                stdout=subprocess.PIPE, stderr=self.err, cwd=cwd,
                creationflags=flags)
        except OSError as e:
            self.err.close()
            raise SearchError("The %s search did not start: %s"
                              % (self.WHAT, e)) from e

    def _ask(self, head, data=b""):
        import numpy as np
        try:
            self.proc.stdin.write(json.dumps(head).encode("ascii") + b"\n")
            self.proc.stdin.write(data)
            self.proc.stdin.flush()
            line = self.proc.stdout.readline()
            while line and not line.startswith(b"{"):   # a library said hello
                line = self.proc.stdout.readline()
            reply = json.loads(line) if line else {}
            if "error" in reply:
                raise SearchError(reply["error"])
            want = reply["n"] * self.DIM * 4
            raw = self.proc.stdout.read(want)
            if len(raw) != want:
                raise ValueError("cut short")
        except (OSError, ValueError, KeyError) as e:
            raise SearchError(
                "The %s search stopped before it was done. This PC may "
                "be short of memory.%s" % (self.WHAT, self._said())) from e
        return np.frombuffer(raw, "<f4").reshape(-1, self.DIM)

    def _said(self):
        try:
            self.proc.wait(2)
            self.err.seek(0)
            said = self.err.read().decode("utf-8", "replace").split("\n")
            said = [x.strip() for x in said if x.strip()]
            return " " + said[-1] if said else ""
        except (OSError, ValueError, subprocess.TimeoutExpired):
            return ""

    def pictures(self, pics):
        return self._ask({"pictures": len(pics)}, pics.tobytes())

    def words(self, texts):
        return self._ask({"words": list(texts)})

    def close(self):
        """End the process, whatever it is doing."""
        try:
            self.proc.kill()
        except OSError:
            pass
        self.proc.wait()
        for f in (self.proc.stdin, self.proc.stdout, self.err):
            try:
                f.close()
            except (OSError, ValueError):
                pass


def everyday_vectors(helper):
    """The table of :data:`EVERYDAY` vectors, kept beside the library."""
    stamp = hashlib.sha256("|".join(
        [payloads.HOST_PAYLOADS["picture-words"].sha256, phrase("x")]
        + EVERYDAY).encode()).hexdigest()[:12]
    return kept_table("picture_search-" + stamp, (len(EVERYDAY), DIM),
                      lambda: helper.words([phrase(w) for w in EVERYDAY]))


def kept_table(name, shape, make):
    """The table *make()* gives, made once on this PC."""
    import numpy as np
    path = os.path.join(payloads.cache_root(), name, "everyday.npy")
    try:
        got = np.load(path, allow_pickle=False)
        if got.shape == shape:
            return got
    except (OSError, ValueError, EOFError):
        pass
    got = make()
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        part = "%s.%d.part.npy" % (path, os.getpid())
        np.save(part, got)
        os.replace(part, path)
    except OSError:
        pass                                    # made again next time
    return got


def worker_main(argv):
    """The helper process: ``library picture-model word-model tokenizer``."""
    import numpy as np
    library, vision, text, tokenizer = argv
    get = Once()

    def _numbers(ask, asks):
        if "pictures" in ask:
            n = ask["pictures"]
            raw = asks.read(n * _PIXELS)
            if len(raw) != n * _PIXELS:
                return None
            x = np.frombuffer(raw, np.uint8).reshape(n, SIZE, SIZE, 3)
            x = (x.astype(np.float32) / 127.5 - 1).transpose(0, 3, 1, 2)
            model = get("vision", lambda: stem_split._Ort(library, vision, 1))
            name = b"pixel_values"
        else:
            tok = get("tokenizer", lambda: Tokenizer(tokenizer))
            x = np.array([tok.row(t) for t in ask["words"]], np.int64)
            model = get("text", lambda: stem_split._Ort(
                library, text, stem_split._threads()))
            name = b"input_ids"
        return one_by_one(model, name, [x[i:i + 1] for i in range(len(x))],
                          b"pooler_output", DIM)
    return serve(_numbers)


class Once(dict):
    """What is made the first time it is asked for."""

    def __call__(self, name, make):
        if name not in self:
            self[name] = make()
        return self[name]


def one_by_one(model, name, inputs, output, dim):
    """The model's numbers for each of *inputs*, in one table."""
    import numpy as np
    # each on its own: the small model rounds a batch as a whole, so a
    # picture's numbers would depend on its neighbours.  Several side by side,
    # a thread each, take half the time of one after another on all threads,
    # and give the same numbers (PAD-2334).
    with ThreadPoolExecutor(stem_split._threads()) as pool:
        return np.concatenate(list(pool.map(
            lambda one: model.infer(name, one, output, (1, dim)), inputs)))


def serve(numbers):
    """A helper process: *numbers(ask, stdin)* answers each request with a
    table, or None when the app went away in the middle of one.

    One line of JSON per request, its data after it; answered the same way.
    Ends when the app closes our stdin, or goes away."""
    import numpy as np
    # the answers get a stdout of their own: libraries print
    out = os.fdopen(os.dup(1), "wb")
    os.dup2(2, 1)
    asks = sys.stdin.buffer
    if hasattr(os, "nice"):
        try:
            os.nice(5)
        except OSError:
            pass
    while True:
        line = asks.readline()
        if not line:
            return 0
        ask = json.loads(line)
        try:
            got = numbers(ask, asks)
            if got is None:
                return 0
            got /= np.maximum(np.linalg.norm(got, axis=1, keepdims=True), 1e-9)
            if not np.isfinite(got).all():
                raise RuntimeError("the model gave no usable result")
        except MemoryError:
            reply, got = {"error": "This PC does not have enough free memory "
                                   "to search by content."}, None
        except Exception as e:                              # noqa: BLE001
            reply, got = {"error": "Searching by content failed: %s" % e}, None
        else:
            reply = {"n": len(got)}
        out.write(json.dumps(reply).encode("ascii") + b"\n")
        if got is not None:
            out.write(got.astype("<f4").tobytes())
        out.flush()


if __name__ == "__main__":
    sys.exit(worker_main(sys.argv[1:]))
