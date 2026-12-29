#!/usr/bin/env python3
"""mkfh2modes.py - custom modes on Pedretti's Funhouse 2.0 (PAD-2516): port, check and build.

The game program ``update/pinball/pinterface`` is a 32-bit ARM C++ program that exports its names.  PAD has no compiler
for the machine, so the modes' library (``plugins/pedretti/padrules_fh2.c``) is built once (``build_fh2.py``) and a
project's modes are packed as data (``core/padrules.py`` data_blob).  Write puts both after the stock program in its
own copy of it, with the piece of code that starts them (``fh2_stub.c``) and a 48-byte tail that says where they are.

The starter has a segment of its own: its header is the one of the program's note (the build's fingerprint, which
nothing reads), and the first entry of ``.init_array`` points at it.  The room after the program's code is not used,
because the Settings tab's changes are there (``plugins/pedretti/fh2_settings.py``).

  mkfh2modes.py port --program <pinterface> --parts <rules.log> [--program ... --parts ...] [--examples]
  mkfh2modes.py check <mode dir>
  mkfh2modes.py embed <mode dir> <pinterface> <out>
"""
import argparse
import hashlib
import json
import os
import re
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import mkpedmodes as MK  # noqa: E402

LABEL, GAME, MAKER = "FH2", "Funhouse 2.0", "Pedretti"
PROGRAM = "update/pinball/pinterface"
HOST_C = os.path.join(REPO, "pinball_decryptor", "plugins", "pedretti", "padrules_fh2.c")
CORE_H = MK.CORE_H
STUB_C = os.path.join(HERE, "fh2_stub.c")
LIB, STUB = "fh2_rules.so", "fh2_stub.bin"
TAIL, MARK, Refused = MK.TAIL, MK.MARK, MK.Refused
AUDIO = rb"assets/fh2/audio/Funhouse_20/(jingle|sfx|voice)/[\w.-]+/([\w.-]+)\.wav"
STUB_MARK = 0x32484650

#: mode keys this game's library cannot do (the text goes on the game's own two-line pop-up, so ``panel`` works)
NOT_HERE = ()
#: the flipper buttons, and every switch that is no play: Start, tilts, doors, the tickets, coins and service buttons
FLIPPERS = (1, 2)
CABINET = (1, 2, 3, 4, 9, 10, 11, 81, 82, 83, 84, 85, 86, 87, 88)
#: coils a mode may fire: the knocker.  The rest move a ball, Rudy or a bumper
COILS = {"knocker": (6, "Knocker")}
WORDS = (("Rt", "Right"), ("Lt", "Left"), ("Ln", "Lane"), ("Tgt", "Target"), ("Lghts", "Lights"), ("Ex", "Extra"),
         ("Ovrhd", "Overhead"), ("Mball", "Multiball"), ("Rightoutlane", "Right Outlane"),
         ("Steps500000", "Steps 500,000"), ("Stepslights", "Steps Lights"))


class Program:
    """``pinterface``: a 32-bit little-endian ARM program that exports its names."""

    def __init__(self, raw):
        self.raw = raw
        try:
            if raw[:6] != b"\x7fELF\x01\x01" or struct.unpack_from("<H", raw, 18)[0] != 40:
                raise ValueError("not a 32-bit ARM program")
            phoff, shoff = struct.unpack_from("<II", raw, 28)
            size, count = struct.unpack_from("<HH", raw, 42)
            self.ph = [(phoff + i * size,) + struct.unpack_from("<8I", raw, phoff + i * size) for i in range(count)]
            self.load = [p for p in self.ph if p[1] == 1]
            self.dynamic = next(p for p in self.ph if p[1] == 2)
            self.note = next(p for p in self.ph if p[1] == 4)
            self.tags = {}
            for at in range(self.dynamic[2], self.dynamic[2] + self.dynamic[5], 8):
                tag, v = struct.unpack_from("<II", raw, at)
                if not tag:
                    break
                self.tags.setdefault(tag, v)
            self.sym, self.str = self.off(self.tags[6]), self.off(self.tags[5])
            self.init = self.off(self.tags[0x19])                             # .init_array
            count, stridx = struct.unpack_from("<HH", raw, 48)
            sec = [struct.unpack_from("<10I", raw, shoff + 40 * i) for i in range(count)]
            names = raw[sec[stridx][4]:sec[stridx][4] + sec[stridx][5]]
            self.sec = {names[s[0]:names.index(b"\0", s[0])]: raw[s[4]:s[4] + s[5]] for s in sec if s[1] != 8}
            self.names = self.sec[b".dynsym"], self.sec[b".dynstr"]
        except (struct.error, StopIteration, KeyError, IndexError, ValueError):
            raise Refused("this project has no Funhouse 2.0 game program PAD can read") from None

    def off(self, va):
        for p in self.load:
            if p[3] <= va < p[3] + p[5]:
                return va - p[3] + p[2]
        raise ValueError("address 0x%x is not in the file" % va)

    def code_sum(self):
        """A checksum of the program's names and their places, which the Settings tab's changes leave alone."""
        return hashlib.sha256(b"".join(self.names)).hexdigest()


def _program(raw, port=None):
    if len(raw) > TAIL.size and raw[-8:] == MARK:
        raise Refused("this game program already has custom modes in it. Extract the official update again")
    prog = Program(raw)
    if port and prog.code_sum() not in port["code_sha256"]:
        raise Refused("this is a Funhouse 2.0 version PAD cannot put custom modes in. They need version %s"
                      % " or ".join(port["versions"]))
    return prog


def embed(raw, blob, port):
    """The game program *raw* with the modes in *blob* in it."""
    prog, stub, lib = _program(raw, port), MK._prebuilt(STUB), MK._prebuilt(LIB)
    if struct.unpack_from("<I", stub, 4)[0] != STUB_MARK:
        raise Refused("this copy of PAD has a broken part of its custom modes (%s). Install PAD again" % STUB)
    out = bytearray(raw) + bytes(-len(raw) % 16)
    lib_at = len(out)
    out += lib + bytes(-len(lib) % 16)
    data_at = len(out)
    out += blob + bytes(-len(blob) % 16)
    at = len(out)
    end = max(p[3] + p[6] for p in prog.load)
    va = ((end + 0xffff) & ~0xffff) + at % 0x10000
    first, = struct.unpack_from("<I", out, prog.init)
    out += stub
    struct.pack_into("<3I", out, at + 4, va, first, prog.dynamic[3])
    struct.pack_into("<I", out, prog.init, va)
    struct.pack_into("<8I", out, prog.note[0], 1, at, va, va, len(stub), len(stub), 5, 0x10000)
    out += bytes(-len(out) % 16)
    return bytes(out) + TAIL.pack(len(raw), lib_at, len(lib), data_at, len(blob), MARK)


# ============================================================================ the port


def nice(name):
    """A part's name as a person reads it: the program's have no spaces, and shorten words."""
    name = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", re.sub(r"[^\x20-\x7e]", "", name).replace("_", " "))
    for a, b in WORDS:
        name = re.sub(r"\b%s\b\.?" % a, b, name)
    return re.sub(r"\s+", " ", name.replace('"', "")).strip()


def parts(log):
    """``{table: {id: name}}`` out of a rig run's rules.log, made with a trace build of the library: the program fills
    its tables of parts as it starts."""
    out = {}
    with open(log, encoding="utf-8", errors="replace") as f:
        for m in re.finditer(r"^(Switches|Coils|Bulbs) \d+ id (\d+) name (.*?) w ", f.read(), re.M):
            out.setdefault(m.group(1), {}).setdefault(int(m.group(2)), m.group(3))
    return out


def make_port(programs, logs):
    """The port for every version in *programs* (``{version: file}``), from each one's ``parts`` log.  Only what every
    version has is offered."""
    raws = {}
    for v, path in programs.items():
        with open(path, "rb") as f:
            raws[v] = f.read()
    tables = [parts(p) for p in logs]
    key, uniq = MK.cg().key, MK.cg()._uniq

    def both(table):
        first = tables[0][table]
        return {n: nice(t) for n, t in sorted(first.items()) if all(n in o[table] for o in tables)}

    seen, sw = set(), {}
    for n, name in both("Switches").items():
        if name and not re.search(r"(?i)unused|not used|test ?position|^switch ?\d*$|^filler", name):
            sw[uniq(key(name), seen)] = (n, name)
    seen, lamps = set(), {}
    for n, name in both("Bulbs").items():
        lamps[uniq(key(name), seen)] = (n - 1, name)         # the board counts them from 0
    files = [sounds(raw) for raw in raws.values()]
    if any(f != files[0] for f in files):
        raise Refused("the versions do not have the same sounds")
    snd = {k: i for i, k in enumerate(files[0])}
    return {
        "title": GAME, "game": LABEL, "version": " and ".join(raws), "versions": list(raws), "maker": MAKER,
        "engine": "padrules", "host": "fh2", "program": PROGRAM,
        "code_sha256": [_program(raw).code_sum() for raw in raws.values()],
        "switches": list(sw), "switch_ids": {k: v[0] for k, v in sw.items()},
        "switch_names": {k: v[1] for k, v in sw.items()}, "optos": [], "cabinet_ids": list(CABINET),
        "coils": list(COILS), "coil_ids": {k: v[0] for k, v in COILS.items()},
        "coil_names": {k: v[1] for k, v in COILS.items()}, "coil_holds": [],
        "no_page": True,                # padrules_fh2.c draws no settings page
        "coil_pulse": {k: MK.cg().COIL_PULSE for k in COILS},
        "lamps": list(lamps), "lamp_ids": {k: v[0] for k, v in lamps.items()},
        "lamp_names": {k: v[1] for k, v in lamps.items()},
        "sounds": list(snd), "sound_ids": snd, "sound_files": list(files[0].values()),
        "keys_not_here": list(NOT_HERE), "points_scale": 1, "flippers": list(FLIPPERS), "rgb_lamps": [],
    }


def load_port(label=LABEL):
    return MK.load_port(label)


def sounds(raw):
    """``{key: file}``: the sound files the program names."""
    out = {}
    for m in sorted(set(re.finditer(AUDIO, raw)), key=lambda m: m.group(0)):
        key = re.sub(r"\W+", "_", m.group(2).decode().lower()).strip("_")
        if out.setdefault(key, m.group(0).decode()) != m.group(0).decode():
            out["%s_%s" % (m.group(1).decode(), key)] = m.group(0).decode()
    return out


def runtime_files(port=None):
    return (CORE_H, HOST_C, os.path.join(os.path.dirname(CORE_H), "lamp_map.h"))


def title_h(port=None):
    port = port or load_port()
    return "/* %s: written by mkfh2modes.py (PAD-2516) */\n#define FH2_SOUNDS \\\n%s\n" % (
        GAME, ", \\\n".join('    "%s"' % f for f in port["sound_files"]))


def source_sums():
    """What the prebuilt pieces were made from: ``{name: checksum}``, line ends left out of it."""
    out = {"fh2_title.h": hashlib.sha256(title_h().encode()).hexdigest()}
    for p in (*runtime_files(), STUB_C):
        with open(p, "rb") as f:
            out[os.path.basename(p)] = hashlib.sha256(f.read().replace(b"\r\n", b"\n")).hexdigest()
    return out


# ============================================================================ the project


def in_project(folder):
    return os.path.isfile(os.path.join(folder or "", *PROGRAM.split("/")))


def keys_not_here(port):
    return sorted(set(MK.ms().keys_not_here(port)) | set(MK.rules().NOT_HERE) | set(NOT_HERE))


def install_note(label=LABEL):
    return ("Copy the update to the kit's USB stick the way you install any update. The modes run in the Funhouse 2.0 "
            "game, not in the classic one. To take them out, delete them and write the update again, or install the "
            "official update.")


def loads_how(label=LABEL):
    return "the update's game program carries them"


def check_program(path, port):
    """Refused when the game program at *path* is not a version the modes are made for."""
    with open(path, "rb") as f:
        _program(f.read(), port)


def check_modes(mode_dir, port, blocks=False):
    return MK.rules().check(mode_dir, port)


def data(mode_dir, port):
    """What the library reads: the modes' data, for a 32-bit program."""
    modes, problems = check_modes(mode_dir, port)
    if problems:
        raise Refused("the modes do not pass the check: " + "; ".join(problems[:6]))
    rules = MK.rules()
    try:
        return rules.data_blob(modes, rules.checked_port(port), bits=32)
    except rules.RulesError as e:
        raise Refused(str(e)) from None


def put(raw, mode_dir, port):
    """The game program *raw* with the modes of *mode_dir* in it."""
    return embed(raw, data(mode_dir, port), port)


def examples(port):
    """Two starter modes: a timed jets mode started from the left gangway, and a targets one."""
    return {
        "jets.mode": "\n".join((
            "name = Jet Fever", "title = JET FEVER", "start = left_gangway_rollunder", "start_count = 2",
            "shots = left_jet right_jet lower_jet", "points = 100000", "seconds = 20", "complete = 10",
            "complete_points = 2000000", "sound_start = step_hit_lit", "ball_save = 10",
            "lamps = upper_jet_bumper lower_jet_bumper upper_right_jet_bumper", "lamp_pattern = chase", "")),
        "superdog.mode": "\n".join((
            "name = Superdog Rush", "title = SUPERDOG RUSH", "start = steps_superdog", "start_count = 1",
            "shots = top_superdog_target center_superdog_target bottom_superdog_target", "points = 250000",
            "seconds = 25", "complete = 6", "complete_points = 3000000", "coil_start = knocker",
            "lamps = superdog_lamp", "lamp_blink = 4", "")),
        "title.cfg": "game = %s\n" % port["game"]}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("port")
    p.add_argument("--program", action="append", required=True, metavar="VERSION=FILE")
    p.add_argument("--parts", action="append", required=True)
    p.add_argument("--examples", action="store_true")
    c = sub.add_parser("check")
    c.add_argument("mode_dir")
    e = sub.add_parser("embed")
    for n in ("mode_dir", "pinterface", "out"):
        e.add_argument(n)
    a = ap.parse_args(argv)
    try:
        if a.cmd == "port":
            port = make_port(dict(x.split("=", 1) for x in a.program), a.parts)
            with open(os.path.join(MK.PORTS, LABEL + ".json"), "w", encoding="utf-8", newline="\n") as f:
                json.dump(port, f, indent=1, sort_keys=True)
                f.write("\n")
            print("%s: %d switches, %d lamps, %d sounds" % (LABEL, len(port["switches"]), len(port["lamps"]),
                                                           len(port["sounds"])))
            if a.examples:
                print(MK.write_examples(LABEL, port))
        elif a.cmd == "check":
            modes, problems = check_modes(a.mode_dir, load_port())
            print("%d mode(s)" % len(modes or ()))
            for pr in problems:
                print("  " + pr)
            return 1 if problems else 0
        else:
            with open(a.pinterface, "rb") as f:
                out = put(f.read(), a.mode_dir, load_port())
            with open(a.out, "wb") as f:
                f.write(out)
    except (Refused, MK.Refused) as ex:
        print("refused: %s" % ex)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
