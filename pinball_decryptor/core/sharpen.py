"""AI sharpening for replacements smaller than their slot (PAD-2290).

A small clip or picture is made bigger by the shared staging
(:mod:`.video_slots`, :mod:`.image_slots`) with a plain resize, which looks
soft on the machine.  This makes the bigger one with Real-ESRGAN's own
portable build instead, on the user's graphics card: a pinned download
(:mod:`.payloads`), nothing is sent anywhere.

It only ever changes the SOURCE handed to the normal conversion: the file made
here is already as big as the slot, so everything after it (codec, bitrate,
length, colour profile, letterbox) is what it always was.  A failure means the
plain resize, never a failed build.

Finished files are kept in ``<project>/.write_cache/sharpened`` so the
preview, the converting ahead and the build make each one once.
"""

import atexit
import contextlib
import hashlib
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor

from . import pad_temp, payloads

log = logging.getLogger(__name__)

#: part of every kept file's name and of every sharpened item's recipe
REV = 1
#: less of an enlargement than this is not worth it (and hard to see)
MIN_GAIN = 1.15

CLIP_MODEL = "realesr-animevideov3"         # -s 2, 3 or 4
PICTURE_MODEL = "realesrgan-x4plus"         # always 4
STORE = os.path.join(".write_cache", "sharpened")
#: the finished files kept, oldest use dropped first
KEEP_BYTES = 4 << 30
MIN_FREE = 2 << 30              # never fill a drive below this
CHUNK_FRAMES = 120
CHUNK_PIXELS = 220_000_000      # of the enlarged frames of one chunk
STALL_SECONDS = 240             # one picture on a slow built-in chip: ~60 s

_FLAGS = 0x08000000 if sys.platform == "win32" else 0
_GPU = threading.Lock()         # one job on the graphics card at a time
_PREPARE = threading.Lock()
_MAKING, _MAKING_LOCK = set(), threading.Lock()


class Failed(Exception):
    """Why something was not sharpened, in words for the log."""


class Cancelled(Failed):
    def __init__(self):
        super().__init__("cancelled")


# -- the tool ---------------------------------------------------------------
def _payload():
    import platform
    arch = platform.machine().lower()
    if sys.platform == "win32":
        return payloads.HOST_PAYLOADS.get("sharpen-windows")
    if sys.platform == "darwin":
        return payloads.HOST_PAYLOADS.get("sharpen-macos")
    if arch in ("x86_64", "amd64"):
        return payloads.HOST_PAYLOADS.get("sharpen-linux")
    return None                 # the Linux build is for PC processors only


def offered(mfr):
    """Whether *mfr*'s games have clips or pictures to replace."""
    caps = getattr(mfr, "capabilities", None)
    return bool(getattr(caps, "replace_video", False)
                or getattr(caps, "replace_image", False))


def supported():
    return _payload() is not None


def download_size():
    p = _payload()
    return p.size if p else 0


def tool_dir():
    p = _payload()
    return p and os.path.join(payloads.cache_root(),
                              "sharpen-" + p.sha256[:12])


def _exe(folder):
    return os.path.join(folder, "realesrgan-ncnn-vulkan"
                        + (".exe" if sys.platform == "win32" else ""))


def installed():
    folder = tool_dir()
    return bool(folder and os.path.isfile(_exe(folder)))


def ready():
    """The tool is here and has worked on this computer's graphics card."""
    return installed() and os.path.isfile(
        os.path.join(tool_dir(), "works.json"))


def _wanted_member(name):
    """The file a zip member becomes, or None for one that is not needed."""
    parts = name.replace("\\", "/").split("/")
    if parts[-1] in ("realesrgan-ncnn-vulkan", "realesrgan-ncnn-vulkan.exe",
                     "vcomp140.dll"):
        return parts[-1]
    if len(parts) > 1 and parts[-2] == "models" and re.fullmatch(
            r"(%s-x[234]|%s)\.(bin|param)" % (
                re.escape(CLIP_MODEL), re.escape(PICTURE_MODEL)), parts[-1]):
        return "models/" + parts[-1]
    return None


def _unpack(zip_path, folder):
    os.makedirs(os.path.dirname(folder), exist_ok=True)
    tmp = tempfile.mkdtemp(prefix="sharpen-new-", dir=os.path.dirname(folder))
    try:
        with zipfile.ZipFile(zip_path) as z:
            for m in z.infolist():
                rel = None if m.is_dir() else _wanted_member(m.filename)
                if rel is None:
                    continue
                dst = os.path.join(tmp, *rel.split("/"))
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                with z.open(m) as src, open(dst, "wb") as out:
                    shutil.copyfileobj(src, out)
        exe = _exe(tmp)
        if not os.path.isfile(exe):
            raise Failed("the sharpening tool's download has no program in it")
        if sys.platform != "win32":
            os.chmod(exe, 0o755)        # zipfile drops the exec bit
        shutil.rmtree(folder, ignore_errors=True)
        os.replace(tmp, folder)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


NO_CARD = ("this computer has no graphics card the sharpening can use "
           "(it needs one with Vulkan)")


def _why(text):
    """The tool's own output as one plain reason."""
    low = (text or "").lower()
    if "libvulkan" in low:
        return ("the sharpening needs Vulkan, which is not installed "
                "(on Debian and Ubuntu: the libvulkan1 package)")
    if "libgomp" in low:
        return ("the sharpening needs a system library that is not installed "
                "(on Debian and Ubuntu: the libgomp1 package)")
    if "invalid gpu" in low or "vkcreateinstance" in low \
            or "no vulkan" in low:
        return NO_CARD
    if "vkallocatememory" in low or "out of memory" in low:
        return "the graphics card ran out of memory"
    return "the sharpening tool stopped with an error"


def prepare(log=None, progress=None, cancel=None):
    """Download and unpack the tool if it is not here, and prove it works on
    this computer.  ``(ok, why)``; *progress(done, total)* is the download's."""
    p = _payload()
    if p is None:
        return False, "the sharpening is not made for this kind of computer"
    with _PREPARE:
        if ready():
            return True, ""

        def moved(done, total):
            if cancel is not None and cancel():
                raise Cancelled()
            if progress is not None:
                progress(done, total)
        try:
            if not installed():
                _unpack(payloads.ensure_cached(p, log=log, progress=moved),
                        tool_dir())
            if sys.platform == "win32":
                import ctypes
                try:            # else Windows itself puts up an error box
                    ctypes.WinDLL("vulkan-1.dll")
                except OSError:
                    raise Failed(NO_CARD)
            _try_out(cancel)
        except Failed as e:
            return False, str(e)
        except RuntimeError as e:
            if cancel is not None and cancel():
                return False, "cancelled"
            return False, str(e)
        except (OSError, zipfile.BadZipFile) as e:
            return False, "the sharpening tool could not be set up: %s" % e
        with contextlib.suppress(OSError):
            with open(os.path.join(tool_dir(), "works.json"), "w",
                      encoding="utf-8") as f:
                json.dump({"rev": REV}, f)
        return True, ""


def _try_out(cancel):
    from PIL import Image
    work = pad_temp.mkdtemp(prefix="pad-sharpen-")
    try:
        im = Image.radial_gradient("L").resize((64, 48)).convert("RGB")
        _enlarge([im], work, CLIP_MODEL, 2, cancel)
    finally:
        shutil.rmtree(work, ignore_errors=True)


def _enlarge(images, work, model, scale, cancel, tick=None, show=None):
    """Run the tool over *images*; the paths of the enlarged ones, in order.
    Its exit code says little, so every picture is looked for and compared.
    *show(i, before, after)* is offered each enlarged picture as it comes;
    False: it is not whole yet, offer it again."""
    src, dst = os.path.join(work, "in"), os.path.join(work, "out")
    for d in (src, dst):
        shutil.rmtree(d, ignore_errors=True)
        os.makedirs(d)
    names = ["%05d.png" % i for i in range(len(images))]

    def save(pair):
        pair[1].save(os.path.join(src, pair[0]), compress_level=1)
    with ThreadPoolExecutor(min(8, os.cpu_count() or 2)) as pool:
        list(pool.map(save, zip(names, images)))
    folder = tool_dir()
    cmd = [_exe(folder), "-i", src, "-o", dst, "-n", model, "-s", str(scale),
           "-m", os.path.join(folder, "models"), "-f", "png"]
    gpu = os.environ.get("PAD_SHARPEN_GPU")
    if gpu:
        cmd += ["-g", gpu]
    said = os.path.join(work, "said.txt")
    with _the_gpu(cancel):
        with open(said, "wb") as err:
            try:
                proc = subprocess.Popen(
                    cmd, stdin=subprocess.DEVNULL, stdout=err, stderr=err,
                    creationflags=_FLAGS)
            except OSError as e:
                raise Failed("the sharpening tool did not start: %s" % e)
            atexit.register(proc.kill)          # it goes when PAD goes
            seen, moved = set(), time.monotonic()
            owed = []                           # come, and not shown yet

            def offer():
                try:
                    owed[:] = [n for n in owed if show(
                        int(n[:5]), os.path.join(src, n),
                        os.path.join(dst, n)) is False]
                except Exception:                       # noqa: BLE001
                    log.warning("sharpen: no preview", exc_info=True)
                    owed.clear()
            try:
                while proc.poll() is None:
                    if cancel is not None and cancel():
                        raise Cancelled()
                    have = set(os.listdir(dst))
                    if show is not None:
                        owed += sorted(n for n in have - seen if n in names)
                        offer()
                    if len(have) != len(seen):
                        if tick is not None:
                            tick(len(have) - len(seen))
                        seen, moved = have, time.monotonic()
                    elif time.monotonic() - moved > STALL_SECONDS:
                        raise Failed("the graphics card took too long")
                    time.sleep(0.1)
            finally:
                if proc.poll() is None:
                    with contextlib.suppress(OSError):
                        proc.kill()
                    proc.wait()
                atexit.unregister(proc.kill)
    if cancel is not None and cancel():
        raise Cancelled()
    out = [os.path.join(dst, n) for n in names]
    if not all(os.path.isfile(p) for p in out):
        with open(said, "r", encoding="utf-8", errors="replace") as f:
            raise Failed(_why(f.read()[-4000:]))
    if show is not None:
        owed += [n for n in names if n not in seen]
        offer()
    for i in sorted({0, len(images) // 2, len(images) - 1}):
        _compare(images[i], out[i])
    return out


def _compare(im, path):
    """A bad driver answers with black or scrambled pictures: the enlarged
    one, shrunk again, must be the picture that went in."""
    from PIL import Image, ImageChops, ImageStat
    size = (min(48, im.width), min(48, im.height))
    try:
        with Image.open(path) as big:
            b = big.convert("RGB").resize(size, Image.BOX)
    except Exception as e:                              # noqa: BLE001
        raise Failed("the graphics card made an unreadable picture") from e
    a = im.convert("RGB").resize(size, Image.BOX)
    diff = ImageStat.Stat(ImageChops.difference(a, b)).mean
    if sum(diff) / 3 > 20:
        raise Failed("the graphics card made a wrong picture")


@contextlib.contextmanager
def _alone(path, cancel):
    """The preview and a build may ask for the same file at once: the second
    waits, and finds it made."""
    while True:
        with _MAKING_LOCK:
            if path not in _MAKING:
                _MAKING.add(path)
                break
        if cancel is not None and cancel():
            raise Cancelled()
        time.sleep(0.1)
    try:
        yield
    finally:
        with _MAKING_LOCK:
            _MAKING.discard(path)


@contextlib.contextmanager
def _the_gpu(cancel):
    while not _GPU.acquire(timeout=0.2):
        if cancel is not None and cancel():
            raise Cancelled()
    try:
        yield
    finally:
        _GPU.release()


# -- what is worth it --------------------------------------------------------
def gain(src, target):
    """How much bigger *src* (w, h) is made to fit in *target*."""
    if not (src and target and min(src) > 0 and min(target) > 0):
        return 0.0
    return min(target[0] / float(src[0]), target[1] / float(src[1]))


def worth_it(src, target):
    return gain(src, target) >= MIN_GAIN


_SIZES = {}                     # (path, size, mtime) -> VideoInfo or (w, h)


def _known(kind, path, probe):
    try:
        st = os.stat(path)
    except OSError:
        return None
    key = (kind, os.path.normcase(path), st.st_size, st.st_mtime_ns)
    if key not in _SIZES:
        if len(_SIZES) > 4000:
            _SIZES.clear()
        _SIZES[key] = probe(path)
    return _SIZES[key]


def _clip_info(path):
    from .video import detect_video_info
    return _known("clip", path, detect_video_info)


def _picture_size(path):
    from .image import detect_image_info
    info = _known("picture", path, detect_image_info)
    return (info.width, info.height) if info else None


def clip_worth_it(src, info):
    """*info* is the slot's, at the size the clip goes on."""
    from .video import backend_for, find_ffmpeg
    if not info or backend_for(src) is not None or not find_ffmpeg():
        return False
    mine = _clip_info(src)
    return bool(mine and worth_it((mine.width, mine.height),
                                  (info.width, info.height)))


def picture_worth_it(src, info):
    return bool(info and worth_it(_picture_size(src),
                                  (info.width, info.height)))


# -- one thing to sharpen ----------------------------------------------------
class Job:
    """One clip or picture for one slot size; :meth:`run` makes :attr:`path`
    (or finds it made)."""

    def __init__(self, assets_dir, src, kind, target, **how):
        from .source_alias import origin
        st = os.stat(src)
        self.src, self.kind, self.target = src, kind, tuple(target)
        self.how = how
        blob = json.dumps([REV, kind, os.path.normcase(origin(src)),
                           st.st_size, st.st_mtime_ns, self.target,
                           sorted(how.items())], default=str)
        self.folder = os.path.join(assets_dir, STORE)
        self.key = hashlib.sha1(blob.encode("utf-8")).hexdigest()[:20]
        self.path = os.path.join(self.folder, self.key + (
            ".png" if kind == "picture" else ".mkv"))

    def done(self):
        return os.path.isfile(self.path)

    def run(self, cancel=None, progress=None, peek=None):
        """:attr:`path`; :class:`Failed` says why not.  *progress(0..1)*;
        *peek*: a clip's frames as they come (core/sharpen_peek.py)."""
        with _alone(self.path, cancel):
            if self.done():
                with contextlib.suppress(OSError):
                    os.utime(self.path)     # the oldest use is dropped first
                return self.path
            return self._make(cancel, progress, peek)

    def _make(self, cancel, progress, peek=None):
        if not ready():
            raise Failed("the sharpening tool is not set up")
        try:
            os.makedirs(self.folder, exist_ok=True)
            if shutil.disk_usage(self.folder).free < MIN_FREE:
                raise Failed("the drive is nearly full")
            # the tool opens paths of up to 260 characters only
            near = self.folder if len(self.folder) < 180 else None
            work = tempfile.mkdtemp(prefix="work-", dir=near)
        except OSError as e:
            raise Failed(str(e)) from e
        made = os.path.join(work, "made" + os.path.splitext(self.path)[1])
        try:
            progress = progress or (lambda _f: None)
            if self.kind == "picture":
                self._picture(work, made, cancel, progress)
            else:
                self._clip(work, made, cancel, progress, peek)
            if cancel is not None and cancel():
                raise Cancelled()
            part = self.path + ".%d.part" % threading.get_ident()
            shutil.move(made, part)
            os.replace(part, self.path)
        except Failed:
            raise
        except Exception as e:                          # noqa: BLE001
            if cancel is not None and cancel():
                raise Cancelled() from e
            raise Failed("it could not be sharpened (%s)" % e) from e
        finally:
            shutil.rmtree(work, ignore_errors=True)
        tidy(self.folder, keep=self.path)
        return self.path

    def _picture(self, work, made, cancel, progress):
        from PIL import Image
        from .image import open_picture
        with open_picture(self.src) as im:
            see_through = im.mode in ("RGBA", "LA", "PA", "La", "RGBa") \
                or "transparency" in im.info
            im = im.convert("RGBA" if see_through else "RGB")
        big = _enlarge([_bleed(im)], work, PICTURE_MODEL, 4, cancel)[0]
        with Image.open(big) as out:
            out = out.convert(im.mode)
            if out.size != self.target:
                out = _resize(out, self.target)
            out.save(made, compress_level=1)
        progress(1.0)

    def _clip(self, work, made, cancel, progress, peek=None):
        _sharpen_clip(self.src, self.target, made, work, cancel, progress,
                      peek=peek, **self.how)


def _bleed(im):
    """*im* with the colour of its see-through parts taken from what is next
    to them: the tool reads colour and transparency apart, and black behind
    an edge comes out as a dark rim."""
    if im.mode != "RGBA":
        return im
    from PIL import Image, ImageFilter
    alpha = im.getchannel("A")
    if alpha.getextrema()[0] > 0:
        return im
    solid = alpha.point(lambda a: 255 if a else 0)
    base = Image.composite(im, Image.new("RGBA", im.size, (0, 0, 0, 0)), solid)
    out = Image.new("RGB", im.size)
    for radius in (32, 8, 2):   # far first, the nearest colour last
        # premultiplied: blurred colour divided by blurred coverage
        soft = base.convert("RGBa").filter(ImageFilter.BoxBlur(radius))
        cover = soft.getchannel(3).point(lambda a: 255 if a else 0)
        near = soft.convert("RGBA").convert("RGB")
        out.paste(near, (0, 0), cover)
    out.paste(im.convert("RGB"), (0, 0), solid)
    out.putalpha(alpha)
    return out


def _resize(im, size):
    from PIL import Image
    if im.mode == "RGBA":
        return im.convert("RGBa").resize(size, Image.LANCZOS).convert("RGBA")
    return im.resize(size, Image.LANCZOS)


# -- clips -------------------------------------------------------------------
_RATES = tuple((n * 1000, 1001) for n in (24, 30, 48, 60, 120))
_TAGS_RE = re.compile(
    r"Video:[^\n]*?\b(?:yuv|nv|p0)\w*\(([^)]*)\)", re.I)
_MATRICES = {"bt709": "bt709", "smpte170m": "smpte170m", "bt470bg": "bt470bg",
             "bt2020nc": "bt2020", "bt2020c": "bt2020", "fcc": "fcc",
             "smpte240m": "smpte240m"}


def _rate(fps):
    for n, d in _RATES:
        if abs(fps - n / d) < 0.006:
            return "%d/%d" % (n, d)
    return "%d" % round(fps) if abs(fps - round(fps)) < 0.001 \
        else "%.5f" % fps


def _colour_tags(banner):
    """``(matrix, primaries, transfer)`` a clip says it has, "" for each it
    does not say."""
    m = _TAGS_RE.search(banner or "")
    for field in (m.group(1).split(",") if m else ()):
        names = field.strip().split("/")
        if len(names) == 3:
            return tuple("" if n in ("unknown", "reserved") else n
                         for n in names)
        if len(names) == 1 and names[0] in _MATRICES:
            return (names[0],) * 3
    return "", "", ""


def _sharpen_clip(src, target, made, work, cancel, progress, limit=0,
                  fps=0.0, alpha=False, encode=None, peek=None):
    """*encode*: ffmpeg's encoder arguments for a finished clip without sound
    (core/hd_videos.py); without it *made* is a master a build encodes.
    *peek* (core/sharpen_peek.py) is given the clip's first frame, then each
    frame with its enlarged one as they come."""
    import io
    from PIL import Image
    from .video import find_ffmpeg
    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        raise Failed("ffmpeg is not installed")
    info = _clip_info(src)
    fps = fps or info.fps
    if not fps or fps <= 0:
        raise Failed("the clip does not say its frame rate")
    # the first frame, for the size as it is shown (a phone's clip is turned)
    first = subprocess.run(
        [ffmpeg, "-hide_banner", "-nostdin", "-i", src, "-map", "0:v:0",
         "-frames:v", "1", "-f", "image2pipe", "-c:v", "png", "-"],
        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
        stderr=subprocess.PIPE, creationflags=_FLAGS, timeout=120)
    try:
        with Image.open(io.BytesIO(first.stdout)) as im:
            w, h = im.size
    except Exception as e:                              # noqa: BLE001
        raise Failed("the clip could not be read") from e
    if peek is not None:
        peek.first(first.stdout)
    tags = _colour_tags(first.stderr.decode("utf-8", "replace"))
    matrix = _MATRICES.get(tags[0], "smpte170m")
    need = gain((w, h), target)
    scale = next((s for s in (2, 3, 4) if s >= need - 0.01), 4)
    fit = [max(2, int(round(n * need / 2.0)) * 2) for n in (w, h)]
    mode, px, bpp = ("RGBA", "rgba", 4) if alpha else ("RGB", "rgb24", 3)
    seconds = info.duration or 0
    if limit:
        seconds = min(seconds or limit, limit)
    total = max(1.0, seconds * fps)
    cut = ["-t", "%.3f" % limit] if limit else []
    rate = _rate(fps)
    chunk = max(8, min(CHUNK_FRAMES,
                       CHUNK_PIXELS // max(1, w * h * scale * scale)))

    names = [n for n in ("colorspace", "color_primaries", "color_trc")]
    says = []
    for flag, tag in zip(names, tags):
        if tag:
            says += ["-" + flag, tag]
    vf = ("scale=%d:%d:flags=lanczos:in_range=pc:out_range=tv"
          ":out_color_matrix=%s" % (fit[0], fit[1], matrix))
    if not tags[0]:             # a clip that does not say keeps not saying
        vf += ",setparams=colorspace=unknown"
    if alpha:                   # kept as RGB, like it came
        vf = "scale=%d:%d:flags=lanczos" % tuple(fit)
        coded = ["-c:v", "ffv1", "-level", "3", "-pix_fmt", "bgra"]
    else:
        coded = ["-c:v", "libx264", "-preset", "veryfast", "-crf", "8",
                 "-pix_fmt", "yuv420p"] + says
    if encode:
        coded = list(encode) + ["-pix_fmt", "yuv420p"] + says
    dec_err = open(os.path.join(work, "dec.txt"), "w+b")
    enc_err = open(os.path.join(work, "enc.txt"), "w+b")
    from .video import alpha_reader_args
    reader = alpha_reader_args(_clip_info(src)) if alpha else []
    dec = enc = None
    done = [0]

    def tick(n):
        done[0] += n
        progress(min(0.99, done[0] / total))
    try:
        dec = subprocess.Popen(
            [ffmpeg, "-v", "error", "-nostdin"] + reader + ["-i", src, "-map", "0:v:0",
             "-an"] + cut + ["-vf", "scale=%d:%d:in_color_matrix=%s"
                             ":out_range=pc" % (w, h, matrix),
                             "-r", rate, "-f", "rawvideo", "-pix_fmt", px,
                             "-"],
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=dec_err,
            creationflags=_FLAGS)
        enc = subprocess.Popen(
            [ffmpeg, "-v", "error", "-nostdin", "-y",
             "-f", "rawvideo", "-pix_fmt", px,
             "-s", "%dx%d" % (w * scale, h * scale), "-r", rate, "-i", "-"]
            + (["-map", "0:v:0", "-vf", vf] + coded + [made] if encode else
               cut + ["-i", src, "-map", "0:v:0", "-map", "1:a?", "-sn",
                      "-dn", "-vf", vf] + coded + ["-c:a", "pcm_f32le", made]),
            stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=enc_err,
            creationflags=_FLAGS)
        n = w * h * bpp
        frames = 0
        with ThreadPoolExecutor(4) as pool:
            while True:
                images = []
                while len(images) < chunk:
                    if cancel is not None and cancel():
                        raise Cancelled()
                    raw = dec.stdout.read(n)
                    if len(raw) < n:
                        break
                    images.append(Image.frombytes(mode, (w, h), raw))
                if not images:
                    break
                frames += len(images)
                if alpha:
                    images = list(pool.map(_bleed, images))
                show = None if peek is None else (
                    lambda i, was, now, at=frames - len(images):
                    peek.frame(at + i, int(round(total)), was, now))
                out = _enlarge(images, work, CLIP_MODEL, scale, cancel, tick,
                               show)
                for i in range(0, len(out), 8):     # a few at a time in memory
                    if cancel is not None and cancel():
                        raise Cancelled()
                    for data in pool.map(lambda p: _raw(p, mode),
                                         out[i:i + 8]):
                        enc.stdin.write(data)
                if len(images) < chunk:
                    break
        if dec.wait() or not frames:
            raise Failed("the clip could not be read")
        enc.stdin.close()
        while enc.poll() is None:
            if cancel is not None and cancel():
                raise Cancelled()
            time.sleep(0.05)
        if enc.returncode:
            enc_err.seek(0)
            said = enc_err.read().decode("utf-8", "replace").strip()
            raise Failed("ffmpeg: %s" % (said.splitlines() or ["error"])[-1])
    finally:
        for p in (dec, enc):
            if p is None:
                continue
            if p.poll() is None:
                with contextlib.suppress(OSError):
                    p.kill()
            for pipe in (p.stdin, p.stdout):
                if pipe is not None:
                    with contextlib.suppress(OSError):
                        pipe.close()
            p.wait()
        dec_err.close()
        enc_err.close()


def _raw(path, mode):
    from PIL import Image
    with Image.open(path) as im:
        return im.convert(mode).tobytes()


def tidy(folder, keep=None):
    """Drop what a stopped run left, and the longest unused files past
    :data:`KEEP_BYTES`."""
    found = []
    with contextlib.suppress(OSError):
        for e in os.scandir(folder):
            with contextlib.suppress(OSError):
                st = e.stat()
                if e.name.startswith("work-") or e.name.endswith(".part"):
                    if time.time() - st.st_mtime > 6 * 3600:
                        if e.is_dir():
                            shutil.rmtree(e.path, ignore_errors=True)
                        else:
                            os.unlink(e.path)
                else:
                    found.append((st.st_mtime, st.st_size, e.path))
    room = KEEP_BYTES
    for _t, size, path in sorted(found, reverse=True):
        room -= size
        if room < 0 and path != keep:
            with contextlib.suppress(OSError):
                os.unlink(path)


# -- what the staging asks for ----------------------------------------------
def clip_job(assets_dir, src, info, trim=False, stretch=False):
    """The :class:`Job` for clip *src* going into a slot of *info*, or None
    when the slot is no bigger."""
    if not clip_worth_it(src, info):
        return None
    mine = _clip_info(src)
    how = {"alpha": bool(mine.has_alpha and info.has_alpha)}
    if not stretch:
        # past the slot's length, and past its frame rate, nothing is used
        if trim and info.duration and mine.duration > info.duration + 1:
            how["limit"] = round(info.duration + 0.5, 3)
        if info.fps and mine.fps > info.fps + 0.01:
            how["fps"] = round(info.fps, 5)
    return Job(assets_dir, src, "clip", (info.width, info.height), **how)


def picture_job(assets_dir, src, info):
    if not picture_worth_it(src, info):
        return None
    return Job(assets_dir, src, "picture", (info.width, info.height))


class Want:
    """The user ticked Sharpen for one pick.  The staging swaps its source
    through :meth:`clip` / :meth:`picture`; :attr:`failed` says why the plain
    resize was used instead (that result is not remembered as the asked one),
    :attr:`used` that it was sharpened."""

    def __init__(self, assets_dir, log=None, fetch=True):
        self.assets_dir = assets_dir
        self.log = log              # log((text, level))
        self.fetch = fetch          # may download the tool when it is missing
        self.failed = ""
        self.used = False

    def clip(self, src, info, trim=False, stretch=False, cancel=None):
        return self._swap(lambda: clip_job(self.assets_dir, src, info, trim,
                                           stretch), src, cancel)

    def picture(self, src, info, cancel=None):
        return self._swap(lambda: picture_job(self.assets_dir, src, info),
                          src, cancel)

    def _swap(self, job, src, cancel):
        try:
            job = job()
            if job is None:
                return src
            if self.fetch and not job.done() and not ready():
                self._set_up(cancel)
            path = job.run(cancel=cancel)
            self.used = True
            return path
        except Failed as e:
            self.failed = str(e)
        except Exception as e:                          # noqa: BLE001
            self.failed = str(e) or e.__class__.__name__
        return src

    rev = REV
    _refused = (0.0, "")            # a build does not ask again per clip

    def _set_up(self, cancel):
        when, why = Want._refused
        if why and time.monotonic() - when < 300:
            raise Failed(why)
        if self.log is not None and not installed():
            self.log(("Getting the AI sharpening tool ready (%d MB to "
                      "download, once)." % (download_size() // 1_000_000),
                      "info"))
        ok, why = prepare(cancel=cancel)
        if not ok:
            if why != "cancelled":
                Want._refused = (time.monotonic(), why)
            raise Failed(why)

    @property
    def note(self):
        """For the end of the clip's log line."""
        if self.failed:
            return "not sharpened: %s" % self.failed
        return "AI sharpened" if self.used else ""
