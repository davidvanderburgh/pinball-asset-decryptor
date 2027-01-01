"""Paint a described picture on this PC, at a slot's size (PAD-2463), or
repaint one that is there: in a new style, or with one thing changed
(PAD-2666).

stable-diffusion.cpp (MIT) does the painting, as a program of its own.  With a
graphics card it runs Z-Image-Turbo; without one the processor runs FLUX.2
klein 4B, which takes half the steps.  Both read the description with the same
Qwen3 file, and all three are under Apache 2.0.  The files are fetched once,
on first use; after that nothing goes over the network, and the description
never does.

Each picture is one run of the program: it takes gigabytes, a stop has to work
in the middle of a step, and ending a process gives all of it back.

A card that fails is not used again until the user says so.  A note on disk
says that a card is at work: one still there afterwards means the PC went down
with it."""

import atexit
import collections
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unicodedata
import zipfile

from . import payloads, sharpen, stem_card, stem_split
from .checksums import MADE_PICTURES_DIR

#: One way to paint.  ``least`` and ``most`` are pixels painted, ``side`` the
#: longest side, ``count`` the pictures per go.
Engine = collections.namedtuple(
    "Engine", "painter decoder steps count least most side")
CARD = Engine("painter", "decoder", 8, 4, 500_000, 1_050_000, 2048)
PROCESSOR = Engine("small-painter", "small-decoder", 4, 2, 260_000, 350_000,
                   1024)
#: How a picture is repainted.  FLUX.2 klein takes a picture to change, which
#: Z-Image-Turbo does not, so a PC with a card downloads it as well.  It stays
#: on the processor there too: it has never run on a card in this app.
REPAINT = PROCESSOR._replace(least=90_000)

#: Bytes.  Below LEAST the PC cannot hold the model.
LEAST = 7.5e9
#: How a picture's time splits: opening and reading the description, then the
#: steps; the rest is turning the painting into pixels.
READ, STEPS_DONE = 0.1, 0.9
#: No word from the program for this long: the card hangs, seconds.  The first
#: run on a card builds its programs, which took 40 s on a fast one.
PATIENCE = 420
#: The systems the makers' own builds run on.
MAC_MIN = (26, 0)
GLIBC_MIN = (2, 38)
#: What the Windows program needs from Microsoft's Visual C++ runtime.
RUNTIME = ("msvcp140.dll", "msvcp140_codecvt_ids.dll", "vcruntime140.dll",
           "vcruntime140_1.dll")


class MakeError(RuntimeError):
    """Said to the user as it is."""


class Cancelled(Exception):
    pass


class _CardFailed(Exception):
    """The card did not paint; *final* when it is not to be tried again."""

    def __init__(self, why, final=False):
        super().__init__(why)
        self.final = final


#: ``card`` is ``(device, name)``, or None for the processor.
Files = collections.namedtuple("Files", "program words painter decoder card")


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


def _system():
    """Which program this PC runs, or None."""
    key = stem_split.platform_key()
    # parity: the makers publish no build for Intel Macs or ARM Linux
    return key if key in ("win-x64", "linux-x64", "mac-arm64") else None


def _version(text):
    return tuple(int(n) for n in re.findall(r"\d+", text)[:2])


def problem():
    """Why this PC cannot do it, or ""."""
    key = _system()
    if key is None:
        if sys.platform == "darwin":
            return "Making pictures needs a Mac with an Apple chip."
        return "Making pictures does not work on this kind of computer."
    if key == "mac-arm64":
        have = _version(platform.mac_ver()[0])
        if have and have < MAC_MIN:
            return "Making pictures needs macOS %d or newer." % MAC_MIN[0]
    if key == "linux-x64":
        name, have = platform.libc_ver()
        if name != "glibc" or _version(have) < GLIBC_MIN:
            return "Making pictures needs a newer Linux, such as Ubuntu " \
                   "24.04."
    if key == "win-x64" and _runtime_dir() is None:
        return "Making pictures needs Microsoft's Visual C++ 2015-2022 " \
               "Redistributable (x64), and it is not on this PC."
    total = _memory()[0]
    if total and total < LEAST:
        return "Making pictures needs a computer with 8 GB of memory or " \
               "more. This one has %.0f GB." % (total / 1024 ** 3)
    return ""


def _runtime_dir():
    """The folder with all of :data:`RUNTIME`: Windows' own or this app's."""
    system = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"),
                          "System32")
    for d in (system, os.path.dirname(sys.executable)):
        if all(os.path.isfile(os.path.join(d, n)) for n in RUNTIME):
            return d
    return None


# ---------------------------------------------------------- the graphics card
def _linux_card():
    """Whether a card with memory of its own is in this Linux PC."""
    root = "/sys/class/drm"
    try:
        names = os.listdir(root)
    except OSError:
        return False
    for n in names:
        if not re.fullmatch(r"card\d+", n):
            continue
        at = os.path.join(root, n, "device")
        try:
            with open(os.path.join(at, "vendor"), encoding="ascii") as f:
                if f.read().strip() == "0x10de":            # NVIDIA
                    return True
            with open(os.path.join(at, "mem_info_vram_total"),
                      encoding="ascii") as f:               # AMD
                if int(f.read()) >= stem_card.MEMORY_MIN:
                    return True
        except (OSError, ValueError):
            pass
    return False


def _guess():
    """Whether this PC seems to have a card that can paint.  Only asks the
    system; :func:`_find_card` asks the program once that is here."""
    key = _system()
    if key is None or os.environ.get("PAD_PICTURE_CARD") == "0":
        return False
    # dispatch, each system has its own way to ask
    if key == "win-x64":
        return bool(_big_cards())
    return key == "mac-arm64" or _linux_card()


def _big_cards():
    """Names of the cards with enough memory of their own, biggest first."""
    try:
        able = [c for c in stem_card.cards() if c[3] >= stem_card.MEMORY_MIN]
    except (OSError, AttributeError, ValueError):
        return []
    return [c[1] for c in sorted(able, key=lambda c: -c[3])]


def _note_path():
    return os.path.join(_folder(), "card.json")


def _note():
    try:
        with open(_note_path(), encoding="utf-8") as f:
            got = json.load(f)
        return got if isinstance(got, dict) else {}
    except (OSError, ValueError):
        return {}


def _write(path, what):
    part = "%s.%d.part" % (path, os.getpid())
    with open(part, "w", encoding="utf-8") as f:
        json.dump(what, f)
    os.replace(part, path)


def _set_note(**kw):
    try:
        os.makedirs(_folder(), exist_ok=True)
        _write(_note_path(), dict(_note(), **kw))
    except OSError:
        pass


def card_given_up():
    """Whether a card that is here is left alone because it failed before."""
    note = _note()
    down = False
    if note.get("trying"):
        # written before this PC started: it went down in the middle.  A
        # younger one is another window at work, or a PAD that was ended.
        try:
            down = os.path.getmtime(_note_path()) \
                < time.time() - time.monotonic()
        except OSError:
            pass
    return bool((note.get("failed") or down) and _guess())


def try_card_again():
    _set_note(trying=False, failed="", strikes=0)


def engine():
    """:data:`CARD` or :data:`PROCESSOR`, whichever this PC paints with."""
    return CARD if _guess() and not card_given_up() else PROCESSOR


def _find_card(program):
    """``(device, name)`` of the card the program should use, or None."""
    try:
        said = subprocess.run(
            [program, "--list-devices"], stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=120,
            env=_env(), creationflags=sharpen._FLAGS).stdout
    except (OSError, subprocess.TimeoutExpired):
        return None
    said = said.decode("utf-8", "replace")
    found = re.findall(r"(?m)^((?:Vulkan|MTL|Metal)\d*)\t(.+?)\s*$", said)
    if _system() == "mac-arm64":
        return found[0] if found else None
    # memory shared with the processor: a chip built into it, no faster
    shared = {"Vulkan" + n for n in re.findall(
        r"(?m)^ggml_vulkan: (\d+) = .*\| uma: 1 ", said)}
    found = [f for f in found if f[0] not in shared]
    big = _big_cards() if _system() == "win-x64" else []
    for name in big:
        for f in found:
            if f[1] == name:
                return f
    return None if big or not found else found[0]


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


_GARMENT = r"(?:clothes|clothing|outfits?|dress|skirts?|blouses?|shirts?|" \
           r"t-?shirts?|pants|trousers|jeans|shorts|tops?|jackets?|uniforms?)"
#: Undressing whoever is in the picture.  "Remove the hat" and "remove the
#: shirt logo" are fine.
_UNDRESS = re.compile(
    r"\b(?:undress\w*|disrob\w*|unclothe\w*|bikinis?|lingerie|underwear|"
    r"panties|thongs?|bras?|swimsuits?|swimwear|bare ?chest\w*|"
    r"(?:without|no|fewer|less) (?:(?:any|her|his|their) )?" + _GARMENT
    + r"(?! \w+ing\b)|"
    r"strip (?:her|him|them|the (?:wo)?m[ae]n|the girl|the boy)|"
    r"(?:remov\w*|tak(?:e|ing) off|strip(?:ping)?(?: off)?|(?:rip|pull)\w* off|"
    r"eras\w*|delet\w*|los(?:e|ing)) "
    r"(?:(?:the|her|his|their|all|any|of|[\w-]+'s|[\w-]+s') ){0,3}" + _GARMENT
    + r"(?=\W*$| ?[.,;:!]| (?:and|from|off|so|on|of|to|in|with|but)\b)|"
    r"(?:tak(?:e|ing)|rip\w*|pull\w*) (?:(?:the|her|his|their|all) ){1,2}"
    + _GARMENT + r" off|"
    r"ausgezogen\w*|ausziehen|unterwasche|dessous|deshabill\w*|"
    r"sous-vetements|desvest\w*|desvist\w*|ropa interior|sin ropa|"
    r"ohne kleid\w*|sans vetements)\b")


def plain(description):
    """*description* in small letters without accents, as the rules read it."""
    s = unicodedata.normalize("NFKD", description).casefold()
    s = "".join(c for c in s if not unicodedata.combining(c))
    return " ".join(s.replace("_", " ").replace("\u2019", "'").split())


def refusal(description, repaint=False):
    """Why *description* is not painted, or "".  *repaint*: it changes a
    picture, which can be a photo of somebody."""
    s = plain(description)
    if _SEXUAL.search(s):
        return "Sexual pictures are not made here. Describe something else."
    if repaint and _UNDRESS.search(s):
        return "Repaint does not undress anybody. Describe something else."
    return ""


# -------------------------------------------------------------------- the size
def plan_size(w, h, how):
    """What engine *how* paints for a *w* x *h* slot, in 16s: the slot's own
    size where it can, else as near its shape as it can."""
    w, h = max(1, w), max(1, h)
    shape, area = w / h, min(max(w * h, how.least), how.most)
    best = None
    for pw in range(256, how.side + 1, 16):
        # the height of that shape and the ones that keep the size in range
        for ph in {round(pw / shape / 16) * 16, round(area / pw / 16) * 16}:
            if not 256 <= ph <= how.side:
                continue
            size = pw * ph / area
            if not 0.7 <= size <= 1.1:
                continue
            lost = 1 - min(pw / ph / shape, shape * ph / pw)
            score = (lost + 0.15 * abs(size - 1), pw, ph)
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
def _pin(name):
    return payloads.HOST_PAYLOADS["picture-maker-" + name]


def _rows(how):
    return [_pin(n) for n in ("words", how.painter, how.decoder)]


def _folder():
    """Where the program is unpacked, with our notes beside it."""
    return os.path.join(payloads.cache_root(), "picture_maker-"
                        + _pin("program-" + (_system() or "win-x64"))
                        .sha256[:12])


def _program():
    return os.path.join(_folder(), "program", "sd-cli"
                        + (".exe" if sys.platform == "win32" else ""))


def _to_come(p):
    return p.size - payloads.part_size(p)


def download_size(how=None):
    """Bytes still to download for *how* (what this PC paints with); 0 once
    everything is here."""
    key = _system()
    if key is None:
        return 0
    size = sum(_to_come(p) for p in _rows(how or engine())
               if not stem_split._sized(payloads.cache_path(p), p.size))
    if not os.path.isfile(_program()):
        size += _to_come(_pin("program-" + key))
    return size


def _stamp(path):
    st = os.stat(path)
    return [st.st_size, st.st_mtime_ns]


def _checked():
    """The files that passed the full check before: ``{name: stamp}``.
    Reading 6 GB again at every go would take longer than a picture."""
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


def _unpack(zip_path):
    """The program and its libraries, all in one folder; not the server."""
    folder = os.path.dirname(_program())
    tmp = tempfile.mkdtemp(prefix="new-", dir=_folder())
    try:
        with zipfile.ZipFile(zip_path) as z:
            for m in z.infolist():
                name = m.filename.replace("\\", "/").rsplit("/", 1)[-1]
                if m.is_dir() or not re.fullmatch(
                        r"sd-cli(\.exe)?|[\w.+-]+\.(dll|dylib|txt)"
                        r"|[\w.+-]+\.so[\d.]*", name):
                    continue
                out = os.path.join(tmp, name)
                with z.open(m) as src, open(out, "wb") as dst:
                    shutil.copyfileobj(src, dst)
                os.chmod(out, 0o755)            # zipfile drops the exec bit
        if not os.path.isfile(os.path.join(tmp, os.path.basename(_program()))):
            raise MakeError("The picture maker's download has no program in "
                            "it.")
        shutil.rmtree(folder, ignore_errors=True)
        os.replace(tmp, folder)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


class Fetch:
    """Bring what *what* ("The picture maker") still needs, told to
    *progress* as one download of *need* bytes.  Used with ``with``: what goes
    wrong inside comes out as :class:`MakeError` or :class:`Cancelled`."""

    def __init__(self, what, need, progress=None, cancel=None, log=None):
        self.what, self.need, self.come = what, need, 0
        self.progress, self.cancel, self.log = progress, cancel, log

    def __enter__(self):
        need, root = self.need, payloads.cache_root()
        try:
            os.makedirs(_folder(), exist_ok=True)
            free = shutil.disk_usage(root).free
        except OSError as e:
            raise MakeError("%s could not be saved: %s" % (self.what, e)) from e
        if need and free < need + 1e9:
            raise MakeError(
                "%s needs %.1f GB of free space for its download, and the "
                "drive with %s has %.1f GB free."
                % (self.what, (need + 1e9) / 1e9, root, free / 1e9))
        if need and os.environ.get("PAD_NO_TOOL_DOWNLOAD"):
            raise MakeError("%s is not on this PC, and downloads are switched "
                            "off (PAD_NO_TOOL_DOWNLOAD)." % self.what)
        return self

    def __exit__(self, kind, e, _tb):
        if isinstance(e, payloads.DownloadCancelled):
            raise Cancelled() from None
        if isinstance(e, (OSError, zipfile.BadZipFile)):
            raise MakeError("%s could not be saved: %s" % (self.what, e)) from e
        if isinstance(e, RuntimeError) and not isinstance(e, MakeError):
            raise MakeError(str(e)) from e

    def get(self, p):
        """*p* in the cache, its download told as part of the whole."""
        held, mine = payloads.part_size(p), 0

        def _step(done, _size):
            nonlocal mine
            mine = max(0, done - held)          # what was left counts as here
            if self.progress and self.need:
                self.progress(min(self.need, self.come + mine), self.need)
        path = payloads.ensure_cached(p, log=self.log, progress=_step,
                                      cancel=self.cancel)
        self.come += mine
        return path

    def program(self):
        """The program, unpacked; its path."""
        if not os.path.isfile(_program()):
            path = self.get(_pin("program-" + _system()))
            _unpack(path)
            try:
                os.remove(path)
            except OSError:
                pass
        return _program()

    def rows(self, rows):
        """Each of the payloads *rows*, checked in full once."""
        checked = _checked()
        for p in rows:
            if not _good(p, checked):
                path = self.get(p)
                checked[os.path.basename(path)] = _stamp(path)
                _write(os.path.join(_folder(), "checked.json"), checked)


def ensure(progress=None, cancel=None, log=None, how=None):
    """The :data:`Files`, exactly the pinned ones, downloading what is
    missing.  *progress* gets ``(done, total)`` bytes.  With *how* that is
    what paints, and no card is looked for."""
    if _system() is None:
        raise MakeError(problem())
    with Fetch("The picture maker", download_size(how), progress, cancel,
               log) as fetch:
        program, card = fetch.program(), None
        if how is None and engine() is CARD:
            card = _find_card(program)
            if card is None:
                # the system has one, but its driver cannot do this
                _set_note(failed="the program does not see it")
        how = how or (CARD if card else PROCESSOR)
        if how is PROCESSOR:
            fetch.need = fetch.come + download_size()
        fetch.rows(_rows(how))
    # whole paths: the program runs in a folder of its own
    return Files(*(os.path.abspath(p) for p in (
        program, *(payloads.cache_path(p) for p in _rows(how)))), card)


# ----------------------------------------------------------------- the painting
def _env(card=None):
    env = dict(os.environ)
    if sys.platform == "win32":
        d = _runtime_dir()
        if d:
            env["PATH"] = d + os.pathsep + env.get("PATH", "")
    if card and card[0].startswith("Vulkan"):
        env["GGML_VK_VISIBLE_DEVICES"] = card[0][6:]    # this card only
    return env


#: What a half-made picture is written to, numbered from 0, and how long its
#: longer side is made for the window (the program writes an eighth).
STEP, STEP_SIDE = "step-%03d.png", 640


def as_words(description):
    """*description* as the program can be given it: <...> would load an
    add-on file, and a dash first would be an option."""
    return re.sub(r"[<>]", " ", description).strip().lstrip("-").strip()


def _command(files, description, size, seed, out, steps=False, start=None):
    """*start*: the picture to change, of the same size.  *steps*: also write each step's picture, as :data:`STEP`.  "proj" is a
    sum the processor does on what the painter already hands over; "vae" and
    "tae" would run another model on the card for every step.  "noisy" is the
    picture as it stands, without it each step is a guess at the end.  Over
    the card's eight steps the first comes out of the noise bit by bit, and
    the guess hardly changes after the second.  Over the processor's four the
    first is noise to the last, and it is the guess that forms."""
    how = CARD if files.card else PROCESSOR
    text = as_words(description)
    cmd = [files.program, "--diffusion-model", files.painter,
           "--vae", files.decoder, "--llm", files.words,
           "--cfg-scale", "1.0", "--steps", str(how.steps),
           "--attn-type", "off,diffusion=flash",
           "-W", str(size[0]), "-H", str(size[1]), "-s", str(seed),
           "-p", text or "picture", "-v", "-o", out]
    if start:
        cmd += ["-r", start]
    if steps:
        cmd += ["--preview", "proj", "--preview-path", STEP]
        if files.card:
            cmd.append("--preview-noisy")
    if files.card is None:
        return cmd + ["--backend", "cpu", "-t", str(stem_split._threads())]
    dev = files.card[0]
    # with only one card to be seen, it is the first; 1 GB stays free
    return cmd + ["--backend", "Vulkan0" if dev.startswith("Vulkan") else dev,
                  "--max-vram", "-1"]


def _lines(stream):
    """What the program says, by line; its step counter ends in \\r."""
    rest = b""
    while True:
        got = stream.read1(65536)
        if not got:
            break
        *whole, rest = re.split(rb"[\r\n]+", rest + got)
        yield from whole
    if rest:
        yield rest


def _share(line, steps, was):
    """How much of a picture is done once the program has said *line*."""
    if b"sampling started" in line:
        return max(was, READ)
    if b"sample completed" in line:
        return max(was, STEPS_DONE)
    m = re.search(rb"\| *(\d+)/(\d+) - ", line)
    # opening the files counts up too, before the painting starts
    if m and was >= READ and int(m[2]) == steps:
        return max(was, READ + (STEPS_DONE - READ) * int(m[1]) / steps)
    return was


def _whole(path):
    """Whether the PNG at *path* is written to its end."""
    try:
        with open(path, "rb") as f:
            f.seek(-8, os.SEEK_END)
            return f.read() == b"IEND\xaeB`\x82"
    except OSError:                                 # not there, or just begun
        return False


def _steps_in(folder, count, on_step):
    """A function that hands the newest step picture written since it was
    last called to ``on_step(k, path)``.  The program says a step is done
    before it writes the picture, so only the file itself tells."""
    after = 0

    def _look():
        nonlocal after
        try:
            for k in reversed(range(after, count)):
                path = os.path.join(folder, STEP % k)
                if _whole(path):
                    after = k + 1
                    on_step(k, path)
                    return
        except Exception:                           # noqa: BLE001
            after = count           # only something to look at: go without
    return _look


def run(command, heard, cancel=None, card=None, cwd=None, look=None):
    """Run the painting program to its end, or until *cancel* or a *card*
    that hangs stops it: ``(exit code, what it said last, whether it hung)``.
    ``heard(line)`` gets what it says; ``look()`` is called all the while, and
    once more after a run that was not stopped."""
    flags = 0
    if sys.platform == "win32":
        flags = (subprocess.CREATE_NO_WINDOW
                 | subprocess.BELOW_NORMAL_PRIORITY_CLASS)
    try:
        proc = subprocess.Popen(
            command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, env=_env(card), creationflags=flags,
            cwd=cwd)
    except OSError as e:
        raise MakeError("The picture maker did not start: %s" % e) from e
    atexit.register(proc.kill)                      # it goes when PAD goes
    over, spoke, hung = threading.Event(), [time.monotonic()], []

    def _watch():
        while not over.wait(0.1):
            if cancel and cancel():
                break
            if card and time.monotonic() - spoke[0] > PATIENCE:
                hung.append(True)
                break
            if look:
                look()
        else:
            if look:
                look()
            return
        try:
            proc.kill()
        except OSError:
            pass
    watcher = threading.Thread(target=_watch, daemon=True)
    watcher.start()
    said = collections.deque(maxlen=60)
    try:
        for line in _lines(proc.stdout):
            spoke[0] = time.monotonic()
            said.append(line)
            heard(line)
        code = proc.wait()
    finally:
        over.set()
        if proc.poll() is None:
            proc.kill()
            proc.wait()
        proc.stdout.close()
        atexit.unregister(proc.kill)
        watcher.join()                  # no look comes after this returns
    return code, b"\n".join(said).decode("utf-8", "replace"), bool(hung)


def short_of_memory(code, text):
    """Whether the program went for want of memory."""
    low = text.lower()
    return "alloc" in low or "out of memory" in low or code < 0 or not text


def _paint(files, description, size, seed, out, moved, cancel, on_step=None,
           start=None):
    """One picture into the file *out*.  *moved* gets its share done, and
    ``on_step(k, path)`` the rough picture after each step, all of them
    before this returns."""
    steps = (CARD if files.card else PROCESSOR).steps
    look = folder = None
    if on_step:
        folder = os.path.splitext(out)[0] + "-steps"
        try:
            os.makedirs(folder, exist_ok=True)
            look = _steps_in(folder, steps, on_step)
        except OSError:
            folder = None
    share = 0

    def _heard(line):
        nonlocal share
        now = _share(line, steps, share)
        if now != share:
            share = now
            moved(share)
    try:
        code, text, hung = run(
            _command(files, description, size, seed, out, bool(look), start),
            _heard, cancel, files.card, folder, look)
    finally:
        if folder:
            shutil.rmtree(folder, ignore_errors=True)
    if cancel and cancel():
        raise Cancelled()
    if hung:
        raise _CardFailed("it stopped answering", final=True)
    if code == 0 and os.path.isfile(out):
        return
    if files.card:
        raise _CardFailed(_reason(text) or "exit code %s" % code,
                          final="devicelost" in text.lower().replace(" ", ""))
    if short_of_memory(code, text):
        raise MakeError(_SHORT)
    raise MakeError("The pictures could not be made: %s"
                    % (_reason(text) or "exit code %s" % code))


def _reason(text):
    """The program's last complaint, without its own place marks."""
    bad = re.findall(r"(?m)^\[E\]\s*(.+?)(?:\s+--- \S+)?\s*$", text)
    return bad[-1][:200] if bad else ""


_SHORT = "The picture maker stopped before it was done. This PC may be " \
         "short of memory: close other programs and try again."


def _blank(path):
    """Whether *path* is one flat colour: what a failing card hands back."""
    from PIL import Image
    with Image.open(path) as im:
        return all(hi - lo <= 2 for lo, hi in im.convert("RGB").getextrema())


def _on_card(paint, out, cancel):
    """Run *paint* on the card, with the note on disk that it is at work."""
    try:
        with sharpen._the_gpu(cancel):
            _set_note(trying=True)
            try:
                paint()
                if _blank(out):
                    raise _CardFailed("the picture came out empty")
            finally:
                _set_note(trying=False)
    except sharpen.Cancelled:
        raise Cancelled() from None
    except _CardFailed as e:
        strikes = _note().get("strikes", 0) + 1
        final = e.final or strikes >= 2
        _set_note(strikes=strikes, failed=str(e) if final else "")
        if final:
            raise MakeError(
                "The graphics card could not paint this picture (%s). Make "
                "pictures again and the processor does it, which takes "
                "longer." % e) from e
        raise MakeError(
            "The graphics card could not paint this picture (%s). Close games "
            "and other programs that use it, and try again." % e) from e
    if _note().get("strikes"):
        _set_note(strikes=0)


def _paintings(count, plan, finish, folder, files, on_picture=None,
               progress=None, cancel=None, on_step=None, on_fail=None):
    """Paint *count* pictures into *folder*, one after the other.
    ``plan(n)`` gives ``(words, painted size, seed, starting picture or
    None)`` when its turn comes; ``finish(n, painting, name, small)`` saves
    what is shown of an open painting as *name* in *folder* and returns its
    file and the see-through one's or None.  The rest is :func:`make`'s.
    With ``on_fail(n, why)`` a picture that fails is left out, unless two in
    a row do."""
    from PIL import Image
    began, failed = time.monotonic(), 0
    if progress:
        progress(0, None)
    for n in range(count):
        out = os.path.join(folder, "painted-%d.png" % (n + 1))

        def _moved(share, n=n):
            if progress:
                at = (n + share) / count
                # opening the files says nothing yet about the painting
                left = (time.monotonic() - began) / at * (1 - at)
                progress(at, left if n or share > 0.3 else None)

        def _step(k, path, n=n):
            with Image.open(path) as im:
                plain, cut = finish(n, im, "forming-%d-%d" % (n + 1, k + 1),
                                    True)
            on_step(n, k, plain, cut)

        def _go(n=n, out=out):
            words, size, seed, start = plan(n)
            _paint(files, words, size, seed % (1 << 31), out, _moved, cancel,
                   _step if on_step else None, start)
        try:
            if cancel and cancel():
                raise Cancelled()
            if files.card:
                _on_card(_go, out, cancel)
            else:
                _go()
            try:
                with Image.open(out) as im:
                    plain, cut = finish(n, im, "picture-%d" % (n + 1), False)
                os.remove(out)
            except (OSError, ValueError) as e:
                raise MakeError("The pictures could not be made: %s"
                                % e) from e
        except MakeError as e:
            failed += 1
            if on_fail is None or failed > 1:
                raise
            on_fail(n, str(e))
        else:
            failed = 0
            if on_picture:
                on_picture(n, plain, cut)
        _moved(1)


def make(description, size, folder, files, seed, count=None, outline=None,
         on_picture=None, progress=None, cancel=None, on_step=None):
    """Paint *count* pictures of *description* for a slot of *size* ``(w,
    h)`` into *folder*.  ``on_picture(n, path, cut path or None)`` comes as
    each is done: the picture, and with *outline* (the original's file) the
    same see-through where that is.  ``on_step(n, k, path, cut path or
    None)`` shows picture *n* forming: rough and small, in the same shape.
    ``progress(share, seconds left or None)``."""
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
    folder = os.path.abspath(folder)
    how = CARD if files.card else PROCESSOR
    less = min(1, STEP_SIDE / max(size))
    rough = [max(1, round(v * less)) for v in size]
    paint_size = plan_size(*size, how)

    def _finish(_n, im, name, small):
        plain, cut = os.path.join(folder, name + ".png"), None
        fit(im, *(rough if small else size)).save(plain)
        if shape is not None:
            cut = os.path.join(folder, name + "-cut.png")
            fit(im, *(rough if small else size), outline=shape).save(cut)
        return plain, cut
    _paintings(count or how.count,
               lambda n: (description, paint_size, seed + n, None), _finish,
               folder, files, on_picture, progress, cancel, on_step)


# --------------------------------------------------------- repaint (PAD-2666)
#: What is asked of the painter around the user's own words.  Without the
#: second half of either it moves things about.
STYLE_WORDS = "Repaint this picture in this style: %s. Keep the " \
              "composition, and keep everything in the same place."
THING_WORDS = "%s. Keep everything else exactly the same."
#: Room around a box that the painter gets to see, as a share of its sides,
#: and the least of it in pixels.
ROOM, ROOM_MIN = 0.25, 24
#: How far a pixel (0 to 255) has to be off to count as changed.  In a try on
#: a real picture what was left alone stayed under 25, what changed was over
#: 95.
CHANGED = 35
#: With more than this share of a whole picture changed, all of it is the
#: painter's: pieces of the old one would only show as patches.
MOSTLY = 0.6

#: One picture to repaint: its file, the slot's size, and what to change it
#: to.  ``box`` is ``(x, y, w, h)`` in the slot's pixels, or None.
Repaint = collections.namedtuple("Repaint", "path size style box",
                                 defaults=(True, None))


def _canvas(w, h, how):
    """The size a *w* x *h* picture is painted at, and the size of what is
    painted for it: a multiple of 16 and 256 at the least, so not always the
    picture's shape."""
    much = min(how.side / max(w, h),
               (min(max(w * h, how.least), how.most) / (w * h)) ** 0.5)
    iw, ih = (max(1, min(how.side, round(v * much))) for v in (w, h))
    return (iw, ih), tuple(max(256, -(-v // 16) * 16) for v in (iw, ih))


class _Start:
    """The picture a repaint starts from, at the slot's size, and the way of
    a painting back into it."""

    def __init__(self, job, how):
        from PIL import Image

        from .image import open_picture
        try:
            with open_picture(job.path) as im:
                self.whole = im.convert("RGBA")
        except Exception as e:                              # noqa: BLE001
            raise MakeError("%s could not be read: %s"
                            % (os.path.basename(job.path), e)) from e
        w, h = job.size
        if self.whole.size != (w, h):
            self.whole = self.whole.resize((w, h), Image.LANCZOS)
        self.style, self.box = job.style, None
        self.clear = self.whole.getchannel("A").getextrema()[0] < 255
        # the painter knows no see-through: black, as an unlit screen
        self.flat = Image.new("RGBA", (w, h), "black")
        self.flat.alpha_composite(self.whole)
        self.flat = self.flat.convert("RGB")
        self.area = (0, 0, w, h)
        if job.box and not job.style:
            x, y, bw, bh = job.box
            x, y = min(max(0, x), w - 1), min(max(0, y), h - 1)
            bw, bh = min(max(1, bw), w - x), min(max(1, bh), h - y)
            self.box = (x, y, x + bw, y + bh)
            rx, ry = (max(ROOM_MIN, round(v * ROOM)) for v in (bw, bh))
            self.area = (max(0, x - rx), max(0, y - ry),
                         min(w, x + bw + rx), min(h, y + bh + ry))
        left, top, right, bottom = self.area
        self.inner, self.canvas = _canvas(right - left, bottom - top, how)
        self.at = tuple((c - i) // 2 for c, i in zip(self.canvas, self.inner))

    def save(self, path):
        """What the painter gets: the area, its edge drawn out to the
        canvas."""
        import numpy as np
        from PIL import Image
        a = np.asarray(self.flat.crop(self.area).resize(self.inner,
                                                        Image.LANCZOS))
        pads = [(p, c - i - p) for p, c, i in zip(self.at, self.canvas,
                                                  self.inner)]
        Image.fromarray(np.pad(a, (pads[1], pads[0], (0, 0)), "edge")) \
            .save(path)

    def _fade(self):
        """Where the painting may show: all of it in the box and half the
        room around it, nothing at the area's edge.  A mask of the area."""
        import numpy as np
        from PIL import Image
        sides = []
        for k in (0, 1):
            a0, a1, b0, b1 = (self.area[k], self.area[k + 2], self.box[k],
                              self.box[k + 2])
            at = np.arange(a0, a1) + 0.5
            m = np.ones(a1 - a0, np.float32)
            # an area that ends with the picture has no edge there to hide
            if a0 > 0:
                m = np.minimum(m, (at - a0 - 0.5) / max(1, (b0 - a0) / 2))
            if a1 < self.whole.size[k]:
                m = np.minimum(m, (a1 - 0.5 - at) / max(1, (a1 - b1) / 2))
            sides.append(m.clip(0, 1))
        return Image.fromarray(
            (np.minimum(sides[1][:, None], sides[0][None, :]) * 255)
            .astype("uint8"))

    def lay(self, painting, rough=False):
        """The slot's picture with *painting* in it; *rough*: one that is
        still forming."""
        from PIL import Image
        k = painting.size[0] / self.canvas[0]       # a step may be smaller
        x, y = self.at
        cut = tuple(v * k for v in (x, y, x + self.inner[0],
                                    y + self.inner[1]))
        size = (self.area[2] - self.area[0], self.area[3] - self.area[1])
        rgb = painting.convert("RGB")
        if self.style or rough:
            new = rgb.resize(size, Image.LANCZOS, box=cut)
            mask = self._fade() if self.box else None
        else:
            new, mask = keep_rest(self.flat.crop(self.area),
                                  rgb.resize(self.inner, Image.LANCZOS,
                                             box=cut),
                                  None if self.box else MOSTLY)
            if self.box:
                from PIL import ImageChops
                mask = ImageChops.multiply(mask, self._fade())
        return self._put(new, mask)

    def _put(self, new, mask):
        """*new* over the area where *mask* says, as see-through as the
        picture was."""
        from PIL import Image
        if self.clear:
            new = _off_black(new, self.whole.getchannel("A").crop(self.area))
        old = self.whole.convert("RGB")
        at = self.area[:2]
        if mask is None:
            old.paste(new, at)
        else:
            old.paste(Image.composite(new, old.crop(self.area), mask), at)
        if self.clear:
            old.putalpha(self.whole.getchannel("A"))
        return old


def _off_black(picture, alpha):
    """*picture*, painted as seen on black, with the black taken out where
    *alpha* is half-way: laid on black again it looks as painted."""
    import numpy as np
    from PIL import Image
    a = np.asarray(alpha, np.float32)[..., None]
    p = np.asarray(picture, np.float32)
    half = (a > 0) & (a < 255)
    return Image.fromarray(np.where(half, p * 255 / a.clip(16), p)
                           .clip(0, 255).astype("uint8"))


def keep_rest(original, painting, mostly=None):
    """``(picture, mask)``: *painting* at *original*'s size and colours, and
    where it is a change; elsewhere the original's own pixels can stay.  The
    painter shifts the colours of everything a little, so those are fitted
    first on what changed least: each colour by itself, as a sum over all
    three could turn a new thing's colour into the old one's.  The mask is None for all of it: with
    *mostly*, when more than that share changed."""
    import numpy as np
    from PIL import Image, ImageFilter
    small = original.resize(painting.size, Image.LANCZOS)
    r = max(1.0, max(painting.size) / 200)

    def _soft(im):
        return np.asarray(im.filter(ImageFilter.GaussianBlur(r)), np.float32) \
            .reshape(-1, 3)
    want, have = _soft(small), _soft(painting)
    off = np.abs(have - want).max(1)
    for _ in range(6):
        same = off <= max(8, np.percentile(off, 60))
        h, w = have[same], want[same]
        mean, aim = h.mean(0), w.mean(0)
        gain = (((h - mean) * (w - aim)).mean(0)
                / np.maximum(h.var(0), 1)).clip(0.7, 1.4)
        shift = aim - gain * mean
        off = np.abs(have * gain + shift - want).max(1)
    k = int(r * 3) | 1
    mask = Image.fromarray(((off > CHANGED) * 255).astype("uint8")
                           .reshape(small.height, small.width))
    for f in (ImageFilter.MinFilter(3), ImageFilter.MaxFilter(k * 2 + 1),
              ImageFilter.MinFilter(k), ImageFilter.GaussianBlur(r * 1.2)):
        mask = mask.filter(f)
    if mostly and np.asarray(mask).mean() / 255 > mostly:
        return painting.resize(original.size, Image.LANCZOS), None
    new = Image.fromarray((np.asarray(painting, np.float32) * gain + shift)
                          .clip(0, 255).astype("uint8"))
    return new.resize(original.size, Image.LANCZOS), \
        mask.resize(original.size, Image.BICUBIC)


def repaint(words, jobs, folder, files, seed, versions=1, on_picture=None,
            progress=None, cancel=None, on_step=None, on_fail=None):
    """Repaint every one of *jobs* (:class:`Repaint`) after *words* into
    *folder*, *versions* times each.  The callbacks are :func:`make`'s, with
    None for the cut path: a picture is as see-through as it was.  All jobs
    share the seeds, so a set comes out alike.  With ``on_fail(n, why)`` a
    picture that fails is left out."""
    why = refusal(words, repaint=True)
    if why:
        raise MakeError(why)
    words = words.strip().rstrip(".!,; ")
    if not words:
        raise MakeError("Describe the change first.")
    folder = os.path.abspath(folder)
    now = [None, None]                      # the job at work and its picture

    def _plan(n):
        job = jobs[n // versions]
        if now[0] is not job:
            now[:] = job, _Start(job, REPAINT)
        path = os.path.join(folder, "start.png")
        now[1].save(path)
        return ((STYLE_WORDS if job.style else THING_WORDS) % words,
                now[1].canvas, seed + n % versions, path)

    def _finish(_n, im, name, small):
        out = now[1].lay(im, small)
        if small:
            out.thumbnail((STEP_SIDE, STEP_SIDE))
        path = os.path.join(folder, name + ".png")
        out.save(path)
        return path, None
    try:
        _paintings(len(jobs) * versions, _plan, _finish, folder, files,
                   on_picture, progress, cancel, on_step, on_fail)
    finally:
        try:
            os.remove(os.path.join(folder, "start.png"))
        except OSError:
            pass


def keep(path, project, description):
    """Copy a picked picture into the project's own folder, named after its
    description; its path there."""
    return keep_as(path, os.path.join(project, MADE_PICTURES_DIR),
                   description, "picture", ".png")


def keep_as(path, folder, description, spare, ext):
    """Copy *path* into *folder* under a name of its own: the start of its
    description, or *spare* when that makes none.  Also for a made sound."""
    os.makedirs(folder, exist_ok=True)
    s = re.sub(r"[^\w -]+", "", unicodedata.normalize("NFC", description))
    s = " ".join(s.split())
    if len(s) > 48:                     # cut between two words where it can
        s = s[:49].rsplit(" ", 1)[0][:48]
    s = s.strip(" -_") or spare
    if re.fullmatch(r"(?i)con|prn|aux|nul|com\d|lpt\d", s):
        s += " " + spare
    n = 1
    while True:
        out = os.path.join(folder, s + ("" if n == 1 else " %d" % n) + ext)
        try:
            with open(out, "xb") as f, open(path, "rb") as src:
                shutil.copyfileobj(src, f)
            return out
        except FileExistsError:
            n += 1
