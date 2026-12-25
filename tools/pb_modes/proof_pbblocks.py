"""proof_pbblocks.py <port label> <out dir> [--no-media] - PAD-2035's rig proof: two Blocks modes on one PB title that
between them use every When block, block, value and condition the PB palette offers (pbblocks.HATS / OPS / VALUES /
CONDS), on the title's own switches, lamps, coils, sounds and game modes. proof_pbblocks.sh plays them.

  BLK  nothing in its form starts it: switch A while it is not running lights it at switch B (Light the mode), and B
       starts it (a lit shot). Its start: words, screen text, 3 counters, a light show, a lamp, its own sound, music
       and a clip over the screen, a 3 s timer, a 5 s ball save. Every 2 s it writes the seconds left and the balls.
       A then C inside 4 s is a combo. Its scoring shots are A and C: each scores more (bonus * 1000) and shows an
       award. C the first time adds 5 s and fades the lamp red; C the second time ends it, its end telling in the log
       how many switches it saw (a variable).
  TWO  switch D while BLK runs makes BLK start it (Start the mode, naming TWO); BLK's C-twice end ends it too. It asks for 2 balls with a 5 s save, holds a coil
       1 s and plays a game sound. A drain with one ball left ends it.
  Both log the ball's end, drains, and the game's own first mode starting (played), and fire their checks of the
  conditions into the log as "cond <name> <0|1>".

<out dir>/modes the mode folder, <out dir>/vm padmodes.cfg and the media (PADVM_DIR). Prints the switch numbers.
"""
import json
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "mode_views"))
import bits_case as BC  # noqa: E402
import log_case as LC  # noqa: E402
import mkpbmodes as M  # noqa: E402
import pbblocks as B  # noqa: E402
from proof_pbmodes_keys import picks, media  # noqa: E402


def n(v):
    return {"k": "num", "v": v}


def var(name):
    return {"k": "var", "name": name}


def log(t):
    return {"op": "log", "text": t}


def cond_log(name, c):
    """an If that writes "cond <name> 1" or "... 0" into the log"""
    return {"op": "if", "cond": c, "then": [log("cond %s 1" % name)], "else": [log("cond %s 0" % name)]}


def strip_of(port):
    sys.path.insert(0, REPO)
    from pinball_decryptor.plugins.jjp import custom_modes as JC
    st = JC.lamp_strips(port.get("lamps") or [])
    return st[0] if st else None


# the shots that start one of a game's own modes in the emulator, for a game with no skill shot (ABBA's are all
# multiballs; rounds of these start Super Trouper's, found on the rig)
STARTERS = {"super_trooper_mb": ["song_scoop", "waterloo_scoop", "super_trouper_target", "sos_hold_target",
                                 "captive_target"]}


def programs(port):
    """(BLK's program, TWO's program, the names they use) for *port*"""
    (a, b, c, d), lamps, _skill = picks(port)
    gm = sorted(port.get("game_mode_addr") or {})
    played = next((g for g in gm if re.match(r"skill", g)), next((g for g in gm if g in STARTERS), gm[0] if gm else ""))
    coil = next(k for k in port["coil_ids"] if re.search(r"knock|kick|eject|vuk|popper|flash", k, re.I)) \
        if any(re.search(r"knock|kick|eject|vuk|popper|flash", k, re.I) for k in port["coil_ids"]) else list(port["coil_ids"])[3]
    hold = port["coil_holds"][0]
    snd = next((s for s in port["sound_ids"] if not s.lower().startswith("service")), list(port["sound_ids"])[0])
    strip = strip_of(port)
    l0, l1 = lamps[0], lamps[1]
    shows = ([{"op": "light_show", "strip": 0, "lamps": strip["lamps"], "first": strip["first"], "last": strip["last"],
               "fx": "chase", "color": "#ffd000", "color2": "#000000", "ms": 1000, "size": 3}] if strip else [])
    every_cond = [cond_log("running", {"k": "running"}), cond_log("lit", {"k": "lit"}),
                  cond_log("can_start", {"k": "can_start"}), cond_log("stock", {"k": "stock"}),
                  cond_log("played", {"k": "played", "mode": played}),
                  cond_log("and", {"k": "and", "a": {"k": "running"}, "b": {"k": "not", "a": {"k": "lit"}}}),
                  cond_log("or", {"k": "or", "a": {"k": "lit"}, "b": {"k": "cmp", "op": ">", "a": {"k": "player"}, "b": n(0)}})]
    blk = {
        "vars": [{"name": "bonus", "reset": "mode"}, {"name": "runs", "reset": "kept"}, {"name": "sw", "reset": "mode"}] + BC.VARS,
        "timers": [{"name": "warm"}],
        "scripts": [
            {"hat": {"kind": "shot", "shot": a, "when": "idle"}, "do": [
                {"op": "light_mode", "shot": b, "lamp": l0, "color": "#ffd000", "blink": 2}, log("lit at B"),
                *every_cond]},
            {"hat": {"kind": "mode_start"}, "do": [
                {"op": "set", "var": "bonus", "value": n(1)}, {"op": "change", "var": "runs", "by": n(1)},
                {"op": "jjp_lamp", "lamp": l1, "color": "#00ff40", "blink": 0},
                *shows,
                {"op": "words", "text": "BLOCKS", "value": var("runs"), "color": "#40c0ff"},
                {"op": "hud_text", "which": "line", "text": "SHOOT A OR C", "value": None},
                {"op": "hud_counter", "counter": 1, "label": "HITS A", "value": {"k": "hits", "shot": a}},
                {"op": "hud_counter", "counter": 2, "label": "BALLS", "value": {"k": "balls"}},
                {"op": "hud_counter", "counter": 3, "label": "PLAYER", "value": {"k": "player"}},
                {"op": "jjp_title", "text": "BLK", "value": var("runs")},
                {"op": "panel", "show": "on"},
                {"op": "sound", "sound": "hit.wav"}, {"op": "music", "bed": "tune.ogg"},
                {"op": "clip", "clip": "clip.mp4", "where": "full"},
                {"op": "timer_start", "timer": "warm", "ms": n(3000)},
                {"op": "ball_save", "seconds": 5}, *every_cond, *BC.blocks(), *LC.blocks("bonus")]},
            {"hat": {"kind": "timer_done", "timer": "warm"}, "do": [
                log("warm timer done"), {"op": "set_time", "seconds": n(40), "at_least": True},
                {"op": "set_time", "seconds": n(35)}, {"op": "clip", "clip": "", "where": "full"},
                {"op": "jjp_coil", "coil": coil, "ms": 0}]},
            {"hat": {"kind": "every", "seconds": 2}, "do": [
                {"op": "hud_text", "which": "line", "text": "LEFT", "value": {"k": "secs_left"}},
                {"op": "hud_counter", "counter": 1, "label": "HITS A", "value": {"k": "hits", "shot": a}}]},
            {"hat": {"kind": "seconds_left", "seconds": 30}, "do": [log("30 seconds left"), {"op": "light_show_off", "strip": 0}]},
            {"hat": {"kind": "switch", "when": "running"}, "do": [{"op": "change", "var": "sw", "by": n(1)}]},
            {"hat": {"kind": "any_shot"}, "do": [
                {"op": "change", "var": "bonus", "by": n(1)},
                {"op": "score", "points": {"k": "op", "op": "*", "a": var("bonus"), "b": n(1000)}},
                {"op": "hud_award", "text": "SHOT", "value": {"k": "scored"}, "sub": "WELL DONE", "seconds": 2},
                {"op": "words", "text": "TOTAL", "value": {"k": "op", "op": "+", "a": {"k": "total"}, "b": n(0)}, "color": "#ffffff"}]},
            {"hat": {"kind": "combo", "name": "ac", "shots": [a, c], "seconds": 4, "when": "running"}, "do": [
                log("combo made"),
                {"op": "words", "text": "COMBO", "value": {"k": "combo_chain"}, "color": "#ff4040"},
                {"op": "hud_text", "which": "line", "text": "STEPS",
                 "value": {"k": "op", "op": "-", "a": {"k": "combo_steps", "combo": "ac"}, "b": n(0)}},
                {"op": "log", "text": "level", "value": {"k": "setting", "key": "level"}},      # PAD-2367
                {"op": "log", "text": "played", "value": {"k": "all_played"}}]},
            {"hat": {"kind": "shot", "shot": c, "when": "running"}, "do": [
                {"op": "if", "cond": {"k": "cmp", "op": ">=", "a": {"k": "hits", "shot": c}, "b": n(2)},
                 "then": [log("C twice: the end"), {"op": "end_mode", "mode": "2_two"}, {"op": "lights_off"}, {"op": "end_mode"}],
                 "else": [log("C once: 5 s more"), {"op": "add_time", "seconds": n(5)},
                          {"op": "jjp_lamp_fade", "lamp": l1, "color": "#ff0000", "ms": 1000},
                          {"op": "set_hits", "shot": a, "value": n(10)},
                          {"op": "hud_text", "which": "line", "text": "TIMER",
                           "value": {"k": "op", "op": "/", "a": {"k": "timer_left", "timer": "warm"}, "b": n(1)}}]}]},
            {"hat": {"kind": "shot", "shot": d, "when": "running"}, "do": [log("D: start TWO"), {"op": "start_mode", "mode": "2_two"}]},
            {"hat": {"kind": "mode_end"}, "do": [
                {"op": "if", "cond": {"k": "cmp", "op": ">=", "a": var("sw"), "b": n(3)},
                 "then": [log("ended after 3 or more switches")], "else": [log("ended after fewer than 3 switches")]},
                {"op": "jjp_lamp_off", "lamp": l1}, {"op": "unlight_mode"}, {"op": "music", "bed": ""}]},
            {"hat": {"kind": "ball_end"}, "do": [log("BLK: the ball ended"), {"op": "timer_stop", "timer": "warm"}]},
            {"hat": {"kind": "drain"}, "do": [log("BLK: a drain")]},
            {"hat": {"kind": "played", "mode": played, "when": "started"}, "do": [log("BLK: the game's %s started" % played)]},
        ]}
    two = {
        "vars": [], "timers": [],
        "scripts": [
            {"hat": {"kind": "mode_start"}, "do": [
                {"op": "multiball", "balls": 2, "save": 5}, {"op": "jjp_coil", "coil": hold, "ms": 1000},
                {"op": "hold_ball", "to": "on"}, {"op": "hold_ball", "to": "off"}, {"op": "game_sounds", "which": "none"}, {"op": "music_duck", "keep": 60},   # PAD-2367
                {"op": "jjp_sound", "sound": snd}, {"op": "words", "text": "TWO BALLS", "value": None, "color": "#ffd000"}]},
            {"hat": {"kind": "drain"}, "do": [
                {"op": "if", "cond": {"k": "and", "a": {"k": "running"}, "b": {"k": "cmp", "op": "<=", "a": {"k": "balls"}, "b": n(1)}},
                 "then": [log("TWO: one ball left, the end"), {"op": "end_mode"}], "else": [log("TWO: a drain")]}]},
            {"hat": {"kind": "mode_end"}, "do": [log("TWO over")]},
        ]}
    names = {"A": a, "B": b, "C": c, "D": d, "lamps": [l0, l1], "coil": coil, "hold": hold, "sound": snd,
             "played": played, "strip": bool(strip)}
    return blk, two, names


def write_modes(port, md, with_media=True):
    """the two modes into *md* (emptied first); M.check's (modes, problems)"""
    os.makedirs(md, exist_ok=True)
    for f in os.listdir(md):
        os.remove(os.path.join(md, f))
    if with_media:
        media(md)
    else:
        for f in ("tune.ogg", "hit.wav", "clip.mp4"):
            open(os.path.join(md, f), "wb").close()
    blk, two, nm = programs(port)
    with open(os.path.join(md, "title.cfg"), "w", encoding="utf-8", newline="\n") as f:
        f.write("game = %s\ncoil_holds = on\n" % port["game"])
    for fn, title, shots, prog in (("1_blk", "BLK", "%s %s" % (nm["A"], nm["C"]), blk), ("2_two", "TWO", nm["D"], two)):
        with open(os.path.join(md, fn + ".mode"), "w", encoding="utf-8", newline="\n") as f:
            f.write("name = %s\ntitle = %s\nshots = %s\nseconds = 60\npoints = 0\ncomplete = 0\ncomplete_points = 0\n"
                    "setting = level | Level | 1-9 | 4 | How hard it is\n" % (title.lower(), title, shots))
        with open(os.path.join(md, fn + B.SUFFIX), "w", encoding="utf-8", newline="\n") as f:
            json.dump(prog, f, indent=1)
    return M.check(md, port)


def main(label, out, with_media=True):
    port = json.load(open(os.path.join(HERE, "ports", label + ".json"), encoding="utf-8"))
    md = os.path.join(out, "modes")
    modes, problems = write_modes(port, md, with_media)
    if problems:
        print("\n".join(problems))
        return 1
    vm = os.path.join(out, "vm")
    if os.path.isdir(vm):
        for f in os.listdir(vm):
            os.remove(os.path.join(vm, f))
    M.build_cfg(md, port, vm)
    _b, _t, nm = programs(port)
    ids = port["switch_ids"]
    print("SW_A=%d SW_B=%d SW_C=%d SW_D=%d HOLD=%d" % (ids[nm["A"]], ids[nm["B"]], ids[nm["C"]], ids[nm["D"]],
                                                        port["coil_ids"][nm["hold"]]))
    starts = STARTERS.get(nm["played"], [])
    if starts and all(k in ids for k in starts):
        print("PLAYED='%s'" % " ".join(str(ids[k]) for k in starts))
    print("# %s" % json.dumps(nm))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1], sys.argv[2], "--no-media" not in sys.argv))
