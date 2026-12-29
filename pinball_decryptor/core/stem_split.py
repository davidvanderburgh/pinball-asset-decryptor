"""Split a song into its vocals and its music, on this PC (PAD-2286).

The model is Meta's Demucs v4 (the vocals specialist of ``htdemucs_ft``) as an
ONNX file, run by Microsoft's onnxruntime.  Both are pinned downloads
(:mod:`core.payloads`), fetched on first use.  onnxruntime is used through its
C interface with ctypes, not through its Python package: the package needs a
build per Python version, while the native library is one file per platform and
works with whatever Python the app runs on.

The music is the song minus the vocals, sample by sample, so the two parts
always add back up to the song.

The work runs in a helper process (``--stem-worker``): the model's memory goes
back to the PC when it ends, and Cancel is ending it.  The helper prints one
JSON line per step; it quits by itself when the app that started it is gone.
"""

import json
import os
import platform
import queue
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import wave
import zipfile

from . import payloads
from .checksums import SPLIT_SONGS_DIR

RATE = 44100
#: The model's input length, samples (7.8 s).
SEGMENT = 343980
#: How much two neighbouring segments share, samples.
OVERLAP = SEGMENT // 4
#: Where the vocals are among the model's four outputs.
VOCALS = 3
PARTS = ("vocals", "instrumental")
INDEX = ".parts.json"

MODEL_KEY = "stem-model"
#: platform: (the library inside the pinned archive, its size, its SHA-256)
LIBRARIES = {
    "win-x64": (
        "onnxruntime/capi/onnxruntime.dll", 15709728,
        "462ea8e85b881b26388c595f96b1b9b39e57565aa4725fe29136695c1ead179f"),
    "linux-x64": (
        "onnxruntime-linux-x64-1.23.2/lib/libonnxruntime.so.1.23.2", 22326072,
        "13ab8084954fa4a47c777880180b90810d6020f021441395712b48a75b74c68b"),
    "linux-arm64": (
        "onnxruntime-linux-aarch64-1.23.2/lib/libonnxruntime.so.1.23.2",
        18693384,
        "648ffa64fbe027ae27139109410900cf776a030dec2dbbac51053318cc44c286"),
    "mac-arm64": (
        "./onnxruntime-osx-arm64-1.23.2/lib/libonnxruntime.1.23.2.dylib",
        35138784,
        "d306d2bc768540766c7ed8a1e0ff05d2870c77a934ebeee4a7bafa1b732ef299"),
    "mac-x64": (
        "./onnxruntime-osx-x86_64-1.23.2/lib/libonnxruntime.1.23.2.dylib",
        39742608,
        "8c9c78de65ea3786f987c0d980e9c1b13a3a5fbc6b3e2965ba05b450e6e4c054"),
}
#: The oldest macOS the pinned library starts on.
MAC_MIN = (13, 4)


class SplitError(RuntimeError):
    """The split cannot be done; the text is for the user."""


class Cancelled(Exception):
    """The user stopped it; nothing is left behind."""
    #: How long the helper had said nothing by then, seconds.
    silent = 0


# ---------------------------------------------------------------- the download
def platform_key():
    """Which :data:`LIBRARIES` row this app's own process needs, or None."""
    if sys.platform == "win32":
        return "win-x64" if sys.maxsize > 2 ** 32 else None
    machine = platform.machine().lower()
    arch = {"x86_64": "x64", "amd64": "x64", "arm64": "arm64",
            "aarch64": "arm64"}.get(machine)
    system = {"linux": "linux", "darwin": "mac"}.get(sys.platform)
    key = "%s-%s" % (system, arch)
    return key if key in LIBRARIES else None


def mac_too_old():
    try:
        have = tuple(int(x) for x in platform.mac_ver()[0].split(".")[:2])
    except ValueError:
        have = ()
    return bool(have) and have < MAC_MIN


def problem():
    """Why a song cannot be split on this PC, or "" when it can."""
    key = platform_key()
    if key is None:
        return "Splitting a song does not work on this kind of computer."
    if key.startswith("mac") and mac_too_old():
        return "Splitting a song needs macOS %d.%d or newer." % MAC_MIN
    from .audio import find_ffmpeg
    if not find_ffmpeg():
        return "Splitting a song needs ffmpeg, and PAD cannot find it."
    return ""


def _payloads(key):
    return (payloads.HOST_PAYLOADS[MODEL_KEY],
            payloads.HOST_PAYLOADS["onnxruntime-" + key])


def library_path(key=None):
    """Where the unpacked onnxruntime library is kept.  In a folder of its
    own: a cache prune only judges files named the way downloads are."""
    key = key or platform_key()
    member, _size, sha = LIBRARIES[key]
    return os.path.join(payloads.cache_root(), "stem_split-" + sha[:12],
                        member.rsplit("/", 1)[-1])


def _sized(path, size):
    try:
        return os.path.getsize(path) == size
    except OSError:
        return False


def _missing(key):
    model, runtime = _payloads(key)
    out = []
    if not _sized(payloads.cache_path(model), model.size):
        out.append(model)
    if not _sized(library_path(key), LIBRARIES[key][1]):
        out.append(runtime)
    return out


def download_size():
    """Bytes a split would download first; 0 once everything is here."""
    from . import stem_card
    key = platform_key()
    if not key:
        return 0
    return sum(p.size for p in _missing(key)) + stem_card.download_size()


def _unpack(archive, key, what="song splitter"):
    """Take the one library out of the pinned *archive*, checked."""
    return unpack_member(archive, *LIBRARIES[key], library_path(key), what)


def unpack_member(archive, member, size, sha, dest, what):
    """The file *member* of *archive* as *dest*, checked."""
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    part = dest + ".part"
    try:
        if archive.endswith(".whl"):
            with zipfile.ZipFile(archive) as z, z.open(member) as src, \
                    open(part, "wb") as out:
                shutil.copyfileobj(src, out)
        else:
            with tarfile.open(archive, "r:gz") as t:
                src = t.extractfile(member)
                with src, open(part, "wb") as out:
                    shutil.copyfileobj(src, out)
        if not _sized(part, size) or payloads.file_sha256(part) != sha:
            raise SplitError("The downloaded %s is damaged. Try again." % what)
        os.replace(part, dest)
    except (OSError, KeyError, zipfile.BadZipFile, tarfile.TarError) as e:
        raise SplitError("The %s could not be unpacked: %s"
                         % (what, e)) from e
    finally:
        try:
            os.remove(part)
        except OSError:
            pass
    return dest


def ensure(progress=None, cancel=None, log=None):
    """``(library, model)`` on disk, exactly the pinned files, downloading
    what is missing.  *progress(done, total)* counts bytes over both, and
    over what a graphics card needs when this PC has one that can help."""
    from . import stem_card
    key = platform_key()
    if key is None:
        raise SplitError(problem())
    if not download_size() and progress:
        progress(1, 1)
    extra = stem_card.download_size()
    seen = [0]

    def _step(done, total):
        seen[0] = total
        if progress:
            progress(done, total + (extra if total > 1 else 0))

    def _card_step(done, _total):
        if progress:
            progress(seen[0] + done, seen[0] + extra)
    lib, paths = fetch([_payloads(key)[0]], key, "song splitter", _step,
                       cancel, log)
    if extra:
        stem_card.fetch(_card_step, cancel, log)
    return lib, paths[0]


def fetch(models, key, what, progress=None, cancel=None, log=None):
    """``(library, [a path for each of models])``: the onnxruntime library for
    *key* and the pinned *models*, checked, downloading what is missing.
    *what* names the feature in the messages (PAD-2285 uses this too)."""
    runtime = payloads.HOST_PAYLOADS["onnxruntime-" + key]
    member_sha = LIBRARIES[key][2]
    lib = library_path(key)
    need_lib = not (os.path.isfile(lib)
                    and payloads.file_sha256(lib) == member_sha)
    todo = [m for m in models
            if not payloads.verify(payloads.cache_path(m), m)[0]] \
        + ([runtime] if need_lib else [])
    if todo and os.environ.get("PAD_NO_TOOL_DOWNLOAD"):
        raise SplitError("The %s is not on this PC, and downloads "
                         "are switched off (PAD_NO_TOOL_DOWNLOAD)." % what)
    total = sum(p.size for p in todo)
    before = 0
    for p in todo:
        def _step(done, _size, base=before):
            if progress:
                progress(base + done, total)
        try:
            path = payloads.ensure_cached(p, log=log, progress=_step,
                                          cancel=cancel)
        except payloads.DownloadCancelled:
            raise Cancelled() from None
        except OSError as e:
            raise SplitError("The %s could not be saved: %s"
                             % (what, e)) from e
        except RuntimeError as e:
            raise SplitError(str(e)) from e
        before += p.size
        if p is runtime:
            _unpack(path, key, what)
            try:
                os.remove(path)         # only the library is ever used
            except OSError:
                pass
    return lib, [payloads.cache_path(m) for m in models]


# --------------------------------------------------------- the project's parts
def folder_for(project):
    return os.path.join(project, SPLIT_SONGS_DIR)


def _same(a, b):
    return os.path.normcase(os.path.abspath(a)) \
        == os.path.normcase(os.path.abspath(b))


def _index(folder):
    try:
        with open(os.path.join(folder, INDEX), encoding="utf-8") as f:
            songs = json.load(f)["songs"]
    except (OSError, ValueError, KeyError, TypeError):
        return []
    return [s for s in songs if isinstance(s, dict)
            and all(isinstance(s.get(k), str) for k in ("source",) + PARTS)] \
        if isinstance(songs, list) else []


def _stamp(path):
    st = os.stat(path)
    return [st.st_size, st.st_mtime_ns]


def find_parts(project, src):
    """The parts *src* was already split into, as ``{"source", "vocals",
    "instrumental"}`` paths, or None.  *src* may be one of the parts itself:
    a row that already uses one can then switch to the other."""
    folder = folder_for(project)
    for s in _index(folder):
        got = {p: os.path.join(folder, os.path.basename(s[p])) for p in PARTS}
        if not all(os.path.isfile(p) for p in got.values()):
            continue
        mine = any(_same(src, p) for p in got.values())
        if not mine:
            try:
                mine = _same(src, s["source"]) and _stamp(src) == s.get("stamp")
            except OSError:
                mine = False
        if mine:
            return dict(got, source=s["source"], quiet=bool(s.get("quiet")))
    return None


def _part_names(folder, src):
    base = os.path.splitext(os.path.basename(src))[0]
    base = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", base)[:120].strip(" .") \
        or "Song"
    n = 1
    while True:
        tail = "" if n == 1 else " %d" % n
        names = {p: "%s%s (%s).wav" % (base, tail, p) for p in PARTS}
        if not any(os.path.exists(os.path.join(folder, v))
                   for v in names.values()):
            return names
        n += 1


def _remember(folder, src, stamp, names, quiet):
    songs = [s for s in _index(folder)
             if all(os.path.isfile(os.path.join(folder, s[p])) for p in PARTS)]
    songs.append(dict(names, source=os.path.abspath(src), stamp=stamp,
                      quiet=quiet))
    tmp = os.path.join(folder, INDEX + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump({"songs": songs}, f, indent=1, ensure_ascii=False)
    os.replace(tmp, os.path.join(folder, INDEX))


# ------------------------------------------------------------------- the split
def _worker_command():
    """What starts the helper: this app itself when frozen, else the app's
    own Python (its console one: pythonw has no pipes to talk through)."""
    exe = sys.executable
    if getattr(sys, "frozen", False):
        return [exe, "--stem-worker"], None
    if os.path.basename(exe).lower() == "pythonw.exe":
        exe = os.path.join(os.path.dirname(exe), "python.exe")
    root = os.path.dirname(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))))
    return [exe, "-m", "pinball_decryptor.core.stem_split"], root


def _rmtree(path):
    for i in range(20):
        shutil.rmtree(path, ignore_errors=True)
        if not os.path.exists(path):
            return
        time.sleep(0.1)


def _sweep(folder):
    """Clear what a split left when the PC went off half way."""
    try:
        names = os.listdir(folder)
    except OSError:
        return
    for n in names:
        p = os.path.join(folder, n)
        try:
            if n.startswith(".split-") and time.time() - os.path.getmtime(p) > 86400:
                shutil.rmtree(p, ignore_errors=True)
        except OSError:
            pass


def split(src, project, library, model, progress=None, cancel=None,
          log=None):
    """Split *src* into two WAV files in the project's "Split songs" folder.

    Returns what :func:`find_parts` does.  *progress(fraction)* goes 0 to 1.
    Raises :class:`SplitError`, or :class:`Cancelled` within a moment of
    *cancel()* saying so; either way no half-made file stays."""
    try:
        stamp = _stamp(src)
    except OSError as e:
        raise SplitError("The sound cannot be read: %s" % e) from e
    folder = folder_for(project)
    made = not os.path.isdir(folder)
    try:
        os.makedirs(folder, exist_ok=True)
        _sweep(folder)
        tmp = tempfile.mkdtemp(prefix=".split-", dir=folder)
    except OSError as e:
        raise SplitError("The project folder cannot be written: %s" % e) from e
    ok = False
    try:
        from . import stem_card
        info = stem_card.split(src, tmp, model, progress, cancel, log)
        if info is None:
            info = _run_worker(src, tmp, library, model, progress, cancel)
        names = _part_names(folder, src)
        from .audio_slots import replace_with_retry
        try:
            for p in PARTS:
                replace_with_retry(os.path.join(tmp, p + ".wav"),
                                   os.path.join(folder, names[p]))
            _remember(folder, src, stamp, names, bool(info.get("quiet")))
        except OSError as e:
            for p in PARTS:
                try:
                    os.remove(os.path.join(folder, names[p]))
                except OSError:
                    pass
            raise SplitError("The parts could not be saved: %s" % e) from e
        ok = True
        return find_parts(project, src) or dict(
            {p: os.path.join(folder, names[p]) for p in PARTS},
            source=os.path.abspath(src), quiet=bool(info.get("quiet")))
    finally:
        _rmtree(tmp)
        if made and not ok:
            try:
                os.rmdir(folder)
            except OSError:
                pass


class CardFailed(Exception):
    """The graphics card could not do it; the processor still can."""

    def __init__(self, why, again=False):
        """*again*: it was not the card's fault."""
        super().__init__(why)
        self.again = again


def _run_worker(src, tmp, library, model, progress, cancel, card=None,
                patience=None):
    """Run the helper to its end.  With *card* (its number) the work is done
    on that graphics card, and what goes wrong there is a
    :class:`CardFailed`, as is no word from the helper for *patience*
    seconds."""
    cmd, cwd = _worker_command()
    flags = 0
    if sys.platform == "win32":
        flags = (subprocess.CREATE_NO_WINDOW
                 | subprocess.BELOW_NORMAL_PRIORITY_CLASS)
    lines = queue.Queue()
    with open(os.path.join(tmp, "errors.txt"), "wb") as err:
        try:
            proc = subprocess.Popen(
                cmd + [library, model, os.path.abspath(src), tmp]
                + ([] if card is None else [str(card)]),
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=err,
                cwd=cwd, creationflags=flags)
        except OSError as e:
            raise SplitError("The song splitter did not start: %s" % e) from e

        def _read():
            for line in proc.stdout:
                lines.put(line)
            lines.put(None)
        threading.Thread(target=_read, daemon=True,
                         name="pad-split-read").start()
        gone = False
        heard = time.monotonic()
        try:
            while True:
                if cancel and cancel():
                    gone = True
                    stopped = Cancelled()
                    stopped.silent = time.monotonic() - heard
                    raise stopped
                try:
                    line = lines.get(timeout=0.1)
                except queue.Empty:
                    if patience and time.monotonic() - heard > patience:
                        gone = True
                        raise CardFailed("no answer for %d seconds" % patience)
                    continue
                heard = time.monotonic()
                if line is None:
                    break
                try:
                    msg = json.loads(line)
                except ValueError:
                    continue            # a library's own chatter
                if not isinstance(msg, dict):
                    continue
                if "card" in msg:
                    raise CardFailed(msg["card"], bool(msg.get("again")))
                if "error" in msg:
                    raise SplitError(msg["error"])
                if "done" in msg:
                    return msg
                if progress and "at" in msg:
                    progress(msg["at"])
        finally:
            if proc.poll() is None:
                try:
                    proc.wait(timeout=0 if gone else 2)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()
            for pipe in (proc.stdin, proc.stdout):
                try:
                    pipe.close()
                except (OSError, ValueError):
                    pass
    tail = ""
    try:
        with open(os.path.join(tmp, "errors.txt"), encoding="utf-8",
                  errors="replace") as f:
            tail = f.read().strip().splitlines()[-1:]
    except OSError:
        pass
    if card is not None:
        raise CardFailed("the helper stopped (exit %s)" % proc.returncode)
    raise SplitError("The song splitter stopped before it was done (exit %s). "
                     "This PC may be short of memory.%s"
                     % (proc.returncode, " " + tail[0] if tail else ""))


# ----------------------------------------------- the model without its last step
#: The model ends by turning a spectrum back into sound, done the slow way (a
#: 4096-point transform as a plain multiplication, and thousands of small steps
#: around it).  :func:`_to_sound` does the same with numpy (PAD-2334).  These
#: two values are what goes into that step: the spectrum, and the sound of the
#: model's other half, which is added to it.
SPECTRUM = (b"/Reshape_8_output_0", (1, 4, 2, 2, 2048, 336))
WAVE = (b"/Add_4_output_0", (1, 4, 2, SEGMENT))


def _varint(b, i):
    v = shift = 0
    while True:
        c = b[i]
        i += 1
        v |= (c & 127) << shift
        if c < 128:
            return v, i
        shift += 7


def _fields(b, i, end):
    """``(number, start, body, end)`` of each field of a protobuf message."""
    while i < end:
        start = i
        tag, i = _varint(b, i)
        kind = tag & 7
        if kind == 2:
            n, body = _varint(b, i)
            i = body + n
        elif kind == 0:
            body = i
            _v, i = _varint(b, i)
        elif kind in (1, 5):
            body = i
            i += 8 if kind == 1 else 4
        else:
            raise ValueError("not an ONNX file")
        if i > end:
            raise ValueError("cut short")
        yield tag >> 3, start, body, i


def _field(number, body):
    def _enc(v):
        out = bytearray()
        while v > 127:
            out.append(v & 127 | 128)
            v >>= 7
        return bytes(out + bytes([v]))
    if isinstance(body, int):
        return _enc(number << 3) + _enc(body)
    return _enc(number << 3 | 2) + _enc(len(body)) + body


def ending_at(model, outputs):
    """The ONNX file *model* (bytes) as a smaller one that ends at *outputs*
    (``(name, shape)``, float32), without the steps and weights only its old
    outputs needed."""
    return cut(model, outputs)[0]


def cut(model, outputs, known=None):
    """:func:`ending_at`, and starting later too: *known* ({name: shape}) are
    values the caller has already.  Returns the smaller file and the names of
    the known values it takes in."""
    b = memoryview(model)
    # ModelProto.graph = 7; GraphProto: node 1, initializer 5, input 11,
    # output 12, value_info 13; NodeProto: input 1, output 2; TensorProto.name = 8
    graphs = [f for f in _fields(b, 0, len(b)) if f[0] == 7]
    if len(graphs) != 1:
        raise ValueError("not an ONNX file")
    _n, start, body, end = graphs[0]
    parts = list(_fields(b, body, end))
    need = {name for name, _shape in outputs}
    made, keep, used = set(), set(), set()
    for number, at, s, e in reversed(parts):    # a step follows its inputs
        if number != 1:
            continue
        names = {1: set(), 2: set()}
        for k, _a, ks, ke in _fields(b, s, e):
            if k in names:
                names[k].add(bytes(b[ks:ke]))
        if names[2] & need:
            keep.add(at)
            made |= names[2]
            used |= names[1] & set(known or ())
            need |= names[1] - used
    if not all(name in made for name, _shape in outputs):
        raise ValueError("a different model")
    out = []
    for number, at, s, e in parts:
        if number in (12, 13) or number == 1 and at not in keep \
                or number == 11 and known:
            continue
        if number == 5 and not any(
                k == 8 and bytes(b[ks:ke]) in need
                for k, _a, ks, ke in _fields(b, s, e)):
            continue
        out.append(b[at:e])
    used = sorted(used)
    for number, ends in ((11, [(n, known[n]) for n in used]), (12, outputs)):
        for name, shape in ends:
            dims = b"".join(_field(1, _field(1, d)) for d in shape)
            kind = _field(1, _field(1, 1) + _field(2, dims))
            out.append(_field(number, _field(1, name) + _field(2, kind)))
    return b"".join([b[:start], _field(7, b"".join(out)), b[end:]]), used


def _to_sound(z):
    """The model's own last step: *z* (channels, real/imaginary, 2048, 336)
    as sound, (channels, SEGMENT)."""
    import numpy as np
    size, hop, frames = 4096, 1024, 340
    window = 0.5 - 0.5 * np.cos(2 * np.pi * np.arange(size) / size)
    total = (frames - 1) * hop + size
    s = np.zeros((len(z), frames, size // 2 + 1), np.complex64)
    s[:, 2:338, :2048] = (z[:, 0] + 1j * z[:, 1]).swapaxes(1, 2)
    parts = (np.fft.irfft(s, size) * (window * 64)).astype(np.float32)
    y = np.zeros((len(z), total), np.float32)
    weight = np.zeros(total)
    for i in range(frames):
        y[:, i * hop:i * hop + size] += parts[:, i]
        weight[i * hop:i * hop + size] += window ** 2
    a = 3 * hop + size // 8
    return y[:, a:a + SEGMENT] / weight[a:a + SEGMENT].astype(np.float32)


def joined(z, wave_part):
    """The vocals, (2, SEGMENT), of the values :data:`SPECTRUM` and
    :data:`WAVE`."""
    return _to_sound(z[0, VOCALS]) + wave_part[0, VOCALS]


def _open_model(library, model):
    """The model ready to run: without its slow last step, or as it is should
    that not work."""
    try:
        with open(model, "rb") as f:
            short = ending_at(f.read(), (SPECTRUM, WAVE))
        ort = _Ort(library, short, _threads())
        ort.short = True
        return ort
    except (OSError, ValueError, IndexError, RuntimeError):
        return _Ort(library, model, _threads())


# ------------------------------------------------------------------ the helper
class _Ort:
    """The few onnxruntime calls a run needs, through its C interface.

    ``OrtApi`` is a table of functions whose order never changes; the numbers
    are positions in it (onnxruntime_c_api.h, API version 23)."""

    VERSION = 23
    AT = {"message": 2, "env": 3, "session": 7, "bytes": 8, "run": 9, "options": 10,
          "no_pattern": 17, "no_arena": 19, "threads": 24, "tensor": 49, "data": 51,
          "memory": 69, "free_status": 93, "free_session": 95, "free_value": 96}
    #: The type numbers of ONNXTensorElementDataType.
    KINDS = {"float32": 1, "int32": 6, "int64": 7}

    #: The model is the one :func:`ending_at` made.
    short = False
    #: Keep freed memory for the next run: faster, and more of it is held.
    arena = False

    def __init__(self, library, model, threads):
        """*model* is a path, or the file's bytes."""
        import ctypes as C
        self.C = C
        self.lib = C.CDLL(library)
        self.lib.OrtGetApiBase.restype = C.c_void_p
        base = C.cast(self.lib.OrtGetApiBase(), C.POINTER(C.c_void_p))
        api = C.CFUNCTYPE(C.c_void_p, C.c_uint32)(base[0])(self.VERSION)
        if not api:
            raise RuntimeError("this onnxruntime is too old")
        self.api = C.cast(api, C.POINTER(C.c_void_p))
        P, I = C.c_void_p, C.c_int
        self.env, self.session, self.memory = P(), P(), P()
        options = P()
        self._call("env", (I, C.c_char_p, P), 3, b"pad", C.byref(self.env))
        self._call("options", (P,), C.byref(options))
        self._call("threads", (P, I), options, threads)
        if not self.arena:
            self._call("no_arena", (P,), options)
        self._prepare(options)
        if isinstance(model, bytes):
            self._call("bytes", (P, C.c_char_p, C.c_size_t, P, P), self.env,
                       model, len(model), options, C.byref(self.session))
        else:
            if os.name == "nt":
                path, kind = model, C.c_wchar_p
            else:
                path, kind = os.fsencode(model), C.c_char_p
            self._call("session", (P, kind, P, P), self.env, path, options,
                       C.byref(self.session))
        # OrtDeviceAllocator, OrtMemTypeDefault
        self._call("memory", (I, I, P), 0, 0, C.byref(self.memory))

    def _prepare(self, options):
        """More settings for the session, before the model is opened."""

    def close(self):
        """Give the model's memory back.  Not usable afterwards."""
        if self.session:
            self._free("free_session", self.session)
            self.session = self.C.c_void_p()

    def _call(self, name, types, *args):
        C = self.C
        self._check(
            C.CFUNCTYPE(C.c_void_p, *types)(self.api[self.AT[name]])(*args))

    def _check(self, status):
        C = self.C
        if status:
            text = C.CFUNCTYPE(C.c_char_p, C.c_void_p)(
                self.api[self.AT["message"]])(status)
            text = (text or b"").decode("utf-8", "replace")
            self._free("free_status", status)
            raise RuntimeError(text)

    def _free(self, name, what):
        C = self.C
        C.CFUNCTYPE(None, C.c_void_p)(self.api[self.AT[name]])(what)

    def infer(self, name, x, out, shape):
        """Run the model on *x* (float32 or int64) as input *name*; its
        output *out* as float32 of *shape*."""
        return self.infer_all(name, x, [(out, shape)])[0]

    def infer_all(self, name, x, wanted):
        """:meth:`infer` for several outputs, ``(name, shape)`` each."""
        return self.run([(name, x)], wanted)

    def run(self, feeds, wanted, held=None):
        """:meth:`infer_all` for several inputs, ``(name, array)`` each.
        With the list *held* the results are not copied: they stay good until
        :meth:`let_go` of what this adds to it."""
        import numpy as np
        count = len(wanted)
        C, P, N = self.C, self.C.c_void_p, self.C.c_size_t
        feeds = [(n, np.ascontiguousarray(x)) for n, x in feeds]
        values = (P * len(feeds))()
        outs = (P * count)()
        try:
            for i, (_name, x) in enumerate(feeds):
                kind = self.KINDS[x.dtype.name]
                dims = (C.c_int64 * x.ndim)(*x.shape)
                value = P()
                self._call("tensor", (P, P, N, P, N, C.c_int, P), self.memory,
                           x.ctypes.data, x.nbytes, C.cast(dims, P), x.ndim,
                           kind, C.byref(value))
                values[i] = value.value
            self._call("run", (P, P, P, P, N, P, N, P), self.session, None,
                       C.cast((C.c_char_p * len(feeds))(
                           *[f[0] for f in feeds]), P),
                       C.cast(values, P), len(feeds),
                       C.cast((C.c_char_p * count)(*[w[0] for w in wanted]),
                              P), count,
                       C.cast(outs, P))
            got = []
            for value_out, (_name, shape) in zip(outs, wanted):
                data = P()
                self._call("data", (P, P), value_out, C.byref(data))
                got.append(np.ctypeslib.as_array(
                    C.cast(data, C.POINTER(C.c_float)), shape))
            if held is None:
                return [x.copy() for x in got]
            held += [value for value in outs]
            outs = ()
            return got
        finally:
            for value in list(values) + list(outs):
                if value:
                    self._free("free_value", value)

    def let_go(self, held):
        """Free the results :meth:`run` left in the list *held*."""
        while held:
            self._free("free_value", held.pop())

    def vocals(self, mix):
        """The vocals of one segment: float32 (2, SEGMENT) in and out."""
        import numpy as np
        x = np.ascontiguousarray(mix[None], np.float32)
        if self.short:
            return joined(*self.infer_all(b"mix", x, [SPECTRUM, WAVE]))
        return self.infer(b"mix", x, b"stems", (4, 2, x.shape[2]))[VOCALS]


def segments(total, size=SEGMENT, overlap=OVERLAP):
    """Where each segment starts.  The last one is moved back to end with the
    song, so the model hears real music there instead of padding."""
    if total <= size:
        return [0]
    step = size - overlap
    starts = list(range(0, total - size, step))
    return starts + [total - size]


def separate(infer, song, emit, size=SEGMENT, overlap=OVERLAP):
    """Run *infer* (2, size) -> (2, size) over *song* (samples, 2) and hand
    ``emit(start, vocals)`` the joined result in order, (n, 2) at a time.

    Neighbours are faded into each other; the song's own first and last
    samples are not faded, or they would be lost."""
    import numpy as np
    total = len(song)
    starts = segments(total, size, overlap)
    acc = np.zeros((2, size), np.float32)
    weight = np.zeros(size, np.float32)
    ramp = (np.arange(overlap, dtype=np.float32) + 1) / (overlap + 1)
    for i, at in enumerate(starts):
        end = min(at + size, total)
        chunk = np.zeros((2, size), np.float32)
        chunk[:, :end - at] = np.asarray(song[at:end], np.float32).T
        w = np.ones(size, np.float32)
        if i:
            w[:overlap] = ramp
        if i + 1 < len(starts):
            w[size - overlap:] = ramp[::-1]
        got = infer(chunk)
        if not np.isfinite(got).all():
            raise RuntimeError("the model gave no usable result")
        acc += got * w
        weight += w
        # everything before the next segment's start is final
        nxt = starts[i + 1] if i + 1 < len(starts) else end
        n = nxt - at
        emit(at, (acc[:, :n] / weight[:n]).T)
        acc[:, :size - n] = acc[:, n:].copy()
        acc[:, size - n:] = 0
        weight[:size - n] = weight[n:].copy()
        weight[size - n:] = 0


def to_parts(song, vocals):
    """16-bit ``(vocals, instrumental)`` of float samples; they add up to the
    16-bit song exactly wherever neither part clips."""
    import numpy as np
    mix = np.clip(np.rint(song * 32767.0), -32768, 32767).astype(np.int32)
    voc = np.clip(np.rint(vocals * 32767.0), -32768, 32767).astype(np.int32)
    inst = np.clip(mix - voc, -32768, 32767)
    return voc.astype("<i2"), inst.astype("<i2")


def _decode(src, dest):
    """*src* as raw 44.1 kHz stereo float samples in the file *dest*.  Piped
    through this process, so ffmpeg ends with it."""
    from .audio import find_ffmpeg, _CREATE_FLAGS
    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        raise SplitError("Splitting a song needs ffmpeg, and PAD cannot "
                         "find it.")
    with open(dest + ".log", "w+b") as err:
        proc = subprocess.Popen(
            [ffmpeg, "-v", "error", "-nostdin", "-i", src, "-vn", "-ac", "2",
             "-ar", str(RATE), "-f", "f32le", "-"], stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE, stderr=err, creationflags=_CREATE_FLAGS)
        with proc.stdout, open(dest, "wb") as out:
            shutil.copyfileobj(proc.stdout, out, 1 << 20)
        code = proc.wait()
        err.seek(0)
        said = err.read().decode("utf-8", "replace").strip().splitlines()
    size = os.path.getsize(dest)
    if size < 8 or (code and size < 8 * RATE // 10):
        raise SplitError("This file has no sound PAD can read.%s"
                         % (" " + said[-1] if said else ""))


def _writer(path):
    w = wave.open(path, "wb")
    w.setnchannels(2)
    w.setsampwidth(2)
    w.setframerate(RATE)
    return w


def split_files(infer, src, tmp, say):
    """Decode *src* and write ``vocals.wav`` and ``instrumental.wav`` in
    *tmp*; *say(dict)* reports.  Song-length independent memory: the decoded
    song stays on disk."""
    import numpy as np
    raw = os.path.join(tmp, "song.f32")
    _decode(src, raw)
    total = os.path.getsize(raw) // 8
    song = np.memmap(raw, "<f4", "r", shape=(total, 2))
    power = {"mix": 0.0, "voc": 0.0}
    with _writer(os.path.join(tmp, "vocals.wav")) as voc, \
            _writer(os.path.join(tmp, "instrumental.wav")) as inst:
        def _emit(at, vocals):
            mix = np.nan_to_num(np.asarray(song[at:at + len(vocals)]))
            v, i = to_parts(mix, vocals)
            voc.writeframesraw(v.tobytes())
            inst.writeframesraw(i.tobytes())
            power["mix"] += float((mix.astype(np.float64) ** 2).sum())
            power["voc"] += float((vocals.astype(np.float64) ** 2).sum())
            say({"at": round((at + len(vocals)) / total, 4)})
        separate(infer, song, _emit)
    # vocals 35 dB or more under the song: there is no singing to speak of
    say({"done": True,
         "quiet": power["voc"] < power["mix"] * 10 ** -3.5 or not power["mix"]})


def _threads():
    """Half the logical processors (the real cores on most PCs), 1 to 8."""
    return min(8, max(1, (os.cpu_count() or 2) // 2))


def _wait_for_app():
    """Return once the app has gone: it holds the other end of our stdin."""
    if sys.platform != "win32":
        try:
            while os.read(0, 1):
                pass
        except OSError:
            pass
        return
    # Look, never read: on Windows a read waiting on stdin holds up every
    # other use of it, and libraries look at stdin while they load (numpy
    # hung there for good).
    import ctypes
    import msvcrt
    peek = ctypes.windll.kernel32.PeekNamedPipe
    peek.argtypes = [ctypes.c_void_p] * 2 + [ctypes.c_uint32] \
        + [ctypes.c_void_p] * 3
    handle = msvcrt.get_osfhandle(0)
    while peek(handle, None, 0, None, None, None):
        time.sleep(0.5)


def _worker_error(e):
    if isinstance(e, MemoryError):
        return {"error": "This PC does not have enough free memory to split a "
                         "song."}
    return {"error": "The song could not be split: %s" % e}


def worker_main(argv):
    """The helper process: ``library model source tmpdir``, and the graphics
    card's number when one does the work."""
    library, model, src, tmp = argv[:4]
    card = int(argv[4]) if len(argv) > 4 else None
    out = sys.stdout

    def _say(msg):
        out.write(json.dumps(msg) + "\n")
        out.flush()

    def _watch():
        _wait_for_app()
        if card is not None:            # the app was closed: no fault of the card
            from . import stem_card
            stem_card.finished()
        os._exit(3)
    threading.Thread(target=_watch, daemon=True).start()
    if hasattr(os, "nice"):
        try:
            os.nice(5)
        except OSError:
            pass
    try:
        if card is None:
            ort = _open_model(library, model)
        else:
            from . import stem_card
            ort = stem_card.open_model(library, model, tmp, card)
        _say({"at": 0})
        split_files(ort.vocals, src, tmp, _say)
    except SplitError as e:
        _say({"error": str(e)})
    except Exception as e:                              # noqa: BLE001
        if card is None:
            _say(_worker_error(e))
        else:
            from . import stem_card
            _say({"card": str(e) or type(e).__name__,
                  "again": stem_card.worth_another_try(e)})
    # not a normal exit: the watcher thread is still waiting
    out.flush()
    os._exit(0)


if __name__ == "__main__":
    worker_main(sys.argv[1:])
