"""Make a sound or a short piece of music from a description, on this PC
(PAD-2710).

audio.cpp (Apache 2.0) does the work, as a program of its own.  It runs Stable
Audio 3 Small, which comes in two: one makes effects, the other music.  Each is
fetched once, when its kind is first made; after that nothing goes over the
network, and the description never does.

It runs on the processor everywhere, never on a graphics card: three 20 second
takes are done in well under a minute on a fast PC.  A run makes all the takes,
and each is on disk as soon as it is done."""

import array
import atexit
import collections
import ctypes
import json
import os
import platform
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

from . import payloads, stem_split
from .checksums import MADE_SOUNDS_DIR
from .picture_maker import (Cancelled, MakeError, _SEXUAL, _lines, _memory,
                            _stamp, _to_come, _version, _write, keep_as, plain)

EFFECT, MUSIC = "effect", "music"
KINDS = (EFFECT, MUSIC)
#: How many a go makes to pick from.
TAKES = 3
#: Seconds a sound can be, and from where a slot is taken for music.
SHORTEST, LONGEST, MUSIC_FROM = 0.5, 120, 15

#: Seconds on eight threads: opening the model, a take of any length, and each
#: second of it.  Fewer threads take longer, by the power below.  Measured.
OPENING, A_TAKE, PER_SECOND, SPREAD = 3.0, 4.5, 0.35, 0.7
#: What a PC nobody has timed yet is given on top.
MARGIN = 1.5

#: The model starts an effect with up to a second of nothing, and a machine's
#: has to be there with the shot: an effect is made this much longer, starts
#: where it is first louder than its peak less so many dB, and is cut to the
#: length that was asked for.
LEAD, LEAD_DB = 1.0, 32

#: Bytes of memory below which the PC cannot hold the model.
LEAST = 3.5e9
#: The systems the makers' own builds run on.
MAC_MIN = (13, 3)
GLIBC_MIN = (2, 38)

LICENCE_URL = "https://stability.ai/community-license-agreement"
#: What the licence asks to be kept with the model.
NOTICE = "This Stability AI Model is licensed under the Stability AI " \
         "Community License, Copyright \u00a9 Stability AI Ltd. All Rights " \
         "Reserved\n\nPowered by Stability AI\n"

Files = collections.namedtuple("Files", "program model")


def offered(mfr):
    """Whether *mfr* has sounds to replace."""
    return bool(getattr(getattr(mfr, "capabilities", None), "replace_audio",
                        False))


def _system():
    """Which program this PC runs, or None."""
    key = stem_split.platform_key()
    # parity: the makers publish no stable build for Intel Macs
    return key if key in ("win-x64", "linux-x64", "linux-arm64",
                          "mac-arm64") else None


def problem():
    """Why this PC cannot do it, or ""."""
    key = _system()
    if key is None:
        if sys.platform == "darwin":
            return "Making sounds needs a Mac with an Apple chip."
        return "Making sounds does not work on this kind of computer."
    if key == "mac-arm64":
        have = _version(platform.mac_ver()[0])
        if have and have < MAC_MIN:
            return "Making sounds needs macOS %d.%d or newer." % MAC_MIN
    if key.startswith("linux"):
        name, have = platform.libc_ver()
        if name != "glibc" or _version(have) < GLIBC_MIN:
            return "Making sounds needs a newer Linux, such as Ubuntu 24.04."
        try:
            ctypes.CDLL("libgomp.so.1")
        except OSError:
            return "Making sounds needs the package libgomp1. Install it " \
                   "with your package manager, then try again."
    total = _memory()[0]
    if total and total < LEAST:
        return "Making sounds needs a computer with 4 GB of memory or " \
               "more. This one has %.0f GB." % (total / 1024 ** 3)
    return ""


def refusal(description):
    """Why *description* is not made, or ""."""
    # "cock a shotgun" is a sound
    s = re.sub(r"\bcock(?= (?:a|an|the|his|her|and|back|it)\b)", "",
               plain(description))
    if _SEXUAL.search(s):
        return "Sexual sounds are not made here. Describe something else."
    return ""


# ---------------------------------------------------------------- the download
def _pin(name):
    return payloads.HOST_PAYLOADS["sound-maker-" + name]


def _folder():
    """Where the program is unpacked, with our notes beside it."""
    return os.path.join(payloads.cache_root(), "sound_maker-"
                        + _pin("program-" + (_system() or "win-x64"))
                        .sha256[:12])


def _program():
    return os.path.join(_folder(), "program", "audiocpp_cli"
                        + (".exe" if sys.platform == "win32" else ""))


def _read(name):
    try:
        with open(os.path.join(_folder(), name), encoding="utf-8") as f:
            got = json.load(f)
        return got if isinstance(got, dict) else {}
    except (OSError, ValueError):
        return {}


def download_size(kind):
    """Bytes still to download before *kind* can be made; 0 once it is here."""
    key = _system()
    if key is None:
        return 0
    p = _pin(kind)
    size = 0 if stem_split._sized(payloads.cache_path(p), p.size) \
        else _to_come(p)
    if not os.path.isfile(_program()):
        size += _to_come(_pin("program-" + key))
    return size


def _members(path):
    """``(name, open it)`` for each plain file in the archive."""
    if zipfile.is_zipfile(path):
        with zipfile.ZipFile(path) as z:
            for m in z.infolist():
                if not m.is_dir():
                    yield m.filename.replace("\\", "/"), \
                        lambda m=m: z.open(m)
        return
    with tarfile.open(path) as t:
        for m in t:
            if m.isfile():
                yield m.name, lambda m=m: t.extractfile(m)


def _unpack(path):
    """The program, its libraries and its model descriptions; not the server
    and the tools.  Names are taken apart, so nothing lands elsewhere."""
    folder = os.path.dirname(_program())
    tmp = tempfile.mkdtemp(prefix="new-", dir=_folder())
    try:
        os.mkdir(os.path.join(tmp, "model_specs"))
        for name, opened in _members(path):
            name = re.sub(r"^\./", "", name)
            if not re.fullmatch(r"audiocpp_cli(\.exe)?|LICENSE"
                                r"|model_specs/\w[\w.+-]*\.json"
                                r"|\w[\w.+-]*\.(dll|dylib)"
                                r"|\w[\w.+-]*\.so[\d.]*", name):
                continue
            out = os.path.join(tmp, *name.split("/"))
            with opened() as src, open(out, "wb") as dst:
                shutil.copyfileobj(src, dst)
            os.chmod(out, 0o755)
        if not os.path.isfile(os.path.join(tmp, os.path.basename(_program()))):
            raise MakeError("The sound maker's download has no program in it.")
        shutil.rmtree(folder, ignore_errors=True)
        os.replace(tmp, folder)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def ensure(kind, progress=None, cancel=None, log=None):
    """The :data:`Files` that make *kind*, exactly the pinned ones,
    downloading what is missing.  *progress* gets ``(done, total)`` bytes."""
    key = _system()
    if key is None:
        raise MakeError(problem())
    need, root = download_size(kind), payloads.cache_root()
    model = _pin(kind)
    path = payloads.cache_path(model)
    try:
        os.makedirs(_folder(), exist_ok=True)
        free = shutil.disk_usage(root).free
        if need and free < need + 5e8:
            raise MakeError(
                "The sound maker needs %.1f GB of free space for its "
                "download, and the drive with %s has %.1f GB free."
                % ((need + 5e8) / 1e9, root, free / 1e9))
        if need and os.environ.get("PAD_NO_TOOL_DOWNLOAD"):
            raise MakeError("The sound maker is not on this PC, and "
                            "downloads are switched off "
                            "(PAD_NO_TOOL_DOWNLOAD).")
        come = 0

        def _get(p):
            """*p* in the cache, its download told as part of the whole."""
            nonlocal come
            held, mine = payloads.part_size(p), 0

            def _step(done, _size):
                nonlocal mine
                mine = max(0, done - held)      # what was left counts as here
                if progress and need:
                    progress(min(need, come + mine), need)
            got = payloads.ensure_cached(p, log=log, progress=_step,
                                         cancel=cancel)
            come += mine
            return got
        if not os.path.isfile(_program()):
            got = _get(_pin("program-" + key))
            _unpack(got)
            try:
                os.remove(got)
            except OSError:
                pass
        # reading 1.7 GB again at every go would take longer than a sound
        checked, name = _read("checked.json"), os.path.basename(path)
        try:
            good = checked.get(name) == _stamp(path)
        except OSError:
            good = False
        if not good:
            _get(model)
            checked[name] = _stamp(path)
            _write(os.path.join(_folder(), "checked.json"), checked)
    except payloads.DownloadCancelled:
        raise Cancelled() from None
    except (OSError, zipfile.BadZipFile, tarfile.TarError, EOFError) as e:
        raise MakeError("The sound maker could not be saved: %s" % e) from e
    except MakeError:
        raise
    except RuntimeError as e:
        raise MakeError(str(e)) from e
    return Files(os.path.abspath(_program()), os.path.abspath(path))


# -------------------------------------------------------------------- the time
def _pace():
    """How much longer than the measured PC this one takes: ``(times, known)``."""
    pace = _read("pace.json").get("pace")
    if isinstance(pace, (int, float)) and 0.05 < pace < 200:
        return float(pace), True
    return (8 / stem_split._threads()) ** SPREAD, False


def _learn(pace):
    """This go took *pace* times the measured PC.  A quicker go than the ones
    before is what the PC can do, and counts at once.  A slower one counts a
    quarter: a busy PC is not a slow one."""
    was, known = _pace()
    if known and pace > was:
        pace = was + (pace - was) / 4
    try:
        _write(os.path.join(_folder(), "pace.json"),
               {"pace": round(pace, 3)})
    except OSError:
        pass


def _a_take(seconds):
    return A_TAKE + PER_SECOND * seconds


def estimate(seconds, takes=TAKES):
    """About how many seconds *takes* of this length take here, without the
    download.  This PC's own goes say it once there were any."""
    pace, known = _pace()
    return (OPENING + takes * _a_take(seconds + LEAD)) * pace \
        * (1.1 if known else MARGIN)


# ------------------------------------------------------------------ the making
def clamp(seconds):
    return round(min(LONGEST, max(SHORTEST, float(seconds))), 2)


def _command(files, takes, out):
    return [files.program, "--task", "gen", "--family", "stable_audio",
            "--model", files.model, "--backend", "cpu",
            "--threads", str(stem_split._threads()),
            "--request-sequence", takes, "--peak-policy", "lookahead",
            "--metrics", "--log", "--out-dir", out]


def _licences(unpacked):
    """The model brings its licences and unpacks them when it runs: they stay
    beside it."""
    to = os.path.join(_folder(), "licences")
    if os.path.isdir(to) and os.path.isfile(os.path.join(to, "LICENSE.md")):
        return
    try:
        for d, _dirs, names in os.walk(unpacked):
            if "LICENSE.md" in names:
                os.makedirs(to, exist_ok=True)
                for n in ("LICENSE_GEMMA.md", "NOTICE", "LICENSE.md"):
                    if n in names:
                        shutil.copyfile(os.path.join(d, n),
                                        os.path.join(to, n))
                with open(os.path.join(to, "NOTICE"), "a",
                          encoding="utf-8") as f:
                    f.write("\n" + NOTICE)
                return
    except OSError:
        pass


def _at_once(path, seconds):
    """The effect in *path* starts right away and is *seconds* long."""
    with wave.open(path, "rb") as f:
        fmt = f.getparams()
        raw = f.readframes(fmt.nframes)
    if fmt.sampwidth != 2:
        return
    data = array.array("h", raw)
    if sys.byteorder == "big":
        data.byteswap()
    ch, want = fmt.nchannels, int(round(seconds * fmt.framerate))
    loud = max((max(data, default=0), -min(data, default=0))) \
        * 10 ** (-LEAD_DB / 20)
    first = next((i for i, v in enumerate(data) if v > loud or v < -loud), 0)
    # a few ms before it, so its first edge is whole; no further than the
    # part that was made on top
    start = max(0, min(first // ch - fmt.framerate // 200,
                       fmt.nframes - want))
    data = data[start * ch:(start + want) * ch]
    fade = min(len(data) // ch, fmt.framerate // 25)    # no click at the cut
    for i in range(fade):
        at = len(data) - (i + 1) * ch
        for c in range(ch):
            data[at + c] = int(data[at + c] * i / fade)
    if sys.byteorder == "big":
        data.byteswap()
    part = path + ".part"
    with wave.open(part, "wb") as f:
        f.setparams(fmt._replace(nframes=0))
        f.writeframes(data.tobytes())
    os.replace(part, path)


def make(description, seconds, folder, files, seed, on_take=None,
         progress=None, cancel=None, count=TAKES, kind=MUSIC):
    """*count* takes of *description*, *seconds* long, as WAV files in
    *folder*: their paths.  ``on_take(n, path)`` gets each as it is done, and
    ``progress(share, seconds left)`` runs by the clock in between."""
    want = clamp(seconds)
    seconds = min(LONGEST, want + LEAD) if kind == EFFECT else want
    out, temp = os.path.join(folder, "takes"), os.path.join(folder, "temp")
    asked = os.path.join(folder, "takes.json")
    os.makedirs(out, exist_ok=True)
    os.makedirs(temp, exist_ok=True)
    with open(asked, "w", encoding="utf-8") as f:
        json.dump([{"id": "take%d" % (n + 1), "text": description,
                    "options": {"duration_sec": "%g" % seconds,
                                "seed": str((seed + n) % (1 << 31))}}
                   for n in range(count)], f)
    # the program unpacks a few files of its own into the temp folder
    env = dict(os.environ, TEMP=temp, TMP=temp, TMPDIR=temp)
    flags = 0
    if sys.platform == "win32":
        flags = (subprocess.CREATE_NO_WINDOW
                 | subprocess.BELOW_NORMAL_PRIORITY_CLASS)
    try:
        proc = subprocess.Popen(
            _command(files, asked, out), stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=env,
            creationflags=flags, cwd=folder)
    except OSError as e:
        raise MakeError("The sound maker did not start: %s" % e) from e
    atexit.register(proc.kill)                      # it goes when PAD goes
    over, made = threading.Event(), []
    began = time.monotonic()
    pace, known = _pace()
    pace *= 1 if known else MARGIN
    clock = {"since": began, "take": _a_take(seconds) * pace,
             "opening": OPENING * pace}

    def _tick():
        """Where the clock says it is; the takes already done put it right."""
        n, now = len(made), time.monotonic()
        part = now - clock["since"] - (0 if n else clock["opening"])
        # one that takes longer than thought: so will the ones after it
        clock["take"] = max(clock["take"], part / 0.95)
        part = max(0, part / clock["take"])
        opening = clock["opening"] / clock["take"]
        gone = min(opening, (now - began) / clock["take"]) if not n \
            else opening
        progress(min(0.99, (gone + n + part) / (opening + count)),
                 (max(0, opening - gone) + count - n - part) * clock["take"])

    def _watch():
        while not over.wait(0.1):
            if cancel and cancel():
                try:
                    proc.kill()
                except OSError:
                    pass
                return
            if progress and len(made) < count:
                _tick()
    watcher = threading.Thread(target=_watch, daemon=True)
    watcher.start()

    def _done():
        """The takes that are there now, handed over in their order."""
        path = os.path.join(out, "take%d.wav" % (len(made) + 1))
        if len(made) < count and os.path.isfile(path):
            now = time.monotonic()
            if made:                            # a whole take, timed
                clock["take"] = max(0.1, now - clock["since"])
            clock["since"] = now
            if kind == EFFECT:
                try:
                    _at_once(path, want)
                except (OSError, EOFError, wave.Error) as e:
                    raise MakeError("The sound could not be read: %s" % e) \
                        from e
            made.append(path)
            if on_take:
                on_take(len(made) - 1, path)
            return True
        return False
    said = collections.deque(maxlen=60)
    try:
        for line in _lines(proc.stdout):
            said.append(line)
            if line.startswith(b"audio_out="):  # written, and closed
                _done()
        code = proc.wait()
    finally:
        over.set()
        if proc.poll() is None:
            proc.kill()
            proc.wait()
        proc.stdout.close()
        atexit.unregister(proc.kill)
        watcher.join()
        _licences(temp)
        shutil.rmtree(temp, ignore_errors=True)
    if cancel and cancel():
        raise Cancelled()
    if code == 0:
        while _done():
            pass
    if len(made) == count:
        _learn((time.monotonic() - began)
               / (OPENING + count * _a_take(seconds)))
        return made
    text = b"\n".join(said).decode("utf-8", "replace")
    low = text.lower()
    if "alloc" in low or "out of memory" in low or code < 0 or not text:
        raise MakeError("The sound maker stopped before it was done. This PC "
                        "may be short of memory: close other programs and "
                        "try again.")
    why = re.findall(r"(?mi)^.*\b(?:error|failed)\b.*$", text)
    raise MakeError("The sounds could not be made: %s"
                    % (why[-1].strip()[:200] if why
                       else "exit code %s" % code))


def keep(path, project, description):
    """Copy a picked take into the project's own folder, named after its
    description; its path there."""
    return keep_as(path, os.path.join(project, MADE_SOUNDS_DIR), description,
                   "sound", ".wav")
