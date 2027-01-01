#!/usr/bin/env python3
"""mkpedmodes.py - custom modes on Pedretti's Tales of the Arabian Nights Remake (PAD-2384): port, check and build.

The game program ``update/pp`` is Chicago Gaming's "z5" engine (the one in Cactus Canyon's ``pin``) for a 64-bit
Raspberry Pi, so the modes' library is the same source, ``plugins/cgc/padrules_z5.c``.  Two things differ in how it
gets there:

* a Pedretti update copies ``pp`` and three files of game data to the machine and nothing else, so everything goes
  inside ``pp``: the stock file with one block of code in its unused room (``totan_stub.c``), then the library, then
  the modes, then a 48-byte tail that says where they are.  Take those away and the file is the stock one;
* PAD has no compiler for the machine, so the library is built once (``build_totan.py``) and a project's modes are
  packed as data (``core/padrules.py`` data_blob).

The project's video mode goes the same way (PAD-2510): the same library plays it (``plugins/cgc/vm_cgc_runtime.h``),
from data beside the modes' (``plugins/pedretti/video_modes.py`` packs it).

Write puts them into its own copy of ``pp``: the project's file never holds modes.

Funhouse 2.0 (PAD-2516) is another program with its own builder, ``mkfh2modes.py``: the functions here that take a port
or a title pass its ones on.

  mkpedmodes.py port <pp> [--examples]      write ports/TOTAN.json (and examples/TOTAN/)
  mkpedmodes.py check <mode dir> TOTAN
  mkpedmodes.py embed <mode dir> TOTAN <pp> <out pp>
"""
import argparse
import hashlib
import importlib.util
import json
import os
import re
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
PORTS = os.path.join(HERE, "ports")
EXAMPLES = os.path.join(HERE, "examples")
PREBUILT = os.path.join(HERE, "prebuilt")
VIDEO_H = os.path.join(REPO, "pinball_decryptor", "plugins", "cgc", "vm_cgc_runtime.h")
ENGINE = os.path.join(REPO, "pinball_decryptor", "core", "video_mode", "engine")
#: the video mode player's parts, out of ENGINE
ENGINE_FILES = ("vm_engine.c", "vm_engine.h", "vm_tables.h", "vm_kinds2.c", "vm_rules.c", "vm_pays.h", "vm_dots.c",
                "vm_dots.h", "vm_dots_tables.h", "vm_total.h")
HOST_C = os.path.join(REPO, "pinball_decryptor", "plugins", "cgc", "padrules_z5.c")
HOST_PAGE_H = os.path.join(REPO, "pinball_decryptor", "plugins", "cgc", "padrules_page.h")
CORE_H = os.path.join(REPO, "tools", "padvm", "padrules.h")
STUB_C = os.path.join(HERE, "totan_stub.c")
LIB, STUB = "pad_rules.so", "totan_stub.bin"
LABEL, GAME, MAKER = "TOTAN", "Tales of the Arabian Nights", "Pedretti"
PP = PROGRAM = "update/pp"
GEN_MARK = "written by tools/pedretti_emu/modes/mkpedmodes.py"

#: mode keys this game's library cannot do
NOT_HERE = (
    # parity: the game starts its ball save only as part of its own ball start, with no call to ask it for one
    "ball_save",
    # parity: during a game the display is the game's own: the library draws only the settings page, in attract
    # (a video mode does draw on it, PAD-2510)
    "panel",
)
#: light-beam switches, which read 1 while nothing is in the beam, and the one that is always closed: counted
#: straight through the switch table (9 = WPC 11).  Read from the running game: it only starts with these turned round
OPTOS = (20, 25, 26, 27, 28, 29, 30, 31, 46)
#: the flipper buttons (F4 and F2), Williams numbers counted straight through, as the game's own switch test takes them
FLIPPERS = (0x84, 0x82)
#: where the game draws its dots on the 1920 x 1080 LCD: left, top (above the screen's edge), pixels a dot, pixels a lamp
DMD = (64, -3, 14, 7)
SOLENOIDS = 16                                   # above these are holds, motors and flashers with other drivers
#: the video mode (PAD-2510): the hole that holds the ball meanwhile and every which ball in it starts one, the
#: buttons (the game's own numbers: a matrix switch is (column - 1) * 8 + row + 8, so Start, 13, is 11; a flipper
#: button F1..F8 is 0x81..0x88), and the 128 x 32 dots over the game's own display, a 256 x 64 panel of 7 px lamps
#: whose first 3 rows of pixels are above the screen's top
VIDEO = {"hold": 21, "hold_name": "BAZAAR EJECT", "every": 3, "left": 0x84, "right": 0x82, "action": 11,
         "dmd": (64, -3, 14, 7), "screen": (1920, 1080), "seed": 1}
BOTH = struct.Struct("<4s3I")
TAIL = struct.Struct("<5Q8s")
MARK = b"PADRULES"

_MOD = {}


def _load(name, path):
    if _MOD.get(name) is None:
        spec = importlib.util.spec_from_file_location(name, path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        _MOD[name] = mod
    return _MOD[name]


def cg():
    """The Chicago Gaming builder: the same engine, so the same way of naming and choosing its parts."""
    return _load("pad_mkcgcmodes_ped", os.path.join(REPO, "tools", "cgc_emu", "modes", "mkcgcmodes.py"))


def rules():
    return _load("pad_padrules_ped", os.path.join(REPO, "pinball_decryptor", "core", "padrules.py"))


def ms():
    return rules().mk()


class Refused(Exception):
    """Modes that cannot go on this game, in words for the person."""


FH2 = "FH2"


def _fh2(name, *args):
    """Funhouse 2.0's own builder (mkfh2modes.py) does it."""
    mod = _load("pad_mkfh2modes", os.path.join(HERE, "mkfh2modes.py"))
    try:
        return getattr(mod, name)(*args)
    except mod.Refused as e:
        raise Refused(str(e)) from None


def _is_fh2(port):
    return (port or {}).get("host") == "fh2"


def __getattr__(name):
    if name.startswith("__"):
        raise AttributeError(name)
    return getattr(ms(), name)


# ============================================================================ the game program


class Program:
    """``pp``: a 64-bit little-endian ARM program that exports its names."""

    def __init__(self, raw):
        self.raw = raw
        try:
            if raw[:6] != b"\x7fELF\x02\x01" or struct.unpack_from("<H", raw, 18)[0] != 183:
                raise ValueError("not a 64-bit ARM program")
            phoff, = struct.unpack_from("<Q", raw, 32)
            size, count = struct.unpack_from("<HH", raw, 54)
            self.ph = [(phoff + i * size,) + struct.unpack_from("<IIQQQQQQ", raw, phoff + i * size)
                       for i in range(count)]
            self.load = [p for p in self.ph if p[1] == 1]
            self.dynamic = next(p for p in self.ph if p[1] == 2)
            self.tags = {}
            for at in range(self.dynamic[3], self.dynamic[3] + self.dynamic[6], 16):
                tag, v = struct.unpack_from("<QQ", raw, at)
                if not tag:
                    break
                self.tags.setdefault(tag, (at, v))
            sym, stre = self.off(self.tags[6][1]), self.off(self.tags[5][1])
            self.syms = {}
            for at in range(sym, stre, 24):              # .dynstr follows .dynsym
                name, _i, _o, shndx, value, _sz = struct.unpack_from("<IBBHQQ", raw, at)
                if name and shndx:
                    end = raw.index(b"\0", stre + name)
                    self.syms.setdefault(raw[stre + name:end].decode("ascii", "replace"), value)
        except (struct.error, StopIteration, KeyError, IndexError, ValueError):
            raise Refused("this project has no Tales of the Arabian Nights game program PAD can read") from None

    def off(self, va):
        for p in self.load:
            if p[4] <= va < p[4] + p[6]:
                return va - p[4] + p[3]
        raise ValueError("address 0x%x is not in the file" % va)

    def u32(self, va):
        return struct.unpack_from("<I", self.raw, self.off(va))[0]

    def pointers(self):
        """``{address: what the loader puts there}`` for every pointer in the program's data."""
        at, size = self.off(self.tags[7][1]), self.tags[8][1]
        return {o: a for o, info, a in struct.iter_unpack("<QQq", self.raw[at:at + size]) if info & 0xffffffff == 1027}

    def text(self, va):
        try:
            at = self.off(va)
        except ValueError:                               # room for a name the program fills in as it runs
            return ""
        return self.raw[at:self.raw.index(b"\0", at)].decode("ascii", "replace")

    def code_sum(self):
        """A checksum of the program's own code and names' places, which the Text tab's edits leave alone."""
        raw = self.raw
        shoff, = struct.unpack_from("<Q", raw, 40)
        count, stridx = struct.unpack_from("<HH", raw, 60)
        sec = [struct.unpack_from("<IIQQQQIIQQ", raw, shoff + 64 * i) for i in range(count)]
        h = hashlib.sha256()
        for s in sec:
            name = raw[sec[stridx][4] + s[0]:].split(b"\0", 1)[0] if s[0] < 4096 else b""
            if name in (b".text", b".dynsym", b".plt"):
                h.update(raw[s[4]:s[4] + s[5]])
        return h.hexdigest()


def _strip(raw):
    """*raw* without a tail PAD put there (a ``pp`` taken from a Write)."""
    if len(raw) > TAIL.size and raw[-8:] == MARK:
        raise Refused("this game program already has custom modes or a video mode in it. "
                      "Extract the official update again")
    return raw


def _program(raw, port=None):
    prog = Program(_strip(raw))
    try:
        same = not port or prog.code_sum() == port["code_sha256"]
    except (struct.error, IndexError):
        same = False
    if not same:
        raise Refused("this is a Tales of the Arabian Nights version PAD cannot put custom modes in. "
                      "They need version %s" % port["version"])
    return prog


def make_port(pp, version):
    """The port: every name is the program's own, as its operator tests show them."""
    with open(pp, "rb") as f:
        raw = f.read()
    prog, CG = _program(raw), cg()
    ptr = prog.pointers()

    def names(table, count):
        at = ptr[prog.syms[table]]
        return [prog.text(ptr[at + 8 * i]).strip() if at + 8 * i in ptr else "" for i in range(count)]

    def used(name):
        return bool(name) and not re.match(r"(?i)\*?(unused|not used|null|switch \d+$)", name)

    seen, sw = set(), {}
    for lin, name in enumerate(names("hook_switch_names", 73)):
        if lin >= 9 and used(name):
            sw[CG._uniq(CG.key(name.lstrip("*")), seen)] = (CG._wpc(lin - 8), name.lstrip("*"))
    seen, lamps, lit = set(), {}, set()
    for i in range(73):                                      # the lamps with an LED: 56 bytes each
        col, mask = prog.raw[prog.off(prog.syms["an_lamp_to_led_map"]) + 56 * i:][:2]
        lit.add((col + 1) * 10 + mask.bit_length())
    for i, name in enumerate(names("hook_lamp_names", 65)):
        if i and used(name) and CG._wpc(i) in lit:
            lamps[CG._uniq(CG.key(name), seen)] = (CG._wpc(i), name)
    seen, coils = set(), {}
    for num, name in enumerate(names("hook_coil_names", SOLENOIDS + 1)):
        if num and used(name) and not CG._NOT_A_MODE_COIL.search(name) and not re.search(r"(?i)\bkick\b", name):
            coils[CG._uniq(CG.key(name), seen)] = (num, name)
    table = prog.syms["hook_sound_table"]
    count, rows = prog.u32(table), ptr[table + 8]
    at = prog.off(rows)
    snd = {"sound_%03d" % n: n for n in range(1, count) if any(raw[at + 6 * n:at + 6 * n + 6])}
    return {
        "title": GAME, "game": LABEL, "version": version, "maker": MAKER, "engine": "padrules", "host": "z5",
        "program": PROGRAM, "code_sha256": prog.code_sum(),
        "switches": list(sw), "switch_ids": {k: v[0] for k, v in sw.items()},
        "switch_names": {k: v[1] for k, v in sw.items()}, "optos": [],       # the library turns them round (OPTOS)
        "cabinet_ids": sorted({v[0] for v in sw.values() if CG._CABINET.search(v[1])}),
        "coils": list(coils), "coil_ids": {k: v[0] for k, v in coils.items()},
        "coil_names": {k: v[1] for k, v in coils.items()},
        # not the ramp diverter: this winding pulls it in, and a separate one (DIVERTER HOLD) may stay on
        "coil_holds": [k for k, v in coils.items() if re.search(r"(?i)magnet", v[1])],
        "coil_pulse": {k: CG.COIL_PULSE for k in coils},
        "lamps": list(lamps), "lamp_ids": {k: v[0] for k, v in lamps.items()},
        "lamp_names": {k: v[1] for k, v in lamps.items()},
        "sounds": list(snd), "sound_ids": snd,
        "keys_not_here": list(NOT_HERE), "points_scale": 1, "display": [128, 32],
        "flippers": list(FLIPPERS),
        "rgb_lamps": list(lamps),                            # PAD-2513: every lamp here lights a full color LED
    }


def ports():
    return sorted(fn[:-5] for fn in os.listdir(PORTS) if fn.endswith(".json")) if os.path.isdir(PORTS) else []


def load_port(label_or_path):
    path = label_or_path if os.path.isfile(label_or_path or "") else os.path.join(PORTS, "%s.json" % label_or_path)
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def keys_not_here(port):
    if _is_fh2(port):
        return _fh2("keys_not_here", port)
    return sorted(set(ms().keys_not_here(port)) | set(rules().NOT_HERE) | set(NOT_HERE))


def label_for_extract(folder, meta=None):
    """The title of a project folder, by the game program in it."""
    if _fh2("in_project", folder):
        return FH2
    here = all(os.path.isfile(os.path.join(folder or "", "update", *p)) for p in (("pp",), ("andata", "dtt.so")))
    return LABEL if here else ""


def install_note(label=""):
    if label == FH2:
        return _fh2("install_note", label)
    return ("Install the update from a USB drive the way you install any update. To take the modes out, delete them "
            "and write the update again, or install the official update.")


def loads_how(label=""):
    if label == FH2:
        return _fh2("loads_how", label)
    return "the update's game program carries them"


def check_program(path, port):
    """Refused when the game program at *path* is not the version the modes are made for."""
    if _is_fh2(port):
        return _fh2("check_program", path, port)
    with open(path, "rb") as f:
        _program(f.read(), port)


def runtime_files(port=None):
    if _is_fh2(port):
        return _fh2("runtime_files", port)
    return (CORE_H, HOST_C, rules().LAMP_MAP_H, rules().QUIET_SDL_H, HOST_PAGE_H) + rules().PAGE_FILES


# ============================================================================ the check


def check_modes(mode_dir, port, blocks=False):
    if _is_fh2(port):
        return _fh2("check_modes", mode_dir, port)
    modes, problems = rules().check(mode_dir, port)
    for m in modes or ():
        for k in NOT_HERE:
            if (m.get(k) or "").strip():
                problems.append("%s: %s is not on %s" % (m.get("name") or "a mode", k, port["title"]))
    return modes, problems


check = check_modes


def has_modes(mode_dir):
    return bool(mode_dir) and os.path.isdir(mode_dir) and any(fn.endswith(".mode") for fn in os.listdir(mode_dir))


def data(mode_dir, port, video=b"", feed=b""):
    """What the library reads: the modes' data; with a video mode or the score feed's settings (``scorefeed.cfg``), a
    short header, that (empty with no modes), the video mode's and the settings."""
    if _is_fh2(port):
        return _fh2("data", mode_dir, port)
    if not (video or feed):
        return _rules_data(mode_dir, port)
    r = _rules_data(mode_dir, port) if has_modes(mode_dir) else b""
    out = BOTH.pack(b"PRV1", len(r), len(video), len(feed)) + r + bytes(-len(r) % 16) + video
    return out + bytes(-len(video) % 16) + feed if feed else out


def _rules_data(mode_dir, port):
    modes, problems = check_modes(mode_dir, port)
    if problems:
        raise Refused("the modes do not pass the check: " + "; ".join(problems[:6]))
    try:
        return rules().data_blob(modes, rules().checked_port(port))
    except rules().RulesError as e:
        raise Refused(str(e)) from None


# ============================================================================ the build


def title_h():
    return ("/* %s - %s (PAD-2384) */\n#define CGR_PROGRAM \"%s\"\n#define CGR_SLUG \"%s\"\n"
            "#define CGR_MAKER \"%s\"\n#define CGR_OPTOS { %s }\n" % (
                GEN_MARK, GAME, PROGRAM.rsplit("/", 1)[-1], LABEL, MAKER, ", ".join(str(n) for n in OPTOS))
            + cg().dmd_h(DMD))


def video_title_h():
    v = VIDEO
    rows = [("VMC_GAME", '"%s"' % GAME), ("VMC_PROGRAM", '"%s"' % PROGRAM.rsplit("/", 1)[-1]), ("VMC_ENGINE_Z5", 1),
            ("VMC_ENGINE_Z5_A64", 1), ("VMC_SEED", "%du" % v["seed"]), ("VMC_LIGHT_EVERY", v["every"]),
            ("VMC_HOLD_NAME", '"%s"' % v["hold_name"]), ("VMC_HOLD_LINEAR", v["hold"]), ("VMC_LEFT_LINEAR", v["left"]),
            ("VMC_RIGHT_LINEAR", v["right"]), ("VMC_ACTION_LINEAR", v["action"])]
    rows += zip(("VMC_DMD_X", "VMC_DMD_Y", "VMC_DMD_PITCH", "VMC_DMD_CELL"), v["dmd"])
    rows += zip(("VMC_FB_W", "VMC_FB_H"), v["screen"])
    return "/* %s - %s (PAD-2510) */\n" % (GEN_MARK, GAME) + "".join("#define %s %s\n" % r for r in rows)


#: PAD-2736: the score feed, the Chicago Gaming games' own source, compiled where it is (it includes by place), with what
#: it includes
FEED_C = os.path.join(REPO, "tools", "cgc_emu", "cgc_feed.c")
VOTES_H = os.path.join(REPO, "pinball_decryptor", "plugins", "cgc", "padrules_votes.h")
FEED_FILES = [VOTES_H] + [os.path.join(REPO, *p.split("/")) for p in (
    "tools/cgc_emu/cgc_names.h", "tools/cgc_emu/cgc_chat.h",
    "tools/jjp_emu/jjp_feed.c", "tools/jjp_emu/mode_board.h", "tools/jjp_emu/jjp_week.h", "tools/jjp_emu/pad_names.h",
    "tools/jjp_emu/pad_chat.h", "tools/jjp_emu/jjp_room_lights.h", "tools/spike2_emu/modes/sdk/room_lights.h")]

VIDEO_C = ("/* pad_video_modes.c - %s (PAD-2510) */\n#define _GNU_SOURCE\n#define kill vm_engine_kill\n"
           "#include \"vm_engine.c\"\n#include \"vm_pays.h\"\n#include \"vm_dots.c\"\n#undef kill\n"
           "#include \"vm_total.h\"\n#include \"vmc_title.h\"\n#include \"vm_cgc_runtime.h\"\n" % GEN_MARK)


def write_sources(out_dir):
    """The library's sources as build_totan.py compiles them."""
    inc = os.path.join(out_dir, "include")
    os.makedirs(inc, exist_ok=True)
    engine = [os.path.join(ENGINE, fn) for fn in ENGINE_FILES]
    core_h, host_c, *page = runtime_files()
    for src, dst in [(host_c, os.path.join(out_dir, "pad_rules.c"))] + [
            (p, os.path.join(inc, os.path.basename(p))) for p in (core_h, *page, VIDEO_H, VOTES_H, *engine)]:
        with open(src, encoding="utf-8") as f, open(dst, "w", encoding="utf-8", newline="\n") as g:
            g.write(f.read())
    for path, text in ((os.path.join(inc, "cgr_title.h"), title_h()),
                       (os.path.join(inc, "vmc_title.h"), video_title_h()),
                       (os.path.join(out_dir, "pad_video_modes.c"), VIDEO_C)):
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)


def source_sums():
    """What prebuilt/ was made from: ``{name: checksum}``, line ends left out of it."""
    out = {k: hashlib.sha256(t.encode()).hexdigest() for k, t in (
        ("cgr_title.h", title_h()), ("vmc_title.h", video_title_h()), ("pad_video_modes.c", VIDEO_C))}
    for p in [*runtime_files(), STUB_C, VIDEO_H, FEED_C, *FEED_FILES] + [os.path.join(ENGINE, fn) for fn in ENGINE_FILES]:
        with open(p, "rb") as f:
            out[os.path.basename(p)] = hashlib.sha256(f.read().replace(b"\r\n", b"\n")).hexdigest()
    return out


def _prebuilt(name):
    try:
        with open(os.path.join(PREBUILT, name), "rb") as f:
            return f.read()
    except OSError:
        raise Refused("this copy of PAD is missing a part of its custom modes (%s). Install PAD again" % name) from None


def embed(raw, blob, port):
    """The game program *raw* with the modes in *blob* in it."""
    if _is_fh2(port):
        return _fh2("embed", raw, blob, port)
    prog, stub, lib = _program(raw, port), _prebuilt(STUB), _prebuilt(LIB)
    seg = next(p for p in prog.load if p[2] & 1)                             # the code's segment
    nxt = min(p[3] for p in prog.load if p[3] > seg[3])
    at = (seg[3] + seg[6] + 0xfff) & ~0xfff
    end = at + len(stub)
    if end > nxt or any(raw[seg[3] + seg[6]:nxt]) or 0xc not in prog.tags or 0x15 not in prog.tags:
        raise Refused("this game program has no room for custom modes")
    va = at - seg[3] + seg[4]
    init_at, init = prog.tags[0xc]
    out = bytearray(raw)
    out[at:end] = stub
    if struct.unpack_from("<Q", out, at + 8)[0] != 0x3130424455545350:
        raise Refused("this copy of PAD has a broken part of its custom modes (%s). Install PAD again" % STUB)
    struct.pack_into("<3Q", out, at + 8, va, init, prog.dynamic[4])
    struct.pack_into("<QQ", out, seg[0] + 32, end - seg[3], end - seg[3])
    struct.pack_into("<Q", out, init_at + 8, va)
    out += bytes(-len(out) % 16)
    lib_at = len(out)
    out += lib + bytes(-len(lib) % 16)
    data_at = len(out)
    out += blob + bytes(-len(blob) % 16)
    return bytes(out) + TAIL.pack(len(raw), lib_at, len(lib), data_at, len(blob), MARK)


def build(mode_dir, port, src, dst, video=b"", feed=b""):
    """The game program *src* with the modes of *mode_dir* in it, the packed *video* mode and the score feed's settings,
    as *dst*.  How many custom modes went in."""
    blob = data(mode_dir, port, video, feed)
    with open(src, "rb") as f:
        out = embed(f.read(), blob, port)
    os.makedirs(os.path.dirname(os.path.abspath(dst)), exist_ok=True)
    with open(dst, "wb") as f:
        f.write(out)
    return len([fn for fn in os.listdir(mode_dir) if fn.endswith(".mode")]) if has_modes(mode_dir) else 0


# ============================================================================ starter modes


def examples(port):
    """Two starter modes: a timed shots mode started from the inlanes, and a targets one."""
    if _is_fh2(port):
        return _fh2("examples", port)
    snd = port["sounds"]
    start = "sound_start = %s" % snd[len(snd) // 3]
    return {
        "rush.mode": "\n".join((
            "name = Rush", "title = SHOT RUSH", "start = left_inlane right_inlane", "start_count = 2",
            "shots = ramp_made_left ramp_made_rgt left_loop", "points = 250000", "seconds = 25", "complete = 4",
            "complete_points = 2000000", start, "lamps = ramp_arrow_left ramp_arrow_rgt", "lamp_blink = 4", "")),
        "frenzy.mode": "\n".join((
            "name = Frenzy", "title = TARGET FRENZY", "start = left_loop", "start_count = 3",
            "shots = left_standups right_standups mini_standups genie_target", "points = 100000", "seconds = 20",
            "complete = 6", "complete_points = 1500000", start, "lamps = g_enie g_e_nie ge_n_ie gen_i_e geni_e", "lamp_pattern = chase", "")),
        "title.cfg": "game = %s\n" % port["game"]}


def write_examples(label, port):
    d = os.path.join(EXAMPLES, label)
    os.makedirs(d, exist_ok=True)
    for fn, text in examples(port).items():
        with open(os.path.join(d, fn), "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
    return d


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("port")
    p.add_argument("pp")
    p.add_argument("--version", default="0.992")
    p.add_argument("--examples", action="store_true")
    c = sub.add_parser("check")
    c.add_argument("mode_dir")
    c.add_argument("label")
    e = sub.add_parser("embed")
    for n in ("mode_dir", "label", "pp", "out"):
        e.add_argument(n)
    a = ap.parse_args(argv)
    try:
        if a.cmd == "port":
            port = make_port(a.pp, a.version)
            os.makedirs(PORTS, exist_ok=True)
            with open(os.path.join(PORTS, LABEL + ".json"), "w", encoding="utf-8", newline="\n") as f:
                json.dump(port, f, indent=1, sort_keys=True)
                f.write("\n")
            print("%s: %d switches, %d coils (%s), %d lamps, %d sounds" % (
                LABEL, len(port["switches"]), len(port["coils"]), " ".join(port["coils"]), len(port["lamps"]),
                len(port["sounds"])))
            if a.examples:
                print(write_examples(LABEL, port))
        elif a.cmd == "check":
            modes, problems = check_modes(a.mode_dir, load_port(a.label))
            print("%d mode(s)" % len(modes or ()))
            for pr in problems:
                print("  " + pr)
            return 1 if problems else 0
        else:
            print("%d mode(s) in %s" % (build(a.mode_dir, load_port(a.label), a.pp, a.out), a.out))
    except Refused as ex:
        print("refused: %s" % ex)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
