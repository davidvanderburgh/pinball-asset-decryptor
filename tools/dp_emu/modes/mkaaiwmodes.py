#!/usr/bin/env python3
"""mkaaiwmodes.py - custom modes on Dutch Pinball's Alice's Adventures in Wonderland (PAD-2516): port, check and build.

The game program ``/opt/pinterface`` is a 64-bit x86 C++ program without names.  PAD has no compiler for the machine, so
the modes' library (``plugins/dp/padrules_aaiw.c``) is built once (``build_aaiw.py``) and a project's modes are packed
as data (``core/padrules.py`` data_blob) at its end, with a 48-byte tail that says where they are.

The machine's update puts two files in ``/opt``: that library, and the machine's own ``run.sh`` with the library
preloaded on the lines that start the game.  The game program itself is not touched.  Every place in the program is one
exact build's (:data:`PLACES`), so the library adds up the program's code and stays off in any other version.

  mkaaiwmodes.py port <pinterface> <parts log> <audio folder> [--examples]
  mkaaiwmodes.py check <mode dir>
  mkaaiwmodes.py library <mode dir> <out .so>
  mkaaiwmodes.py zone <mode dir>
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
HOST_C = os.path.join(REPO, "pinball_decryptor", "plugins", "dp", "padrules_aaiw.c")
CORE_H = os.path.join(REPO, "tools", "padvm", "padrules.h")
TRACE_H = os.path.join(os.path.dirname(HOST_C), "aaiw_trace.h")
CARDS_H = os.path.join(REPO, "tools", "jjp_emu", "padcards.h")          # PAD-2496
PICK_H = os.path.join(os.path.dirname(HOST_C), "aaiw_pick.h")           # PAD-2621
#: PAD-2755: the score feed, mode boards and room lights: what the game says, and the other makers' sender with its parts
FEED_H = (os.path.join(os.path.dirname(HOST_C), "aaiw_feed.h"),
          *(os.path.join(REPO, "tools", "jjp_emu", n) for n in ("jjp_feed.c", "mode_board.h", "jjp_week.h", "pad_names.h",
                                                                "pad_chat.h", "jjp_room_lights.h")),
          os.path.join(REPO, "tools", "spike2_emu", "modes", "sdk", "room_lights.h"))
FEED_CFG = "scorefeed.cfg"              # in the mode folder; on the machine in FEED_ON_CARD
FEED_ON_CARD = "pad_feed/" + FEED_CFG      # beside the library, in /opt
FEED_OFF = b"off\n"
WORDS_H = os.path.join(os.path.dirname(HOST_C), "aaiw_captions.h")
SAID_H = os.path.join(REPO, "tools", "jjp_emu", "cap_words.h")          # PAD-2578
QUIET_H = os.path.join(REPO, "tools", "padvm", "padquiet_sdl.h")
LABEL, GAME, MAKER = "AAIW", "Alice's Adventures in Wonderland", "Dutch Pinball"
VERSIONS = ("1.05",)
#: where a project keeps the machine's own program and start script (plugins/dp/aaiw.py puts them there)
PROGRAM, RUN_SH = "opt/pinterface", "opt/run.sh"
#: the library on the machine, beside the program
LIB, ON_CARD = "aaiw_rules.so", "pad_rules.so"
TAIL = struct.Struct("<5Q8s")
MARK = b"PADRULES"
#: right before TAIL, with captions on: where captions.cfg's text is in the file
WORDS = struct.Struct("<2Q8s")
WORDS_MARK = b"PADCAPTN"
START = b"./pinterface >>"
PRELOAD = b"LD_PRELOAD=/opt/" + ON_CARD.encode() + b" "
#: PAD-2545: the card has no time zone, so with quiet hours the start line carries this computer's
OURS = re.compile(rb"(?:TZ='[^'\n]*' )?" + re.escape(PRELOAD))

#: 1.05's places in the program, as the library's title file names them
PLACES = {
    "PLAYERS": 0x184ea0, "STATE": 0x17f2a8, "SWITCHES": 0x17f3b0, "TROUGH": 0x17ed20, "TIMERS": 0x17ee40,
    "LAMP0": 0x183c70, "ADD": 0x123a50, "SCORE": 0x59740, "TIMER": 0x1234a0,
    "SAVE_ON": 0x1380d0, "FIRE": 0x1149f0, "COLOUR": 0x121cd0,
    # a lamp's red, green and blue as the board's sender asks for them (PAD-2635)
    "RED": 0x121c70, "GREEN": 0x121c90, "BLUE": 0x121cb0,
    "MODE": 0x122660, "SETTING": 0x11bd80,
    # the two helpers the rules draw their luck through, and how far up the stack each keeps who called it (PAD-2543)
    "LUCK_RANGE": 0x12a7a0, "LUCK_RANGE_END": 0x12a8c0, "LUCK_RANGE_RET": 0x13d8,
    "LUCK_LIST": 0x12a4e0, "LUCK_LIST_END": 0x12a7a0, "LUCK_LIST_RET": 0x1418, "CODE_END": 0x138dc1,
}
NLAMPS, NSWITCHES, SET_BALLS = 110, 96, 0x21
#: coils a mode may fire: the knocker and the shaker.  The rest move a ball, a toy or a bumper
COILS = {"knocker": (0x183680, "Knocker"), "shaker": (0x183820, "Shaker")}
#: the coils that send a ball on or stand targets up again, by the P-ROC's own numbers: the recorder notes each time
#: the game fires one (PAD-2543)
KICKS = {63: "trough", 56: "auto_launcher", 44: "lock_release", 43: "vuk", 37: "drop_target", 36: "scoop", 35: "saucer"}
#: mode keys this game's library cannot do
NOT_HERE = ()

_MOD = {}


def _load(name, path):
    if _MOD.get(name) is None:
        spec = importlib.util.spec_from_file_location(name, path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        _MOD[name] = mod
    return _MOD[name]


def rules():
    return _load("pad_padrules_aaiw", os.path.join(REPO, "pinball_decryptor", "core", "padrules.py"))


def ms():
    return rules().mk()


def __getattr__(name):
    """Everything else is mkspkmodes': the mode keys and their kinds (the Modes tab's module calls them here)."""
    if name.startswith("__"):
        raise AttributeError(name)
    return getattr(ms(), name)


class Refused(Exception):
    """Modes that cannot go on this game, in words for the person."""


# ============================================================================ the program


def code_sum(raw):
    """The sum of a 64-bit x86 program's code, as the library makes it (FNV-1a, 64 bits)."""
    try:
        if raw[:6] != b"\x7fELF\x02\x01" or struct.unpack_from("<H", raw, 18)[0] != 62:
            raise ValueError
        phoff, = struct.unpack_from("<Q", raw, 32)
        size, count = struct.unpack_from("<HH", raw, 54)
        h = 0xcbf29ce484222325
        for i in range(count):
            kind, flags, off, _va, _pa, n = struct.unpack_from("<IIQQQQ", raw, phoff + i * size)
            if kind == 1 and flags & 1:
                for b in raw[off:off + n]:
                    h = (h ^ b) * 0x100000001b3 & 0xffffffffffffffff
        return h
    except (struct.error, ValueError):
        raise Refused("this project has no Alice game program PAD can read") from None


def check_program(path, port):
    """Refused when the game program at *path* is not the version the modes are made for."""
    try:
        with open(path, "rb") as f:
            raw = f.read()
    except OSError:
        raise Refused("this project does not have the machine's game program. Extract the image again") from None
    if hashlib.sha256(raw).hexdigest() not in port["code_sha256"]:
        raise Refused("this is a version of the game PAD cannot put custom modes in. They need version %s"
                      % " or ".join(port["versions"]))


def zone(mode_dir):
    """This computer's time zone for the start line when the modes in *mode_dir* ask for quiet hours, else ""."""
    r, port = rules(), load_port()
    modes, _ = check_modes(mode_dir, port)
    if not modes or not r.quiet_values(modes[0].get("_title") or {}, port)[0]:
        return ""
    return _load("pad_clock_zone", os.path.join(REPO, "pinball_decryptor", "core", "clock_zone.py")).posix_zone()


def run_sh(raw, modes=True, tz=""):
    """The machine's start script *raw* with the library on the lines that start the game, and the time zone *tz*
    (:func:`zone`); without *modes*, the stock script again."""
    stock = OURS.sub(b"", raw)
    if stock.count(START) != 2:
        raise Refused("the machine's start script is not the one PAD knows")
    ours = (b"TZ='%s' " % tz.encode("ascii") if tz else b"") + PRELOAD
    return stock.replace(START, ours + START) if modes else stock


# ============================================================================ the port


def nice(name):
    """A part's name as a person reads it: the program numbers some, and writes others with underscores."""
    name = re.sub(r"^\d\d ", "", re.sub(r"[^\x20-\x7e]", "", name)).replace("_", " ")
    name = name.replace("-Insert", " Insert").replace("MPF", "Mini Playfield").replace("VUK", "Up-Kicker")
    name = name.replace("Volume +", "Volume Up").replace("Volume -", "Volume Down")
    return re.sub(r"\s+", " ", name).strip()


def key(name):
    return re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_") or "x"


def _uniq(k, seen):
    out, n = k, 2
    while out in seen:
        out, n = "%s_%d" % (k, n), n + 1
    seen.add(out)
    return out


def parts(log):
    """``{table: {place: name}}`` out of a rig run's rules.log, made with a trace build of the library."""
    out = {}
    with open(log, encoding="utf-8", errors="replace") as f:
        for m in re.finditer(r"^(Switches|Lamps) (\d+) id -?\d+ name (.*?) w$", f.read(), re.M):
            out.setdefault(m.group(1), {})[int(m.group(2))] = m.group(3)
    return out


def sounds(audio):
    """``{key: file on the machine}``: the sound files in the game's *audio* folder."""
    out = {}
    for d, dirs, files in os.walk(audio):
        dirs.sort()
        for fn in sorted(files):
            if fn.lower().endswith(".wav"):
                rel = os.path.relpath(os.path.join(d, fn), audio).replace(os.sep, "/")
                out[_uniq(key(fn[:-4]), out.keys() | set())] = "assets/alice/audio/" + rel
    return out


CABINET = r"(?i)flipper|start button|^tilt|coin|menu|right save|left save|trough|shooter lane"


def make_port(program, log, audio):
    with open(program, "rb") as f:
        raw = f.read()
    t = parts(log)
    seen, sw, cab, flip = set(), {}, [], []
    for n, name in sorted(t["Switches"].items()):
        name = nice(name)
        if not name or name == "-":
            continue
        k = _uniq(key(name), seen)
        sw[k] = (n, name)
        if re.search(CABINET, name) and "Trough" not in name:
            cab.append(n)
        if name.endswith(" Flipper"):
            flip.append(n)
    seen, lamps = set(), {}
    for n, name in sorted(t["Lamps"].items()):
        lamps[_uniq(key(nice(name)), seen)] = (n, nice(name))
    snd = sounds(audio)
    return {
        "title": GAME, "game": LABEL, "version": " and ".join(VERSIONS), "versions": list(VERSIONS), "maker": MAKER,
        "engine": "padrules", "host": "aaiw", "program": PROGRAM,
        "code_sha256": [hashlib.sha256(raw).hexdigest()], "code_sum": "0x%x" % code_sum(raw),
        "switches": list(sw), "switch_ids": {k: v[0] for k, v in sw.items()},
        "switch_names": {k: v[1] for k, v in sw.items()}, "optos": [], "cabinet_ids": cab,
        "coils": list(COILS), "coil_ids": {k: i for i, k in enumerate(COILS)},
        "coil_names": {k: v[1] for k, v in COILS.items()}, "coil_holds": [], "coil_pulse": {k: 30 for k in COILS},
        "no_page": True,                # padrules_aaiw.c draws no settings page
        "lamps": list(lamps), "lamp_ids": {k: v[0] for k, v in lamps.items()},
        "lamp_names": {k: v[1] for k, v in lamps.items()}, "rgb_lamps": list(lamps),
        "sounds": list(snd), "sound_ids": {k: i for i, k in enumerate(snd)}, "sound_files": list(snd.values()),
        "keys_not_here": list(NOT_HERE), "points_scale": 1, "flippers": flip,
    }


def ports():
    return sorted(fn[:-5] for fn in os.listdir(PORTS) if fn.endswith(".json")) if os.path.isdir(PORTS) else []


def load_port(label_or_path=LABEL):
    path = label_or_path if os.path.isfile(label_or_path or "") else os.path.join(PORTS, "%s.json" % label_or_path)
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def runtime_files(port=None):
    return (CORE_H, os.path.join(os.path.dirname(CORE_H), "lamp_map.h"), QUIET_H, HOST_C, TRACE_H, WORDS_H, SAID_H, CARDS_H, PICK_H,
            *FEED_H)


def title_h(port=None):
    port = port or load_port()
    rows = [("SUM", port["code_sum"] + "ull"), *(("%s" % k, "0x%x" % v) for k, v in PLACES.items()),
            ("LAMPS", NLAMPS), ("NSW", NSWITCHES), ("LEFT", port["switch_ids"]["left_flipper"]),
            ("RIGHT", port["switch_ids"]["right_flipper"]), ("SET_BALLS", "0x%x" % SET_BALLS),
            ("COILS", ", ".join("0x%x" % v[0] for v in COILS.values())),
            ("KICKS", ", ".join('{%d, "%s"}' % k for k in KICKS.items())),
            ("QUIET_COILS", ", ".join("0x%x" % COILS[k][0] for k in ("knocker", "shaker"))),
            ("FONT", '"/opt/assets/alice/fonts/text.ttf"'), ("VERSION", '"%s"' % VERSIONS[-1])]
    return "/* %s %s: written by mkaaiwmodes.py (PAD-2516) */\n%s\n#define AAIW_SOUNDS \\\n%s\n" % (
        GAME, port["version"], "\n".join("#define AAIW_%s %s" % r for r in rows),
        ", \\\n".join('    "/opt/%s"' % f for f in port["sound_files"]) or '""')


def source_sums():
    """What the prebuilt library was made from: ``{name: checksum}``, line ends left out of it."""
    out = {"aaiw_title.h": hashlib.sha256(title_h().encode()).hexdigest()}
    for p in runtime_files():
        with open(p, "rb") as f:
            out[os.path.basename(p)] = hashlib.sha256(f.read().replace(b"\r\n", b"\n")).hexdigest()
    return out


# ============================================================================ the project


def label_for_extract(folder, meta=None):
    """The title of a project folder, by the game program in it (an older project has only its sounds and pictures)."""
    folder = folder or ""
    if os.path.isfile(os.path.join(folder, *PROGRAM.split("/"))):
        return LABEL
    return LABEL if os.path.isdir(os.path.join(folder, "audio", "mu")) and \
        os.path.isdir(os.path.join(folder, "fonts")) else ""


def keys_not_here(port):
    return sorted(set(ms().keys_not_here(port)) | set(rules().NOT_HERE) | set(NOT_HERE))


def install_note(label=LABEL):
    return ("Put the update zip on a USB stick, plug it into the machine and switch the machine on. When the update is "
            "done, switch it off and on once more: the modes start then. To take them out, delete them and write the "
            "update again.")


def loads_how(label=LABEL):
    return "the update adds them beside the game program"


def check_modes(mode_dir, port, blocks=False):
    return rules().check(mode_dir, port)


check = check_modes


def has_modes(mode_dir):
    return bool(mode_dir) and os.path.isdir(mode_dir) and any(fn.endswith(".mode") for fn in os.listdir(mode_dir))


def data(mode_dir, port, none=False):
    """What the library reads: the modes' data, for a 64-bit program. *none*: a folder without modes is fine (a replay's
    rig, where the library still records the game)."""
    modes, problems = ([], []) if none and not has_modes(mode_dir) else check_modes(mode_dir, port)
    if problems:
        raise Refused("the modes do not pass the check: " + "; ".join(problems[:6]))
    r = rules()
    try:
        return r.data_blob(modes, r.checked_port(port), bits=64) + \
            card_lines((modes[0].get("_title") if modes else None) or {}, modes)
    except r.RulesError as e:
        raise Refused(str(e)) from None


def card_lines(title, modes=()):
    """PAD-2496: what padrules_aaiw.c ac_lines reads after the modes' data, or b"": the co-op awards, the characters
    (PAD-2621) with the places of the *modes* whose time and shots they leave alone, and what each player's handicap
    (fixed at the build here) changes the game's own ball save by.  A library from before them stops at the data's end."""
    mj, out = ms().MJ, []
    awards, characters = mj.awards_of(title), mj.characters_of(title)
    if awards:
        out.append("awards " + ", ".join("%s: %s" % a[:2] for a in awards))
    if characters:
        out += ["characters on"] + ["character%d %s" % (n, " | ".join(c)) for n, c in enumerate(characters, 1)]
        fixed = [str(i) for i, m in enumerate(modes) if (m.get("use_handicap") or "yes").strip().lower() == "no"]
        if fixed:
            out.append("fixed " + " ".join(fixed))
    bad, handicap = mj.parse_handicap(title.get("handicap", ""))
    saves = [] if bad else [mj.level_saves(title)[n + 3] for n in handicap[1]]
    if any(saves):
        out.append("saves " + " ".join(map(str, saves)))
    return b"PRC1" + "\n".join(out).encode("ascii", "replace") + b"\0" if out else b""


def _prebuilt(name):
    try:
        with open(os.path.join(PREBUILT, name), "rb") as f:
            return f.read()
    except OSError:
        raise Refused("this copy of PAD is missing a part of its custom modes (%s). Install PAD again" % name) from None


def captions(mode_dir):
    """captions.cfg's text when title.cfg asks for captions (PAD-2489), else b""."""
    try:
        with open(os.path.join(mode_dir, "title.cfg"), encoding="utf-8", errors="replace") as f:
            on = re.search(r"(?m)^\s*captions\s*=\s*(on|yes)\b", f.read(), re.I)
        with open(os.path.join(mode_dir, "captions.cfg"), "rb") as f:
            return f.read().replace(b"\r\n", b"\n") if on else b""
    except OSError:
        return b""


def feed_cfg(mode_dir):
    """PAD-2755: scorefeed.cfg as the machine gets it. An update never deletes a file, so every library comes with one:
    it says off when the folder has none."""
    try:
        with open(os.path.join(mode_dir, FEED_CFG), "rb") as f:
            return f.read().replace(b"\r\n", b"\n") or FEED_OFF
    except OSError:
        return FEED_OFF


def feed_on(mode_dir):
    """Whether the machine has somewhere to post to or a light to drive: reason enough for the library with no mode."""
    lines = feed_cfg(mode_dir).decode("utf-8", "replace").splitlines()
    return any(ln.startswith("feed ") for ln in lines) and "off" not in lines \
        or any(ln.startswith(("board ", "light ")) for ln in lines)


def library(mode_dir, port, lib=None, none=False):
    """The library's bytes with the modes of *mode_dir*, and the callouts' words, at its end."""
    blob, lib = data(mode_dir, port, none), lib or _prebuilt(LIB)
    at = len(lib) + -len(lib) % 16
    out = lib.ljust(at, b"\0") + blob + bytes(-len(blob) % 16)
    words = captions(mode_dir)
    if words:
        out += words + bytes(-len(words) % 16) + WORDS.pack(len(out), len(words), WORDS_MARK)
    return out + TAIL.pack(len(lib), 0, len(lib), at, len(blob), MARK)


# ============================================================================ starter modes


def examples(port):
    """Two starter modes: a timed bumper mode started from the inlanes, and one about Alice's two target banks."""
    return {
        "teaparty.mode": "\n".join((
            "name = Tea Party", "title = TEA PARTY", "start = inlane_left_rollover inlane_right_rollover",
            "start_count = 2", "shots = pop_bumper_top pop_bumper_left pop_bumper_right", "points = 10000",
            "seconds = 25", "complete = 10", "complete_points = 250000", "coil_start = knocker", "ball_save = 10",
            "sound_start = %s" % next((s for s in port["sounds"] if "tea_time" in s), port["sounds"][0]),
            "lamps = %s" % " ".join(_lamps(port, r"bumper|jet|pop", 3)), "lamp_color = ff00ff", "lamp_blink = 4", "")),
        "eatme.mode": "\n".join((
            "name = Eat Me", "title = EAT ME", "start = left_loop_rollover", "start_count = 1",
            "shots = three_target_bank_eat two_target_bank_me", "points = 25000", "seconds = 20", "complete = 5",
            "complete_points = 300000", "lamps = %s" % " ".join(_lamps(port, r"^cat_", 4)),
            "lamp_pattern = chase", "")),
        "title.cfg": "game = %s\n" % port["game"]}


def _lamps(port, pattern, most):
    found = [k for k in port["lamps"] if re.search(pattern, k)]
    return (found or port["lamps"])[:most]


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
    for n in ("pinterface", "parts", "audio"):
        p.add_argument(n)
    p.add_argument("--examples", action="store_true")
    c = sub.add_parser("check")
    c.add_argument("mode_dir")
    sub.add_parser("zone").add_argument("mode_dir")
    e = sub.add_parser("library")
    e.add_argument("mode_dir")
    e.add_argument("out")
    e.add_argument("--lib", help="another build of the library (a trace one)")
    e.add_argument("--none", action="store_true", help="a folder without modes is fine")
    a = ap.parse_args(argv)
    try:
        if a.cmd == "port":
            port = make_port(a.pinterface, a.parts, a.audio)
            os.makedirs(PORTS, exist_ok=True)
            with open(os.path.join(PORTS, LABEL + ".json"), "w", encoding="utf-8", newline="\n") as f:
                json.dump(port, f, indent=1, sort_keys=True)
                f.write("\n")
            print("%s: %d switches, %d lamps, %d sounds" % (LABEL, len(port["switches"]), len(port["lamps"]),
                                                           len(port["sounds"])))
            if a.examples:
                print(write_examples(LABEL, port))
        elif a.cmd == "check":
            modes, problems = check_modes(a.mode_dir, load_port())
            print("%d mode(s)" % len(modes or ()))
            for pr in problems:
                print("  " + pr)
            return 1 if problems else 0
        elif a.cmd == "zone":
            print(zone(a.mode_dir))
        else:
            lib = None
            if a.lib:
                with open(a.lib, "rb") as f:
                    lib = f.read()
            with open(a.out, "wb") as f:
                f.write(library(a.mode_dir, load_port(), lib, a.none))
    except Refused as ex:
        print("refused: %s" % ex)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
