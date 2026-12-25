"""Paint a described picture on this PC, at a slot's size (PAD-2463).

The model is LCM Dreamshaper v7 (MIT), run by the processor through the same
onnxruntime library :mod:`core.stem_split` uses.  The files are fetched once,
on first use; after that nothing goes over the network, and the description
never does.

The model runs in a process of its own: it takes 5 GB or more, a stop has to
work in the middle of a step, and ending a process gives all of it back."""

import collections
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unicodedata

from . import payloads, stem_split
from .checksums import MADE_PICTURES_DIR

COUNT = 4               # pictures per go
STEPS = 4
GUIDANCE = 8.0
SCALE = 0.18215         # of the model's own picture space
AREA = 512 * 512        # what the model was taught on
WORDS = 77
START, END = 49406, 49407
#: Decoding a picture takes about as long as this many steps.
DECODE = 2

#: Bytes.  Below LEAST the PC cannot hold the model; with ROOMY free it keeps
#: its working memory between steps, which is nearly twice as fast.
LEAST = 7.5e9
ROOMY = 11e9

MODELS = ("picture-maker-words", "picture-maker-painter",
          "picture-maker-painter-data", "picture-maker-decoder",
          "picture-maker-merges", "picture-maker-vocab")


class MakeError(RuntimeError):
    """Said to the user as it is."""


class Cancelled(Exception):
    pass


Files = collections.namedtuple(
    "Files", "library words painter decoder merges vocab")


def offered(mfr):
    """Whether *mfr* has pictures to replace."""
    return bool(getattr(getattr(mfr, "capabilities", None),
                        "replace_image", False))


def _memory():
    """``(all, free)`` memory of this PC in bytes, None where it won't say."""
    from .transcribe import _available_ram_gb
    free = _available_ram_gb()
    free = free * 1024 ** 3 if free else None
    if sys.platform != "win32":
        try:
            return os.sysconf("SC_PHYS_PAGES") * os.sysconf("SC_PAGE_SIZE"), \
                free
        except (AttributeError, ValueError, OSError):
            return None, free
    import ctypes
    kb = ctypes.c_ulonglong()
    try:
        if ctypes.windll.kernel32.GetPhysicallyInstalledSystemMemory(
                ctypes.byref(kb)):
            return kb.value * 1024, free
    except (AttributeError, OSError):
        pass
    return None, free


def problem():
    """Why this PC cannot do it, or ""."""
    key = stem_split.platform_key()
    if key is None:
        return "Making pictures does not work on this kind of computer."
    if key.startswith("mac") and stem_split.mac_too_old():
        return "Making pictures needs macOS %d.%d or newer." \
            % stem_split.MAC_MIN
    total = _memory()[0]
    if total and total < LEAST:
        return "Making pictures needs a computer with 8 GB of memory or " \
               "more. This one has %.0f GB." % (total / 1024 ** 3)
    return ""


# ------------------------------------------------------------- the description
#: Whole words, and beginnings of words, that ask for a sexual picture.
_SEXUAL = re.compile(
    r"\b(?:sex|sexy|nude|nudes|nudity|naked|nsfw|xxx|topless|"
    r"undressed|unclothed|boob\w*|tits|titties|breasts?|nipples?|genital\w*|"
    r"penis\w*|vagina\w*|vulva\w*|cock|pussy|orgasm\w*|orgy|orgies|"
    r"blowjobs?|handjobs?|cum|cumshots?|dildos?|bdsm|milfs?|camel ?toe|"
    r"strip ?tease|"
    r"sexual\w*|porn\w*|erotic\w*|hentai\w*|masturbat\w*|fetish\w*|"
    r"nackt\w*|sexuell\w*|desnud\w*|nues?|sexuel\w*|erotisch\w*)\b")


def refusal(description):
    """Why *description* is not painted, or ""."""
    s = unicodedata.normalize("NFKD", description).casefold()
    s = "".join(c for c in s if not unicodedata.combining(c))
    if _SEXUAL.search(s.replace("_", " ")):
        return "Sexual pictures are not made here. Describe something else."
    return ""


class Tokenizer:
    """The model's own word cutter: CLIP's byte pairs."""

    def __init__(self, merges, vocab):
        with open(vocab, encoding="utf-8") as f:
            self.numbers = json.load(f)
        with open(merges, encoding="utf-8") as f:
            lines = f.read().split("\n")[1:49152 - 256 - 2 + 1]
        self.rank = {tuple(x.split()): i for i, x in enumerate(lines)}
        # every byte as a letter that can be seen
        seen = list(range(33, 127)) + list(range(161, 173)) \
            + list(range(174, 256))
        self.letters = {b: chr(b) for b in seen}
        for b in range(256):
            if b not in self.letters:
                self.letters[b] = chr(256 + len(self.letters) - len(seen))

    @staticmethod
    def cut(text):
        """The words, single digits and runs of signs of *text*."""
        s = " ".join(unicodedata.normalize("NFC", text).split()).lower()
        out, i = [], 0

        def kind(c):
            k = unicodedata.category(c)[0]
            return k if k in "LN" else " " if c.isspace() else "."
        while i < len(s):
            tail = next((t for t in ("'s", "'t", "'re", "'ve", "'m", "'ll",
                                     "'d") if s.startswith(t, i)), None)
            k = kind(s[i])
            j = i + (len(tail) if tail else 1)
            if not tail and k in "L.":
                while j < len(s) and kind(s[j]) == k:
                    j += 1
            if k != " ":
                out.append(s[i:j])
            i = j
        return out

    def _pairs(self, word):
        bits = [self.letters[b] for b in word.encode("utf-8")]
        bits[-1] += "</w>"
        while len(bits) > 1:
            at = min(zip(bits, bits[1:]),
                     key=lambda p: self.rank.get(p, 1 << 30))
            if at not in self.rank:
                break
            out, i = [], 0
            while i < len(bits):
                if tuple(bits[i:i + 2]) == at:
                    out.append(bits[i] + bits[i + 1])
                    i += 2
                else:
                    out.append(bits[i])
                    i += 1
            bits = out
        return bits

    def ids(self, text):
        return [self.numbers.get(b, END) for w in self.cut(text)
                for b in self._pairs(w)]

    def row(self, text):
        ids = [START] + self.ids(text)[:WORDS - 2]
        return ids + [END] * (WORDS - len(ids))


# -------------------------------------------------------------------- the size
def plan_size(w, h):
    """What to paint for a *w* x *h* slot: about :data:`AREA`, in 64s, as near
    the slot's shape as the model can."""
    shape = max(1, w) / max(1, h)
    best = None
    for pw in range(256, 1025, 64):
        for ph in range(256, 1025, 64):
            size = pw * ph / AREA
            if not 0.7 <= size <= 1.35:
                continue
            cut = 1 - min(pw / ph / shape, shape * ph / pw)
            score = (cut + 0.15 * abs(size - 1), pw, ph)
            if best is None or score < best:
                best = score
    return best[1], best[2]


def fit(picture, w, h, outline=None):
    """A painted PIL picture cut from its middle to the slot's shape, at the
    slot's exact size; with *outline* (the original picture) see-through
    where that is."""
    from PIL import Image
    pw, ph = picture.size
    if pw * h > ph * w:
        cw, ch = max(1, round(ph * w / h)), ph
    else:
        cw, ch = pw, max(1, round(pw * h / w))
    x, y = (pw - cw) // 2, (ph - ch) // 2
    out = picture.convert("RGB").resize(
        (w, h), Image.LANCZOS, box=(x, y, x + cw, y + ch))
    if outline is not None:
        a = outline.convert("RGBA").getchannel("A")
        if a.size != (w, h):
            a = a.resize((w, h), Image.LANCZOS)
        out.putalpha(a)
    return out


def see_through(path):
    """Whether the picture *path* has see-through parts."""
    from .image import open_picture
    try:
        with open_picture(path) as im:
            if im.mode not in ("RGBA", "LA", "PA") \
                    and "transparency" not in im.info:
                return False
            return im.convert("RGBA").getchannel("A").getextrema()[0] < 250
    except Exception:                                       # noqa: BLE001
        return False


# ---------------------------------------------------------------- the download
def _rows():
    return [payloads.HOST_PAYLOADS[k] for k in MODELS]


def download_size():
    """Bytes still to download; 0 once everything is here."""
    key = stem_split.platform_key()
    if key is None:
        return 0
    size = sum(p.size - payloads.part_size(p) for p in _rows()
               if not stem_split._sized(payloads.cache_path(p), p.size))
    if not stem_split._sized(stem_split.library_path(key),
                             stem_split.LIBRARIES[key][1]):
        size += payloads.HOST_PAYLOADS["onnxruntime-" + key].size
    return size


def _folder():
    return os.path.join(payloads.cache_root(), "picture_maker-"
                        + payloads.HOST_PAYLOADS[MODELS[2]].sha256[:12])


def _stamp(path):
    st = os.stat(path)
    return [st.st_size, st.st_mtime_ns]


def _checked():
    """The files that passed the full check before: ``{name: stamp}``.
    Reading 4 GB again at every go would take longer than a picture."""
    try:
        with open(os.path.join(_folder(), "checked.json"),
                  encoding="utf-8") as f:
            got = json.load(f)
        return got if isinstance(got, dict) else {}
    except (OSError, ValueError):
        return {}


def _good(p, checked):
    path = payloads.cache_path(p)
    try:
        return checked.get(os.path.basename(path)) == _stamp(path)
    except OSError:
        return False


def _beside(src, name):
    """*src* under the name the model file asks for, in our own folder."""
    dst = os.path.join(_folder(), name)
    try:
        if os.path.samefile(src, dst):
            return dst
    except OSError:
        pass
    try:
        if _stamp(src) == _stamp(dst):          # a copy, made below
            return dst
    except OSError:
        pass
    part = "%s.%d.part" % (dst, os.getpid())
    try:
        os.link(src, part)
    except OSError:
        shutil.copy2(src, part)
    os.replace(part, dst)
    return dst


def ensure(progress=None, cancel=None, log=None):
    """The :data:`Files`, exactly the pinned ones, downloading what is
    missing.  *progress* gets ``(done, total)`` bytes."""
    key = stem_split.platform_key()
    if key is None:
        raise MakeError(problem())
    rows, checked = _rows(), _checked()
    todo = [p for p in rows if not _good(p, checked)]
    need = download_size()
    root = payloads.cache_root()
    os.makedirs(_folder(), exist_ok=True)
    free = shutil.disk_usage(root).free
    if need and free < need + 5e8:
        raise MakeError(
            "The picture maker needs %.1f GB of free space for its download, "
            "and the drive with %s has %.1f GB free."
            % ((need + 5e8) / 1e9, root, free / 1e9))
    # what a stopped download left counts as arrived already
    held = sum(payloads.part_size(p) for p in todo
               if not os.path.exists(payloads.cache_path(p)))

    def _step(done, total):
        if progress and total > held:
            progress(max(0, done - held), total - held)
    try:
        lib, _paths = stem_split.fetch(todo, key, "picture maker",
                                       _step, cancel, log)
        paths = [payloads.cache_path(p) for p in rows]
        if todo:
            now = {os.path.basename(p): _stamp(p) for p in paths}
            name = os.path.join(_folder(), "checked.json")
            part = "%s.%d.part" % (name, os.getpid())
            with open(part, "w", encoding="utf-8") as f:
                json.dump(now, f)
            os.replace(part, name)
        words, painter, data, decoder, merges, vocab = paths
        painter = _beside(painter, "model.onnx")
        _beside(data, "model.onnx_data")        # the name painter looks for
    except stem_split.Cancelled:
        raise Cancelled() from None
    except stem_split.SplitError as e:
        raise MakeError(str(e)) from e
    except OSError as e:
        raise MakeError("The picture maker could not be saved: %s" % e) from e
    return Files(lib, words, painter, decoder, merges, vocab)


# ----------------------------------------------------------------- the painting
def schedule(steps=STEPS):
    """``(alphas, times)``: how much picture is left in the noise at each of
    the 1000 times the model knows, and the ones to stop at."""
    import numpy as np
    betas = np.linspace(.00085 ** .5, .012 ** .5, 1000) ** 2
    times = (np.arange(1, 51) * 20 - 1)[::-(50 // steps)][:steps]
    return np.cumprod(1 - betas), [int(t) for t in times]


def guidance_row(scale=GUIDANCE):
    import numpy as np
    e = np.exp(np.arange(128) * -(np.log(10000) / 127)) * scale * 1000
    return np.concatenate([np.sin(e), np.cos(e)])[None].astype(np.float32)


def paint(guess, w, h, seed, step=None):
    """One picture in the model's own space, float32 (1, 4, h/8, w/8).
    *guess* is ``f(noisy, time) -> noise``, *step* is called after each."""
    import numpy as np
    left, times = schedule()
    rng = np.random.default_rng(seed)
    x = rng.standard_normal((1, 4, h // 8, w // 8)).astype(np.float32)
    clean = x
    for n, t in enumerate(times):
        noise = guess(x, t)
        s = t / .1
        skip, out = .25 / (s * s + .25), s / np.sqrt(s * s + .25)
        clean = skip * x + out * (x - np.sqrt(1 - left[t]) * noise) \
            / np.sqrt(left[t])
        if n + 1 < len(times):
            a = left[times[n + 1]]
            x = (np.sqrt(a) * clean + np.sqrt(1 - a)
                 * rng.standard_normal(x.shape)).astype(np.float32)
        if step:
            step()
    return clean.astype(np.float32)


class _Model(stem_split._Ort):
    def __init__(self, library, model, roomy):
        self.arena = roomy
        super().__init__(library, model, stem_split._threads())

    def _prepare(self, options):
        import ctypes as C
        if not self.arena:
            self._call("no_pattern", (C.c_void_p,), options)


def run_job(job, say):
    """Paint what *job* asks for, telling *say* about every step and file."""
    import numpy as np
    from PIL import Image
    f = Files(*job["files"])
    w, h = job["paint"]
    row = Tokenizer(f.merges, f.vocab).row(job["description"])
    model = _Model(f.library, f.words, False)
    words = model.infer(b"input_ids", np.array([row], np.int32),
                        b"last_hidden_state", (1, WORDS, 768))
    model.close()
    strong = guidance_row()
    painter = _Model(f.library, f.painter, job["roomy"])
    decoder = _Model(f.library, f.decoder, job["roomy"])
    say({"at": 0})
    at = 0

    def guess(x, t):
        return painter.run(
            [(b"sample", x), (b"timestep", np.array([t], np.int64)),
             (b"encoder_hidden_states", words), (b"timestep_cond", strong)],
            [(b"out_sample", x.shape)])[0]

    def step():
        nonlocal at
        at += 1
        say({"at": at})
    for n in range(job["count"]):
        x = paint(guess, w, h, job["seed"] + n, step)
        im = decoder.infer(b"latent_sample", x / np.float32(SCALE), b"sample",
                           (1, 3, h, w))[0]
        im = (im.transpose(1, 2, 0) / 2 + .5).clip(0, 1) * 255
        path = os.path.join(job["out"], "painted-%d.png" % (n + 1))
        Image.fromarray(im.round().astype(np.uint8)).save(path)
        at += DECODE
        say({"at": at, "picture": n, "path": path})


def _worker_command():
    exe = sys.executable
    if getattr(sys, "frozen", False):
        return [exe, "--picture-maker"], None
    if os.path.basename(exe).lower() == "pythonw.exe":
        exe = os.path.join(os.path.dirname(exe), "python.exe")
    root = os.path.dirname(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))))
    return [exe, "-m", "pinball_decryptor.core.picture_maker"], root


_SHORT = "The picture maker stopped before it was done. This PC may be " \
         "short of memory: close other programs and try again."


def make(description, size, folder, files, seed, count=COUNT, outline=None,
         on_picture=None, progress=None, cancel=None):
    """Paint *count* pictures of *description* for a slot of *size* ``(w,
    h)`` into *folder*.  ``on_picture(n, path, cut path or None)`` comes as
    each is done: the picture, and with *outline* (the original's file) the
    same see-through where that is.  ``progress(share, seconds left or
    None)``."""
    from PIL import Image

    from .image import open_picture
    why = refusal(description)
    if why:
        raise MakeError(why)
    if not description.strip():
        raise MakeError("Describe the picture first.")
    shape = None
    if outline:
        with open_picture(outline) as im:
            shape = im.convert("RGBA")
    free = _memory()[1]
    job = {"files": list(files), "description": description,
           "paint": plan_size(*size), "count": count, "seed": seed,
           "out": folder, "roomy": bool(free and free >= ROOMY)}
    note = os.path.join(folder, "job.json")
    with open(note, "w", encoding="utf-8") as f:
        json.dump(job, f)
    cmd, cwd = _worker_command()
    flags = 0
    if sys.platform == "win32":
        flags = (subprocess.CREATE_NO_WINDOW
                 | subprocess.BELOW_NORMAL_PRIORITY_CLASS)
    with tempfile.TemporaryFile() as err:
        try:
            proc = subprocess.Popen(
                cmd + [note], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                stderr=err, cwd=cwd, creationflags=flags)
        except OSError as e:
            raise MakeError("The picture maker did not start: %s" % e) from e
        over = threading.Event()

        def _watch():
            while not over.wait(0.1):
                if cancel and cancel():
                    proc.kill()
                    return
        threading.Thread(target=_watch, daemon=True).start()
        total, began, made = count * (STEPS + DECODE), None, 0
        try:
            for line in proc.stdout:
                if not line.startswith(b"{"):       # a library said hello
                    continue
                msg = json.loads(line)
                if "error" in msg:
                    raise MakeError(msg["error"])
                now, at = time.monotonic(), msg["at"]
                began = began or now
                if "picture" in msg:
                    n = msg["picture"]
                    with Image.open(msg["path"]) as im:
                        plain = os.path.join(folder, "picture-%d.png" % (n + 1))
                        fit(im, *size).save(plain)
                        cut = None
                        if shape is not None:
                            cut = os.path.join(folder,
                                               "picture-%d-cut.png" % (n + 1))
                            fit(im, *size, outline=shape).save(cut)
                    os.remove(msg["path"])
                    made += 1
                    if on_picture:
                        on_picture(n, plain, cut)
                if progress:
                    progress(at / total, (now - began) / at * (total - at)
                             if at else None)
            if made < count and not (cancel and cancel()):
                raise MakeError(_SHORT)
        except (ValueError, KeyError, OSError) as e:
            if not (cancel and cancel()):
                raise MakeError("The pictures could not be made: %s" % e) \
                    from e
        finally:
            over.set()
            proc.kill()
            proc.wait()
            proc.stdin.close()
            proc.stdout.close()
    if cancel and cancel():
        raise Cancelled()


def keep(path, project, description):
    """Copy a picked picture into the project's own folder, named after its
    description; its path there."""
    folder = os.path.join(project, MADE_PICTURES_DIR)
    os.makedirs(folder, exist_ok=True)
    s = re.sub(r"[^\w -]+", "", unicodedata.normalize("NFC", description))
    s = " ".join(s.split())
    if len(s) > 48:                     # cut between two words where it can
        s = s[:49].rsplit(" ", 1)[0][:48]
    s = s.strip(" -_") or "picture"
    if re.fullmatch(r"(?i)con|prn|aux|nul|com\d|lpt\d", s):
        s += " picture"
    n = 1
    while True:
        out = os.path.join(folder, s + ("" if n == 1 else " %d" % n) + ".png")
        try:
            with open(out, "xb") as f, open(path, "rb") as src:
                shutil.copyfileobj(src, f)
            return out
        except FileExistsError:
            n += 1


def worker_main(argv):
    """The helper process: the path of a job file."""
    out = os.fdopen(os.dup(1), "wb")
    os.dup2(2, 1)                       # whatever a library prints

    def _say(msg):
        out.write(json.dumps(msg).encode("ascii") + b"\n")
        out.flush()

    def _watch():
        stem_split._wait_for_app()
        os._exit(3)
    threading.Thread(target=_watch, daemon=True).start()
    if hasattr(os, "nice"):
        try:
            os.nice(5)
        except OSError:
            pass
    try:
        with open(argv[0], encoding="utf-8") as f:
            job = json.load(f)
        run_job(job, _say)
    except MemoryError:
        _say({"error": "This PC does not have enough free memory to make "
                       "pictures. Close other programs and try again."})
    except Exception as e:                              # noqa: BLE001
        said = str(e)
        if "alloc" in said.lower():
            _say({"error": _SHORT})
        else:
            _say({"error": "The pictures could not be made: %s"
                           % (said or type(e).__name__)})
    os._exit(0)                 # the watcher thread is still waiting


if __name__ == "__main__":
    worker_main(sys.argv[1:])
