"""PAD-2462 Cut out a subject: everything but the subject of a picture made see-through.

BiRefNet lite (Zheng et al., MIT) says for every pixel how much of it belongs to the subject.  It runs on the
processor, in a helper process of its own, on the same pinned onnxruntime the song splitter uses: it needs about 6 GB
of memory while it works, and ending the process gives all of it back at once, whatever it was doing.

What the model gives is a *mask* (0 to 1).  :func:`matte` puts it on the picture: a pixel at the edge of hair or a
sleeve is part subject, part background, so its background share is worked out and taken off, or the old background
would show as a rim on the new one.  Pixels that are not kept lose their colour too: a format or a tool that drops the
see-through part must not bring the old background back.

A clip is cut frame by frame, piped from one ffmpeg through the model into another, and never held whole in memory.
"""

import json
import os
import subprocess
import sys
import tempfile
import threading
import time

from . import payloads, stem_split, video
from .checksums import CUTOUTS_DIR

MODEL = "cutout-model"
SIDE = 1024                     # the model reads a square picture of this side
_PIXELS = SIDE * SIDE * 3
MAX_SIDE = 2048                 # a bigger picture is made this big first: no machine's screen shows more
SOLID_EXTS = (".jpg", ".jpeg", ".bmp")          # picture files with no see-through part
_MEAN = (0.485, 0.456, 0.406)
_STD = (0.229, 0.224, 0.225)

Cancelled = stem_split.Cancelled


class CutoutError(RuntimeError):
    """The subject cannot be cut out; the text is for the user."""


def offered(mfr):
    """Whether *mfr* has pictures to replace."""
    return bool(getattr(getattr(mfr, "capabilities", None), "replace_image", False))


def clips_offered(mfr):
    """Whether *mfr* has clips to replace (a slot must also play see-through video)."""
    return bool(getattr(getattr(mfr, "capabilities", None), "replace_video", False))


def problem():
    """Why this PC cannot do it, or ""."""
    key = stem_split.platform_key()
    if key is None:
        return "Cutting out a subject does not work on this kind of computer."
    if key.startswith("mac") and stem_split.mac_too_old():
        return "Cutting out a subject needs macOS %d.%d or newer." % stem_split.MAC_MIN
    return ""


# ---------------------------------------------------------------- the download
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
    """The files :class:`Helper` needs, exactly the pinned ones, downloading what is missing: ``(library, model)``."""
    key = stem_split.platform_key()
    if key is None:
        raise CutoutError(problem())
    try:
        lib, models = stem_split.fetch([payloads.HOST_PAYLOADS[MODEL]], key, "subject cutter", progress, cancel, log)
    except stem_split.SplitError as e:
        raise CutoutError(str(e)) from e
    return lib, models[0]


# ------------------------------------------------------------------ the helper
def _worker_command():
    cmd, cwd = stem_split._worker_command()
    if cmd[-1] == "--stem-worker":
        return cmd[:-1] + ["--cutout-worker"], cwd
    return cmd[:-1] + ["pinball_decryptor.core.cutout"], cwd


class Helper:
    """The process the model runs in.  Not for two threads at once, but :meth:`close` may come from any."""

    def __init__(self, files):
        flags = 0
        if sys.platform == "win32":
            flags = subprocess.CREATE_NO_WINDOW | subprocess.BELOW_NORMAL_PRIORITY_CLASS
        cmd, cwd = _worker_command()
        self.seconds = 0.0                      # what the last picture took
        self.closed = False
        self.err = tempfile.TemporaryFile()
        try:
            self.proc = subprocess.Popen(cmd + list(files), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                         stderr=self.err, cwd=cwd, creationflags=flags)
        except OSError as e:
            self.err.close()
            raise CutoutError("The subject cutter did not start: %s" % e) from e

    def mask(self, im):
        """How much of every pixel of the RGB picture *im* is the subject: float32 (height, width), 0 to 1."""
        import numpy as np
        from PIL import Image
        small = im.convert("RGB").resize((SIDE, SIDE), Image.BILINEAR)
        try:
            self.proc.stdin.write(b'{"picture": 1}\n')
            self.proc.stdin.write(small.tobytes())
            self.proc.stdin.flush()
            line = self.proc.stdout.readline()
            while line and not line.startswith(b"{"):       # a library said hello
                line = self.proc.stdout.readline()
            reply = json.loads(line) if line else {}
            if "error" in reply:
                raise CutoutError(reply["error"])
            self.seconds = float(reply["seconds"])
            raw = self.proc.stdout.read(SIDE * SIDE * 4)
            if len(raw) != SIDE * SIDE * 4:
                raise ValueError("cut short")
        except (OSError, ValueError, KeyError) as e:
            if self.closed:
                raise Cancelled() from e
            raise CutoutError("The subject cutter stopped before it was done. This PC may be short of memory: it needs "
                              "about 6 GB free.%s" % self._said()) from e
        got = Image.fromarray(np.frombuffer(raw, "<f4").reshape(SIDE, SIDE)).resize(im.size, Image.BICUBIC)
        return np.clip(np.asarray(got, np.float32), 0, 1)

    def _said(self):
        try:
            self.proc.wait(2)
            self.err.seek(0)
            said = [x.strip() for x in self.err.read().decode("utf-8", "replace").split("\n") if x.strip()]
            return " " + said[-1] if said else ""
        except (OSError, ValueError, subprocess.TimeoutExpired):
            return ""

    def stop(self):
        """End the process, whatever it is doing; a :meth:`mask` at work raises :class:`Cancelled`."""
        self.closed = True
        try:
            self.proc.kill()
        except OSError:
            pass

    def close(self):
        self.stop()
        self.proc.wait()
        for f in (self.proc.stdin, self.proc.stdout, self.err):
            try:
                f.close()
            except (OSError, ValueError):
                pass


class Running:
    """``with Running(files, cancel) as helper``: a helper that is ended the moment *cancel* says so."""

    def __init__(self, files, cancel=None):
        self.helper = Helper(files)
        self._over = threading.Event()
        if cancel is not None:
            threading.Thread(target=self._watch, args=(cancel,), daemon=True, name="pad-cutout-stop").start()

    def _watch(self, cancel):
        while not self._over.wait(0.1):
            if cancel():
                self.helper.stop()
                return

    def __enter__(self):
        return self.helper

    def __exit__(self, *_exc):
        self._over.set()
        self.helper.close()


def worker_main(argv):
    """The helper process: ``library model``.

    One line of JSON per picture, its 1024 x 1024 RGB pixels after it; answered the same way.  Ends when the app closes
    our stdin, or goes away."""
    import numpy as np
    out = os.fdopen(os.dup(1), "wb")            # the answers get a stdout of their own: libraries print
    os.dup2(2, 1)
    asks = sys.stdin.buffer
    library, path = argv
    if hasattr(os, "nice"):
        try:
            os.nice(5)
        except OSError:
            pass
    model = None
    mean, std = (np.array(v, np.float32) for v in (_MEAN, _STD))
    while True:
        if not asks.readline():
            return 0
        raw = asks.read(_PIXELS)
        if len(raw) != _PIXELS:
            return 0
        got = None
        try:
            if model is None:
                model = stem_split._Ort(library, path, stem_split._threads())
            t0 = time.monotonic()
            x = np.frombuffer(raw, np.uint8).reshape(1, SIDE, SIDE, 3).astype(np.float32) / 255
            x = np.ascontiguousarray(((x - mean) / std).transpose(0, 3, 1, 2))
            got = model.infer(b"input_image", x, b"output_image", (1, 1, SIDE, SIDE))
            if not np.isfinite(got).all():
                raise RuntimeError("the model gave no usable result")
            got = 1 / (1 + np.exp(-np.clip(got, -40, 40)))
            reply = {"seconds": round(time.monotonic() - t0, 3)}
        except MemoryError:
            reply, got = {"error": "This PC does not have enough free memory to cut out a subject. It needs about 6 GB."}, None
        except Exception as e:                              # noqa: BLE001
            reply, got = {"error": "Cutting out the subject failed: %s" % e}, None
        out.write(json.dumps(reply).encode("ascii") + b"\n")
        if got is not None:
            out.write(got.astype("<f4").tobytes())
        out.flush()


# ----------------------------------------------------------------- the picture
def open_upright(path, side=MAX_SIDE):
    """The picture *path*, RGBA, the way it was taken, no side over *side*."""
    from PIL import Image, ImageOps

    from .image import open_picture
    try:
        with open_picture(path) as im:
            im = ImageOps.exif_transpose(im).convert("RGBA")
    except Exception as e:                                  # noqa: BLE001 - Pillow raises all kinds
        raise CutoutError("PAD cannot read this picture: %s" % e) from e
    k = side / max(im.size)
    if k < 1:
        im = im.resize(tuple(max(1, round(n * k)) for n in im.size), Image.LANCZOS)
    return im


def _blur(a, r):
    """The mean of the (2r + 1) square round every pixel of *a* (height, width, channels); outside counts as nothing."""
    import numpy as np
    for axis in (0, 1):
        n = a.shape[axis]
        at = np.arange(n)
        total = np.concatenate([np.zeros_like(np.take(a, [0], axis), np.float64), np.cumsum(a, axis, np.float64)], axis)
        a = ((np.take(total, np.minimum(at + r + 1, n), axis) - np.take(total, np.maximum(at - r, 0), axis))
             / (2 * r + 1)).astype(np.float32)
    return a


def _own_colours(rgb, mask):
    """*rgb* with the background's share taken off the pixels that are only part subject (blur fusion, Forte 2021)."""
    import numpy as np
    part = (mask > 0) & (mask < 1)
    if not part.any():
        return rgb
    rows, cols = np.flatnonzero(part.any(1)), np.flatnonzero(part.any(0))
    pad = 24
    box = (slice(max(0, rows[0] - pad), rows[-1] + pad + 1), slice(max(0, cols[0] - pad), cols[-1] + pad + 1))
    im = rgb[box].astype(np.float32) / 255
    a = mask[box][..., None]
    front, back = im, im
    for r in (24, 4):
        wa, wb = _blur(a, r), _blur(1 - a, r)
        front, back = _blur(front * a, r) / (wa + 1e-5), _blur(back * (1 - a), r) / (wb + 1e-5)
        front = np.clip(front + a * (im - a * front - (1 - a) * back), 0, 1)
    out = rgb.copy()
    where = part[box]
    out[box][where] = np.rint(front[where] * 255).astype(np.uint8)
    return out


def settled(mask):
    """*mask* with the last few percent at each end made whole: a haze of 1 % shows on a black screen."""
    import numpy as np
    return np.clip((np.asarray(mask, np.float32) - 0.03) / 0.94, 0, 1)


def cleaned(im, mask):
    """The RGB picture *im* shown through *mask*: its own colours, with the background off the edge."""
    import numpy as np
    from PIL import Image
    return Image.fromarray(_own_colours(np.asarray(im.convert("RGB")), np.asarray(mask, np.float32)))


def matte(im, mask, behind=None):
    """*im* with only what *mask* (0 to 1) keeps.  What was see-through before stays so.  *behind* is an (r, g, b) to
    lay it on, for a file that cannot be see-through."""
    import numpy as np
    from PIL import Image
    im = im.convert("RGBA")
    whole = np.asarray(im)
    mask = np.asarray(mask, np.float32)
    rgb = _own_colours(whole[..., :3], mask)
    alpha = np.rint(mask * whole[..., 3]).astype(np.uint8)
    out = np.dstack([np.where(alpha[..., None] > 0, rgb, 0).astype(np.uint8), alpha])
    out = Image.fromarray(out, "RGBA")
    if behind is None:
        return out
    base = Image.new("RGBA", im.size, tuple(behind) + (255,))
    base.alpha_composite(out)
    return base.convert("RGB")


def holds_clear(path):
    """Whether a picture file named like *path* can be see-through."""
    return os.path.splitext(path)[1].lower() not in SOLID_EXTS


def claim(project, source, ext):
    """A new, empty file in the project's "Cut outs" folder for the subject of *source*.  No file there is touched."""
    folder = os.path.join(project, CUTOUTS_DIR)
    os.makedirs(folder, exist_ok=True)
    base = os.path.splitext(os.path.basename(source))[0][:80].rstrip()
    if not base.endswith("(cut out)"):
        base += " (cut out)"
    n = 1
    while True:
        path = os.path.join(folder, "%s%s%s" % (base, "" if n == 1 else " %d" % n, ext))
        try:
            os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
            return path
        except FileExistsError:
            n += 1


def drop(*paths):
    """Remove the files *paths*, those that are there."""
    for p in paths:
        try:
            os.remove(p)
        except OSError:
            pass


def save(im, project, source):
    """Save the cut *im* of the picture *source* in *project*: the new file's path."""
    path = claim(project, source, ".png")
    part = path + ".part"
    try:
        im.save(part, "PNG", optimize=True)
        os.replace(part, path)
    except BaseException:
        drop(part, path)
        raise
    return path


# -------------------------------------------------------------------- the clip
_SQUARE = "scale=w='max(2,round(iw*sar))':h=ih:flags=lanczos,setsar=1"


def _ffmpeg():
    found = video.find_ffmpeg()
    if not found:
        raise CutoutError("Cutting out a clip needs ffmpeg, and PAD cannot find it.")
    return found


def plan_clip(source, slot=(0, 0), slot_fps=0.0):
    """What cutting the clip *source* takes: ``{"w", "h", "fps", "seconds", "frames", "alpha", "reader"}``.  It is made
    no bigger and no faster than its *slot* shows it: every frame costs seconds."""
    from . import clip_cut
    try:
        got = clip_cut.read(source)
    except clip_cut.CutError as e:
        raise CutoutError(str(e)) from e
    info = video.detect_video_info(source)
    fps = float(getattr(info, "fps", 0) or 0) or 30.0
    if slot_fps and slot_fps > 0:
        fps = min(fps, float(slot_fps))
    w, h = got["w"], got["h"]
    k = min(1.0, max(slot[0] / w, slot[1] / h)) if slot[0] > 0 and slot[1] > 0 else 1.0
    alpha = bool(info is not None and info.has_alpha)
    return {"w": max(2, round(w * k / 2) * 2), "h": max(2, round(h * k / 2) * 2), "fps": fps, "seconds": got["seconds"],
            "frames": max(1, int(round(got["seconds"] * fps))), "alpha": alpha,
            "reader": video.alpha_reader_args(info) if alpha else []}


def _frames(source, plan, extra=(), before=()):
    return subprocess.Popen(
        [_ffmpeg(), "-v", "error", "-nostdin"] + list(plan["reader"]) + list(before)
        + ["-i", os.path.abspath(source), "-map", "0:V:0", "-an", "-vf",
           "%s,scale=%d:%d:flags=lanczos,fps=%.6f,format=rgba" % (_SQUARE, plan["w"], plan["h"], plan["fps"])]
        + list(extra) + ["-f", "rawvideo", "-"],
        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, creationflags=video._CREATE_FLAGS)


def clip_frame(source, plan, share=0.5):
    """One RGBA frame of the clip, *share* of the way in."""
    from PIL import Image
    want = plan["w"] * plan["h"] * 4
    for at in (plan["seconds"] * share, 0.0):
        p = _frames(source, plan, ["-frames:v", "1"], ["-ss", "%.3f" % at])
        raw = p.communicate(timeout=120)[0]
        if len(raw) >= want:
            return Image.frombytes("RGBA", (plan["w"], plan["h"]), raw[:want])
    raise CutoutError("This file has no picture PAD can read.")


def cut_clip(source, project, plan, files, progress=None, cancel=lambda: False):
    """Cut the subject out of every frame of the clip *source*: the new see-through .mov in *project*, with the clip's
    own sound and timing.  Raises :class:`Cancelled` when *cancel* says so, and then leaves no file.  *progress* is
    told ``(frames done, seconds a frame takes)``."""
    from PIL import Image
    size, want = (plan["w"], plan["h"]), plan["w"] * plan["h"] * 4
    path = claim(project, source, ".mov")
    part = path + ".part.mov"
    reader = writer = None
    done, n, last, cut, took = False, 0, None, None, []
    err = tempfile.TemporaryFile()
    try:
        with Running(files, cancel) as helper:
            reader = _frames(source, plan)
            writer = subprocess.Popen(
                [_ffmpeg(), "-v", "error", "-nostdin", "-y", "-f", "rawvideo", "-pix_fmt", "rgba", "-s", "%dx%d" % size,
                 "-r", "%.6f" % plan["fps"], "-i", "-", "-i", os.path.abspath(source), "-map", "0:v:0", "-map", "1:a:0?",
                 "-map_metadata", "-1", "-c:v", "prores_ks", "-profile:v", "4444", "-pix_fmt", "yuva444p10le",
                 "-alpha_bits", "16", "-c:a", "pcm_s16le", part],
                stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=err, creationflags=video._CREATE_FLAGS)
            while True:
                raw = reader.stdout.read(want)
                if len(raw) < want:
                    break
                if cancel():
                    raise Cancelled()
                if raw != last:                 # a still stretch is worked out once
                    im = Image.frombytes("RGBA", size, raw)
                    t0 = time.monotonic()
                    cut = matte(im, settled(helper.mask(im))).tobytes()
                    took = (took + [time.monotonic() - t0])[-8:]
                    last = raw
                try:
                    writer.stdin.write(cut)
                except OSError:
                    break                       # the writer says why, below
                n += 1
                if progress:
                    progress(n, sum(took) / len(took))
            if reader.wait(30) and n < plan["frames"] - 2:
                raise CutoutError("The clip could not be read to its end.")
            try:
                writer.stdin.close()
            except OSError:
                pass
            while writer.poll() is None:
                if cancel():
                    raise Cancelled()
                time.sleep(0.05)
        err.seek(0)
        said = err.read().decode("utf-8", "replace").strip().splitlines()
        if writer.returncode or not n or not video.probe_video_duration(part):
            raise CutoutError("The cut out clip could not be saved.%s" % (" " + said[-1] if said else ""))
        os.replace(part, path)
        done = True
    finally:
        for p in (reader, writer):
            if p is not None:
                if p.poll() is None:
                    p.kill()
                    p.wait()
                for f in (p.stdin, p.stdout):
                    try:
                        if f is not None:
                            f.close()
                    except OSError:
                        pass
        err.close()
        if not done:
            drop(part, path)
    return path


if __name__ == "__main__":
    sys.exit(worker_main(sys.argv[1:]))
