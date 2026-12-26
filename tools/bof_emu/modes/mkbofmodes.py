#!/usr/bin/env python3
"""Barrels of Fun custom modes (PAD-2156): the checker, the pad/ folder and the port reports.

Every BoF title is a Godot 4 game of the same family as Spooky's Looney Tunes (its "cooper"
framework: the Game, Modes, Audio, Switches, Coils and Leds autoloads, Fast for the boards and
Events for the game's flow), so the mode runtime is Looney Tunes' own,
``tools/spooky_emu/modes/godot/pad_modes.gd``: it finds the game's autoloads by name when it
starts and works with either family. This file reuses ``mkspkmodes.py`` for everything about a
mode file (the keys, the checker, the blocks) and only says where BoF keeps its port reports and
how one is made.

How it gets into the game: the runtime is one more autoload, named by an ``override.cfg`` beside
GDCraze.x86_64 (``[autoload] PadModes="*<pad>/pad_modes.gd"``), which the game's engine reads at
start after its own project settings - as on Looney Tunes. On the emulator rig
(``tools/bof_emu/run_game.sh``) BOF_PAD_OVERLAY=<pad folder> does that; on a Labyrinth machine the
multi-boot card does (``mkbofmulti.py --modes <pad folder>``). A Dune or Winchester update brings
the machine nothing but its one game program, so there everything goes inside that program's pack
(PAD-2498, :func:`pack_adds`): the engine reads ``res://override.cfg`` too, and it names
``pad_boot.gd``, which copies the pad/ folder to ``user://pad`` and starts the runtime from there.

  mkbofmodes.py check <mode dir> --port <label>        the modes' problems (exit 1 if any)
  mkbofmodes.py stage <mode dir> <pad dir> --port <label>   the pad/ folder (runtime + modes)
  mkbofmodes.py port <raw.json> --label <title-version> --title <name> --out <port.json>
      the port report from the runtime's own (PADMODES_PORT, run_game.sh BOF_PADMODES_PORT=1)
"""
import argparse
import collections
import hashlib
import importlib.util
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PORTS = os.path.join(HERE, "ports")
EXAMPLES = os.path.join(HERE, "examples")
SPK_MODES = os.path.join(os.path.dirname(os.path.dirname(HERE)), "spooky_emu", "modes")
#: what the runtime is read as on the machine and the rig: the pad/ folder's runtime
RUNTIME = "pad_modes.gd"
#: PAD-2498: inside a game program's pack: our folder, the script that starts it, and the engine's settings file
PACK_DIR = "pad"
BOOT = "pad_boot.gd"
OVERRIDE = "override.cfg"

_MS = []


def ms():
    """tools/spooky_emu/modes/mkspkmodes.py, loaded once: the mode keys and the checker."""
    if not _MS:
        spec = importlib.util.spec_from_file_location("pad_mkspkmodes_bof", os.path.join(SPK_MODES, "mkspkmodes.py"))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        _MS.append(mod)
    return _MS[0]




def _refused():
    return ms().Refused


def labels():
    return sorted(fn[:-5] for fn in (os.listdir(PORTS) if os.path.isdir(PORTS) else ()) if fn.endswith(".json"))


#: PAD-2358: switches a video mode must not start from. Dune's sand trap and pain box have motors and magnets of
#: their own, which the held coils would stop with a ball inside.
VIDEO_MODE_NEVER = {"dune": ("pain_box", "sand_trap_trigger", "sand_trap_behind_target", "sand_trap_target",
                             "sand_trap_kicker")}


def load_port(path_or_label):
    p = path_or_label if os.path.isfile(path_or_label) else os.path.join(PORTS, path_or_label + ".json")
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def check(mode_dir, port):
    """(modes, problems) - mkspkmodes.check_modes on a BoF port."""
    return ms().check_modes(mode_dir, port)


def stage(mode_dir, pad_dir, port, watch=None):
    """The pad/ folder (runtime, its GDExtension, the checked modes and their files) -> its path."""
    return ms().stage(mode_dir, pad_dir, port, watch=watch)


def override_text(pad_dir_on_machine):
    """The [autoload] part of override.cfg that loads the runtime from *pad_dir_on_machine*."""
    return '[autoload]\n\nPadModes="*%s/%s"\n' % (pad_dir_on_machine.rstrip("/"), RUNTIME)


# ---------------------------------------------------------------------------- inside the game program (PAD-2498)
def pack_adds(pad_dir):
    """``{path in the pack: bytes}`` that puts the staged *pad_dir* into a game program: its files under pad/, their
    list with sizes, a stamp of them all, and pad_boot.gd. override.cfg is the packer's (:func:`merge_override`), as
    the game program may have one already."""
    files = {}
    for d, _dirs, names in os.walk(pad_dir):
        for n in names:
            p = os.path.join(d, n)
            with open(p, "rb") as f:
                files[os.path.relpath(p, pad_dir).replace(os.sep, "/")] = f.read()
    rels = sorted(files)
    stamp = hashlib.sha256()
    for r in rels:
        stamp.update(("%d %s\n" % (len(files[r]), r)).encode("utf-8"))
        stamp.update(files[r])
    with open(os.path.join(HERE, BOOT), "rb") as f:
        boot = f.read().replace(b"\r\n", b"\n")
    out = {"%s/%s" % (PACK_DIR, r): files[r] for r in rels}
    out[PACK_DIR + "/files.txt"] = "".join("%d %s\n" % (len(files[r]), r) for r in rels).encode("utf-8")
    out[PACK_DIR + "/stamp.txt"] = stamp.hexdigest().encode("ascii")
    out["%s/%s" % (PACK_DIR, BOOT)] = boot
    return out


def merge_override(text, modes=True):
    """The pack's override.cfg *text* ("" for none) with our autoload line in it, or (*modes* False) taken out.
    Everything else in it stays; "" when nothing is left."""
    line = 'PadModes="*res://%s/%s"' % (PACK_DIR, BOOT)
    rows = [r for r in text.replace("\r\n", "\n").split("\n") if not re.match(r"\s*PadModes\s*=", r)]
    at = next((i for i, r in enumerate(rows) if r.strip() == "[autoload]"), None)
    if modes:
        if at is None:
            rows = rows + [""] if any(r.strip() for r in rows) else []
            rows += ["[autoload]", "", line]
        else:
            rows.insert(at + 2 if rows[at + 1:at + 2] == [""] else at + 1, line)
    elif at is not None:
        end = next((i for i in range(at + 1, len(rows)) if rows[i].strip().startswith("[")), len(rows))
        if not any(r.strip() for r in rows[at + 1:end]):
            del rows[at:end]
    body = "\n".join(rows).strip("\n")
    return body + "\n" if body.strip() else ""


# ---------------------------------------------------------------------------- the port report
#: coils a mode never fires: the flippers (the game drives them), the trough and the plunger (a
#: stray pulse puts a ball in play), and lamps the game drives as coils
COIL_NEVER = re.compile(r"FLIPPER|TROUGH|PLUNGE|LAUNCH|_LED$|^LED_|START_LED|BACKBOX|COIN|LOCKOUT|TICKET"
                        r"|^COIL_?\d+$")      # a ticket dispenser, and drivers the game never named
#: coils safe to hold on: diverters, posts, pegs, gates and magnets (none of them heats a pulse coil)
COIL_HOLD = re.compile(r"DIVERTER|POST|PEG|GATE|MAGNET")
#: ...but a drop bank's or diverter's knock-down / reset, and a kicker, only ever pulse
COIL_PULSE_ONLY = re.compile(r"KNOCKDOWN|RESET|EJECT|KICK|VUK|SCOOP")
POINTS_NOTE = ("Game.score multiplies by the playfield multiplier (Game.base_multiplier) and a shot's "
               "special multiplier, rounds to 10, and scores nothing while the game is tilted; the "
               "runtime calls it as the game's own awards do")


def pick_coils(names):
    """{coil: own pulse ms} the runtime read -> (pulse coils, hold coils), each sorted."""
    pulse = sorted(n for n in names if not COIL_NEVER.search(n))
    hold = sorted(n for n in pulse if COIL_HOLD.search(n) and not COIL_PULSE_ONLY.search(n))
    return pulse, hold


#: cooper's own running of the game: modes nothing may take the place of, whatever their priority
PLACE_SYSTEM = ("attract", "base", "ball_search", "bonus", "tilt_controller", "ball_sw_monitor", "match",
                "high_score_entry", "guided_tour")
PLACE_SYSTEM_WHY = "it is part of how the game runs, not a mode played for points"
#: Bon Jovi plays every ball inside a song, so a ball with its song taken away has no game in it (PAD-2516)
PLACE_SONG_WHY = "every ball is played inside a song, so the song has to run"


def place_never(types):
    """The game's modes a mode may not start in the place of, from cooper's ``[type, priority]`` per mode.
    Only type 3, a mode the game starts in play (skillshot, a multiball, a scene), may be taken: type 0
    (trough, coins, mechs, the scoops) runs the machine, type 1 runs the whole ball (the controllers
    that count shots toward the game's modes), priority 9000 up is the service menu, Wi-Fi and tests,
    and :data:`PLACE_SYSTEM` runs the game itself."""
    out = collections.OrderedDict()
    for name, tp in (types or {}).items():
        kind, prio = (list(tp) + [None, None])[:2]
        if name in PLACE_SYSTEM or kind != 3 or (prio is not None and prio >= 9000):
            out[name] = PLACE_SYSTEM_WHY
        elif name.startswith("song_"):
            out[name] = PLACE_SONG_WHY
    return out


def make_port(raw, label, title, defaults=None):
    game, _, ver = label.partition("-")
    if raw.get("engine") != "godot":
        raise _refused()("the report is not from the Godot runtime")
    if raw.get("game_version") and ver and str(raw["game_version"]) != ver:
        raise _refused()("the report is from %s %s, not %s" % (raw.get("game_title"), raw["game_version"], ver))
    m = raw.get("points_scale_measured") or {}
    if not m.get("scored"):
        raise _refused()("the report has no points measurement: run a game with BOF_PADMODES_PORT=1 to its "
                         "first ball")
    if int(m.get("multiplier") or 1) != 1:
        raise _refused()("the points were measured under a x%s playfield multiplier" % m["multiplier"])
    pulse, hold = pick_coils(raw.get("coil_names") or {})
    if "coil_hold" in (raw.get("keys_not_here") or ()):      # PAD-2516: Bon Jovi's boards have no held coil
        hold = []
    out = collections.OrderedDict([
        ("title", title), ("game", game), ("version", ver), ("update_ext", ".fun"), ("engine", "godot"),
        ("maker", "bof"),
        ("made_by", "the runtime itself in the running game on the BoF rig (PADMODES_PORT, "
                    "tools/bof_emu/run_game.sh BOF_PADMODES_PORT=1), PAD-2156"),
        ("runtime_script", RUNTIME), ("points_round", 10), ("points_note", POINTS_NOTE),
    ])
    if defaults:
        out["defaults"] = defaults
    for k, v in raw.items():
        if k not in out and k not in ("points_scale_measured", "coil_names"):
            out[k] = v
    out["coils"] = pulse
    out["coil_holds"] = hold
    # PAD-2358: a video mode plays on Labyrinth with the ball in its scoop and the game's coils held back
    out["keys_not_here"] = sorted(raw.get("keys_not_here") or ())
    never = [s for s in VIDEO_MODE_NEVER.get(game, ()) if s in (raw.get("switches") or ())]
    if never:
        out["video_mode_never"] = never
    out["place_never"] = place_never(raw.get("game_mode_types"))
    out["points_scale"] = int(round(float(m["scored"]) / float(m["asked"])))
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("check")
    c.add_argument("dir")
    c.add_argument("--port", required=True)
    s = sub.add_parser("stage")
    s.add_argument("dir")
    s.add_argument("out")
    s.add_argument("--port", required=True)
    r = sub.add_parser("port")
    r.add_argument("raw")
    r.add_argument("--label", required=True)
    r.add_argument("--title", required=True)
    r.add_argument("--defaults", help="a starter .mode file: the new mode form's picks")
    r.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    try:
        if a.cmd == "port":
            with open(a.raw, encoding="utf-8") as f:
                raw = json.load(f)
            d = None
            if a.defaults:
                with open(a.defaults, encoding="utf-8", errors="replace") as f:
                    rows = ms().MJ.parse_cfg(f.read())
                keep = ("start", "shots", "sound_start", "sound_shot", "sound_complete")
                d = collections.OrderedDict((k, v) for _n, k, v in rows if k in keep)
            p = make_port(raw, a.label, a.title, d)
            if "game_shows" not in p and os.path.isfile(a.out):     # PAD-2369: proven by hand, so a remade report keeps them
                with open(a.out, encoding="utf-8") as f:
                    old = json.load(f)
                if old.get("game_shows"):
                    p["game_shows"] = old["game_shows"]
            with open(a.out, "w", encoding="utf-8", newline="\n") as f:
                json.dump(p, f, indent=1)
                f.write("\n")
            print("%s: %d switches, %d lamps, %d sounds, %d coils (%d to hold), %d game modes" % (
                a.out, len(p["switches"]), len(p["lamps"]), len(p["sounds"]), len(p["coils"]),
                len(p["coil_holds"]), len(p.get("game_modes") or ())))
            return 0
        port = load_port(a.port)
        if a.cmd == "check":
            modes, problems = check(a.dir, port)
            for m in modes:
                print("ok  %s (%s)" % (m["name"], m["file"]))
            for p in problems:
                print("PROBLEM  " + p)
            return 1 if problems else 0
        print(stage(a.dir, a.out, port))
        return 0
    except ms().Refused as e:
        print("refused: %s" % e, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
