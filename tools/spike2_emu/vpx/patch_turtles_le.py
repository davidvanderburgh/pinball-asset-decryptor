#!/usr/bin/env python3
"""patch_turtles_le.py - Bigus / Cheese3075's "Teenage Mutant Ninja Turtles
(Stern-Data East mash-up)" v2.86d, rewired from Data East's 1991 tmnt_104 ROM
to the Spike 2 emulator running turtles_le (or turtles_pro: --map).

    python patch_turtles_le.py "<Teenage Mutant Ninja Turtles (Stern-Data East mash-up) v2.86d.vpx>" <out dir> [--map <x.vpxmap.json>]

turtles_pro.vpxmap.json is this map renumbered by name for the Pro card, the
one the table plays today: the LE card starts no game in the emulator
(PAD-811, rigbatch startcheck), so the Pro map is the preferred one and
writes "(PAD).vpx"; the LE map writes "... LE (PAD).vpx".

Writes `<out dir>/<original name> (PAD).vpx` beside a copy of PADSPIKE2.vbs,
which the table loads from its own folder, and the patched script as
`<original name> (PAD).script.vbs`. The table is re-signed
(vpxfile.write_patched) so Visual Pinball loads it.

The body is Stern's TMNT LE (the Party Wagon van with its lock, one right
spinner); the brain was Data East's. WHAT CHANGES, all of it driven by
turtles_le.vpxmap.json:

  script   controller.vbs + DE.VBS -> PADSPIKE2.vbs (PAD.Controller), the
           cabinet switches set to turtles_le's ids;
           every switch edge -> its Spike 2 id + 1000, by the object whose
           event sub sends it (Data East shared numbers between objects);
           the solenoid block -> the Spike 2 coils;
           the table's own kicker trough (three balls, outhole + ball
           release coils) -> a cvpmBallStack on TROUGH 1..6 + JAM with the
           machine's six balls, emptied by the TROUGH coil;
           the van kicker (the Pro's Ninja Pizza Parlor) -> the lock's two
           sections: a ball goes into the UPPER one (UPPER LOCK 1..3), the
           UPPER LOCK coil drops it into the lower one (LOWER LOCK 1/2, a
           cvpmBallStack), the LOWER LOCK coil lets it out; a ball rolling
           down the LAIR lane (lair_lane) stops on a post there, LOWER LOCK 1,
           and rolls on on that coil; KRANG shakes Krang;
           UpdateLamps' inserts -> their Stern LEDs (1000 + node * 100 +
           index), the flasher domes LampFlasher drives -> the Stern flash
           LEDs (an object in lamp_flasher_objects leaves its block for
           its own LED); GI follows the GI LEDs, the pizza turntable the SPIN DISC
           outputs; the lamp arrays grow to 3000;
           slingshots, the left ramp entry, the van entry and the right
           ramp exit send the edges the Data East script never did;
           the Lockbar key holds the Action button (launch); the Plunger key
           is the table's own plunger, so a pulled plunger launches the ball
           and the AUTO PLUNGER fires only when the game fires it (PAD-1281);
           the shooter lane's upper switch (UPPER SHOOTER LANE on the Pro,
           SKILL SHOT on the LE) on a trigger of its own: the game keeps the
           turtle select open until the launched ball crosses it (PAD-897).
  objects  START EPISODE's insert (cloned from l58a), PadUpperShooter (cloned
           from sw14) and PadTestTimer.

Everything else - art, physics, ramps, sounds, animations - is the authors'.
"""
import json
import os
import re
import shutil
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import vpxfile  # noqa: E402
import vpxsounds  # noqa: E402

import vpxusermaps  # noqa: E402
MAP = vpxusermaps.patcher_map(os.path.join(HERE, "turtles_le.vpxmap.json"), __name__)  # PAD-2097: a player's own map
LAMP_ARRAY = 3000          # lamp numbers run to 1000 + 15 * 100 + 95


def lamp_num(leds):
    node, idx = leds[0]
    return 1000 + node * 100 + idx


def sw_holds(m, key):
    """The held switches' numbers; a 0 in the map (no such switch) is left out."""
    return [1000 + x for x in m["switch_holds"].get(key, []) if x]


def object_of(sub):
    """The table object a VPX event sub belongs to: `sw20a_unHit` -> sw20a."""
    return sub.rsplit("_", 1)[0] if "_" in sub else sub


def cabinet_lines(m):
    c = m["cabinet"]
    return [
        "' ---- PAD: turtles_le's cabinet (switch_list.txt ids + 1000); PADSPIKE2.vbs",
        "' ---- carries godzilla_le's, so the ones that differ are set here",
        "swStartButton = %d : swTilt = %d : swSlamTilt = %d" % (c["start"], c["tilt"], c["slam"]),
        "swLaunch = %d" % c["launch"],
        "swLLFlip = %d : swLRFlip = %d : swULFlip = %d"
        % (c["left_flipper"], c["right_flipper"], c["up_left_flipper"]),
        "swCoin1 = 1039 : swCoin2 = 1040 : swCoin3 = 1041",
        # the service buttons: PADSPIKE2.vbs's own (the controller finds each
        # in the title's switch table, PAD-882)
    ]


def gen_sol_callbacks(m):
    out = ["'---- PAD: Spike 2 coils, numbered as turtles_le.vpxmap.json `solenoids` says"]
    for num, s in m["solenoids"].items():
        if num == "_" or not s.get("callback"):
            continue
        name = s["callback"]
        const = {"SolRFlipper": "sLRFlipper", "SolLFlipper": "sLLFlipper",
                 "SolULFlipper": "sULFlipper"}.get(name, num)
        out.append("SolCallback(%s) = \"%s\"          ' %s" % (const, name, s["name"]))
    return out


def gen_lamp_lines(m):
    """NFadeL per insert; a light sharing its number with an earlier one is
    NFadeLm and comes FIRST (NFadeL steps the fading state, NFadeLm only reads it)."""
    by_num = {}
    for light, v in m["lamps"].items():
        if light == "_":
            continue
        by_num.setdefault(lamp_num(v["leds"]), []).append((light, v["name"]))
    for light, v in m["retrofit_lights"]["lights"].items():
        by_num.setdefault(lamp_num(v["leds"]), []).append((light, "retrofit"))
    out = ["\t'---- PAD: every insert on its Spike 2 LED (1000 + node * 100 + index)"]
    for num, lights in by_num.items():
        for light, name in lights[1:]:
            out.append("\tNFadeLm %d, %s    ' %s" % (num, light, name))
        light, name = lights[0]
        out.append("\tNFadeL %d, %s    ' %s" % (num, light, name))
    for name, v in (m.get("lit_overlays") or {}).items():
        if not name.startswith("_"):    # PAD-1914: a sign's panel glows while its LED is lit
            out.append("\tPadLitOverlay %d, %s    ' %s" % (lamp_num(v["leds"]), name, v["name"]))
    out.append("\tPadGiTick")
    out.append("\tPadVanHeal        " + HEAL_TICK_MARK)
    if "disc_leds" in m:
        out.append("\tPadDiscTick")
    return out


#: PAD-2027: a glider table patched before the machine steered its glider gets Patch again
GLIDER_MARK = "' PAD: the glider follows the machine's servo, centre too, and reports its ball on GLIDER LOCK OPTO"
#: PAD-2066 (reopened): a glider table patched before its glider kept just one ball gets Patch again;
#: without it a ramp ball comes to rest behind the ball parked on the glider and both sit there
ONE_BALL_MARK = "' PAD: the glider keeps one ball; a ball coming down behind it runs on to a flipper"
#: PAD-2027 (reopened): a table patched before the van fed the glider gets Patch again; without it the
#: TMNT LE's attract van cycle never ends and Start rarely takes (see glider_feed_subs)
FEED_MARK = "' PAD: the van lets its ball out onto the glider, where the game parks one before it takes a Start"
#: how long the van's ball takes to reach the glider; a LOWER LOCK inside it sends the next ball out of the van
GLIDER_FEED_MS = 1000
#: PAD-2066 (reopened again): a glider table patched before the attract ball waited out of
#: sight gets Patch again; without it a ball sits on the glider's wire form before a game
HIDDEN_MARK = "' PAD: the glider's attract ball waits out of sight on GLIDER LOCK OPTO, not on the wire form"
#: PAD-2075: a TMNT LE table patched before the glider kept the van's attract ball for good gets Patch
#: again; without it the first Action press after the skill shot let that ball onto the playfield as an
#: extra ball, GLIDER LOCK OPTO opened, and the game stopped steering the glider for the rest of the ball
KEEP_MARK = "' PAD: the glider keeps the van's attract ball for good; the Action button only turns the glider"


#: PAD-2027 (reopened again): a table patched before VAN DOOR opened the van to the plunger gets Patch
#: again; without it the TMNT LE's attract balls never reach the van (see van_door_subs)
DOOR_MARK = "' PAD: VAN DOOR opens the van to the plunger, as the machine's attract cycle needs"
#: PAD-2066: a table patched before attract balls went into the van without waiting for VAN DOOR gets
#: Patch again; without it the van never catches a ball and the attract plunges never stop
ATTRACT_MARK = "' PAD: in attract every auto plunge goes into the van; in a game only while VAN DOOR is open"
#: PAD-2079: a table patched before a Pizza Parlor shot stopped crossing VAN ENTER gets Patch again;
#: on it the LE game served a ball for each shot and, in Training, let the shot ball back out: two balls
VAN_ENTER_MARK = "' PAD: a Pizza Parlor shot lands on the lock without crossing VAN ENTER"


def van_door_subs(m):
    """PAD-2027 (reopened again): the TMNT LE's attract van cycle. MEASURED on the rig
    (turtles_le 1.59, 2026-12-12): every ~20 s the game fires VAN DOOR, then the auto
    plunger three times, and each plunged ball reaches VAN ENTER 0.8 s later; UPPER LOCK
    and LOWER LOCK let it back out. The cycle ends once a ball rests on the glider
    (GLIDER LOCK OPTO 91). The game takes Start only while all its balls are home, so
    while the cycle runs most presses are ignored (two of three in one run, the third
    landing between cycles). On the table the plunged balls ran round the playfield
    instead: the van never got a ball, so it never fed the glider (glider_feed_subs),
    the cycle never ended and Start almost never took. Now, for `open_ms` after VAN
    DOOR fires, a ball going up past the map's shooter-lane `trigger` goes into the van's
    upper section as a shot ball does (PadVanIn). Moving the ball inside the Hit did
    not hold (headless VPX: it ran on round the orbit), so it is taken off the table
    and counted in.
    PAD-2066: the game fires VAN DOOR only once its attract balls are reaching the van.
    MEASURED on the rig (turtles_le 1.59, 2026-12-12) with every attract plunge kept
    out of the van: no VAN DOOR in 330 s, just a plunge every 2 s. Its first attract
    plunges come before any VAN DOOR, so on the table the van never took one and the
    plunges never stopped. So in attract (the flippers dead: vpmFlips.FlippersEnabled,
    the map's game_on solenoid) every ball going up the lane goes into the van, as the
    rig's ball model has always sent them; in a game only while VAN DOOR is open.
    PAD-2075: and only a VAN DOOR the game fired during that game. One fired in attract,
    still inside its window when the game started, would take the game's first ball
    into the van before it reached SKILL SHOT (rig: the game fires none after Start)."""
    d = m.get("van_door")
    if not d:
        return []
    return [
        "",
        DOOR_MARK,
        "' padVanDoorGame: the door opened during a game; one opened in attract takes no game ball (PAD-2075)",
        "Dim padVanDoorT, padVanDoorGame : padVanDoorT = -1000000 : padVanDoorGame = False",
        "Sub PadVanDoor(Enabled)",
        "\tIf Enabled Then",
        "\t\tpadVanDoorT = GameTime",
        "\t\tpadVanDoorGame = PadGameOn",
        "\tEnd If",
        "End Sub",
        ATTRACT_MARK,
        "' the flippers are live: a game is on (core.vbs follows the game_on solenoid)",
        "Function PadGameOn",
        "\tPadGameOn = True",
        "\tOn Error Resume Next",
        "\tPadGameOn = CBool(vpmFlips.FlippersEnabled)",
        "\tOn Error GoTo 0",
        "End Function",
        "' a ball going up the shooter lane goes into the van: in attract always, in a game",
        "' while the door is open",
        "Function PadVanDoorTakes",
        "\tPadVanDoorTakes = False",
        "\tIf ActiveBall.VelY >= 0 Then Exit Function",
        "\tIf GameTime - padVanDoorT > %d Or Not padVanDoorGame Then" % d["open_ms"],
        "\t\tIf PadGameOn Then Exit Function",
        "\tEnd If",
        "\tIf padVanUp + padVanComing >= 3 Then Exit Function        ' the van is full",
        "\tActiveBall.DestroyBall",
        "\tvpmTimer.PulseSw 1084        ' VAN ENTER OPTO",
        "\tpadVanComing = padVanComing + 1 : padVanComeT = GameTime",
        "\tPadVanRollIn padVanUp + padVanComing",
        "\tIf PadGameOn Then padVanDoorT = -1000000        ' one ball for each VAN DOOR pulse in a game (PAD-2094)",
        "\tPadVanDoorTakes = True",
        "End Function",
    ]


def glider_feed_subs(g):
    """PAD-2027 (reopened): the TMNT LE's van lets its balls out onto the glider. In
    attract the game shoots balls into the van and out again, over and over, until
    one rests on the glider (GLIDER LOCK OPTO closed); then it holds the glider
    centred (servo 190) and stops, with every ball home, so Start takes at once (rig,
    turtles_le 1.59). It takes Start only while all its balls are home, so while the
    cycle runs most presses are ignored (see van_door_subs).
    The table's van let every ball out of the van kicker onto the playfield, so
    the glider never got one: balls kept coming out and Start did nothing.
    PadGliderWants says whether the glider can take the van's ball; PadGliderFeed
    sends it there. A table with Msaint30's glider (`deck`) gets the ball from the
    map's `feed` kicker (his portal's exit onto the glider's ramp); a table with
    no glider keeps it out of sight on GLIDER LOCK OPTO until the game turns the
    servo fully to a side, then lets it out of the van kicker as before.
    PAD-2066 (reopened again): on a table with the glider the van's ball no longer sits
    on the wire form before a game (the reporter: no ball rests there on the machine).
    It is kept out of sight as the glider's kept ball (glider_subs): GLIDER LOCK OPTO
    closes once it would have reached the deck, so the game still ends its attract van
    cycle and takes Start.
    PAD-2075: it stays there for good. It came out of the `feed` kicker when the game
    turned the glider, which the first Action press after SKILL SHOT does: an extra ball
    on the playfield, and with GLIDER LOCK OPTO open the game centred the glider and
    ignored the Action button for the rest of the ball. MEASURED on the rig (turtles_le
    1.59, 2026-12-12): with 91 closed all game, every press steers it, ball after ball;
    with 91 opened after Start, no press steers it; with 91 opened in attract the van
    cycle starts again and Start is refused. A table with no glider keeps its ball the
    same way."""
    opto = 1000 + g["opto"]
    head = ["", FEED_MARK]
    if "deck" in g:
        f = g["feed"]
        return head + [
            HIDDEN_MARK,
            KEEP_MARK,
            "Function PadGliderWants",
            "\tPadGliderWants = Not padGlider91 And Not padGliderKept And GameTime - padGliderFeedT > %d"
            % (3 * GLIDER_FEED_MS),
            "End Function",
            "' the van's ball is the glider's kept ball: out of sight, on GLIDER LOCK OPTO once it",
            "' would have reached the deck, and there for good: turning the glider never lets it out",
            "Sub PadGliderFeed",
            "\tpadGliderFeedT = GameTime",
            "\tpadGliderKept = True",
            "\tpadGliderVan = True",
            "\tpadGliderHeld.RemoveAll",
            "\tIf padGliderDir = 0 Then PadGliderSteer 0",
            "End Sub",
        ]
    return head + [
        KEEP_MARK,
        "' This table has no glider: its ball waits out of sight with GLIDER LOCK OPTO",
        "' closed, for good. The game turns the servo with the Action button in a game;",
        "' that never lets the ball out (PAD-2075).",
        "Dim padGliderBall, padGliderFeedT : padGliderBall = 0 : padGliderFeedT = 0",
        "Function PadGliderWants : PadGliderWants = (padGliderBall = 0) : End Function",
        "Sub PadGliderFeed : padGliderBall = 1 : padGliderFeedT = GameTime : End Sub",
        "Sub PadGliderTimer_Timer",
        "\tIf padGliderBall = 1 And GameTime - padGliderFeedT >= %d Then" % GLIDER_FEED_MS,
        "\t\tpadGliderBall = 2",
        "\t\tController.Switch(%d) = 1" % opto,
        "\tEnd If",
        "End Sub",
    ]


def glider_subs(g):
    """PAD-2027: Msaint30's glider on this table (his GL_ ramps, GL_Diverter
    and GL_SetDiverter, kept from his table by Patch again) steered by the
    machine. The ball on the deck closes GLIDER LOCK OPTO; the game then
    turns GLIDER DIVERTER SERVO, read as a lamp (raw_coil_rewrite): low
    levels point left, high ones right, the middle is centred. His own
    GL_Timer, which caught and steered the ball by itself, is switched off.
    His GL_SetDiverter turns it left or right; a centred servo centres it
    here (his newer table's sub has no centre, PAD-2027). A table without
    his glider leaves the timer off and nothing else.
    PAD-2066 (reopened): the glider keeps one ball. MEASURED on the rig (turtles_le 1.59,
    2026-12-12): in a game the servo stays centred (190) with the attract ball on the
    glider, through four LEFT RAMP ENTER (88) closes, until the first Action press; then
    each press swings it 230 / 150. The left ramp feeds the glider (Msaint30's portal),
    so a ramp ball came down onto the centred glider and stopped behind the parked ball,
    and both sat there (the reporter's photo, headless proof). Now, when a second ball
    comes down onto the deck, the parked one is taken off the table and counted as
    still on the glider (GLIDER LOCK OPTO stays closed), and the newcomer runs off to the
    side the glider last pointed (the model stays centred). When the game turns the
    glider to a side, the kept ball comes back from the `feed` kicker and rolls off it.
    PAD-2075: the van's attract ball (glider_feed_subs) is kept for good, so only a game
    ball kept this way comes back."""
    x0, x1 = g["deck"]["x"]
    y0, y1 = g["deck"]["y"]
    z = g["deck"]["z_above"]
    c = g.get("centre") or {"angle": 4, "model": 4}
    f = g.get("feed") or {"kicker": "Kicker2", "kick": [190, 7]}
    return [
        "",
        GLIDER_MARK,
        "' A ball on the glider's deck closes GLIDER LOCK OPTO. The game then turns the",
        "' GLIDER DIVERTER SERVO (its drive level: %d and below points left, %d and above"
        % (g["left_at_most"], g["right_at_least"]),
        "' right, centred between). While it is centred the ball waits at the top of the",
        "' deck for as long as the game keeps it so; with no servo level from the game,",
        "' %d ms at most, then it rolls off left. The ball the game loads in attract is kept"
        % g["hold_ms"],
        "' out of sight instead (PadGliderFeed).",
        "Dim padGliderOn, padGlider91, padGliderLvl, padGliderDir, padGliderT0, padGliderHeld, padGliderFeedT",
        "padGliderFeedT = -100000        ' when the van last sent the glider a ball (PAD-2027)",
        "padGliderOn = -1 : padGlider91 = False : padGliderLvl = -1 : padGliderDir = 0 : padGliderT0 = 0",
        "Set padGliderHeld = CreateObject(\"Scripting.Dictionary\")",
        ONE_BALL_MARK,
        "' padGliderKept: the parked ball, taken off the table while another ball runs past it;",
        "' padGliderLast: the side the glider last pointed (1 left, as the table starts, -1 right);",
        "' padGliderPass: the glider's flipper (not its model) turned that way for the passing ball",
        "' padGliderBackT: when the kept ball was sent back; GLIDER LOCK OPTO stays closed on its way",
        "' padGliderVan: the kept ball is the van's attract ball, kept for good (PAD-2075)",
        "Dim padGliderKept, padGliderLast, padGliderPass, padGliderBackT, padGliderVan",
        "padGliderKept = False : padGliderLast = 1 : padGliderPass = False : padGliderBackT = -100000 : padGliderVan = False",
        "Sub PadGliderStart",
        "\tpadGliderOn = 0",
        "\tOn Error Resume Next",
        "\tGL_Timer.Enabled = False",
        "\tErr.Clear",
        "\tGL_SetDiverter 1",
        "\tIf Err.Number = 0 Then padGliderOn = 1",
        "\tOn Error GoTo 0",
        "\tIf padGliderOn = 1 Then PadGliderSteer 0",
        "\tIf padGliderOn = 0 Then PadGliderTimer.Enabled = False",
        "End Sub",
        "Sub PadGliderSteer(dir)",
        "\tpadGliderDir = dir",
        "\tOn Error Resume Next",
        "\tIf dir = 0 And padGliderKept Then        ' a ball coming down runs past to its last side",
        "\t\tGL_SetDiverter padGliderLast",
        "\t\tGL_primGlider.RotY = %s : GL_primGlider2.RotY = %s" % (c["model"], c["model"]),
        "\tElseIf dir = 0 Then",
        "\t\tGL_Diverter.StartAngle = %s : GL_Diverter.EndAngle = %s : GL_Diverter.RotateToEnd"
        % (c["angle"], c["angle"]),
        "\t\tGL_primGlider.RotY = %s : GL_primGlider2.RotY = %s" % (c["model"], c["model"]),
        "\tElse",
        "\t\tGL_SetDiverter dir",
        "\tEnd If",
        "\tOn Error GoTo 0",
        "\tpadGliderPass = False",
        "\tIf dir <> 0 Then",
        "\t\tpadGliderHeld.RemoveAll",
        "\t\tpadGliderLast = dir",
        "\t\tIf padGliderKept And Not padGliderVan Then        ' a kept game ball comes back and rolls off this way",
        "\t\t\tpadGliderKept = False",
        "\t\t\tpadGliderFeedT = GameTime : padGliderBackT = GameTime",
        "\t\t\tOn Error Resume Next",
        "\t\t\t%s.CreateBall : %s.Kick %d, %d" % (f["kicker"], f["kicker"], f["kick"][0], f["kick"][1]),
        "\t\t\tOn Error GoTo 0",
        "\t\tEnd If",
        "\tEnd If",
        "End Sub",
        "' a second ball on the deck while one is parked: the parked one is kept off the table",
        "' (still on GLIDER LOCK OPTO) and the glider's flipper turns to its last side for the",
        "' newcomer; the model stays centred",
        "Sub PadGliderKeep(parked)",
        "\tOn Error Resume Next",
        "\tparked.DestroyBall",
        "\tOn Error GoTo 0",
        "\tpadGliderHeld.RemoveAll",
        "\tpadGliderKept = True",
        "\tpadGliderPass = True",
        "\tOn Error Resume Next",
        "\tGL_SetDiverter padGliderLast",
        "\tGL_primGlider.RotY = %s : GL_primGlider2.RotY = %s" % (c["model"], c["model"]),
        "\tOn Error GoTo 0",
        "End Sub",
        "Sub PadGliderTimer_Timer",
        "\tDim b, on91, k, p, lvl, parked, n",
        "\tIf padGliderOn = -1 Then PadGliderStart",
        "\tIf padGliderOn = 0 Then Exit Sub",
        "\tlvl = LampState(%d)" % g["servo"],
        "\tIf lvl <> padGliderLvl Then",
        "\t\tpadGliderLvl = lvl",
        "\t\tIf lvl > 0 And lvl <= %d Then" % g["left_at_most"],
        "\t\t\tPadGliderSteer 1",
        "\t\tElseIf lvl >= %d Then" % g["right_at_least"],
        "\t\t\tPadGliderSteer -1",
        "\t\tElseIf lvl > 0 Then",
        "\t\t\tPadGliderSteer 0",
        "\t\tEnd If",
        "\tEnd If",
        "\ton91 = (padGliderKept And GameTime - padGliderFeedT >= %d) Or GameTime - padGliderBackT < 600"
        % GLIDER_FEED_MS,
        "\tSet parked = Nothing : n = 0",
        "\tFor Each b In GetBalls",
        "\t\tIf b.Z > %d And b.X > %d And b.X < %d And b.Y > %d And b.Y < %d Then" % (z, x0, x1, y0, y1),
        "\t\t\tn = n + 1",
        "\t\t\tIf padGliderHeld.Exists(CStr(b.ID)) Then Set parked = b",
        "\t\tEnd If",
        "\tNext",
        "\tIf padGliderDir = 0 And Not padGliderKept And n > 1 And Not parked Is Nothing Then PadGliderKeep parked",
        "\tIf padGliderPass And n = 0 And padGliderDir = 0 Then PadGliderSteer 0        ' it has gone by: centred again",
        "\tFor Each b In GetBalls",
        "\t\tIf b.Z > %d And b.X > %d And b.X < %d And b.Y > %d And b.Y < %d Then" % (z, x0, x1, y0, y1),
        "\t\t\ton91 = True",
        "\t\t\tIf Not padGlider91 And padGliderHeld.Count = 0 Then padGliderT0 = GameTime",
        "\t\t\tk = CStr(b.ID)",
        "\t\t\tIf padGliderDir = 0 And Not padGliderKept And (b.Y < %d Or padGliderHeld.Exists(k) Or GameTime - padGliderFeedT < %d) Then"
        % (g["hold_above_y"], 3 * GLIDER_FEED_MS),
        "\t\t\t\tIf padGliderLvl > 0 Or GameTime - padGliderT0 < %d Then" % g["hold_ms"],
        "\t\t\t\t\tIf Not padGliderHeld.Exists(k) Then padGliderHeld.Add k, Array(b.X, b.Y, b.Z)",
        "\t\t\t\t\tp = padGliderHeld(k)",
        "\t\t\t\t\tb.X = p(0) : b.Y = p(1) : b.Z = p(2)",
        "\t\t\t\t\tb.VelX = 0 : b.VelY = 0 : b.VelZ = 0",
        "\t\t\t\tElse",
        "\t\t\t\t\tPadGliderSteer 1",
        "\t\t\t\tEnd If",
        "\t\t\tEnd If",
        "\t\tEnd If",
        "\tNext",
        "\tIf on91 <> padGlider91 Then",
        "\t\tpadGlider91 = on91",
        "\t\tController.Switch(%d) = on91" % (1000 + g["opto"]),
        "\t\tIf Not on91 Then",
        "\t\t\tpadGliderHeld.RemoveAll",
        "\t\t\tpadGliderLvl = -1        ' the deck is empty: back to where the servo points",
        "\t\tEnd If",
        "\tEnd If",
        "End Sub",
    ]


def trigger_subs(m):
    """A retrofit trigger with a `switch` holds that switch while a ball sits
    on it, as a rollover on the machine does."""
    out = []
    for name, v in m.get("retrofit_triggers", {}).items():
        if name.startswith("_") or not v.get("switch"):
            continue
        sid = 1000 + v["switch"]
        if (m.get("van_door") or {}).get("trigger") == name:
            hit = ["Sub %s_Hit" % name,
                   "\tIf PadVanDoorTakes Then Exit Sub        ' into the van (VAN DOOR open, PAD-2027)",
                   "\tController.Switch(%d) = 1" % sid,
                   "End Sub"]
        else:
            hit = ["Sub %s_Hit : Controller.Switch(%d) = 1 : End Sub" % (name, sid)]
        out += [
            "' %s: %s" % (name, v.get("why", "")),
        ] + hit + [
            "Sub %s_unHit : Controller.Switch(%d) = 0 : End Sub" % (name, sid),
            "",
        ]
    return out


def disc_subs(m):
    """The pizza disc on the LE's SPIN DISC CW / CCW outputs, which are LED
    channels there. The Pro's disc is its PIZZA MOTOR coil (its `solenoids`
    entry calls PadPizzaMotor): the game commands it again every ~2.25 s
    while the disc should turn (emulator, Ninja Pizza Multiball), so it spins
    until no command came for 3 s rather than stopping between them."""
    if "disc_leds" not in m:
        return [
            "' the pizza disc: the PIZZA MOTOR coil, commanded again and again while it turns",
            "Sub PadPizzaMotor(Enabled)",
            "\tIf Enabled Then",
            "\t\tpadDiscOn = padDiscOn + 1",
            "\t\tIf padDiscOn = 1 Then SolPizzaSpin True",
            "\t\tvpmTimer.AddTimer 3000, \"PadPizzaQuiet \" & padDiscOn & \" '\"",
            "\tEnd If",
            "End Sub",
            "",
            "Sub PadPizzaQuiet(n)",
            "\tIf n = padDiscOn Then",
            "\t\tpadDiscOn = 0",
            "\t\tSolPizzaSpin False",
            "\tEnd If",
            "End Sub",
            "",
        ]
    cw = lamp_num([m["disc_leds"]["cw"]])
    ccw = lamp_num([m["disc_leds"]["ccw"]])
    return [
        "' the pizza disc: SPIN DISC CW (%d) / CCW (%d) are the motor's outputs" % (cw, ccw),
        "Sub PadDiscTick",
        "\tDim lit",
        "\tlit = 0",
        "\tIf LampState(%d) Or LampState(%d) Then" % (cw, ccw),
        "\t\tlit = 1",
        "\tEnd If",
        "\tIf lit <> padDiscOn Then",
        "\t\tpadDiscOn = lit",
        "\t\tttPizza.SpinCW = (LampState(%d) = 0)" % ccw,
        "\t\tSolPizzaSpin (lit = 1)",
        "\tEnd If",
        "End Sub",
        "",
    ]


#: a ball's roll from the upper section's post down to LOWER LOCK
VAN_ROLL_MS = 240
#: a ball shot into the upper section crosses each free switch above its place
VAN_CROSS_MS = 80
#: LOWER LOCK lets the ball on LOWER LOCK 1 out; the one on LOWER LOCK 2 drops onto LOWER LOCK 1
#: this much later (the rig's ball model, VAN_DROP_S)
VAN_DROP_MS = 100
#: PAD-2094: a table whose lower lock section was a cvpmBallStack gets Patch again (see low_subs)
LOW_MARK = "' PAD: the lock's lower section: a ball rolls over LOWER LOCK 2 onto LOWER LOCK 1, as on the machine"


def roll_in_sub(up, sub="PadVanRollIn", rest="PadVanRest"):
    """PadVanRollIn(place): a ball shot in crosses the free switches above
    `place` (UPPER LOCK n down to place+1, one at a time, so the game never
    counts more balls than will rest there) and rests on `place` (PadVanRest).
    vpmTimer runs at 40 ms, so each switch is made for one tick. The lower
    section's PadLowRoll is the same (PAD-2094)."""
    lines = ["Sub %s(place)" % sub, "\tSelect Case place"]
    for place in range(1, len(up) + 1):
        lines.append("\tCase %d" % place)
        t = 0
        for n in reversed(up[place:]):
            lines += ["\t\tvpmTimer.AddTimer %d, \"Controller.Switch(%d) = 1 '\"" % (t, n),
                      "\t\tvpmTimer.AddTimer %d, \"Controller.Switch(%d) = 0 '\"" % (t + VAN_CROSS_MS // 2, n)]
            t += VAN_CROSS_MS
        lines.append("\t\tvpmTimer.AddTimer %d, \"%s '\"" % (t + VAN_CROSS_MS // 2, rest))
    return lines + ["\tEnd Select", "End Sub", ""]


#: the key-down line that says whose the plunger key is; a table patched before
#: PAD-1281 lacks it (the maps' `repatch`)
PLUNGER_MARK = "' PAD: the plunger key is the table's own plunger, the lockbar key the Action button (launch)"

#: a lock step this overdue was lost from vpmTimer's queue; the next lock coil takes it (PAD-1334)
HEAL_MS = 1000

#: how long the LAIR post waits, armed, for a ball that crossed the switch going down
LAIR_ARM_MS = 2000


def van_exit_kick(m):
    """Where LOWER LOCK lets a ball out, as (kicker, direction, force): the map's
    van_exit kicker (the Pro lets its lock balls out at the top of the left orbit,
    PAD-1952), else the van's own sw41."""
    v = m.get("van_exit")
    if not v:
        return "sw41", 190, 7
    return v["name"], v["kick"][0], v["kick"][1]


def low_subs(m, van):
    """PAD-2094: the lock's lower section (LOWER LOCK 1, and on the LE LOWER LOCK 2
    above it). It was a cvpmBallStack, and each ball in or out set its count
    (bsVan.Balls = n), which puts every ball back at the top of the stack and lets
    them roll down again: a lone ball closed LOWER LOCK 2 first and reached LOWER
    LOCK 1 only some ticks later. When the game fired LOWER LOCK in between, the
    ball left from LOWER LOCK 2 and LOWER LOCK 1 never closed (reporter's switch
    log), and a second ball coming down made LOWER LOCK 1 open and close again
    under the ball already resting there.
    Now each ball that rolls down from the upper section crosses the free
    switches above its place, one tick each, and rests on its place (PadLowRoll,
    as PadVanRollIn above); only a ball at rest leaves on LOWER LOCK. When it
    does, the ball on LOWER LOCK 2 drops onto LOWER LOCK 1 VAN_DROP_MS later,
    LOWER LOCK 2 opening as LOWER LOCK 1 closes (the rig's ball model). The upper
    section lets its next ball roll down only once the lower one is at rest.
    padLow counts the balls in the section, padLowAt those at rest on a switch."""
    assert 1 <= len(van) <= 2, van
    sw = []
    for k, n in enumerate(van):
        sw += ["\tIf padLowAt >= %d Then" % (k + 1), "\t\tController.Switch(%d) = 1" % n,
               "\tElse", "\t\tController.Switch(%d) = 0" % n, "\tEnd If"]
    kicker, kdir, kforce = van_exit_kick(m)
    take = [
        "' the ball on LOWER LOCK 1 leaves",
        "Sub PadLowTake",
        "\tpadLow = padLow - 1",
        "\tpadLowT = GameTime",
    ]
    if len(van) == 2:
        take += [
            "\tIf padLowAt >= 2 Then        ' the one on LOWER LOCK 2 drops onto LOWER LOCK 1",
            "\t\tpadLowAt = 0",
            "\t\tController.Switch(%d) = 0" % van[0],
            "\t\tvpmTimer.AddTimer %d, \"PadLowDrop '\"" % VAN_DROP_MS,
            "\t\tExit Sub",
            "\tEnd If",
        ]
    take += [
        "\tpadLowAt = padLowAt - 1",
        "\tPadLowSw",
        "End Sub",
        "",
    ]
    if len(van) == 2:
        take += [
            "Sub PadLowDrop",
            "\tController.Switch(%d) = 0" % van[1],
            "\tPadLowRest",
            "End Sub",
            "",
        ]
    return [
        LOW_MARK,
        "' (PAD-2094). Only a ball at rest leaves on LOWER LOCK; the next one comes down",
        "' from the upper section once the lower one is at rest",
        "Sub PadLowSw",
    ] + sw + [
        "End Sub",
        "",
    ] + roll_in_sub(van, "PadLowRoll", "PadLowRest") + [
        "Sub PadLowRest",
        "\tIf padLowAt >= padLow Then Exit Sub        ' at rest already (PadVanHeal): a late timer",
        "\tpadLowAt = padLowAt + 1",
        "\tPadLowSw",
        "\tPadVanFlow",
        "End Sub",
        "",
    ] + take + [
        "' LOWER LOCK lets the ball out of the van",
        "Sub PadLowKick",
        "\tPadLowTake",
        "\tPlaySound SoundFX(\"solenoid\",DOFContactors)",
        "\tvpmCreateBall(%s).Kick %d, %d" % (kicker, kdir, kforce)
        + ("   ' PAD: out at the top of the left orbit" if m.get("van_exit") else ""),
        "End Sub",
        "",
    ]


def lair_post_name(m):
    """The kicker the patcher adds in the LAIR lane (the map's lair_lane.post), or None."""
    lane = m.get("lair_lane") or {}
    return (lane.get("post") or {}).get("name") if lane.get("trigger") else None


def lair_subs(m, van):
    """The Pro's LAIR lane: the shot goes in UNDER the upper flipper and rolls
    DOWN the lane, over the trigger, onto LOWER LOCK 1, where the LOWER LOCK
    post holds it; the game holds it there ~1.7 s (~7-10 s when it starts
    Training), drops the post, and the ball rolls on down to the left flipper
    (emulator, PAD-1268). A ball crossing the trigger going down arms the post
    (a hidden kicker below it, the map's lair_lane.post); the post catches it,
    makes LOWER LOCK 1, and lets it go on the LOWER LOCK coil. A ball coming UP
    the lane from the inlane rolls on. PAD-896 had the lane the other way
    round: it took a ball going UP into the van and never counted the shot."""
    post = lair_post_name(m)
    if not post:
        return []
    return [
        "' the LAIR lane: a ball rolling down it (in under the upper flipper) arms the post below the switch",
        "Sub PadLairIn(aTrigger)",
        "\tIf ActiveBall.VelY > 0 And Not padLairHeld And padLow + padVanFalling = 0 Then",
        "\t\t%s.Enabled = True" % post,
        "\t\tpadLairArmT = GameTime",
        "\t\tvpmTimer.AddTimer %d, \"PadLairDisarm '\"" % LAIR_ARM_MS,
        "\tEnd If",
        "End Sub",
        "",
        "Sub PadLairDisarm",
        "\tIf Not padLairHeld Then %s.Enabled = False" % post,
        "End Sub",
        "",
        "' the LOWER LOCK post holds the LAIR ball on LOWER LOCK 1",
        "Sub %s_Hit" % post,
        "\tIf padLairHeld Or padLow + padVanFalling > 0 Then",
        "\t\t%s.Kick 180, 3        ' the place filled meanwhile: on through" % post,
        "\t\t%s.Enabled = False" % post,
        "\t\tExit Sub",
        "\tEnd If",
        "\tpadLairHeld = True",
        "\tpadLow = padLow + 1 : padLowAt = padLowAt + 1",
        "\tPadLowSw",
        "End Sub",
        "",
        "' LOWER LOCK with the LAIR ball on LOWER LOCK 1: the post drops, it rolls on to the left flipper",
        "Sub PadLairOut",
        "\tpadLairHeld = False",
        "\tPadLowTake",
        "\t%s.Kick 180, 3" % post,
        "\t%s.Enabled = False" % post,
        "End Sub",
        "",
    ]


def pad_subs(m):
    gi = " Or ".join("LampState(%d)" % lamp_num([l]) for l in m["gi_leds"]["leds"])
    van = sw_holds(m, "van")
    up = sw_holds(m, "van_upper")
    up_sw = []
    for k, n in enumerate(up):
        up_sw += ["\tIf padVanUp >= %d Then" % (k + 1), "\t\tController.Switch(%d) = 1" % n,
                  "\tElse", "\t\tController.Switch(%d) = 0" % n, "\tEnd If"]
    flash = {v for k, v in m["lamp_flasher_numbers"].items() if not k.startswith("_")}
    faces = [FACE_MARK] if TURTLE_LAMPS <= flash else []
    overlays = [k for k in (m.get("lit_overlays") or {}) if not k.startswith("_")]
    if [k for k in overlays if k.startswith("PadSign")]:
        faces.append(RAMP_MARK)    # PAD-1914: a copy without it gets Patch again
    if TRAINING_LAMPS <= flash:
        faces.append(DOME_MARK)    # PAD-1914: a copy without it gets Patch again
    return [
        "",
        "'---- PAD: what the Spike 2 machine drives that Data East's ROM did not ----",
    ] + faces + [    # PAD-1489: a copy without it gets Patch again

    ] + ([
        "' a lit panel of a sign (PAD-1914): shown while its LED is lit, hidden",
        "' when it goes out; set only when that changes",
        "Dim padOverlayLit : Set padOverlayLit = CreateObject(\"Scripting.Dictionary\")",
        "Sub PadLitOverlay(nr, obj)",
        "\tDim lit",
        "\tlit = (LampState(nr) <> 0)",
        "\tIf padOverlayLit.Exists(obj.Name) Then",
        "\t\tIf padOverlayLit(obj.Name) = lit Then Exit Sub",
        "\tElseIf Not lit Then",
        "\t\tExit Sub",
        "\tEnd If",
        "\tpadOverlayLit(obj.Name) = lit",
        "\tobj.Visible = lit",
        "End Sub",
        "",
    ] if overlays else []) + [
        "' GI: the machine's GI LEDs; SolGi(True) puts the table's GI OUT",
        "Sub PadGiTick",
        "\tDim lit",
        "\tlit = 0",
        "\tIf %s Then" % gi,
        "\t\tlit = 1",
        "\tEnd If",
        "\tIf lit <> padGiState Then",
        "\t\tpadGiState = lit",
        "\t\tSolGi (lit = 0)",
        "\tEnd If",
        "End Sub",
        "",
    ] + up_flipper_subs(m) + pizza_magnet_subs(m) + disc_subs(m) + [
        "' the lock's upper section (UPPER LOCK 1..%d): a ball shot in rests on the" % len(up),
        "' UPPER LOCK post. The game counts a lock there; a ball put straight into",
        "' the lower section was let out again at once (PAD-896). On its way down",
        "' it rolls over the free switches above its place, as on the machine: the",
        "' game calls a lock switch that no ball crosses for many balls broken, and",
        "' then lights no more locks (PAD-1116)",
        VAN_ENTER_MARK,
        "' (PAD-2079). On the machine only the plunger's shooter ramp feeds VAN ENTER:",
        "' the game serves a ball each time it closes, and in Training it lets the",
        "' parlor ball straight back out, so a shot through it made two balls",
        "Sub PadVanIn(aKicker)",
        "\tIf padVanUp + padVanComing < %d Then" % len(up),
        "\t\taKicker.DestroyBall",
        "\t\tpadVanComing = padVanComing + 1",
        "\t\tpadVanComeT = GameTime",
        "\t\tPadVanRollIn padVanUp + padVanComing",
        "\tElse",
        "\t\taKicker.Kick 190, 7        ' the upper section is full: it comes back out",
        "\tEnd If",
        "End Sub",
        "",
    ] + roll_in_sub(up) + [
        "Sub PadVanRest",
        "\tIf padVanComing <= 0 Then Exit Sub        ' taken already (PadVanHeal): a late timer",
        "\tpadVanComing = padVanComing - 1",
        "\tpadVanUp = padVanUp + 1",
        "\tPadVanUpperSw",
        "\tPadVanFlow",
        "End Sub",
        "",
        "Sub PadVanUpperSw",
    ] + up_sw + [
        "End Sub",
        "",
        "' UPPER LOCK is the post under the upper section: while it is down the balls",
        "' there roll on to LOWER LOCK, one after another as the lower place has room.",
        "' The game holds it down ~5 s to start Ninja Pizza Multiball and expects all",
        "' of them out; one ball per pulse used up its retries and it called UPPER",
        "' LOCK, then LOWER LOCK, a DEVICE MALFUNCTION (PAD-1116, emulator)",
        "Sub PadVanDrop(Enabled)",
        "\tpadVanPost = Enabled",
        "\tPadVanFlow",
        "End Sub",
        "",
        "' A step the timer queue lost would leave a ball between two places for good:",
        "' core.vbs keeps 50 timers at most and drops the rest without a word. The game",
        "' then fires the lock again and again, calls it a malfunction, and holds the",
        "' next game back until Visual Pinball restarts (PAD-1334, emulator). Every lock",
        "' coil, and the lamp tick, take any step overdue by %d ms and say so in the" % HEAL_MS,
        "' controller log. Before PAD-1963 only the coils did: at game over the game",
        "' fires none, so a ball stayed hidden and came out in the next game's multiball",
        "Sub PadVanHeal",
        "\tIf padVanComing > 0 And GameTime - padVanComeT > %d Then" % HEAL_MS,
        "\t\tpadVanComeT = GameTime",
        "\t\tController.PadNote = \"lock: a ball shot in never reached its place; put there now\"",
        "\t\tPadVanRest",
        "\tEnd If",
        "\tIf padVanFalling > 0 And GameTime - padVanFallT > %d Then" % HEAL_MS,
        "\t\tpadVanFallT = GameTime",
        "\t\tController.PadNote = \"lock: a ball rolling down never reached LOWER LOCK; put there now\"",
        "\t\tPadVanLand",
        "\tEnd If",
        "\tIf padLowAt < padLow And GameTime - padLowT > %d Then" % HEAL_MS,
        "\t\tpadLowT = GameTime",
        "\t\tController.PadNote = \"lock: a ball in the lower section never came to rest; put there now\"",
        "\t\tpadLowAt = padLow",
        "\t\tPadLowSw",
        "\tEnd If",
    ] + ([
        "\tIf %s.Enabled And Not padLairHeld And GameTime - padLairArmT > %d Then" % (lair_post_name(m), LAIR_ARM_MS + HEAL_MS),
        "\t\t%s.Enabled = False        ' its disarm was lost: a ball coming up the lane would stop on it" % lair_post_name(m),
        "\tEnd If",
    ] if lair_post_name(m) else []) + [
        "End Sub",
        "",
        "Sub PadVanFlow",
        "\tPadVanHeal",
        "\tIf padVanPost And padVanUp > 0 And padVanFalling = 0 And padLow < %d And padLowAt = padLow And Not padLairHeld Then" % len(van),
        "\t\tpadVanUp = padVanUp - 1",
        "\t\tPadVanUpperSw",
        "\t\tpadVanFalling = padVanFalling + 1",
        "\t\tpadVanFallT = GameTime",
        "\t\tvpmTimer.AddTimer %d, \"PadVanLand '\"   ' the roll down to LOWER LOCK" % VAN_ROLL_MS,
        "\tEnd If",
        "End Sub",
        "",
        "Sub PadVanLand",
        "\tIf padVanFalling <= 0 Then Exit Sub        ' taken already (PadVanHeal): a late timer",
        "\tpadVanFalling = padVanFalling - 1",
        "\tpadLow = padLow + 1",
        "\tpadLowT = GameTime",
        "\tPadLowRoll padLow        ' over the free switches above its place, then at rest (PadLowRest)",
        "End Sub",
        "",
    ] + low_subs(m, van) + lair_subs(m, van) + [
        "' LOWER LOCK: the van gives back one ball (LOWER LOCK %s); with the post" % "/".join(str(x) for x in van),
        "' still down the next one rolls on",
        "Sub PadVanOut(Enabled)",
        "\tIf Enabled Then PadVanHeal",
        "\tIf Enabled And padLairHeld Then",
        "\t\tPadLairOut",
        "\t\tPadVanFlow",
        "\tElseIf Enabled Then",
        "\t\tIf padLowAt > 0 Then",
        "\t\t\tpizzavanshake",
        "\t\t\tpizzavan.blenddisablelighting = 0.1",
        "\t\tEnd If",
    ] + ([
        "\t\tIf padLowAt > 0 And PadGliderWants Then        ' onto the glider (PAD-2027)",
        "\t\t\tPadLowTake",
        "\t\t\tPadGliderFeed",
        "\t\tElseIf padLowAt > 0 Then",
        "\t\t\tPadLowKick",
        "\t\tEnd If",
    ] if m.get("glider") else [
        "\t\tIf padLowAt > 0 Then PadLowKick",
    ]) + [
        "\t\tPadVanFlow",
        "\tEnd If",
        "End Sub",
        "",
        "' KRANG: the coil that shakes Krang on the machine shakes the table's",
        "Sub PadKrang(Enabled)",
        "\tIf Enabled Then",
        "\t\tPikachuShake",
        "\tEnd If",
        "End Sub",
        "",
    ] + trigger_subs(m) + [
        "' at most as many shadows / rolling sounds as the table made objects for",
        "Function PadMin(a, b)",
        "\tIf a < b Then",
        "\t\tPadMin = a",
        "\tElse",
        "\t\tPadMin = b",
        "\tEnd If",
        "End Function",
        "",
        "'---- PAD: scripted keys for a test run. Visual Pinball polls its keyboard",
        "'---- itself, so a test cannot hand it a key from outside; this timer reads",
        "'---- %TEMP%\\padvpx_keys.txt (one `down <code>` / `up <code>` per line,",
        "'---- DirectInput codes: 2 = Start, 42 = left flipper, 54 = right, 28 = launch)",
        "'---- and feeds the table's own key handlers, then deletes the file.",
        "Sub PadTestTimer_Timer",
        "\tOn Error Resume Next",
        "\tDim fso, p, f, parts",
        "\tSet fso = CreateObject(\"Scripting.FileSystemObject\")",
        "\tp = fso.GetSpecialFolder(2) & \"\\padvpx_keys.txt\"",
        "\tIf Not fso.FileExists(p) Then Exit Sub",
        "\tSet f = fso.OpenTextFile(p, 1)",
        "\tDo While Not f.AtEndOfStream",
        "\t\tparts = Split(Trim(f.ReadLine), \" \")",
        "\t\tIf UBound(parts) = 1 Then",
        "\t\t\tIf parts(0) = \"down\" Then table1_KeyDown CInt(parts(1))",
        "\t\t\tIf parts(0) = \"up\" Then table1_KeyUp CInt(parts(1))",
        "\t\tEnd If",
        "\tLoop",
        "\tf.Close",
        "\tfso.DeleteFile p",
        "End Sub",
        "",
    ]


#: the line the table's exit sub carries; a table patched before PAD-1489 lacks
#: it (the maps' `repatch`)
EXIT_MARK = "' PAD: closing the table stops the game, its backglass and DOF"
#: the line the lamp sub carries once each of the sign's lit overlays (Flash7,
#: Flash41, Flash16, Flash42) follows its own TURTLE LED. PAD-1870: before, all
#: four followed one guessed LED, and the glows PAD-1483/1489 added sat under
#: the overlays, so only Leonardo's ever showed
FACE_MARK = "' PAD: each turtle's square on the sign lights from its own LED"
#: the TURTLE MICHEALANGELO..LEONARDO lamps (8/59..62)
TURTLE_LAMPS = {1859, 1860, 1861, 1862}
#: the line the lamp sub carries once the ramp signs' TRAINING (and the LE's
#: GLIDER) panels light from their LEDs. PAD-1868 put bulbs on the ramp floors
#: instead, and the signs, the art those LEDs light on the machine, stayed
#: dark through every Training mode (PAD-1914)
#: v1.720.2's panels were static (drawn once, while hidden), so they never lit
RAMP_MARK = "' PAD: the ramp signs light their Training and Glider panels while the game plays"
#: the line the lamp sub carries once each ramp sign's clear dome (Flasherlit6
#: on the left sign, Flasherlit9 on the right) flashes with its RAMP TRAINING
#: LED. v1.720.14 lit the sign's TRAINING half instead, and Mike wanted the
#: dome beside it lit, as a flasher (PAD-1914)
DOME_MARK = "' PAD: the ramp signs' clear domes flash for Training"
#: LEFT / RIGHT RAMP TRAINING (9/49, 9/62)
TRAINING_LAMPS = {1949, 1962}
#: the line the patched script carries once the pizza disc has its magnet. The
#: game holds its PIZZA MAGNET coil (node 9 coil 6: 255 for 1200 ms, then 128
#: until it lets go; PAD-420) to keep balls on the spinning disc in its pizza
#: features, and the table had no magnet there, so they rolled straight off
#: (PAD-1950)
PIZZA_MAG_MARK = "' PAD: the pizza disc's magnet holds balls while the game holds PIZZA MAGNET"
#: cvpmMagnet's strength, with GrabCenter off. 25 catches a ball rolling
#: onto the disc slow or fast and holds two or three there side by side; 12-14
#: let a fast ball through, 40 knocks the second and third away, and a centre
#: grab keeps one ball and bounces the rest off it (PAD-1950, headless VPX
#: physics on this table)
PIZZA_MAG_STRENGTH = 25


#: the line the patched script carries once the upper left flipper has its own
#: coil. The table's left flipper coil moved both left flippers and the game's
#: UPPER LEFT FLIPPER coil (node 8 coil 6) drove nothing, so the upper one went
#: up only with the lower one. On the machine the game can hold it up by
#: itself: on the Pro the balls let down the left orbit spill off it onto the
#: pizza disc and its magnet (PAD-1952)
UP_FLIP_MARK = "' PAD: the upper left flipper follows its own coil, which the game can hold up by itself"

#: Data East's lamp 61 lit the flashers on both orbits together; the map's
#: lamp_flasher_objects takes some out of their LampFlasher block and lights
#: them from their own LED: the ones by the right orbit's inserts follow the
#: right orbit's flash LED (PAD-1963). A copy without it gets Patch again
#: PAD-1963: the lamp tick takes a lock step the timer queue lost, so a ball
#: never stays hidden in the lock until the next lock coil (the next game)
HEAL_TICK_MARK = "' PAD: a lock step the timer queue lost is taken within a second, not at the next lock coil"
ORBIT_MARK = "' PAD: the flashers on each orbit follow that orbit's own flash LED"


def flasher_objects(m):
    """{object name, lower case: (its name, the lamp that lights it)} from lamp_flasher_objects."""
    return {k.lower(): (k, int(v)) for k, v in (m.get("lamp_flasher_objects") or {}).items()
            if not k.startswith("_")}


def moved_flasher_lines(moved):
    """LampFlasher's closing blocks: each moved object's on and off lines under its own LED."""
    out = [ORBIT_MARK] if moved else []
    for lamp in sorted(moved):
        on, off = moved[lamp]["on"], moved[lamp]["off"]
        out += ["If LampState(%d) = 1 Then" % lamp] + ["\t" + s for s in on]
        if off:
            out += ["Else"] + ["\t" + s for s in off]
        out.append("End If")
    return out


def up_flipper(m):
    """The table's upper left flipper object, when its coil has a callback."""
    s = m["solenoids"].get("36")
    return s.get("flipper") if isinstance(s, dict) and s.get("callback") == "SolULFlipper" else None


def up_flipper_subs(m):
    """SolULFlipper: the upper left flipper on its own coil. It is SolCallback(36)
    (sULFlipper), which core.vbs's vpmFlips wraps as it does the other two."""
    f = up_flipper(m)
    if not f:
        return []
    return [
        UP_FLIP_MARK,
        "Sub SolULFlipper(Enabled)",
        "\tIf Enabled Then",
        "\t\tPlaySoundAt \"fx_Flipperup\", %s : %s.RotateToEnd" % (f, f),
        "\tElse",
        "\t\tPlaySoundAt \"fx_Flipperdown\", %s : %s.RotateToStart" % (f, f),
        "\tEnd If",
        "End Sub",
        "",
    ]


def pizza_magnet_sol(m):
    """The solenoid number whose callback is the pizza disc's magnet, or None."""
    for num, s in m["solenoids"].items():
        if num != "_" and isinstance(s, dict) and s.get("callback") == "PadPizzaMagnet":
            return int(num)
    return None


def pizza_magnet_subs(m):
    """PizzaTrigger feeds the turntable and the magnet both (core.vbs's
    CreateEvents would each write PizzaTrigger_Hit, the second replacing the
    first). While the magnet is on, the balls on the disc are the magnet's
    alone: core.vbs's turntable pushes a ball sideways harder every tick it
    spins, and at this table's speed it threw every ball off any magnet that
    did not snap it to the centre."""
    if pizza_magnet_sol(m) is None:
        return []
    return [
        PIZZA_MAG_MARK,
        "Sub PizzaTrigger_Hit",
        "\tpadPizzaMag.AddBall ActiveBall",
        "\tIf Not padPizzaMag.MagnetOn Then ttPizza.AddBall ActiveBall",
        "End Sub",
        "Sub PizzaTrigger_UnHit",
        "\tttPizza.RemoveBall ActiveBall",
        "\tpadPizzaMag.RemoveBall ActiveBall",
        "End Sub",
        "' the PIZZA MAGNET coil: the balls on the disc stay put while it holds, and",
        "' the spinning disc throws them off again once it lets go",
        "Sub PadPizzaMagnet(Enabled)",
        "\tDim b",
        "\tpadPizzaMag.MagnetOn = Enabled",
        "\tFor Each b In padPizzaMag.Balls",
        "\t\tIf Enabled Then ttPizza.RemoveBall b Else ttPizza.AddBall b",
        "\tNext",
        "End Sub",
        "",
    ]


def exit_sub(text):
    """The table's exit sub stops the game, B2S.Server and DOF (PADSPIKE2.vbs's
    PadStopB2S). PAD-1489: the tribute table has no exit sub, so closing it
    told nothing to stop - the cabinet's DOF toys (LED strips) kept the last
    colours the game gave them, even with Visual Pinball closed. A cut of
    the table with an exit sub of its own gets the calls at its top."""
    have = re.search(r"(?im)^[ \t]*Sub[ \t]+\w+_Exit\b[^\n]*\n", text)
    if have:
        end = re.compile(r"(?im)^[ \t]*End[ \t]+Sub\b").search(text, have.end())
        stops = re.search(r"(?i)\bController\.Stop\b", text[have.end():end.start() if end else len(text)])
        body = ["\t" + EXIT_MARK, "\tOn Error Resume Next"] + ([] if stops else ["\tController.Stop"]) + ["\tPadStopB2S"]
        return text[:have.end()] + "\n".join(body) + "\n" + text[have.end():], "its exit sub also stops B2S and DOF"
    key = re.search(r"(?im)^[ \t]*Sub[ \t]+(\w+)_KeyDown\b", text)
    table = key.group(1) if key else "table1"
    body = ["", "Sub %s_Exit" % table, "\t" + EXIT_MARK, "\tOn Error Resume Next",
            "\tController.Stop", "\tPadStopB2S", "End Sub", ""]
    return text + "\n".join(body), "%s_Exit stops the game, B2S and DOF" % table


def patch_script(src, m):
    """The table script, rewired. Returns (text, report lines)."""
    rep = []
    out = []
    rewrite = {int(k): int(v) for k, v in m["switch_rewrite"].items() if not k.startswith("_")}
    by_obj = {k.lower(): int(v) for k, v in m["switch_by_object"].items() if not k.startswith("_")}
    extra = {k.lower(): int(v) for k, v in m["switch_extra"].items() if not k.startswith("_")}
    flash = {int(k): int(v) for k, v in m["lamp_flasher_numbers"].items() if not k.startswith("_")}
    fobj = flasher_objects(m)
    moved = {}            # lamp -> {"on": [...], "off": [...]}: LampFlasher lines that follow their own LED
    fbranch = None        # inside LampFlasher: "on" / "off" half of the If LampState block
    trough = sw_holds(m, "trough")
    van = sw_holds(m, "van")
    sw_re = re.compile(r"(PulseSw\s*\(?\s*|Controller\.Switch\s*\(\s*)(\d+)(\s*\)?)", re.I)
    cur_sub = None
    dropped = 0
    edges = 0
    in_update_lamps = False
    in_sol_block = False
    done = set()

    def once(key):
        if key in done:
            return False
        done.add(key)
        return True

    lines = src.split("\n")
    i = 0
    while i < len(lines):
        line = lines[i].rstrip("\r")
        i += 1
        s = line.strip()
        low = s.lower()

        # ---- subs replaced whole: skip to their End Sub
        if cur_sub == "__drop__":
            if low == "end sub":
                cur_sub = None
            continue

        msub = re.match(r"^(?:public |private )?sub\s+([A-Za-z0-9_]+)", s, re.I)
        one_liner = bool(msub) and low.endswith("end sub")
        if msub:
            cur_sub = msub.group(1)
        sub_low = (cur_sub or "").lower()

        # ---- the header: our system script, our title
        if low.startswith('executeglobal gettextfile("controller.vbs")'):
            out.append('ExecuteGlobal GetTextFile("PADSPIKE2.vbs")')
            continue
        if low.startswith("if err then msgbox \"you need the controller.vbs"):
            out.append('If Err Then MsgBox "You need PADSPIKE2.vbs beside this table (tools\\spike2_emu\\vpx)"')
            continue
        if low == "on error goto 0" and once("cabinet"):
            out.append(line)
            out.extend(cabinet_lines(m))
            continue
        if re.match(r"^const usegi\s*=", low):
            out.append("Const UseGI \t\t\t= False   ' PAD: GI follows the GI LEDs (PadGiTick)")
            continue
        if low.startswith("usevpmdmd") and "true" in low:
            out.append("UseVPMDMD = False   ' PAD: the game's LCD is the rig's window, not a VPM DMD")
            continue
        if low.startswith("const cgamename"):
            out.append('Const cGameName = "%s"' % m["title"])
            rom = re.search(r'cgamename\s*=\s*"([^"]*)"', low)
            if rom:   # the backglass (B2S, DOF) knows the table by its ROM
                out.append('PadB2SName = "%s"' % rom.group(1))
            out.append("Dim bsTrough, bsVan, padVanUp, padVanComing, padVanFalling, padVanPost, padGiState, padDiscOn, "
                       "padLairHeld, padVanComeT, padVanFallT, padPizzaMag, padULGame, padLairArmT, padLow, padLowAt, padLowT")
            out.append("padVanUp = 0 : padVanComing = 0 : padVanFalling = 0 : padVanPost = False : "
                       "padGiState = -1 : padDiscOn = 0 : padLairHeld = False : "
                       "padVanComeT = 0 : padVanFallT = 0 : padULGame = 0 : padLairArmT = 0 : "
                       "padLow = 0 : padLowAt = 0 : padLowT = 0")
            continue
        if low.startswith("loadvpm "):
            out.append('LoadVPM "01000000","PADSPIKE2.vbs",3.10')
            continue
        if low == '.createevents "ttpizza"' and pizza_magnet_sol(m) is not None:
            ind = line[:len(line) - len(line.lstrip())]
            sol = pizza_magnet_sol(m)
            out += [
                ind + "' PAD: PizzaTrigger_Hit / _UnHit feed the disc and its magnet (PAD-1950)",
                ind + "Set padPizzaMag = New cvpmMagnet",
                ind + "padPizzaMag.InitMagnet PizzaTrigger, %d" % PIZZA_MAG_STRENGTH,
                ind + "padPizzaMag.GrabCenter = False   ' PadPizzaMagnet (%s) switches it" % m["solenoids"][str(sol)]["name"],
            ]
            rep.append("pizza disc: a magnet on PizzaTrigger follows solenoid %d (PIZZA MAGNET)" % sol)
            continue
        # ---- the left flipper coil moves the lower left flipper only: the upper
        # one has its own coil (up_flipper_subs, PAD-1952)
        if sub_low == "sollflipper" and up_flipper(m):
            f = up_flipper(m)
            new = re.sub(r"\s*:\s*%s\.RotateTo(?:End|Start)\b" % re.escape(f), "", line, flags=re.I)
            if new != line:
                out.append(new)
                if once("ulflip"):
                    rep.append("upper left flipper: %s follows solenoid 36 (UPPER LEFT FLIPPER), "
                               "not the left flipper's" % f)
                continue
        if low.startswith("vpmnudge.tiltswitch"):
            out.append("\tvpmNudge.TiltSwitch\t\t= %d   ' TILT PENDULUM" % m["cabinet"]["tilt"])
            continue

        # ---- solenoid callbacks: Data East's go (both blocks), ours come once
        if re.match(r"^solcallback\s*\(", low):
            if not in_sol_block:
                in_sol_block = True
                out.extend(gen_sol_callbacks(m))
            continue

        # ---- lamps: bigger arrays, a bounded ChangedLamps, regenerated inserts
        if low.startswith("dim ") and "(340)" in low:
            out.append(line.replace("(340)", "(%d)" % LAMP_ARRAY))
            continue
        if low.startswith("lampstate(chglamp(ii, 0) )"):
            ind = line[:len(line) - len(line.lstrip())]
            out.append(ind + "If chgLamp(ii, 0) <= %d Then" % LAMP_ARRAY)
            out.append(ind + "\t" + s)
            continue
        if low.startswith("fadinglevel(chglamp(ii, 0) )"):
            ind = line[:len(line) - len(line.lstrip())]
            out.append(ind + "\t" + s)
            out.append(ind + "End If")
            continue
        if re.match(r"^sub\s+updatelamps\b", low):
            out.append(line)
            in_update_lamps = True
            out.extend(gen_lamp_lines(m))
            continue
        if in_update_lamps:
            if low == "end sub":
                in_update_lamps = False
                cur_sub = None
                out.append(line)
                continue
            if re.match(r"^nfadelm?\s", low):
                continue                     # Data East's numbering: regenerated above
            out.append(line)                 # Flashc on the backbox lamps, LampFlasher()
            continue
        if sub_low == "lampflasher":
            if re.match(r"^if\s+lampstate", low):
                fbranch = "on"
            elif low == "else":
                fbranch = "off" if fbranch else None
            elif re.match(r"^end\s+if", low):
                fbranch = None
            mo = re.match(r"^([A-Za-z0-9_]+)\s*\.", s)
            if fbranch and mo and mo.group(1).lower() in fobj:
                name, lamp = fobj[mo.group(1).lower()]
                moved.setdefault(lamp, {"on": [], "off": []})[fbranch].append(s)
                continue
            if low == "end sub":
                out.extend(moved_flasher_lines(moved))
                for lamp in sorted(moved):
                    rep.append("LampFlasher: %s follow lamp %d" % (", ".join(sorted(
                        {re.match(r"[A-Za-z0-9_]+", x).group(0) for x in moved[lamp]["on"] + moved[lamp]["off"]})), lamp))
                cur_sub = None
            line = re.sub(r"LampState\s*\(\s*(\d+)\s*\)",
                          lambda mm: "LampState(%d)" % flash[int(mm.group(1))], line)
            out.append(line)
            continue

        # ---- balls: the machine's six in a stack; the table's own trough goes
        if re.match(r"^sub\s+creatballs\b", low):
            out.append("Sub CreatBalls()")
            out.append("\t' PAD: the machine's six balls live in bsTrough (table1_Init)")
            out.append("End Sub")
            cur_sub = "__drop__"
            continue
        if re.match(r"^sub\s+drain_hit\b", low):
            out.append("Sub Drain_Hit()")
            out.append("\tPlaySound \"drain\"")
            out.append("\tbsTrough.AddBall Me        ' TROUGH 1..6 held while the balls sit there")
            out.append("End Sub")
            cur_sub = "__drop__"
            continue
        if low == "creatballs" and sub_low == "table1_init":
            out.append(line)
            out += [
                "",
                "\t' PAD: the machine's trough: six balls on TROUGH 1..6 (+ JAM), out on the TROUGH coil",
                "\tSet bsTrough = New cvpmBallStack",
                "\tbsTrough.InitSw 0, %s" % ", ".join(str(x) for x in trough),
                "\tbsTrough.InitKick BallRelease, 70, 5",
                "\tbsTrough.InitExitSnd SoundFX(\"BallRelease\",DOFContactors), SoundFX(\"Solenoid\",DOFContactors)",
                "\tbsTrough.Balls = 6",
                "\t' PAD: the lock's lower section is padLow (PadLowRoll, PadLowTake), the upper",
                "\t' section padVanUp (PadVanIn, PadVanDrop)",
            ]
            continue
        if sub_low == "sw41_hit" and re.match(r"^controller\.switch\s*\(\s*41\s*\)", low):
            out.append("\tPadVanIn Me        ' the lock's upper section, until UPPER LOCK drops it")
            edges += 1
            continue

        # ---- the keys: the Action button (launch) on the lockbar key, the upper
        # flipper's own button on the left key (the machine's button closes both).
        # The plunger key stays the table's own plunger: it also pressed the
        # Action button, so the game fired its AUTO PLUNGER the moment the key
        # went down and a pulled plunger never launched a ball (PAD-1281)
        if re.match(r"^sub\s+table1_keydown\b", low):
            out.append(line)
            out += [
                "\t" + PLUNGER_MARK,
                "\tIf keycode = LockBarKey Then",
                "\t\tController.Switch(swLaunch) = 1",
                "\tEnd If",
                "\tIf keycode = LeftFlipperKey Then",
                "\t\tController.Switch(swULFlip) = 1",
            ] + ([
                "\t\tpadULGame = vpmFlips.SolState(2)   ' the game holds it up already",
                "\t\tvpmFlips.FlipUL True",
            ] if up_flipper(m) else []) + [
                "\tEnd If",
            ]
            continue
        if re.match(r"^sub\s+table1_keyup\b", low):
            out.append(line)
            out += [
                "\tIf keycode = LockBarKey Then",
                "\t\tController.Switch(swLaunch) = 0",
                "\tEnd If",
                "\tIf keycode = LeftFlipperKey Then",
                "\t\tController.Switch(swULFlip) = 0",
            ] + ([
                "\t\tvpmFlips.FlipUL False",
                "\t\tIf padULGame And vpmFlips.SolState(2) Then SolULFlipper True   ' still held by the game",
            ] if up_flipper(m) else []) + [
                "\tEnd If",
            ]
            continue

        # ---- the ball shadows and rolling sounds stop at tnob
        if sub_low == "ballshadowupdate_timer" and low == "for b = 0 to ubound(bot)":
            out.append(line.replace("UBound(BOT)", "PadMin(UBound(BOT), tnob - 1)"))
            continue
        if sub_low == "rollingtimer_timer" and low == "for b = 0 to ubound(bot)":
            out.append(line.replace("UBound(BOT)", "PadMin(UBound(BOT), tnob)"))
            continue

        # ---- the LAIR lane (the map's lair_lane): a ball rolling down it stops on
        # the lock's lower place, LOWER LOCK 1, as on the machine (PAD-1268)
        lair = (m.get("lair_lane") or {}).get("trigger", "")
        if lair and one_liner and sub_low == lair.lower() + "_hit":
            out.append("Sub %s:PadLairIn Me:End Sub   ' PAD: the LAIR lane" % msub.group(1))
            edges += 1
            cur_sub = None
            continue

        # ---- switch numbers: by the object whose sub sends them, else the rewrite
        obj = object_of(sub_low)
        if obj in by_obj:
            sid = by_obj[obj]

            def _obj(mm):
                nonlocal dropped
                if int(mm.group(2)) >= 1000:
                    return mm.group(0)
                if sid == 0:
                    dropped += 1
                return "%s%d%s" % (mm.group(1), (1000 + sid) if sid else 0, mm.group(3))
            line2 = sw_re.sub(_obj, line)
            if line2 != line:
                rep.append("%s: -> %s" % (cur_sub, (1000 + sid) if sid else "dropped"))
            line = line2
        else:
            def _rw(mm):
                nonlocal dropped
                n = int(mm.group(2))
                if n >= 1000 or n == 0:
                    return mm.group(0)
                sid = rewrite.get(n, 0)
                if sid == 0:
                    dropped += 1
                    return "%s%d%s" % (mm.group(1), 0, mm.group(3))
                return "%s%d%s" % (mm.group(1), 1000 + sid, mm.group(3))
            line2 = sw_re.sub(_rw, line)
            if line2 != line:
                rep.append("%s (by number): %s" % (cur_sub, line2.strip()[:70]))
            line = line2

        # ---- edges the Data East script never sent
        if sub_low in extra:
            sid = 1000 + extra[sub_low]
            assert not one_liner, cur_sub
            out.append(line)
            if msub:
                out.append("\tvpmTimer.PulseSw %d   ' PAD: %s" % (sid, {
                    "leftslingshot_slingshot": "LEFT SLINGSHOT", "rightslingshot_slingshot": "RIGHT SLINGSHOT",
                    "portalentre_hit": "LEFT RAMP ENTER OPTO", "trigger001_hit": "VAN ENTER OPTO"}.get(sub_low, "")))
                edges += 1
            if low == "end sub":
                cur_sub = None
            continue

        out.append(line)
        if one_liner or low == "end sub":
            cur_sub = None

    text = "\n".join(out)
    text += "\n".join(pad_subs(m))
    g = m.get("glider")
    if g and "deck" in g:
        text += "\n" + "\n".join(glider_subs(g))
        rep.append("glider: steered by the servo (lamp %d), deck reports opto %d"
                   % (g["servo"], g["opto"]))
    if m.get("van_door"):
        text += "\n".join(van_door_subs(m))
        rep.append("van: in a game, VAN DOOR lets one plunged ball into the van within %d ms (%s)"
                   % (m["van_door"]["open_ms"], m["van_door"]["trigger"]))
    if g:
        text += "\n" + "\n".join(glider_feed_subs(g))
        rep.append("glider: the van lets its ball out onto it (%s)"
                   % ("by %s" % g["feed"]["kicker"] if "deck" in g else "out of sight, opto %d" % g["opto"]))
    text, how = exit_sub(text)
    rep.append("on close: %s" % how)
    rep.append("switch edges dropped (no Stern switch): %d; edges added: %d" % (dropped, edges))
    return text, rep


def retrofit_light(src, name, v):
    """One retrofit Light: `src` cloned to `at`, then given the map's own
    `fields` for it (VPX tag -> value, a float as <f, an int as <i: the
    shadow maps' convention, vpxshadow.retrofit_items). PAD-1483: the turtle
    faces on the plaque over the shooter lane are bulbs whose glow (BHHI)
    sits just over their face, in that turtle's colour (COLR)."""
    item = vpxfile.clone_item(src, name, *v["at"])
    has = {tag for tag, _, _ in vpxfile.biff_records(item, 4)}   # a stand-in light may lack some
    fields = {tag: struct.pack("<f" if isinstance(x, float) else "<i", x)
              for tag, x in (v.get("fields") or {}).items() if tag in has}
    return vpxfile.set_fields(item, fields) if fields else item


def clip_mesh(verts, idx, box):
    """The part of a primitive's mesh whose picture lies inside `box` (u0, v0,
    u1, v1): each triangle clipped to the box in UV space, every attribute of
    a cut point (place, normal, UV) taken along its edge. `verts` are VPX's
    8-float vertices (x, y, z, nx, ny, nz, u, v). Returns (verts, idx)."""
    u0, v0, u1, v1 = box
    planes = [(6, u0, 1), (6, u1, -1), (7, v0, 1), (7, v1, -1)]
    out_v, out_i = [], []
    for k in range(0, len(idx) - 2, 3):
        poly = [verts[i] for i in idx[k:k + 3]]
        for axis, edge, sign in planes:
            cut = []
            for a, b in zip(poly, poly[1:] + poly[:1]):
                da, db = sign * (a[axis] - edge), sign * (b[axis] - edge)
                if da >= 0:
                    cut.append(a)
                if (da >= 0) != (db >= 0):
                    t = da / (da - db)
                    cut.append(tuple(p + t * (q - p) for p, q in zip(a, b)))
            poly = cut
            if len(poly) < 3:
                break
        if len(poly) < 3:
            continue
        base = len(out_v)
        out_v += poly
        for j in range(1, len(poly) - 1):     # a fan keeps the triangle's winding
            out_i += [base, base + j, base + j + 1]
    return out_v, out_i


def lit_overlay(src, name, v):
    """PAD-1914: a lit copy of part of a sign. `src` is the sign primitive
    (the TMNT ramp signs, Primitive001 / Primitive011: one flat picture, the
    sign's outline cut out by its transparency); the copy keeps only the part
    of the picture in `v["uv"]` (the sign's TRAINING half, say), sits `lift`
    over its face, draws additively and unlit, is not static, and starts hidden: the lamp sub shows it while its LED is lit (PadLitOverlay), so that half of the sign
    glows the way the machine's LED lights it from behind."""
    import zlib
    rec = {}
    for tag, payload, _ in vpxfile.item_records(src, 4):
        rec.setdefault(tag, payload)
    nv = struct.unpack("<i", rec["M3VN"])[0]
    ni = struct.unpack("<i", rec["M3FN"])[0]
    vb = zlib.decompress(rec["M3CX"])
    ib = zlib.decompress(rec["M3CI"])
    verts = [struct.unpack_from("<8f", vb, k * 32) for k in range(nv)]
    idx = struct.unpack("<%d%s" % (ni, "H" if len(ib) == 2 * ni else "I"), ib)
    cv, ci = clip_mesh(verts, idx, v["uv"])
    if not ci:
        raise ValueError("%s: nothing of the picture lies in %s" % (name, v["uv"]))
    lift = float(v.get("lift", 0.05))
    vb = b"".join(struct.pack("<8f", x + lift * nx, y + lift * ny, z + lift * nz, nx, ny, nz, tu, tv)
                  for x, y, z, nx, ny, nz, tu, tv in cv)
    ib = struct.pack("<%d%s" % (len(ci), "H" if len(cv) < 65536 else "I"), *ci)
    cx, cj = zlib.compress(vb), zlib.compress(ib)
    fields = {"M3VN": struct.pack("<i", len(cv)), "M3CY": struct.pack("<i", len(cx)), "M3CX": cx,
              "M3FN": struct.pack("<i", len(ci)), "M3CJ": struct.pack("<i", len(cj)), "M3CI": cj,
              "TVIS": struct.pack("<i", 0),      # hidden until its LED lights
              "ISTO": struct.pack("<i", 0),      # not a toy (ISTO is VPX's Toy flag)
              "CLDR": struct.pack("<i", 0), "HTEV": struct.pack("<i", 0),   # never in the ball's way
              "ADDB": struct.pack("<i", 1)}      # adds its light to the sign under it
    # as bright as its picture, whatever the GI: a table VPX 10.8 saved keeps
    # this as the float DILT, an older one as DILI (10.8 still reads DILI,
    # clamped to 1)
    fields["DILT" if "DILT" in rec else "DILI"] = struct.pack("<f", 1.0)
    # not static (STRE): VPX draws a static primitive once, up front, without
    # its transparency, so one the script shows later never appears. The
    # original TMNT signs are static; v1.720.2's panels copied that and stayed
    # dark in play (Mike)
    if "STRE" in rec:
        fields["STRE"] = struct.pack("<i", 0)
    if "COLR" in v:
        fields["COLR"] = struct.pack("<i", int(v["COLR"]))
    pos = rec.get("VPOS")
    x, y = struct.unpack_from("<ff", pos, 0) if pos else (0.0, 0.0)
    return vpxfile.set_fields(vpxfile.clone_item(src, name, x, y), fields)


def retrofit_items(table, m, rep=None):
    """New GameItem streams: lights cloned from the map's `clone` light, the
    test timer cloned from its `clone` timer, and the lit overlays cut from
    the sign primitives they light (`lit_overlays`)."""
    by_name = {}
    for data in table.items:
        kind, name, pos = table.item_info(data)
        by_name[name.lower()] = (kind, data)
    items = []
    for name, v in (m.get("lit_overlays") or {}).items():
        if name.startswith("_"):
            continue
        if v["clone"].lower() not in by_name:     # another cut of the table, without that sign
            if rep is not None:
                rep.append("%s left out: the table has no %s to light" % (name, v["clone"]))
            continue
        kind, src = by_name[v["clone"].lower()]
        assert kind == "Primitive", v["clone"]
        items.append(lit_overlay(src, name, v))
    rl = m["retrofit_lights"]
    for name, v in rl["lights"].items():
        clone = v.get("clone", rl["clone"])
        if clone.lower() not in by_name:    # another cut of the table: the map's own template
            clone = rl["clone"]
        kind, src = by_name[clone.lower()]
        assert kind == "Light", clone
        items.append(retrofit_light(src, name, v))
    for name, v in m.get("retrofit_triggers", {}).items():
        if name.startswith("_"):
            continue
        kind, src = by_name[v["clone"].lower()]
        assert kind == "Trigger", v["clone"]
        item = vpxfile.clone_item(src, name, *v["at"])
        if "surface" in v:   # on a ramp (PAD-2094: RAMP RIGHT EXIT on the right ramp's top run)
            surf = v["surface"].encode("ascii")
            item = vpxfile.set_fields(item, {"SURF": struct.pack("<i", len(surf)) + surf})
        items.append(item)
    post = (m.get("lair_lane") or {}).get("post")
    if post:   # the LAIR lane's LOWER LOCK post: a hidden kicker, off until a ball comes down
        kind, src = by_name[post["clone"].lower()]
        assert kind == "Kicker", post["clone"]
        items.append(vpxfile.set_fields(vpxfile.clone_item(src, post["name"], *post["at"]),
                                        {"EBLD": struct.pack("<i", 0), "TMON": struct.pack("<i", 0)}))
    exit_ = m.get("van_exit")
    if exit_:   # where the lock lets its balls out: a hidden kicker that never catches one
        kind, src = by_name[exit_["clone"].lower()]
        assert kind == "Kicker", exit_["clone"]
        items.append(vpxfile.set_fields(vpxfile.clone_item(src, exit_["name"], *exit_["at"]),
                                        {"EBLD": struct.pack("<i", 0), "TMON": struct.pack("<i", 0)}))
    for name, v in m.get("retrofit_timers", {}).items():
        if name.startswith("_"):
            continue
        kind, src = by_name[v["clone"].lower()]
        assert kind == "Timer", v["clone"]
        item = vpxfile.clone_item(src, name, 0, 0)
        items.append(vpxfile.set_fields(item, {"TMON": struct.pack("<i", 1),
                                               "TMIN": struct.pack("<i", int(v["interval_ms"]))}))
    return items


def main(argv):
    mpath = MAP
    if "--map" in argv:
        i = argv.index("--map")
        mpath = argv[i + 1]
        argv = argv[:i] + argv[i + 2:]
    if len(argv) != 3:
        print(__doc__)
        return 2
    src, outdir = argv[1], argv[2]
    os.makedirs(outdir, exist_ok=True)
    m = json.load(open(mpath, encoding="utf-8"))
    table = vpxfile.VpxTable(src)
    if not table.verify():
        print("refusing: %s does not verify against its own MAC" % src)
        return 1
    script = table.script()
    if not all(d in script or d in os.path.basename(src) for d in m["detect"]):
        print("refusing: %s is not the table %s is for (detect %s)"
              % (src, os.path.basename(mpath), m["detect"]))
        return 1
    script, rep = patch_script(script, m)
    script, streams = vpxsounds.quiet(script, table.ole, rep)   # PAD-858
    items = retrofit_items(table, m, rep)
    table.ole.close()
    out_name = m.get("output") or os.path.splitext(os.path.basename(src))[0] + " (PAD).vpx"
    dst = os.path.join(outdir, out_name)
    mac = vpxfile.write_patched(src, dst, script=script, new_items=items, streams=streams)
    shutil.copyfile(os.path.join(HERE, "PADSPIKE2.vbs"), os.path.join(outdir, "PADSPIKE2.vbs"))
    open(os.path.join(outdir, out_name[:-4] + ".script.vbs"), "w", encoding="utf-8",
         newline="").write(script)
    ok = vpxfile.VpxTable(dst).verify()
    print("wrote %s\n  MAC %s  verify %s\n  +%d items (%d lights, %d timers)"
          % (dst, mac.hex(), "OK" if ok else "MISMATCH", len(items),
             len(m["retrofit_lights"]["lights"]),
             len([k for k in m.get("retrofit_timers", {}) if not k.startswith("_")])))
    for r in rep:
        print("  " + r)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
