"""PAD-2039: the emulator proof of blocks modes on a Spooky game (P-ROC, Unity and Godot titles).

Two modes made of blocks that between them use every hat, block, value and condition the P-ROC runtime offers
(spkblocks.catalogue), written into a mode folder and staged as the Modes tab's Try it would (mkspkmodes.stage).
rigrun.sh then plays SWITCHES on the rig, hidden and muted, and check() reads the mode log for EXPECT.

    python proof_spkblocks.py <port label> <out dir>      -> <out>/modes, <out>/pad (the rig's overlay)
    python proof_spkblocks.py --check <log> [<port label>]  -> exit 0 when every line of EXPECT is there
    (pinHeck: <out>/pad/<PRG>.PRG, the modes PRG from the title's stock update (PAD_SPOOKY_IMAGES, default
    D:/Pinball/images/Spooky), and AT, the pinheck/prove.py --at events that play SWITCHES)
    (Unity and Looney Tunes too: their switches by role, spots(); RIGSW the numbers unity/rigrun.sh takes; the
    Godot runtime's log is <out>/pad_modes.log)
"""
import io
import math
import os
import shutil
import struct
import sys
import wave

HERE = os.path.dirname(os.path.abspath(__file__))
MODES = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(MODES)), "mode_views"))
import bits_case as BC  # noqa: E402
import log_case as LC  # noqa: E402

#: A lights B; B (lit) starts BLK; a ramp is one of its scoring shots; A then C is its combo and C's first hit;
#: the warm timer runs out; D: BLK starts TWO (2 balls, PAD-2240); C again: BLK ends TWO, then itself; the drains
#: end the ball
SWITCHES = ("leftInlane rightInlane leftRampMake leftInlane leftOrbit wait:4 spinner wait:3 leftOrbit "
            "drain drain wait:3 drain")
A, B, C, D = "leftInlane", "rightInlane", "leftOrbit", "spinner"
#: what the mode log must hold, in no particular order
EXPECT = (
    "BLK says: lit at B", "BLK says: running? no", "BLK says: lit? yes", "BLK says: can_start? yes",
    "BLK says: stock? ",
    "BLK: its lit switch rightInlane: start", "BLK: STARTED", "BLK: light show 1, effect 2",
    'BLK: words "BLOCKS 1"', 'BLK: screen text "SHOOT A OR C"', "BLK: the panel shown",
    "a file of the mode's own", "BLK says: running? yes", "BLK says: and? yes",
    "BLK: its blocks scored 2000", 'BLK: award "SHOT', "BLK: combo 1 made (chain 1)", "BLK says: combo made",
    "BLK says: C once: 5 s more", "BLK: +5 s", "BLK: timer 1 ran out", "BLK says: warm timer done",
    "BLK: 40 s left", "BLK: 35 s left", "coil ", "BLK: the panel shows",
    "BLK starts the mode TWO", "TWO: started by another mode", "TWO: multiball, 2 balls asked for", "TWO: coil ", "held 1000 ms",
    "BLK says: C twice: the end", "BLK ends the mode TWO", "BLK: lights off", "BLK says: ended after 3 or more switches",
"the game's Skillshot", "BLK says: BLK: the game's Skillshot started",
    "BLK says: BLK: a drain", "TWO says: TWO over", "BLK says: BLK: the ball ended",
) + tuple("BLK says: " + e for e in BC.expect()) + tuple("BLK " + e for e in LC.expect("bonus"))


def n(v):
    return {"k": "num", "v": v}


def var(name):
    return {"k": "var", "name": name}


def log(t):
    return {"op": "log", "text": t}


def cond_log(name, c):
    return {"op": "if", "cond": c, "then": [log("%s? yes" % name)], "else": [log("%s? no" % name)]}


def _k(name):
    return "".join(c for c in str(name).lower() if c.isalnum())


#: pinHeck's switches have numbers only: the ones its example modes use as shots (none a trough or shooter lane)
PINHECK_SPOTS = {"A": "switch_20", "B": "switch_21", "C": "switch_22", "D": "switch_23", "ramps": ["switch_41"]}
#: the stock updates the pinHeck proofs build from
PINHECK_ZIPS = {"JET_V004": "Jetsons_Code.zip", "DOM_V006": "DOM_v6.zip", "RZO_V026": "rzupdate_V26.zip"}


def spots(port):
    """{A, B, C, D, ramps}: the switches the proof plays on *port*, by their roles (Rick and Morty's names there)."""
    if (port or {}).get("engine") == "pinheck":
        return dict(PINHECK_SPOTS, ramps=list(PINHECK_SPOTS["ramps"]))
    sws = list(port.get("switches") or ())
    used = []

    def pick(*want):
        for w in want:
            for x in sws:
                if x not in used and (_k(x) == w if not w.endswith("*") else w[:-1] in _k(x)):
                    used.append(x)
                    return x
        return None
    got = {"A": pick("leftinlane", "leftinlane*", "inlane*", "leftspinner"),
           "B": pick("rightinlane", "rightinlane*", "inlane*", "rightspinner"),
           "C": pick("leftorbit", "leftouterorbit", "leftorbit*", "orbit*", "rughit"),
           "D": pick("spinner", "spinner*", "rightorbit*", "target*")}
    got["ramps"] = [x for x in sws if "ramp" in _k(x) and x not in used and ("make" in _k(x) or "exit" in _k(x))][:2] \
        or [x for x in sws if "ramp" in _k(x) and x not in used][:2]
    return got


def switches(port):
    """SWITCHES with *port*'s own switches in the roles."""
    sp = spots(port)
    names = {A: sp["A"], B: sp["B"], C: sp["C"], D: sp["D"], "leftRampMake": sp["ramps"][0]}
    return " ".join(names.get(w, w) for w in SWITCHES.split())


def rig_switches(port):
    """switches(port) as Unity's rigrun.sh takes them: numbers, drain, and a 2.5 s wait per wait."""
    ids = port.get("switch_ids") or {}
    out = []
    for w in switches(port).split():
        if w.startswith("wait:"):
            out += ["wait"] * max(1, int(round(float(w[5:]) / 2.5)))
        elif w == "drain":
            out.append(w)
        else:
            out.append(str(ids[w]))
    return " ".join(out)


def _cat(port):
    sys.path.insert(0, MODES)
    import spkblocks
    return spkblocks.catalogue(port)


def game_mode_blocks(port):
    """The game's modes can be told running on *port* (its palette offers the played and stock blocks)."""
    return "played" in _cat(port)["hats"]


def _offered(port, op):
    return port is None or op in _cat(port)["ops"]


#: the lines a block the runtime does not offer would have written (pinHeck: no files of the mode's own;
#: Rob Zombie: no coils a mode may fire)
_OP_LINES = {"sound": ("a file of the mode's own",), "jjp_coil": ("coil ", "TWO: coil ", "held 1000 ms")}


_GM_LINES = ("BLK says: stock? ", "the game's Skillshot", "BLK says: BLK: the game's Skillshot started")


def expect(port):
    """EXPECT, the game's mode its played block waits for being *port*'s (none where its modes cannot be told)."""
    played, b = picks(port)[4], spots(port)["B"]
    gm = port is None or game_mode_blocks(port)
    drop = {e for op, lines in _OP_LINES.items() if not _offered(port, op) for e in lines}
    return tuple(e.replace("Skillshot", played).replace(B, b) for e in EXPECT
                 if (gm or e not in _GM_LINES) and e not in drop)


def strip_of(port):
    lamps = set(port.get("lamps") or ())
    for stem in ("antigravityMeter", "loopbackSlot", "leftShipSlot"):
        got = sorted(int(x[len(stem):]) for x in lamps if x.startswith(stem) and x[len(stem):].isdigit())
        if len(got) >= 3:
            return {"lamps": stem + "%d", "first": got[0], "last": got[-1]}
    stems = {}
    for x in sorted(lamps):                   # any numbered row of lamps (SCOOBY SNACK 1..5)
        t = x.rstrip("0123456789")
        if t != x and t.strip():
            stems.setdefault(t, []).append(int(x[len(t):]))
    for t, got in sorted(stems.items(), key=lambda kv: (-len(kv[1]), kv[0])):
        got = sorted(got)
        if len(got) >= 3 and got == list(range(got[0], got[-1] + 1)):
            return {"lamps": tok(t + "%d"), "first": got[0], "last": got[-1]}
    return None


def tok(name):
    """A lamp or coil as a mode writes it: one word (Scooby-Doo's "SCOOBY SNACK 4" is SCOOBY_SNACK_4)."""
    return "_".join(str(name).split())


def picks(port):
    lamps = list(port.get("lamps") or ())
    want = [x for x in ("leftInlaneCircle", "leftRampTriangle") if x in lamps]
    want += [x for x in lamps if x not in want][:2 - len(want)]
    coils = list(port.get("coils") or ())
    pulse = next((c for w in ("knocker", "garageflasher") for c in coils         # Looney Tunes: KNOCKER
                  if _k(c) == w and c not in (port.get("coil_holds") or ())),
                 next((c for c in coils if c not in (port.get("coil_holds") or ())), coils[0] if coils else ""))
    hold = next((c for c in ("garageFlasher", "portalFlasher") if c in (port.get("coil_holds") or ())),
                (port.get("coil_holds") or coils or [""])[0])
    sounds = list(port.get("sounds") or ())
    snd = next((s for s in sounds if not s.startswith(("adjust", "service"))), sounds[0])
    gm = list(port.get("game_modes") or ())
    played = "Skillshot" if "Skillshot" in gm else next((g for g in gm if _k(g).startswith("skillshot")), gm[-1] if gm else "")
    return [tok(x) for x in want], tok(pulse), tok(hold), snd, played


def programs(port):
    """(BLK's program, TWO's program, the names they use) for *port*."""
    (l0, l1), coil, hold, snd, played = picks(port)
    sp = spots(port)
    A, B, C, D = sp["A"], sp["B"], sp["C"], sp["D"]
    strip = strip_of(port)
    shows = ([{"op": "light_show", "strip": 0, "lamps": strip["lamps"], "first": strip["first"], "last": strip["last"],
               "fx": "chase", "color": "#ffd000", "color2": "#000000", "ms": 1000, "size": 3}] if strip else [])
    every_cond = [cond_log("running", {"k": "running"}), cond_log("lit", {"k": "lit"}),
                  cond_log("can_start", {"k": "can_start"})]
    if game_mode_blocks(port):
        every_cond += [cond_log("stock", {"k": "stock"}), cond_log("played", {"k": "played", "mode": played})]
    every_cond += [
                  cond_log("and", {"k": "and", "a": {"k": "running"}, "b": {"k": "not", "a": {"k": "lit"}}}),
                  cond_log("or", {"k": "or", "a": {"k": "lit"}, "b": {"k": "cmp", "op": ">", "a": {"k": "player"}, "b": n(0)}})]
    own = [{"op": "log", "text": t, "value": v} for t, v in (      # PAD-2367
        ("level", {"k": "setting", "key": "level"}), ("played", {"k": "all_played"})) if v["k"] in _cat(port)["values"]]
    blk = {
        "vars": [{"name": "bonus", "reset": "mode"}, {"name": "runs", "reset": "kept"}, {"name": "sw", "reset": "mode"}] + BC.VARS,
        "timers": [{"name": "warm"}],
        "scripts": [
            {"hat": {"kind": "shot", "shot": A, "when": "idle"}, "do": [
                {"op": "light_mode", "shot": B, "lamp": l0, "color": "#ffd000", "blink": 2}, log("lit at B")]
                + every_cond},
            {"hat": {"kind": "mode_start"}, "do": [
                {"op": "set", "var": "bonus", "value": n(1)}, {"op": "change", "var": "runs", "by": n(1)},
                {"op": "jjp_lamp", "lamp": l1, "color": "#00ff40", "blink": 0}] + shows + [
                {"op": "words", "text": "BLOCKS", "value": var("runs"), "color": "#40c0ff"},
                {"op": "hud_text", "which": "line", "text": "SHOOT A OR C", "value": None},
                {"op": "hud_counter", "counter": 1, "label": "HITS A", "value": {"k": "hits", "shot": A}},
                {"op": "hud_counter", "counter": 2, "label": "BALLS", "value": {"k": "balls"}},
                {"op": "hud_counter", "counter": 3, "label": "PLAYER", "value": {"k": "player"}},
                {"op": "jjp_title", "text": "BLK", "value": var("runs")},
                {"op": "panel", "show": "on"},
                {"op": "sound", "sound": "hit.wav"}, {"op": "music", "bed": "tune.wav"},
                {"op": "timer_start", "timer": "warm", "ms": n(6000)},
                {"op": "ball_save", "seconds": 5}] + every_cond + BC.blocks() + LC.blocks("bonus")},
            {"hat": {"kind": "timer_done", "timer": "warm"}, "do": [
                log("warm timer done"), {"op": "set_time", "seconds": n(40), "at_least": True},
                {"op": "set_time", "seconds": n(35)}, {"op": "jjp_coil", "coil": coil, "ms": 0},
                {"op": "hud_progress", "value": {"k": "secs_left"}}]},
            {"hat": {"kind": "every", "seconds": 2}, "do": [
                {"op": "hud_text", "which": "line", "text": "LEFT", "value": {"k": "secs_left"}},
                {"op": "hud_counter", "counter": 1, "label": "HITS A", "value": {"k": "hits", "shot": A}}]},
            {"hat": {"kind": "seconds_left", "seconds": 30}, "do": [log("30 seconds left"), {"op": "light_show_off", "strip": 0}]},
            {"hat": {"kind": "switch", "when": "running"}, "do": [{"op": "change", "var": "sw", "by": n(1)}]},
            {"hat": {"kind": "any_shot"}, "do": [
                {"op": "change", "var": "bonus", "by": n(1)},
                {"op": "score", "points": {"k": "op", "op": "*", "a": var("bonus"), "b": n(1000)}},
                {"op": "hud_award", "text": "SHOT", "value": {"k": "scored"}, "sub": "WELL DONE", "seconds": 2},
                {"op": "words", "text": "TOTAL", "value": {"k": "op", "op": "+", "a": {"k": "total"}, "b": n(0)}, "color": "#ffffff"}]},
            {"hat": {"kind": "combo", "name": "ac", "shots": [A, C], "seconds": 4, "when": "running"}, "do": [
                log("combo made"),
                {"op": "words", "text": "COMBO", "value": {"k": "combo_chain"}, "color": "#ff4040"},
                {"op": "hud_text", "which": "line", "text": "STEPS",
                 "value": {"k": "op", "op": "-", "a": {"k": "combo_steps", "combo": "ac"}, "b": n(0)}}] + own},
            {"hat": {"kind": "shot", "shot": C, "when": "running"}, "do": [
                {"op": "if", "cond": {"k": "cmp", "op": ">=", "a": {"k": "hits", "shot": C}, "b": n(2)},
                 "then": [log("C twice: the end"), {"op": "end_mode", "mode": "2_two"},      # PAD-2240
                          {"op": "lights_off"}, {"op": "end_mode"}],
                 "else": [log("C once: 5 s more"), {"op": "add_time", "seconds": n(5)},
                          {"op": "jjp_lamp_fade", "lamp": l1, "color": "#ff0000", "ms": 1000},
                          {"op": "set_hits", "shot": A, "value": n(10)},
                          {"op": "hud_text", "which": "line", "text": "TIMER",
                           "value": {"k": "op", "op": "/", "a": {"k": "timer_left", "timer": "warm"}, "b": n(1)}}]}]},
            {"hat": {"kind": "mode_end"}, "do": [
                {"op": "if", "cond": {"k": "cmp", "op": ">=", "a": var("sw"), "b": n(3)},
                 "then": [log("ended after 3 or more switches")], "else": [log("ended after fewer than 3 switches")]},
                {"op": "jjp_lamp_off", "lamp": l1}, {"op": "unlight_mode"}, {"op": "music", "bed": ""}]},
            {"hat": {"kind": "shot", "shot": D, "when": "running"}, "do": [                    # PAD-2240
                log("D: start TWO"), {"op": "start_mode", "mode": "2_two"}]},
            {"hat": {"kind": "ball_end"}, "do": [log("BLK: the ball ended"), {"op": "timer_stop", "timer": "warm"}]},
            {"hat": {"kind": "drain"}, "do": [log("BLK: a drain")]},
        ] + ([{"hat": {"kind": "played", "mode": played, "when": "started"},
                "do": [log("BLK: the game's %s started" % played)]}] if game_mode_blocks(port) else [])}
    two = {
        "vars": [], "timers": [],
        "scripts": [
            {"hat": {"kind": "mode_start"}, "do": [
                {"op": "multiball", "balls": 2, "save": 5}, {"op": "jjp_coil", "coil": hold, "ms": 1000},
                {"op": "hold_ball", "to": "on"}, {"op": "hold_ball", "to": "off"},          # PAD-2367
                {"op": "game_sounds", "which": "none"}, {"op": "music_duck", "keep": 60},
                {"op": "jjp_sound", "sound": snd}, {"op": "words", "text": "TWO BALLS", "value": None, "color": "#ffd000"},
                {"op": "panel", "show": "off"}]},
            {"hat": {"kind": "drain"}, "do": [
                {"op": "if", "cond": {"k": "and", "a": {"k": "running"}, "b": {"k": "cmp", "op": "<=", "a": {"k": "balls"}, "b": n(1)}},
                 "then": [log("TWO: one ball left, the end"), {"op": "end_mode"}], "else": [log("TWO: a drain")]}]},
            {"hat": {"kind": "mode_end"}, "do": [log("TWO over")]},
        ]}
    names = {"A": A, "B": B, "C": C, "D": D, "lamps": [l0, l1], "coil": coil, "hold": hold, "sound": snd,
             "played": played, "strip": bool(strip)}
    ops = _cat(port)["ops"]
    return _only(blk, ops), _only(two, ops), names


def _only(prog, ops):
    """*prog* without the blocks the runtime does not offer (pinHeck's sound and music; a coil on Rob Zombie)."""
    def keep(body):
        out = []
        for b in body:
            if b.get("op") not in ops:
                continue
            b = dict(b)
            for k in ("then", "else"):
                if k in b:
                    b[k] = keep(b[k])
            out.append(b)
        return out
    return dict(prog, scripts=[dict(sc, do=keep(sc["do"])) for sc in prog["scripts"]])


def prove_at(port):
    """SWITCHES as pinheck/prove.py's --at events, from 26 s (the ball is served at 20-24 s): N:swK, N:drain."""
    t, out = 26.0, []
    for w in switches(port).split():
        if w.startswith("wait:"):
            t += float(w[5:])
            continue
        out.append("%g:%s" % (t, "drain" if w == "drain" else "sw%d" % int(w.rsplit("_", 1)[-1])))
        t += 1.5
    return out


def pinheck_stock(port):
    images = os.environ.get("PAD_SPOOKY_IMAGES", "D:/Pinball/images/Spooky")
    return os.path.join(images, PINHECK_ZIPS.get(port.get("prg", ""), port.get("prg", "") + ".zip"))


def _wav(path, secs, hz):
    rate = 22050
    w = wave.open(path, "wb")
    w.setnchannels(1)
    w.setsampwidth(2)
    w.setframerate(rate)
    w.writeframes(b"".join(struct.pack("<h", int(8000 * math.sin(2 * math.pi * hz * i / rate)))
                           for i in range(int(rate * secs))))
    w.close()


def _mk():
    sys.path.insert(0, MODES)
    import mkspkmodes
    return mkspkmodes


def write_modes(port, md):
    """The two modes into *md* (emptied first) -> mkspkmodes.check_modes's (modes, problems)."""
    import json
    if os.path.isdir(md):
        shutil.rmtree(md)
    os.makedirs(md)
    blk, two, _names = programs(port)
    game = (port.get("game") or "rick_and_morty")
    with io.open(os.path.join(md, "title.cfg"), "w", newline="") as f:
        f.write(u"game = %s\n" % game)
    with io.open(os.path.join(md, "1_blk.mode"), "w", newline="") as f:
        f.write(u"name = BLK\nshots = %s\npoints = 100000\nseconds = 30\n"
                u"complete = 0\ncomplete_points = 0\n%s%s" % (" ".join(spots(port)["ramps"]),
                                                          u"setting = level | Level | 1-9 | 4 | How hard it is\n" if "setting" in _cat(port)["values"] else u"",
                                                          u"sound_channel = fx\n" if port.get("engine") == "proc" else u""))
    with io.open(os.path.join(md, "2_two.mode"), "w", newline="") as f:
        f.write(u"name = TWO\npoints = 100000\nseconds = 0\ncomplete = 0\ncomplete_points = 0\n")
    for fn, prog in (("1_blk.blocks.json", blk), ("2_two.blocks.json", two)):
        with io.open(os.path.join(md, fn), "w", newline="") as f:
            f.write(u"%s" % json.dumps(prog, indent=1))
    _wav(os.path.join(md, "hit.wav"), 0.3, 880)
    _wav(os.path.join(md, "tune.wav"), 2.0, 330)
    return _mk().check_modes(md, port)


def main(label, out):
    mk = _mk()
    port = mk.load_port(label)
    md, pad = os.path.join(out, "modes"), os.path.join(out, "pad")
    modes, problems = write_modes(port, md)
    for p in problems:
        print("PROBLEM %s" % p)
    if problems:
        return 1
    if os.path.isdir(pad):
        shutil.rmtree(pad)
    if port.get("engine") == "pinheck":
        stock = pinheck_stock(port)
        if not os.path.isfile(stock):
            print("PROBLEM the stock update %s is not on this machine" % stock)
            return 1
        print("PRG=%s" % mk.stage(md, pad, port, stock))
        print("STOCK=%s" % stock)
        print("AT='%s'" % " ".join("--at " + a for a in prove_at(port)))
    else:
        mk.stage(md, pad, port)
    print("MODES=%s" % md)
    print("PAD=%s" % pad)
    print("SWITCHES='%s'" % switches(port))
    if port.get("switch_ids"):
        print("RIGSW='%s'" % rig_switches(port))
    return 0


def check(log_path, label=None):
    with io.open(log_path, encoding="utf-8", errors="replace") as f:
        text = f.read()
    want = expect(_mk().load_port(label)) if label else EXPECT
    missing = [e for e in want if e not in text]
    for e in missing:
        print("MISSING %s" % e)
    print("%d of %d expected lines there" % (len(want) - len(missing), len(want)))
    return 1 if missing else 0


if __name__ == "__main__":
    if len(sys.argv) in (3, 4) and sys.argv[1] == "--check":
        sys.exit(check(*sys.argv[2:]))
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    sys.exit(main(sys.argv[1], sys.argv[2]))
