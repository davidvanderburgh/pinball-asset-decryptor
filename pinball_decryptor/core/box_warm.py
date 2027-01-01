"""PAD-2591: what a saved boot of a boxed game depends on.

Barrels of Fun, Spooky, American Pinball, Pinball Brothers, Dutch Pinball and
Pedretti games run in a container that criu can freeze (``tools/xbox_emu``).
``tools/xbox_emu/boxwarm.py`` keeps the first attract screen after a full boot
and starts from it after an edit, by the rule in :mod:`.warm_start`.  Which of
a build's files a game has already read is not guessed: the files it opened
while booting are watched, so one rule serves every maker:

* a picture, sound or video the game has not opened yet is read when it is
  needed, and a changed one simply takes its place;
* any other file that differs is a boot;
* so is any change to the settings and scores the game keeps.

Pure functions and the standard library alone: the rig runs this with its own
Python, the tests without a rig.
"""

import re
import struct

from .warm_start import FROZEN, LATE

#: maker -> its boxed rigs that can start from a saved boot.  Predator
#: (Pinball Brothers' ``pb`` rig) is up 3 seconds sooner by booting.
RIGS = {
    "ap": ("ap",),
    "bof": ("bof",),
    "spooky": ("spooky",),
    "pb": ("pbio",),
    "dp": ("dp",),
    "pedretti": ("pedretti",),
}


def offered(mfr):
    """Can this maker's emulated games start from a saved boot?"""
    # parity: the makers whose games run in the container. Not JJP: its game's own child process ptraces it, so criu
    # is refused ("Unable to interrupt task: Operation not permitted", Guns N' Roses 3.03, PAD-2626)
    return mfr.key in RIGS


# -- files ------------------------------------------------------------------
_KINDS = {
    "picture": "png jpg jpeg webp bmp gif tga dds ktx dmd cdmd ctex",
    "sound": "wav ogg mp3 flac opus sample oggvorbisstr oggstr mp3str",
    "video": "webm mp4 ogv mkv avi mov m4v mpg mpeg",
}
_WHAT = {ext: what for what, exts in _KINDS.items() for ext in exts.split()}


def media(path):
    """"picture", "sound", "video", or "" for a file that is none of them."""
    return _WHAT.get(path.rsplit(".", 1)[-1].lower(), "") if "." in path else ""


def what(path):
    """What the owner calls the file."""
    return media(path) or "game file"


def kind(path, read, replaceable=True):
    """LATE for media the game had not opened when its boot was saved, if the
    rig can put another file in its place; FROZEN for everything else."""
    return LATE if replaceable and not read and media(path) else FROZEN


#: What the prepare scripts keep at the top of a build for themselves, naming
#: the update it came from; Barrels of Fun's updates carry the check sums of
#: their own files (``md5``).  All of them differ after every edit.
_OURS = frozenset(("used", ".used", "src", "src_key", "source", "stamp", "md5", ".complete",
                   ".pad_id", ".pad_source"))


def ours(path):
    return path in _OURS


#: What a game writes among its settings that says nothing about them.
_NOISE = re.compile(r"(?:^|/)(?:logs?|shader_cache|vulkan|\.cache|\.pulse|cache|tmp)(?:/|$)|\.(?:log|bak|tmp)(?:\.\d+)?$", re.I)


#: Counts of games started and coins dropped, in files of their own.  Every
#: game played moves them, and nothing on the screen depends on them: they are
#: no reason to boot.  boxload.sh leaves the newest in place (the same words).
_COUNTERS = re.compile(r"audit[^/]*$", re.I)


#: The Arabian Nights rig lays the update's own files among the settings.
_LAID_IN = re.compile(r"^(?:pp$|andata/)")

#: A rig's sound bank the game holds whole in memory, in the format of
#: ``plugins/cgc/warm_start.py``: a changed sound of the same length is written
#: into the saved boot.
BANKS = {"pedretti": "update/andata/usb.so"}


def noise(path):
    return bool(_NOISE.search(path) or _COUNTERS.search(path) or _LAID_IN.search(path))


#: Pinball Brothers' Linux games keep everything in one ``<title>.nvr``: the
#: blocks of it (by the program's own names) that move while the game is only
#: switched on.  The rest is adjustments, scores, language, volume, coins.
NVR_COUNTERS = (b"feature_audit_memory", b"system_timestamps", b"current_date", b"swh_history")
#: a line of its table: number, alignment, address in the program, size, times written
_NVR_LINE = struct.Struct("<IIQQQ")
_NVR_BLOCK = 0x1000


def symbols(elf, names):
    """``{address: name}`` for these names of a 64-bit program."""
    if elf[:5] != b"\x7fELF\2":
        return {}
    at, = struct.unpack_from("<Q", elf, 0x28)
    each, count = struct.unpack_from("<HH", elf, 0x3a)
    heads = [struct.unpack_from("<IIQQQQIIQQ", elf, at + i * each) for i in range(count)]
    out = {}
    for h in heads:
        if h[1] != 2:                   # SHT_SYMTAB
            continue
        text = elf[heads[h[6]][4]:heads[h[6]][4] + heads[h[6]][5]]
        want = {text.find(b"\0" + n + b"\0") + 1: n for n in names}
        want.pop(0, None)
        for name, _info, _other, _sec, value, _size in struct.iter_unpack("<IBBHQQ", elf[h[4]:h[4] + h[5]]):
            if name in want:
                out[value] = want[name]
    return out


def nvr_settings(data, counters):
    """A ``.nvr`` without what counts by itself.  *counters*: the addresses
    of NVR_COUNTERS in the program (none known: all of it counts)."""
    if not counters:
        return data
    out = bytearray(data)
    for at in range(0, _NVR_BLOCK, _NVR_LINE.size):
        number, _align, address, size, _written = _NVR_LINE.unpack_from(data, at)
        if not address or not 0 < size <= _NVR_BLOCK * 4:
            break
        out[at + 24:at + 32] = bytes(8)
        if address in counters:
            out[number * _NVR_BLOCK:number * _NVR_BLOCK + size] = bytes(size)
    return bytes(out[:len(data)])


def same_game(was, now):
    """Are two sets of file names the same game's?"""
    was, now = set(was), set(now)
    return bool(was) and len(was & now) * 2 >= max(len(was), len(now))


# -- run options ------------------------------------------------------------
#: The variables box.sh takes for options of a run.
OPTION = re.compile(r"^(?:PAD|BOF|SPK|SPP|AP|PB|PBIO|DP|PED|PROC)[A-Z]*_|^PADVM|^PADMODES")
#: They change the window, the sound or whose run it is, not the game.
_HARMLESS = re.compile(
    r"^(?:PAD_(?:SLOT|LABEL|TICKET|RUN_ID|VISIBLE|HIDDEN|AUDIO\w*|TITLE|PULSE\w*|BOARD\w*|WARM\w*|SAVES|REWIND|GAMEKEYS|HOLDER|SESSION|ROOT"
    r"|RIG_\w+|TEST_\w+)|BOF_KEYS|PROC_KEYS|\w+_KEYS|\w+_DISPLAY)$")
#: A run made of more than the build: modes being tried, a replay, a clip, a
#: machine's own settings, or anything from a Windows drive.  It neither uses nor leaves a saved boot.
_SPECIAL = re.compile(
    r"^PADMODES|^PADVM|_OVERLAY$|^PAD_MODS|_MODS$|REPLAY|CLIP|_SETTINGS$|_FRESH$|_HOME_DIR$|_MACHINE$|_GAME_DIR$")


def options(environ):
    """``(facts, special)``: the run options that shape a boot, and the name of
    one that rules a saved boot out (or "")."""
    out, special = {}, ""
    for name in sorted(environ):
        value = environ[name]
        if not OPTION.search(name) or _HARMLESS.search(name) or not value:
            continue
        if _SPECIAL.search(name) or value.startswith("/mnt/") or re.search(r"/box\d+/in/", value):
            if value != "0":
                special = special or name
            continue
        out[name] = value
    return out, special


# -- presses ----------------------------------------------------------------
#: rig -> (its log, what a press looks like in it).  The others leave a mark in
#: the box (``pressed``) when a switch is asked for.
PRESSES = {
    "ap": ("rig.log", re.compile(r"\bsw: (?!drain|no switch|reset)\S+")),
    "bof": ("hw/bofhw.log", re.compile(r"\bSW \d+ -> active \(ctl")),
    "spooky": ("warden.log", re.compile(r"\bswitch \d+ .* on\b")),
    "pbio": ("board.log", re.compile(r"\bswitch \d+ .* on\b")),
}


def presses(rig, text):
    """The switch presses in a piece of the rig's log."""
    if rig not in PRESSES:
        return []
    return [line for line in text.splitlines() if PRESSES[rig][1].search(line)]
