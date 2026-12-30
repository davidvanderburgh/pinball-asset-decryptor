#!/usr/bin/env python3
"""mks1modes.py - custom modes for Stern Spike 1 games (PAD-2162).

    mks1modes.py port  <game program> <label>            write ports/<label>.json from the program's own tables
    mks1modes.py check <modes folder> <label>
    mks1modes.py build <modes folder> <label> <stock card> <out card>
    mks1modes.py grow  <modes folder> <label> <game program> <out folder>   (the rig's Try it: out/game + out/padvm)

A Spike 1 game is one static ARM program with its own symbols (tools/padvm/s1grow.py).  The shared rules core
(tools/padvm/padrules.h) is grown into it with the video-mode runtime (tools/padvm/s1/padvm_s1.c, its rules half
padrules_s1.h): the modes are compiled to C (pinball_decryptor/core/padrules.py), so the card carries no mode files,
only the grown program.  A card holds one growth, so a card with a video mode and custom modes gets both at once.

PORTS
  ports/<label>.json, made from the game program itself: its switch map (tools/spike1_emu/switchmaps), the
  coil_table_data names, the light_table_data names and the sound_effect_table_data names, each with the number the
  runtime passes to the game's own call.  examples/<label>/ holds the two starter modes a new title gets.
  Transformers The Pin, the first Spike 1 program, has its own tables and host (PAD-2516, padvm_s1early.c).
"""
import argparse
import collections
import hashlib
import importlib.util
import json
import os
import re
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PADVM = os.path.dirname(HERE)
TOOLS = os.path.dirname(PADVM)
REPO = os.path.dirname(TOOLS)
PORTS = os.path.join(HERE, "ports")
EXAMPLES = os.path.join(HERE, "examples")
SWITCHMAPS = os.path.join(TOOLS, "spike1_emu", "switchmaps")
MAKER = "s1m"

#: the titles' names, by the start of their card names
NAMES = {"GOT_LE": "Game of Thrones LE", "KISS_LE": "KISS LE", "WN": "Whoa Nellie! Big Juicy Melons",
         "WWE_LE": "WWE WrestleMania LE", "can_crusher": "Can Crusher", "ghostbusters_le": "Ghostbusters LE",
         "primus": "Primus", "transformers_pin": "Transformers The Pin"}
#: Spike 1 titles the rules cannot go on, and why
LEFT_OUT = {
}
#: Stern's first Spike 1 program (PAD-2516): its own switch, lamp and sound calls, and the host padvm_s1early.c
EARLY = "transformers_pin"
#: what that host leaves out: no dot display, single-colour lamps, and only coils that move the ball
EARLY_NOT_HERE = ("panel", "lamp_color", "coil_start", "coil_shot", "coil_complete", "coil_hold", "coil_hold_on")
#: the game program's calls a key needs; a title without one cannot do the key
NEEDS = {"ball_save": ("_Z29sys_ball_save_start_ball_savettjj",)}
#: coils a mode never fires: the ball's own path and the flippers (the game owns them); and the ones it may hold
_NOT_A_MODE_COIL = re.compile(r"(?i)flipper|trough|launch|autofire|auto.plunger|plunger|kicker|eject|release|vuk|"
                              r"catapult|scoop|lock|saucer|knocker|^gi$|reserved|tbd|aux|backpanel|start.button|"
                              r"ballsave|not used|unused|spare|^coil \d+$")
#: a coil the program only numbers (coil_22, optional_coil) is not on the playfield, and a kickback or popper moves the ball
_NO_NAME = re.compile(r"(^|_)(coil_\d+|optional|kickback|popper|spare|ticket|dispenser|q24|meter_\d+)(_|$)|reel_")
_HOLD = re.compile(r"(?i)flash|magnet|motor|shaker|post|diverter|spot|lid|gate|light")
#: switches of the cabinet, not the playfield (valid_playfield and the start counts leave them out)
_CABINET = re.compile(r"(?i)\b(start|coin|tilt|flipper button|tournament|door|service|volume|begin test|player "
                      r"button|slam|menu|enter|select|e\.o\.s|dip|memory protect|ticket)\b")
COIL_PULSE = 30

_MOD = {}


def _load(name, path):
    if name not in _MOD or getattr(_MOD[name], "__file__", None) != path:
        spec = importlib.util.spec_from_file_location(name, path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        _MOD[name] = mod
    return _MOD[name]


def rules():
    """pinball_decryptor/core/padrules.py: the mode files compiled for the C core."""
    return _load("pad_padrules", os.path.join(REPO, "pinball_decryptor", "core", "padrules.py"))


def ms():
    """mkspkmodes.py: the mode files' keys and their check."""
    return rules().mk()


def s1elf():
    return _load("pad_s1elf", os.path.join(TOOLS, "spike1_emu", "s1elf.py"))


class Refused(Exception):
    """Modes that cannot go on this game, in words for the person."""


def __getattr__(name):
    """Everything else is mkspkmodes': the mode keys, their kinds, the blocks (plugins/padrules_modes.py)."""
    if name.startswith("__"):
        raise AttributeError(name)
    return getattr(ms(), name)


# ============================================================================ ports


def key(name):
    return re.sub(r"_+", "_", re.sub(r"[^a-z0-9]+", "_", str(name).lower())).strip("_")


def split_label(label):
    """GOT_LE-1_37 -> (GOT_LE, 1.37); KISS_LE-1_41_0 -> (KISS_LE, 1.41.0)."""
    game, _, ver = (label or "").rpartition("-")
    return (game, ver.replace("_", ".")) if game else (label, "")


def _switches(game):
    path = os.path.join(SWITCHMAPS, game + ".json")
    if not os.path.isfile(path):
        raise Refused(LEFT_OUT.get(game) or "PAD has no switch map for %s" % game)
    with open(path, encoding="utf-8") as f:
        m = json.load(f)
    m = m.get("switches", m)
    out = collections.OrderedDict()
    for k, v in sorted(m.items(), key=lambda kv: [int(x) for x in kv[0].split(",")] if "," in kv[0] else [999]):
        if isinstance(v, str) and "," in k:
            node, idx = (int(x) for x in k.split(","))
            n = key(v)
            if n and n not in out:
                out[n] = (node * 64 + idx, v)
    return out


def _rev(elf):
    rev = collections.defaultdict(list)
    for k, v in elf.syms.items():
        rev[v].append(k)
    return rev


def _count(elf, sym):
    try:
        return elf.read_u32(elf.syms[sym])
    except (KeyError, ValueError):
        return 0


def _coils(elf):
    out = collections.OrderedDict()
    n = _count(elf, "COIL_TABLE_DATA_ENTRY_COUNT")
    base = elf.syms.get("coil_table_data")
    for cid in range(1, min(n, 256)):
        try:
            name = s1elf()._name(elf, elf.read_u32(base + s1elf().COILTAB_ENTRY * cid + s1elf()._COILTAB_NAME_OFF))
        except Exception:                                   # noqa: BLE001 - a hole in the table
            continue
        k = key(name or "")
        if k and k not in out:
            out[k] = (cid, name)
    return out


def _lights(elf, rev):
    out = collections.OrderedDict()
    n = _count(elf, "LIGHT_TABLE_DATA_ENTRY_COUNT")
    base = elf.syms.get("light_table_data")
    for i in range(1, min(n, 256)):                          # sys_light_table_get_entry takes a byte
        try:
            p = elf.read_u32(base + 8 * i)
        except ValueError:
            continue
        name = next((m.group(1) for s in rev.get(p, ()) for m in [re.search(r"subtable_index_lt_(\w+)", s)] if m), "")
        k = key(name)
        if k and k not in out and not re.search(r"(^|_)(gi|invalid|unused)(_|$)", k):
            out[k] = (i, name, elf.read_vaddr(base + 8 * i + 4, 1)[0])
    return out


def _sounds(elf, rev):
    out = collections.OrderedDict()
    n = _count(elf, "SOUND_EFFECT_TABLE_DATA_ENTRY_COUNT")
    base = elf.syms.get("sound_effect_table_data")
    for i in range(1, min(n, 4096)):
        name = ""
        try:
            for off, pat in ((0, r"se_(\w+?)_history_list_ram"), (8, r"ssi_list_se_(\w+)")):
                p = elf.read_u32(base + 20 * i + off)
                name = next((m.group(1) for s in rev.get(p, ()) for m in [re.search(pat, s)] if m), "")
                if name:
                    break
        except ValueError:
            continue
        k = key(name)
        if k and k not in out:
            out[k] = (i, name)
    return out


def _early_port(raw, game, ver):
    """The port of Transformers The Pin's program: plugins/stern/spike1_early.py reads its tables."""
    _s1v()
    from pinball_decryptor.plugins.stern import spike1_early as E
    if not E.is_early_program(s1elf()._Elf(raw).syms):
        raise Refused("%s's program is not the one PAD knows" % NAMES[game])
    sw = collections.OrderedDict((key(n), (i, n)) for i, n in sorted(E.switch_table(raw)))
    named = E.shot_lamps(raw)
    lamps = collections.OrderedDict((key(named.get(i) or "lamp_%d" % i), i) for i in range(64))
    snd = collections.OrderedDict()
    for i, fn in sorted(E.wave_table(raw).items()):
        snd.setdefault(key(os.path.splitext(fn)[0]), i)
    return {
        "title": NAMES[game], "game": game, "version": ver, "maker": MAKER, "engine": "padrules",
        "program_sha256": hashlib.sha256(raw).hexdigest(), "program_size": len(raw),
        "switches": list(sw), "switch_ids": {k: v[0] for k, v in sw.items()},
        "switch_names": {k: v[1].replace("_", " ") for k, v in sw.items()},
        "cabinet_ids": sorted(v[0] for k, v in sw.items() if k in ("start", "tilt") or "flipper" in k),
        "coils": [], "coil_ids": {}, "coil_holds": [], "coil_pulse": {},
        "lamps": list(lamps), "lamp_ids": dict(lamps), "rgb_lamps": [],
        "sounds": list(snd), "sound_ids": dict(snd),
        "keys_not_here": sorted(EARLY_NOT_HERE), "points_scale": 1,
        "no_page": True,                # no dot display to draw the settings page on
    }


def make_port(game_path, label):
    """The port of the Spike 1 program *game_path* for the title *label* (GOT_LE-1_37)."""
    game, ver = split_label(label)
    if game in LEFT_OUT:
        raise Refused(LEFT_OUT[game])
    with open(game_path, "rb") as f:
        raw = f.read()
    if game == EARLY:
        return _early_port(raw, game, ver)
    elf = s1elf()._Elf(raw)
    for need in ("sys_led_set_led_request", "sys_coil_fire_immediate", "sys_sound_effect_request"):
        if not any(need in s for s in elf.syms):
            raise Refused("%s's program has no %s call for the modes" % (NAMES.get(game, game), need))
    rev = _rev(elf)
    sw, coils, lamps, snd = _switches(game), _coils(elf), _lights(elf, rev), _sounds(elf, rev)
    mode_coils = [k for k, (_i, n) in coils.items() if not _NOT_A_MODE_COIL.search(n) and not _NO_NAME.search(k)]
    holds = [k for k in mode_coils if _HOLD.search(coils[k][1])]
    not_here = sorted(k for k, syms in NEEDS.items() if not all(s in elf.syms for s in syms))
    return {
        "title": NAMES.get(game, game), "game": game, "version": ver, "maker": MAKER, "engine": "padrules",
        "program_sha256": hashlib.sha256(raw).hexdigest(), "program_size": len(raw),
        "switches": list(sw), "switch_ids": {k: v[0] for k, v in sw.items()},
        "switch_names": {k: v[1] for k, v in sw.items()},
        "cabinet_ids": sorted({v[0] for v in sw.values() if _CABINET.search(v[1])}),
        "coils": mode_coils, "coil_ids": {k: coils[k][0] for k in mode_coils}, "coil_holds": holds,
        "coil_pulse": {k: COIL_PULSE for k in mode_coils},
        "lamps": list(lamps), "lamp_ids": {k: v[0] for k, v in lamps.items()},
        "rgb_lamps": [k for k, v in lamps.items() if v[2] == 2],          # three LEDs: its color can be changed
        "sounds": list(snd), "sound_ids": {k: v[0] for k, v in snd.items()},
        "keys_not_here": not_here, "points_scale": 1, "display": [128, 32],
        "practice": practice_modes().rows(game, set(elf.syms)),                  # PAD-2745: its own modes
    }


def practice_modes():
    """practice_modes.py beside this file (this module is loaded by its path)."""
    if HERE not in sys.path:
        sys.path.insert(0, HERE)
    import practice_modes as P
    return P


def ports():
    out = []
    for fn in sorted(os.listdir(PORTS)) if os.path.isdir(PORTS) else ():
        if fn.endswith(".json"):
            out.append(fn[:-5])
    return out


def load_port(label_or_path):
    path = label_or_path if os.path.isfile(label_or_path or "") else os.path.join(PORTS, "%s.json" % label_or_path)
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def keys_not_here(port):
    return sorted(set(ms().keys_not_here(port)) | set(rules().NOT_HERE) | set((port or {}).get("keys_not_here") or ()))


def runtime_files(port):
    """The files a build needs; raises (the why) when the title cannot take modes."""
    game = (port or {}).get("game", "")
    if game in LEFT_OUT:
        raise Refused(LEFT_OUT[game])
    if game == EARLY:
        return rules().CORE_H, rules().LAMP_MAP_H, os.path.join(HERE, "padvm_s1early.c")
    return (rules().CORE_H, rules().LAMP_MAP_H, os.path.join(HERE, "padrules_s1.h"), os.path.join(HERE, "s1_lamps.h"),
            os.path.join(HERE, "s1_page.h"), os.path.join(HERE, "s1_practice.h"),
            os.path.join(HERE, "s1_captions.h"), os.path.join(HERE, "padvm_s1.c"), rules().PAGE_H)


# ============================================================================ check and build


def check_modes(mode_dir, port, blocks=False):
    """(modes, problems) for *port*'s game."""
    return rules().check(mode_dir, port)


check = check_modes


def rules_h(mode_dir, port):
    """padrules_data.h's text for the checked modes; raises Refused with the problems."""
    modes, problems = check_modes(mode_dir, port)
    if problems:
        raise Refused("the modes do not pass the check: " + "; ".join(problems[:6]))
    try:
        title = None if modes else rules().mk()._title_of(mode_dir)          # PAD-2489: title.cfg's rows with no mode
        data = rules().data_h(modes, rules().checked_port(port), title=title)
        if port.get("game") == EARLY:                                        # no display, no page
            return data
        if rules().practice_rows(modes, port, title):                        # PAD-2745
            data += practice_modes().table_c(port)
        return data + rules().page_h(modes, port, title)
    except rules().RulesError as e:
        raise Refused(str(e)) from None


def captions_c(mode_dir, card, log=None):
    """PAD-2489: the callouts' words by where each recording is on *card*, for the end of :func:`rules_h`'s text."""
    if REPO not in sys.path:
        sys.path.insert(0, REPO)
    from pinball_decryptor.plugins.stern import spike1_captions
    return spike1_captions.table_c(mode_dir, card, log)


def _s1v():
    if REPO not in sys.path:
        sys.path.insert(0, REPO)
    from pinball_decryptor.plugins.stern import spike1_video_modes
    return spike1_video_modes


def _same_program(raw, port):
    # the card's own program, or the emulator's copy of it (s1patch.py changes a few bytes there)
    want = [port[k] for k in ("card_sha256", "program_sha256") if port.get(k)]
    if want and hashlib.sha256(raw).hexdigest() not in want:
        raise Refused("this game program is not %s %s's stock one (a different version, or grown already)"
                      % (port.get("title"), port.get("version")))


def _card_program(card, port):
    """``(program, stock)``: the card's program without the modes PAD may have put in it, checked to be *port*'s, and
    the SHA-256 of the maker's own it comes from (PAD-2533)."""
    raw, _dir, stock, _had = _s1v().card_program(card)
    if stock not in (port.get("card_sha256"), port.get("program_sha256")):
        _same_program(raw, port)
    return raw, stock


def grow(mode_dir, port, game_elf, out_dir, log=None, chain=None, checked=False, card=None):
    """*game_elf* grown with the modes into ``out_dir/game`` (and ``out_dir/padvm``). *checked*: the caller knows the
    program is *port*'s. *card*: the card its sounds are on, for the captions."""
    if not checked:
        with open(game_elf, "rb") as f:
            _same_program(f.read(), port)
    data = rules_h(mode_dir, port)
    if port.get("game") != EARLY:
        data += captions_c(mode_dir, card, log)
    S1V = _s1v()
    try:
        return S1V.build(None, None, out_dir, "modes", port["game"], game_elf=game_elf, log=log, chain=chain,
                         rules=data)
    except S1V.Spike1VideoModeError as e:
        raise Refused(str(e)) from None


def stage(mode_dir, pad_dir, port, stock=None):
    """Try it: the grown program in *pad_dir* (``game`` + ``padvm/``) for the Spike 1 emulator; *stock* is the card
    the program comes from (None: the emulator's own copy of the title)."""
    work = os.path.join(pad_dir, "_stock")
    os.makedirs(work, exist_ok=True)
    elf = os.path.join(work, "game")
    if stock:
        raw, _stock = _card_program(stock, port)
        with open(elf, "wb") as f:
            f.write(raw)
    else:
        src = os.environ.get("PAD_S1_GAME") or ""
        if not os.path.isfile(src):
            raise Refused("no stock card to take %s's program from" % port.get("title"))
        shutil.copyfile(src, elf)
    try:
        grow(mode_dir, port, elf, pad_dir, checked=bool(stock), card=stock)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    return pad_dir


def build(stock, mode_dir, out, port, log=None, progress=None, cancelled=None):
    """The card *stock* copied to *out* with its game program grown with the modes."""
    say = log or (lambda *a, **k: None)
    S1V = _s1v()
    raw, stock_sha = _card_program(stock, port)
    rules_h(mode_dir, port)                                  # refuse before the copy
    from pinball_decryptor.core import pad_temp
    work = pad_temp.mkdtemp(prefix="pad_s1_modes_")
    try:
        elf = os.path.join(work, "game.stock")
        with open(elf, "wb") as f:
            f.write(raw)
        grow(mode_dir, port, elf, os.path.join(work, "out"), log=say, checked=True, card=stock)
        from pinball_decryptor.plugins.stern import spike1_undo
        spike1_undo.attach(os.path.join(work, "out", "game"), raw, stock_sha)
        if cancelled and cancelled():
            raise Refused("cancelled")
        say("Copying the card %s" % os.path.basename(stock))
        shutil.copyfile(stock, out)
        if progress:
            progress(1, 2)
        S1V.write_card(out, os.path.join(work, "out", "game"), log=say)
        if progress:
            progress(2, 2)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    return out


# ============================================================================ starter modes

_SHOT = re.compile(r"(?i)ramp|orbit|loop|spinner|lane|scoop|target|standup|drop|hole|saucer|vuk|lock|kickback|"
                   r"bumper|sling")


def examples(port):
    """Two starter modes for *port*: a timed shots mode started from the inlanes, and a spinner-or-targets one."""
    sw = [s for s in port["switches"] if port["switch_ids"][s] not in set(port.get("cabinet_ids") or ())
          and not re.search(r"(?i)trough|eos|e_o_s|shooter|flipper|tilt|opto_\d|ball_\d|coin|reel|ticket|notch|drain|"
                            r"invalid|button", s)]
    inl = [s for s in sw if "inlane" in s or "in_lane" in s or "return" in s][:2]
    # a game with no ramps (Primus): its ejects, top lanes and rollovers, never the inlanes that start the mode
    rest = [s for s in sw if s not in inl]
    shots = [s for s in rest if re.search(r"(?i)ramp|orbit|loop|scoop|saucer|vuk", s)][:3] or \
        [s for s in rest if re.search(r"(?i)eject|top_lane|hole|lock|rollover|standup|target", s)][:3] or \
        [s for s in rest if _SHOT.search(s)][:3] or rest[:3]
    targets = [s for s in sw if re.search(r"(?i)target|standup|drop|spinner", s) and s not in shots][:4] or sw[3:7]
    snd = port["sounds"]

    def pick(*words):
        for w in words:
            for s in snd:
                if w in s:
                    return s
        return snd[0] if snd else ""
    lamps = port.get("lamps") or []
    lamp = [l for l in lamps if any(w in l for w in ("arrow", "ramp", "orbit", "loop"))][:2] or lamps[:2]
    first = ["name = Rush", "title = SHOT RUSH",
             "start = %s" % " ".join(inl or targets[:1]), "start_count = %d" % (2 if len(inl) == 2 else 1),
             "shots = %s" % " ".join(shots), "points = 250000", "seconds = 25", "complete = 4",
             "complete_points = 2000000"]
    second = ["name = Frenzy", "title = TARGET FRENZY", "start = %s" % (shots[0] if shots else sw[0]),
              "start_count = 3", "shots = %s" % " ".join(targets), "points = 100000", "seconds = 20",
              "complete = 6", "complete_points = 1500000"]
    for lines in (first, second):
        for k, v in (("sound_start", pick("hurry", "start", "multiball")), ("sound_shot", pick("jackpot", "award")),
                     ("sound_complete", pick("super", "complete", "jackpot"))):
            if v:
                lines.append("%s = %s" % (k, v))
    if lamp:
        first.append("lamps = %s" % " ".join(lamp))
        first.append("lamp_blink = 4")
    return {"rush.mode": "\n".join(first) + "\n", "frenzy.mode": "\n".join(second) + "\n",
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
    p.add_argument("game")
    p.add_argument("label")
    p.add_argument("--examples", action="store_true")
    c = sub.add_parser("check")
    c.add_argument("modes")
    c.add_argument("label")
    b = sub.add_parser("build")
    for a in ("modes", "label", "stock", "out"):
        b.add_argument(a)
    g = sub.add_parser("grow")
    for a in ("modes", "label", "game", "out"):
        g.add_argument(a)
    a = ap.parse_args(argv)
    try:
        if a.cmd == "port":
            port = make_port(a.game, a.label)
            os.makedirs(PORTS, exist_ok=True)
            with open(os.path.join(PORTS, a.label + ".json"), "w", encoding="utf-8", newline="\n") as f:
                json.dump(port, f, indent=1, sort_keys=True)
                f.write("\n")
            if a.examples:
                write_examples(a.label, port)
            print("%s: %d switches, %d lamps, %d coils (%d hold), %d sounds; not here: %s" % (
                a.label, len(port["switches"]), len(port["lamps"]), len(port["coils"]), len(port["coil_holds"]),
                len(port["sounds"]), ", ".join(port["keys_not_here"]) or "-"))
        elif a.cmd == "check":
            _m, problems = check_modes(a.modes, load_port(a.label))
            print("\n".join(problems) or "ok")
            return 1 if problems else 0
        elif a.cmd == "build":
            build(a.stock, a.modes, a.out, load_port(a.label), log=print)
        else:
            print(grow(a.modes, load_port(a.label), a.game, a.out, log=print))
    except Refused as e:
        print("refused: %s" % e, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
