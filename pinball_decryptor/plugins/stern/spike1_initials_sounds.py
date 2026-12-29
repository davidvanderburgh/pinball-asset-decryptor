"""PAD-2695: the sounds of the Spike 1 score feed's "Send scores?" and initials pages (tools/padvm/s1/s1_initials.h).

A game has a tune, spoken lines and clicks for its own high score page. PAD's page plays the same tune and clicks, and a
line that only says "Enter your initials" (the games' other lines praise the player, wrong for a low score): the game's
own where it has one, else the one shipped with PAD. The owner can pick a file of their own for each, or none.

A sound that is not the game's own is added to the card's ``image.bin`` behind the last recording, where no sound script
points at it. :data:`TRAILER`, right before the sound directory, says where each one is, so the build that follows finds
them and a second Write takes them off again. The game program swaps a recording for them only while the page is up."""
import os
import struct
import wave
import zlib

from ...core import staged_changes

KINDS = ("tune", "say", "move", "enter")
NONE = "none"
#: the project's folder for the owner's files
FOLDER = "score_feed"
#: the longest each may play, seconds
LONGEST = {"tune": 180, "say": 15, "move": 3, "enter": 3}
WORDS = {"tune": "tune", "say": "spoken line", "move": "moving sound", "enter": "choosing sound"}

#: the end of what PAD added: each kind's offset (0 = none) and its file's CRC-32, where it all starts, MAGIC
TRAILER = struct.Struct("<4Q4IQ8s")
MAGIC = b"PADINI01"

#: the games' own recordings that say no more than "Enter your initials": (frames, SHA-256 of the samples)
NEUTRAL = {
    (65257, "41a1b3f1a49bd26ecfffccd6"): "Ghostbusters LE 1.17",
    (78169, "5ad0c6b0a35dac6b5bd860c2"): "Game of Thrones LE 1.37",
    (59152, "f8df87b3da456d54587af1cf"): "WWE WrestleMania LE 1.35",
}
#: the Network tab's rows: what it is, what plays when nothing is picked, its tooltip
ROWS = {
    "tune": ("Music", "The game's own", "Plays from \"Send scores?\" until the last player is done, and repeats. "
             "Up to 3 minutes of your file is used."),
    "say": ("Spoken line", "\"Enter your initials\"", "Plays once for each player, when their page comes up. "
            "Up to 15 seconds of your file is used."),
    "move": ("Moving", "The game's own", "Plays each time a flipper button moves to another letter, or between Yes and No. "
             "Up to 3 seconds of your file is used."),
    "enter": ("Choosing", "The game's own", "Plays each time Start picks a letter, or Yes or No. "
              "Up to 3 seconds of your file is used."),
}
_LINE = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "resources",
                     "feed_sounds", "enter_initials.wav")

_REQUEST = "_Z24sys_sound_effect_requestt"
_BEGIN = "_ZL42auto_game1_hstd_enter_initials_begin_startPv"
_START = "_ZL36auto_game1_hstd_enter_initials_startPv"
_NEED = (_REQUEST, _BEGIN, _START, "_Z24sys_sound_effect_requesttj", "_Z23sys_sound_effect_existst",
         "_Z21sys_sound_effect_killt", "sound_effect_table_data", "hook_sound_script_table_entry_count",
         "_ZL20sscr_execute_op_playP12sscr_state_s", "_Z36sys_flash_memory_decode_location_pdiyRhRy")
#: the newer programs' list of the recordings their scripts play, and what finds an entry of it (or makes one)
_HEAD_LIST = "_ZL16sound_header_map"
_HEADS = "_ZNSt8__detail9_Map_baseIySt4pairIKy7sound_sE"
_CLICK = "hook_hstd_enter_initials_%s_sound"
#: a sound script's steps: how many bytes follow each
_ARGS = {0: 0, 1: 2, 2: 2, 3: 0, 4: 2, 5: 6, 6: 0, 7: 1, 8: 4, 9: 15, 10: 9, 11: 1, 12: 2, 13: 4, 14: 1, 15: 4, 16: 1, 17: 8}
_LOOP, _PLAY = 7, 10
_LANGUAGES = 5


class SoundError(Exception):
    """In words for the person."""


# ---- the choice, kept beside the feed's tick -------------------------------------------------------------------------
def _raw(project):
    from . import score_feed as SF
    if not project:
        return {}
    try:
        raw = staged_changes.load(project).get(SF.STAGED_KEY)
    except Exception:                                   # noqa: BLE001 - an unreadable sidecar: the game's own
        return {}
    got = raw.get("sounds") if isinstance(raw, dict) else None
    return got if isinstance(got, dict) else {}


def choices(project):
    """``{kind: "" (the game's own), "none", or the file's path}``; a file that is gone is the game's own."""
    out = dict.fromkeys(KINDS, "")
    for kind, v in _raw(project).items():
        if kind not in out:
            continue
        if v == NONE:
            out[kind] = NONE
        elif isinstance(v, dict) and os.path.isfile(_path(project, kind)):
            out[kind] = _path(project, kind)
    return out


def names(project):
    """``{kind: the owner's own file name}`` of the kinds with a file."""
    raw, chosen = _raw(project), choices(project)
    return {k: str(raw[k].get("name") or os.path.basename(v)) for k, v in chosen.items() if v and v != NONE}


def rows(project):
    """The Network tab's rows: ``[{kind, label, tip, stock, value: "" | "none" | "file", name, path}]``."""
    chosen, own = choices(project), names(project)
    return [{"kind": k, "label": label, "stock": stock, "tip": tip, "value": "file" if k in own else chosen[k],
             "name": own.get(k, ""), "path": chosen[k] if k in own else ""}
            for k, (label, stock, tip) in ROWS.items()]


def _path(project, kind):
    return os.path.join(project, FOLDER, "initials_%s.wav" % kind)


def choose(project, kind, source=""):
    """*source*: ``""`` the game's own, ``"none"``, or a sound file (or a video), kept in the project as a WAV."""
    from . import score_feed as SF
    if kind not in KINDS:
        raise SoundError("There is no such sound.")
    to = _path(project, kind)
    value = source
    if source and source != NONE:
        _convert(source, to, LONGEST[kind])
        value = {"name": os.path.basename(source)}
    elif os.path.isfile(to):
        os.remove(to)
    data = staged_changes.load(project)
    raw = data.get(SF.STAGED_KEY) if isinstance(data.get(SF.STAGED_KEY), dict) else {}
    sounds = {k: v for k, v in _raw(project).items() if k in KINDS and k != kind}
    if value:
        sounds[kind] = value
    raw = dict(raw, sounds=sounds)
    if not sounds:
        raw.pop("sounds")
    raw.setdefault("on", False)
    raw.setdefault("url", "")
    data[SF.STAGED_KEY] = raw
    staged_changes.save(project, data)


def _convert(source, to, seconds):
    from ...core.audio import find_ffmpeg
    from . import coop_play as CP
    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        raise SoundError("ffmpeg is needed to read that file. Install it from the Prerequisites.")
    os.makedirs(os.path.dirname(to), exist_ok=True)
    tmp = to[:-4] + ".new.wav"
    try:
        try:
            got = CP.intro_audio(source, tmp, ffmpeg, max_seconds=seconds)
        except CP.CoopError as e:
            raise SoundError(str(e)) from None
        if not got or not os.path.isfile(tmp) or not _frames(tmp):
            raise SoundError("%s has no sound the app can read." % os.path.basename(source))
        os.replace(tmp, to)
    finally:
        if os.path.isfile(tmp):
            os.remove(tmp)


def _frames(path):
    try:
        with wave.open(path, "rb") as w:
            return w.getnframes()
    except (OSError, EOFError, wave.Error):
        return 0


def said(project):
    """What a Write says beside the feed: ``"2 sounds of your own"``, or ``""``."""
    n = len(names(project))
    off = sum(v == NONE for v in choices(project).values())
    own = "%d sound%s of your own" % (n, "" if n == 1 else "s") if n else ""
    return ", ".join(x for x in (own, "%d sound%s off" % (off, "" if off == 1 else "s") if off else "") if x)


# ---- what the game plays ---------------------------------------------------------------------------------------------
class _Program:
    def __init__(self, raw):
        import sys
        from . import spike1_video_modes as S1V
        sys.path.insert(0, os.path.join(S1V._REPO, "tools", "padvm"))
        import s1grow
        self.raw, self.names = raw, s1grow.symbols(raw)
        self.segs = [(va, off, filesz) for _at, t, off, va, filesz in (p[:5] for p in s1grow.phdrs(raw)) if t == 1]

    def at(self, addr, n):
        for va, off, filesz in self.segs:
            if va <= addr and addr + n <= va + filesz:
                return self.raw[off + addr - va:off + addr - va + n]
        return b"\0" * n

    def num(self, addr, n=4):
        return int.from_bytes(self.at(addr, n), "little")

    def requested(self, function, limit=400):
        """The sound effects *function* asks for by number, in order: what r0 was last set to before each call."""
        at, r0, out = self.names[function], None, []
        ends = min((a for a in self.names.values() if a > at), default=at + limit)
        for p in range(at, min(ends, at + limit), 4):
            i = self.num(p)
            if i & 0x0FFFF000 == 0x03A00000:            # mov r0, #n
                v, rot = i & 255, (i >> 8 & 15) * 2
                r0 = (v >> rot | v << (32 - rot)) & 0xFFFFFFFF if rot else v
            elif i & 0x0FF0F000 == 0x03000000:          # movw r0, #n
                r0 = i >> 4 & 0xF000 | i & 0xFFF
            elif i & 0x0FFFF000 == 0x059F0000:          # ldr r0, [pc, #n]
                r0 = self.num(p + 8 + (i & 0xFFF))
            elif i & 0x0F000000 == 0x0B000000:          # bl
                o = i & 0xFFFFFF
                if p + 8 + (o - (o >> 23 << 24)) * 4 == self.names[_REQUEST] and r0 is not None and r0 not in out:
                    out.append(r0)
        return out

    def scripts(self, effect):
        """The numbers of *effect*'s sound scripts. The list ends in 0; its numbers take 4 bytes, on some games 2."""
        at = self.num(self.names["sound_effect_table_data"] + 20 * effect + 8)
        count = self.num(self.names["hook_sound_script_table_entry_count"])
        for size in (4, 2):
            out = []
            while at and len(out) < 1000:
                n = self.num(at + size * len(out), size)
                if not n:
                    break
                out.append(n)
            if out and max(out) < count:
                return out
        return []


def _steps(m, master, script):
    """``[(op, its bytes)]`` of a sound script, in English."""
    p = master["table_off"] + 8 * script * _LANGUAGES
    at = struct.unpack("<Q", m[p:p + 8])[0]
    if not master["md_start"] <= at:
        return []
    b, p, out = m[at:at + 4096], 0, []
    while p < len(b) and b[p] and b[p] in _ARGS:
        out.append((b[p], bytes(b[p + 1:p + 1 + _ARGS[b[p]]])))
        p += 1 + _ARGS[b[p]]
    return out


def _plays(steps):
    return [struct.unpack_from("<Q", a, 1)[0] for op, a in steps if op == _PLAY]


class Sounds:
    """What the page plays on one game: ``tune`` and ``say`` are ``(effect, entry of its list)`` or None, ``plays``
    ``{kind: [where its recordings start in image.bin]}``, ``neutral`` the game's own plain line or 0."""

    def __init__(self, elf, m, master):
        self.tune = self.say = None
        self.plays = dict.fromkeys(KINDS, ())
        self.neutral = 0
        prog = _Program(elf)
        self.heads = next((n for n in prog.names if n.startswith(_HEADS) and "ixE" in n), "") if _HEAD_LIST in prog.names else ""
        self.ok = all(n in prog.names for n in _NEED)
        if _HEAD_LIST in prog.names and not (self.heads and "g_flashmem" in prog.names):
            self.ok = False
        if not self.ok:
            return
        lines = {}
        for effect in prog.requested(_BEGIN) + prog.requested(_START):
            for entry, script in enumerate(prog.scripts(effect)):
                steps = _steps(m, master, script)
                got = _plays(steps)
                if not got:
                    continue
                if any(op == _LOOP for op, _a in steps):
                    if self.tune is None:
                        self.tune, self.plays["tune"] = (effect, entry), got
                elif not self.tune or self.tune[0] != effect:
                    lines.setdefault(effect, {})[entry] = got
        plain = _neutral(m, master)
        for effect, entries in lines.items():
            for entry, got in entries.items():
                if self.say is None or set(got) & plain and not set(self.plays["say"]) & plain:
                    self.say, self.plays["say"] = (effect, entry), got
        self.neutral = min(plain, default=0)
        if set(self.plays["say"]) & plain:
            self.neutral = self.plays["say"][0]
        for kind, ways in (("move", ("cursor_left", "cursor_right")), ("enter", ("enter",))):
            found = []
            for way in ways:
                name = _CLICK % way
                for script in prog.scripts(prog.num(prog.names[name], 2)) if name in prog.names else ():
                    found += [o for o in _plays(_steps(m, master, script)) if o not in found]
            self.plays[kind] = found

    def shape(self, m, kind):
        """``(offset, frames, channels, divisor)`` of the recording an own file of *kind* takes the place of: the
        last of them, the one a tune repeats."""
        for off in reversed(self.plays[kind]):
            frames, ch, div = struct.unpack("<IHH", m[off:off + 8])
            if frames and ch in (1, 2) and 1 <= div <= 8:
                return off, frames, ch, div
        return None


def _neutral(m, master):
    import hashlib
    sizes = {n for n, _h in NEUTRAL}
    out = set()
    for rec in master["records"]:
        for off, frames, ch, _div in rec["tracks"]:
            if frames in sizes and off not in out:
                raw = bytes(m[off + 8:off + 8 + 2 * ch * frames])
                if (frames, hashlib.sha256(raw).hexdigest()[:24]) in NEUTRAL:
                    out.add(off)
    return out


# ---- on the card -----------------------------------------------------------------------------------------------------
def trailer(m, master):
    """``({kind: (offset, CRC-32)}, where PAD's sounds start)`` of the card, or ``({}, the directory's start)``."""
    end = master["md_start"]
    raw = bytes(m[end - TRAILER.size:end])
    got = TRAILER.unpack(raw) if len(raw) == TRAILER.size else None
    if not got or got[-1] != MAGIC or not 0 < got[8] < end:
        return {}, end
    return {k: (got[i], got[4 + i]) for i, k in enumerate(KINDS) if got[i]}, got[8]


def _crc(path):
    with open(path, "rb") as f:
        return zlib.crc32(f.read())


def files(chosen, sounds):
    """``{kind: file}``: the sounds the card has to carry, the shipped line with them where the game has no plain one."""
    out = {k: v for k, v in chosen.items() if v and v != NONE and sounds.plays[k]}
    if not chosen["say"] and sounds.say and not sounds.neutral and os.path.isfile(_LINE):
        out["say"] = _LINE
    return out


def wanted(project, elf, m, master, log=None, afresh=False):
    """The bodies to add to image.bin, ``[(kind, bytes, CRC-32)]``; None when the card needs nothing new.
    *afresh*: longer sounds go in too, and what an earlier build put on the card would be lost behind them."""
    from . import spike1 as S
    import numpy as np
    sounds = Sounds(elf, m, master)
    if not sounds.ok:
        return None
    todo = files(choices(project), sounds)
    have, _start = trailer(m, master)
    if not afresh and all(k in have and have[k][1] == _crc(p) for k, p in todo.items()):
        return None
    out = []
    for kind, path in todo.items():
        shape = sounds.shape(m, kind)
        if shape is None:
            continue
        off, frames, ch, div = shape
        rate = S._BASE_RATE // div
        try:
            rep, rep_rate = S._load_wav(path)
        except Exception as e:                          # noqa: BLE001 - the game's own plays then
            if log:
                log("  ! Initials page: the %s could not be read (%s), so the game's own plays." % (WORDS[kind], e), "warning")
            continue
        rep = S._mix_channels(S._resample(rep, rep_rate, rate), ch)
        orig = np.frombuffer(bytes(m[off + 8:off + 8 + 2 * ch * frames]), "<i2").astype(np.float32).reshape(-1, ch)
        rep = S._match_level(rep, orig, 0.0, how=S._level_how(None), rate=rate)
        pcm = np.rint(rep).astype("<i2").tobytes()
        body = struct.pack("<IHH", len(rep), ch, div) + pcm
        out.append((kind, body + b"\0" * (-len(body) % 8), _crc(path)))
    return out or None


def lay_out(own, start, room=0):
    """The bytes of *own* (:func:`wanted`) as they go in at *start*, :data:`TRAILER` last; at least *room* bytes, so a
    file that already had some never gets shorter."""
    at, crcs, out = dict.fromkeys(KINDS, 0), dict.fromkeys(KINDS, 0), bytearray()
    for kind, body, crc in own:
        at[kind], crcs[kind] = start + len(out), crc
        out += body
    out += b"\0" * max(0, room - TRAILER.size - len(out))
    return bytes(out) + TRAILER.pack(*(at[k] for k in KINDS), *(crcs[k] for k in KINDS), start, MAGIC)


def defines(project, elf, m, master, log=None):
    """The ``S1_INI_...`` lines of the build's ``s1_data.h`` for the card as it is now, and whether any recording is
    swapped: ``(text, bool)``."""
    say = log or (lambda *a, **k: None)
    chosen, sounds = choices(project), Sounds(elf, m, master)
    if not sounds.ok:
        say("Initials page: this game program's sounds are not ones PAD can use, so only its clicks play.", "warning")
        return "", False
    have, _start = trailer(m, master)
    swaps, todo = [], files(chosen, sounds)
    put = {}
    for kind in KINDS:
        to = 0
        if kind in todo:
            got = have.get(kind)
            to = got[0] if got and got[1] == _crc(todo[kind]) else 0
            if not to:
                say("Initials page: the %s is not on the card, so %s." % (
                    WORDS[kind], "none is spoken" if kind == "say" and not sounds.neutral else "the game's own plays"), "warning")
        if kind == "say" and not to and chosen[kind] != NONE:
            to = sounds.neutral
        put[kind] = to
        swaps += [(off, to) for off in sounds.plays[kind] if to and off != to and off not in [s[0] for s in swaps]]
    tune = sounds.tune if chosen["tune"] != NONE else None
    line = sounds.say if chosen["say"] != NONE and put["say"] else None      # never the game's praise
    text = ["#define S1_INI_TUNE %d" % (tune or (0, 0))[0], "#define S1_INI_TUNE_AT %d" % (tune or (0, 0))[1],
            "#define S1_INI_SAY %d" % (line or (0, 0))[0], "#define S1_INI_SAY_AT %d" % (line or (0, 0))[1],
            "#define S1_INI_MOVE %d" % (chosen["move"] != NONE), "#define S1_INI_ENTER %d" % (chosen["enter"] != NONE),
            "#define S1_INI_SWAPS %d" % len(swaps)]
    if swaps:
        text.append("static const uint64_t S1_INI_SWAP[S1_INI_SWAPS][2] = {%s};"
                    % ", ".join("{0x%XULL, 0x%XULL}" % s for s in swaps))
        if sounds.heads:                                # the game's list of what it plays: s1_initials.h, ini_head
            text.append('#define S1_INI_HEADS "%s"' % sounds.heads)
    def what(k):
        if chosen[k] == NONE or not sounds.plays[k] or k == "say" and not put[k]:
            return "off"
        if chosen[k] and put[k]:
            return "your own" if k != "say" or put[k] != sounds.neutral else "\"Enter your initials\""
        return "\"Enter your initials\"" if k == "say" else "the game's own"
    say("Initials page: %s." % ", ".join("%s %s" % (WORDS[k], what(k)) for k in KINDS), "info")
    return "\n".join(text) + "\n", bool(swaps)


def on_card(project, card, elf, log=None):
    """:func:`defines` for the written card image *card*."""
    from . import spike1 as S
    from ...core.longpath import ext as lp
    from .formats import spike1_linux_partitions
    parts = spike1_linux_partitions(card)
    with open(lp(card), "rb") as disk:
        reader, _dir, image, _sp, _sn = S.locate_assets(disk, parts)
        fmap = S._FileMap(reader, image)
        m = S._CardWindow(disk, fmap)
        return defines(project, elf, m, S.parse_master(m, fmap.size), log)
