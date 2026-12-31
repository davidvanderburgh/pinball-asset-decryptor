"""PAD-2078 rig proof: the Split Flipper Battle (KAIJU BATTLE) on Godzilla, start to GAME OVER.

python scripts/proof_pad2078_rig.py <out> --slot N [--title godzilla_le|godzilla_pro|godzilla_pro_115] [--art] [--size %] [--fsize side.index=%,...]

A project of the card with the battle ticked goes through Try it on rig slot N (taken for PAD-2078 first). In attract
the start menu's MODE CHALLENGE is walked to KAIJU BATTLE and Start picks it. Player 1 picks the second Godzilla
(KINGOJI, freeze), player 2 the third rival (RODAN, freeze), then a place. In round 1 the right ramp (81, player 1's
side) is made five times to fill player 1's bar and Action fires the freeze on player 2's flipper; then the left ramp
(73, player 2's side) five times and Action freezes player 1's. The board's coil rules are read before, during and
after each freeze (pad2078_rules.py). Between rounds the ball is drained; the combo phase is played from the logged
sequences (player 1 right, player 2 one wrong button); the ending runs to GAME OVER.
Saved in <out>: result.json, mode.log, frames.
"""
import json
import os
import re
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import proof_pad1668_rig as P  # noqa: E402

#: PAD-2222 (DoomWalrus666: two players logged in went back to fighter select after the victory; the stock map showed
#: in the victory; the third game's start menu froze): --pad2222 plays three battle games in one boot - the first with
#: two players (a second Start straight after the pick), shot every second from the victory to attract
#: PR #104 (PAD-2308): where the start menu map has the tournament. --pr104 placed (in a folder), timed (there, with
#: two lengths), off (timed, the operator's BATTLE TOURNAMENT row Off), unused (left in Not used: the battle's step)
PR104 = sys.argv[sys.argv.index("--pr104") + 1] if "--pr104" in sys.argv else ""
#: PR #107 (PAD-2393): the battle and its tournament are two entries in a SPLIT FLIPPER folder with SWAP TEXT on, as the
#: Start menu tab lays them out. --pr107 tournament|normal: which entry Start is pressed on. With --play the fight is
#: played to its end, a ball drained every few hits
PR107 = sys.argv[sys.argv.index("--pr107") + 1] if "--pr107" in sys.argv else ""
PAD2222 = "--pad2222" in sys.argv
#: PAD-2791: how many rounds the battle and its tournament play
N_ROUNDS = int(sys.argv[sys.argv.index("--nrounds") + 1]) if "--nrounds" in sys.argv else 3
#: PAD-2257: helper messages that name the color ({COLOR}), player 2's a long one, a typed word on some fighters and one
#: simplified color. With --r20 --rows simple=1 every round's fighter has its own word; with --r20normal the simplified
#: words show
PAD2257 = "--pad2257" in sys.argv
TICKET = os.environ["PAD_PROOF_WHO"] if os.environ.get("PAD_PROOF_WHO") else "PAD-2393" if PR107 else "PAD-2308" if PR104 else "PAD-2222" if PAD2222 else "PAD-2257" if PAD2257 else "PAD-2078"
P.RIG_HELPER = P.RIG_HELPER.replace("PAD-1668", TICKET).replace(
    '    modelog) cat',
    '    both)    python3 swpoke.py 59 "$2" & python3 swpoke.py 60 "$2"; wait ;;\n'
    '    startleft) python3 swpoke.py 36 "$2" & python3 swpoke.py 60 "$2"; wait ;;\n'
    '    rules)   python3 %(scripts)s/pad2078_rules.py "$ROOT/dump/padled" ;;\n'
    '    leds)    python3 %(scripts)s/pad2078_leds.py "$ROOT/dump/padled" ;;\n'
    '    players) python3 %(scripts)s/pad2222_players.py %(slot)s "$2" $3 ;;\n'
    '    where)   python3 -c "import plunge as p; m=p._open(); g=p._mrg(m); print(\'trough\', p._model().count(g), \'lane\', g[p.SHOOTER])" ;;\n'
    '    modelog) bash riglock.sh use %(slot)s ' + TICKET + ' battle proof >/dev/null 2>&1; cat')
REPO, say = P.REPO, P.say
TITLE = sys.argv[sys.argv.index("--title") + 1] if "--title" in sys.argv else "godzilla_le"
CARDS = {"godzilla_le": ("godzilla_le-1_17_0_spike2.Release.8G.sdcard.raw", "1.17", "Godzilla LE 1.17"),
         "godzilla_pro": ("godzilla_pro-1_17_0_spike2.Release.8G.sdcard.raw", "1.17", "Godzilla Pro 1.17"),
         "godzilla_pro_115": ("godzilla_pro-1_15_0_spike2.Release.8G.sdcard.raw", "1.15", "Godzilla Pro 1.15")}
CARD, VER, LABEL = CARDS[TITLE]
CARD = os.path.join(os.environ.get("PAD_PROOF_CARDS", r"D:\Pinball\images\Stern\spike2"), CARD)
LEFT, RIGHT, ACTION, START = 60, 59, 34, 36
LEFT_RAMP, RIGHT_RAMP = 73, 81
SCOOP = 53                     # the right scoop: where the game's own battles start (and its city select opens)


NAME = "SPLIT FLIPPER KAIJU BATTLE"
R6 = "--round6" in sys.argv or "--idle-quit" in sys.argv     # round 6: bonus shots, combo pauses, the new end, auto quit
SWAP = "--swap" in sys.argv     # round 9: the right ramp changes hands, 10 s each in round 1, 15 s in round 2 (P2 first)
#: round 12 (PAD-2078 reopened): six fighters a side (the select grid fits them), a hurt picture on player 2's, the
#: pop bumper player 1's shot, the flippers dead through the combos, the victory screen skipped by Action
R12 = "--r12" in sys.argv
#: round 13: player 1's special is one still picture held 4 s and shaking (DoomWalrus666: "adjust how long the special
#: attack image is held ... vibrated")
R13 = "--r13" in sys.argv
# round 14: long bios wrap on the select screen, a 4x group (player 1's four shots all 4x in round 1), a swap shot on
# the VS screen's playfield diagram, an 8 s round card; the WINS line outlined white
#: round 15: a 15 s victory screen, a font per part, and the round 1 bonus shots on chase, color and white, strobe
#: round 16: black outlines, player 1's fighter's own special move and victory sounds, the VS screen and the round card
#: skipped by both flippers; player 1's special fires on hit 2 (power 50) and knocks player 2 out on hit 4 (health 40)
#: round 19: the tournament has its own fight numbers (health 60, round 1 25 s, no combo) against the normal battle's
#: (health 100, 35 s rounds, combo on); --r19 plays the tournament, --r19normal the normal battle from the same folder
R19N = "--r19normal" in sys.argv
R19 = "--r19" in sys.argv or R19N
#: round 20: simplified colors, helper text, the tournament as a version of the battle's entry. --r20 plays the
#: tournament, --r20normal the normal battle (Start alone, a freeze), --r20off with the three rows Off;
#: --map: a start menu map of the author's own, the battle first on it, kept before round 20 (a BATTLE TOURNAMENT too)
R20N = "--r20normal" in sys.argv
R20OFF = "--r20off" in sys.argv
R20 = "--r20" in sys.argv or R20N or R20OFF or bool(PR104) or bool(PR107)
R18 = "--r18" in sys.argv or R19 or R20         # round 18: the tournament in a folder, allies, Mind Control
R17 = "--r17" in sys.argv or PAD2222               # round 17: pick sounds too, the burning building's frames close together
#: round 17: the hits land on the real right ramp (PAD-2078: 1.17's own game hands the battle its shots)
R16 = "--r16" in sys.argv or "--r16many" in sys.argv or R17
R16MANY = "--r16many" in sys.argv or R17
R15 = "--r15" in sys.argv or R16
R14 = "--r14" in sys.argv or "--r14ko" in sys.argv or R15
R14KO = "--r14ko" in sys.argv or R15   # round 14: a knock out in round 1, its one ball drained during the victory screen
POP_BUMPER = 49                # Godzilla's pop bumper switch (shot 0x40 on the LE)
IDLEQ = int(sys.argv[sys.argv.index("--idle-quit") + 1]) if "--idle-quit" in sys.argv else 0
#: PAD-2169: --rows menu=1,rounds=1,combo=1,power=1 - the battle's operator rows start at these values (1-based, as the
#: Service menu tab keeps them: 1 = Off on an Off / On row, BATTLE ROUNDS 1 = one round); mode.log must say the battle
#: read them, and with menu=1 the start menu must not offer the battle
#: PAD-2200 (DoomWalrus666: a battle reset with Start + left flipper, then the next battle's victory screen froze and
#: went back to fighter select): --reset-first picks the battle, resets it on the select screen, then plays the next
#: one (with --r14ko, a knock out) to the game's end; no second pick may come in that game
RESET_FIRST = "--reset-first" in sys.argv
#: PAD-2200: Start pressed once in round 1 (it used to add player 2, whose turn began the battle again)
START_IN_ROUND = "--start-in-round" in sys.argv
LOADING = "--loading" in sys.argv or PAD2222     # PAD-2200: a loading picture (3 s at least), shot after the pick
ROWV = ({"battle_" + k: int(v) for k, v in (x.split("=") for x in sys.argv[sys.argv.index("--rows") + 1].split(","))}
        if "--rows" in sys.argv else {"battle_tourney": 1} if PR104 == "off" else {})


def make_art(folder, tag="p1", skin=((40, 160, 60), (30, 120, 50), (25, 100, 40), (20, 90, 35))):
    """Animations of player 1's fighters' own (round 2 of the ticket): a figure that sways (standing), lunges
    (hit) and glows (special), as GIFs - so the proof shows a fighter's own frames beside player 2's portraits."""
    from PIL import Image, ImageDraw
    out = {}
    for state, n in (("idle", 12), ("hit", 10), ("special", 18)):
        frames = []
        for k in range(n):
            im = Image.new("RGBA", (260, 380), (0, 0, 0, 0))
            d = ImageDraw.Draw(im)
            sway = (k % 6 - 3) * 3 if state == "idle" else 0
            reach = int(90 * (1 - abs(k - n / 2) / (n / 2))) if state == "hit" else 0
            if state == "special":
                r = 40 + k * 7
                d.ellipse([130 - r, 190 - r, 130 + r, 190 + r], fill=(80, 255, 140, max(0, 160 - k * 8)))
            d.ellipse([90 + sway, 20, 170 + sway, 100], fill=skin[0] + (255,))           # head
            d.rectangle([80 + sway, 95, 180 + sway, 290], fill=skin[1] + (255,))         # body
            d.rectangle([170 + sway, 140, 200 + sway + reach, 170], fill=skin[1] + (255,))  # arm
            d.rectangle([90, 285, 125, 378], fill=skin[2] + (255,))
            d.rectangle([140, 285, 175, 378], fill=skin[2] + (255,))
            d.polygon([(80 + sway, 120), (40 + sway, 330), (80 + sway, 290)], fill=skin[3] + (255,))  # tail
            frames.append(im)
        path = os.path.join(folder, "%s_%s.gif" % (tag, state))
        frames[0].save(path, save_all=True, append_images=frames[1:], duration=70, loop=0, disposal=2)
        out[state] = path
    return out


def make_intros(folder, secs=6):
    """Two intro videos (6 s, or longer for the skip proof) with sound: player 1's colour bars with a 440 Hz tone, player 2's SMPTE bars with 660 Hz."""
    import subprocess
    from pinball_decryptor.plugins.stern import film_cut
    ff = film_cut._ffmpeg(None)
    out = {}
    for side, (src, hz) in enumerate((("testsrc", 440), ("smptebars", 660))):
        path = os.path.join(folder, "intro_p%d.mp4" % (side + 1))
        subprocess.run([ff, "-v", "error", "-y", "-f", "lavfi", "-i", "%s=size=640x360:rate=30:duration=%d" % (src, secs),
                        "-f", "lavfi", "-i", "sine=frequency=%d:duration=%d" % (hz, secs), "-pix_fmt", "yuv420p",
                        "-shortest", path], check=True, capture_output=True)
        out[side] = path
    return out


def tone_wav(path, hz, secs=3.0, rate=22050):
    """a plain tone: the battle's music for the proof"""
    import math
    import struct
    import wave
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(b"".join(struct.pack("<h", int(6000 * math.sin(2 * math.pi * hz * i / rate)))
                               for i in range(int(secs * rate))))


def main():
    out = os.path.abspath(sys.argv[1])
    slot = sys.argv[sys.argv.index("--slot") + 1] if "--slot" in sys.argv else ""
    if slot not in ("1", "2", "3", "4", "5"):
        print("refused: --slot must be a rig slot of 1 to 5 taken for PAD-2078, not %r" % slot)
        return 2
    os.makedirs(out, exist_ok=True)
    sys.path.insert(0, REPO)
    P.RIG_HELPER = P.RIG_HELPER.replace("%(scripts)s", P.win_to_wsl(HERE))
    result = {"card": LABEL}
    rig = P.Rig(slot, out)
    scratch = P.rig_scratch.make("pad2078rig-")
    project = os.path.join(scratch, "%s Extract" % LABEL)
    os.makedirs(os.path.join(project, "modes"))
    P.PROJ.make(project, "Right scoop", media=False)    # Try it wants a mode to try
    with open(os.path.join(project, ".extract_source.json"), "w", encoding="utf-8") as f:
        json.dump({"input_path": CARD, "input_name": os.path.basename(CARD), "card_version": VER}, f)
    from pinball_decryptor.plugins.stern import battle_build as BB, split_battle as SB
    SB.set_on(project, True)
    if "--art" in sys.argv:                                 # player 1's fighters get animations of their own
        art = make_art(scratch)
        from pinball_decryptor.plugins.stern import mode_project as _MP  # noqa: F401
        d = SB.load(project, *BB.game_and_port(project))
        arts = (art, make_art(scratch, "p2", ((200, 60, 50), (160, 40, 40), (130, 30, 30), (110, 25, 25))))
        for side in (0, 1):
            for i in range(len(d["fighters"][side])):
                for st, path in arts[side].items():
                    d["fighters"][side][i]["sprite"][st] = SB.store_file(project, path, "p%d_%d_%s" % (side + 1, i, st))
                d["fighters"][side][i]["sprite"]["flip"] = side == 1
        d["combo"]["seconds"] = 6                           # the author's own: the rig's presses are slow
        SB.save(project, d)
    if "--size" in sys.argv:                                # round 10: the fighters' size on the fight screen, %
        d = SB.load(project, *BB.game_and_port(project))
        d["size"] = int(sys.argv[sys.argv.index("--size") + 1])
        SB.save(project, d)
    if "--fsize" in sys.argv:                               # round 11: fighters' own sizes, "side.index=%,..."
        d = SB.load(project, *BB.game_and_port(project))
        for item in sys.argv[sys.argv.index("--fsize") + 1].split(","):
            at, pct = item.split("=")
            side, i = (int(x) for x in at.split("."))
            d["fighters"][side][i]["size"] = int(pct)
        SB.save(project, d)
    if R12:
        from PIL import Image, ImageDraw
        d = SB.load(project, *BB.game_and_port(project))
        names = ["MOTHRA", "GIGAN", "ANGUIRUS", "BARAGON", "MANDA", "KUMONGA", "VARAN", "BIOLLANTE"]
        for side in (0, 1):
            del d["fighters"][side][6:]                       # DoomWalrus666 plays six a side
            while len(d["fighters"][side]) < 6:
                f = json.loads(json.dumps(d["fighters"][side][-1]))
                f["name"] = names.pop(0)
                d["fighters"][side].append(f)
        hurt = os.path.join(scratch, "hurt.png")
        im = Image.new("RGBA", (300, 380), (0, 0, 0, 0))
        dr = ImageDraw.Draw(im)
        dr.ellipse((40, 20, 260, 370), fill=(255, 0, 255, 255))
        dr.line((60, 60, 240, 330), fill=(255, 255, 0, 255), width=24)
        dr.line((240, 60, 60, 330), fill=(255, 255, 0, 255), width=24)
        im.save(hurt)
        for i in range(len(d["fighters"][1])):
            d["fighters"][1][i]["sprite"]["hurt"] = SB.store_file(project, hurt, "p2_%d_hurt" % i)
        d = SB.move_shot(d, "Pop bumper", 0) or d
        d["idle"] = 0                                       # the proof hits shots, never a flipper: no auto quit
        SB.save(project, d)
        d = SB.load(project, *BB.game_and_port(project))
        result["r12_cfg"] = {"fighters": [len(x) for x in d["fighters"]], "p1_shots": d["sides"][0]["shots"],
                             "hurt": d["fighters"][1][2]["sprite"].get("hurt")}
        say("round 12 cfg:", result["r12_cfg"])
        BB.refresh(project, log=say)
    if R14:
        d = SB.load(project, *BB.game_and_port(project))
        bio = ("A three-headed golden dragon from space, pure evil incarnate, who levels whole cities with gravity "
               "beams and leaves nothing but ash and ruin behind it")
        for side in (0, 1):
            for f in d["fighters"][side]:
                f["bio"] = bio
        keep = list(d["sides"][0]["shots"])
        for n in keep[4:]:
            d = SB.move_shot(d, n, -1)                      # player 1 keeps four shots: all of them 4x in round 1
        if "Right ramp" not in d["sides"][0]["shots"]:
            d = SB.move_shot(d, "Right ramp", 0) or d
        d["rounds"][0].update(bonus=0, bonus3=0, bonus4=4, bonus4_look="fade", bonus4_move="stay")
        d["rounds"][1].update(swap=["Left ramp"], swap_every=15, swap_first=1)
        d["card"] = 8
        d["health"] = 60 if R14KO else 1000                 # 4x hits: nobody knocked out before the ending (r14ko: 3 hits)
        d["idle"] = 0
        SB.save(project, d)
        d = SB.load(project, *BB.game_and_port(project))
        result["r14_cfg"] = {"p1": d["sides"][0]["shots"], "p2": d["sides"][1]["shots"], "card": d["card"],
                             "r1": {k: v for k, v in d["rounds"][0].items() if k.startswith("bonus")},
                             "swap2": d["rounds"][1]["swap"]}
        say("round 14 cfg:", result["r14_cfg"])
        if R15:
            d["rounds"][0].update(bonus=1, bonus_look="chase", bonus_move="stay", bonus3=1, bonus3_look="white",
                                  bonus3_move="stay", bonus4=2, bonus4_look="strobe", bonus4_move="stay")
            d["victory"] = 15
            d["fonts"] = {"title": "stencil", "name": "impact", "text": "georgia"}
            d["health"] = 30
            SB.save(project, d)
            d = SB.load(project, *BB.game_and_port(project))
            result["r15_cfg"] = {"victory": d["victory"], "fonts": d["fonts"], "health": d["health"],
                                 "r1": {k: v for k, v in d["rounds"][0].items() if k.startswith("bonus")}}
            say("round 15 cfg:", result["r15_cfg"])
            if R16:
                tone_wav(os.path.join(scratch, "roar.wav"), 330, 1.5)
                tone_wav(os.path.join(scratch, "cheer.wav"), 880, 2.0)
                d["outline"], d["health"], d["power"] = "black", 40, 50  # 2x ramp: 10 a hit, out on hit 4
                if R16MANY:                                  # every fighter its own two sounds: more than the carriers
                    import copy
                    for k in range(2):
                        side = d["fighters"][k]
                        while len(side) < SB.MAX_FIGHTERS:
                            side.append(copy.deepcopy(side[len(side) % max(1, len(side))]))
                        for i, f in enumerate(side):
                            for key, hz, base in (("sound_special", 200, 0), ("sound_win", 700, 1))[:2] + (
                                    (("sound_pick", 1200, 2),) if R17 else ()):
                                # the first fighters (the ones picked) the shortest, so they choose last and share
                                w = os.path.join(scratch, "f%d_%d_%s.wav" % (k, i, key))
                                tone_wav(w, hz + 10 * (20 * k + i), (0.5 if i == 0 else 1.0 + 0.05 * i) + 0.01 * k)
                                f[key] = SB.store_file(project, w, "fighters_%d_%d_%s" % (k, i, key))
                else:
                    for i in range(len(d["fighters"][0])):
                        d["fighters"][0][i]["sound_special"] = SB.store_file(project, os.path.join(scratch, "roar.wav"),
                                                                             "fighters_0_%d_sound_special" % i)
                        d["fighters"][0][i]["sound_win"] = SB.store_file(project, os.path.join(scratch, "cheer.wav"),
                                                                         "fighters_0_%d_sound_win" % i)
                SB.save(project, d)
                d = SB.load(project, *BB.game_and_port(project))
                result["r16_cfg"] = {"outline": d["outline"], "health": d["health"], "power": d["power"],
                                     "p1_sounds": [(f["sound_special"], f["sound_win"]) for f in d["fighters"][0]][:2]}
                say("round 16 cfg:", result["r16_cfg"])
            BB.refresh(project, log=say)
    if R13:
        from PIL import Image, ImageDraw
        d = SB.load(project, *BB.game_and_port(project))
        still = os.path.join(scratch, "special.png")
        im = Image.new("RGBA", (300, 380), (0, 0, 0, 0))
        dr = ImageDraw.Draw(im)
        dr.rectangle((30, 20, 270, 370), fill=(0, 255, 255, 255))
        dr.line((50, 40, 250, 350), fill=(0, 0, 0, 255), width=20)
        im.save(still)
        for i in range(len(d["fighters"][0])):
            sp = d["fighters"][0][i]["sprite"]
            sp["special"] = SB.store_file(project, still, "p1_%d_special" % i)
            sp["hold"], sp["shake"] = 4, True
        d["idle"] = 0                                       # the proof hits ramps, never a flipper: no auto quit
        SB.save(project, d)
        result["r13_cfg"] = SB.load(project, *BB.game_and_port(project))["fighters"][0][0]["sprite"]
        say("round 13 cfg:", result["r13_cfg"])
        BB.refresh(project, log=say)
    if LOADING:                                             # PAD-2200: the owner's loading picture
        from PIL import Image, ImageDraw
        lp = os.path.join(scratch, "loading.png")
        im = Image.new("RGB", (1920, 1080), (20, 30, 90))
        dr = ImageDraw.Draw(im)
        for k in range(0, 1920, 120):
            dr.rectangle((k, 0, k + 59, 1080), fill=(30, 60, 150))
        dr.rectangle((560, 420, 1360, 660), fill=(250, 200, 30))
        dr.text((600, 500), "GODZILLA: KAIJU BATTLE SPLIT FLIPPER - LOADING", fill=(0, 0, 0))
        im.save(lp)
        d = SB.load(project, *BB.game_and_port(project))
        d["loading"] = SB.store_file(project, lp, "loading")
        d["loading_secs"] = 3
        SB.save(project, d)
        result["loading_cfg"] = [SB.load(project, *BB.game_and_port(project)).get(k) for k in ("loading", "loading_secs")]
    if "--intros" in sys.argv:                              # round 3: every fighter gets an intro video
        vids = make_intros(scratch, 20 if "--skip-intros" in sys.argv else 6)
        d = SB.load(project, *BB.game_and_port(project))
        for side in (0, 1):
            for i in range(len(d["fighters"][side])):
                d["fighters"][side][i]["intro"] = SB.store_file(project, vids[side], "fighters_%d_%d_intro" % (side, i))
        SB.save(project, d)
    if R6:                                                  # round 6's settings, the author's own
        d = SB.load(project, *BB.game_and_port(project))
        p1 = list(d["sides"][0]["shots"])                   # player 1: 4 shots, the right ramp one - all bonus in round 1
        keep4 = ["Right ramp"]                               # round 7: player 1's one shot, so always its 3x shot
        for n in p1:
            if n not in keep4:
                d = SB.move_shot(d, n, -1)
        # round 7: 2x and 3x lit at once, each its own look and movement (round 3 is DoomWalrus666's example)
        d["rounds"][0].update(bonus=1, bonus_look="blink", bonus_move="stay", bonus3=4, bonus3_look="fade",
                              bonus3_move="stay")              # all four lit 3x: the 3x come first, no 2x left
        d["rounds"][1].update(bonus=1, bonus_look="fade", bonus_move="time", bonus_every=4,
                              bonus3=1, bonus3_look="blink", bonus3_move="hit")
        d["rounds"][2].update(count=3, bonus=2, bonus_look="fade", bonus_move="time", bonus_every=4,
                              bonus3=1, bonus3_look="blink", bonus3_move="hit")
        d["combo"].update(intro=12, pause=10, seconds=6)     # long enough for the rig's frames to land in them
        for key, hz in (("select", 330), ("intro", 440), ("intro@6", 550)):    # round 7: select music, mode 6
            wav = os.path.join(scratch, "m_%s.wav" % key.replace("@", "_"))
            tone_wav(wav, hz)
            d["music"][key] = SB.store_file(project, wav, "music_" + key.replace("@", "_m"))
        d["health"] = 400                                   # round 7: nobody knocked out before round 3's 3x hit
        d["idle"] = IDLEQ                                   # 0: the proof hits ramps for whole rounds, no flipper
        SB.save(project, d)
        result["round6_cfg"] = {"rounds": SB.load(project, *BB.game_and_port(project))["rounds"], "idle": IDLEQ}
    if SWAP:                                                # round 9's settings, the author's own
        d = SB.load(project, *BB.game_and_port(project))
        d["rounds"][0].update(seconds=40, swap=["Right ramp"], swap_every=10, swap_first=1)
        d["rounds"][1].update(seconds=45, add_balls=0, swap=["Right ramp"], swap_every=15, swap_first=2)
        d["health"] = 400                                   # nobody knocked out by the ramp hits
        d["idle"] = 0                                       # the proof hits ramps, never a flipper
        SB.save(project, d)
        result["swap_cfg"] = [{k: r[k] for k in ("seconds", "swap", "swap_every", "swap_first")}
                              for r in SB.load(project, *BB.game_and_port(project))["rounds"]]
    if R18:                                                 # round 18: allies, the tournament, Mind Control
        from PIL import Image
        d = SB.load(project, *BB.game_and_port(project))
        png = os.path.join(scratch, "ally_psychic.png")
        Image.new("RGB", (200, 200), (192, 96, 255)).save(png)
        wav = os.path.join(scratch, "ally_psychic.wav")
        tone_wav(wav, 660, 1.0)
        psychic = {"name": "PSYCHIC", "color": "#c060ff", "kind": "mind", "value": 8, "trigger": "time",
                   "tvalue": 10, "uses": 2, "picture": SB.store_file(project, png, "ally_0_1_pic"),
                   "sound": SB.store_file(project, wav, "ally_0_1_snd")}
        d["allies_on"], d["tournament"] = True, True
        d["allies"] = [[{"name": "TANK SQUAD", "color": "#c0c040", "kind": "blast", "value": 10, "trigger": "hits",
                         "tvalue": 8}, psychic],
                       [{"name": "REPAIR DRONE", "color": "#40c0ff", "kind": "heal", "value": 20, "trigger": "health",
                         "tvalue": 30}]]
        for r in d["rounds"]:
            r.update(seconds=35)
        d["idle"] = 0                                       # the proof hits ramps, never a flipper: no auto quit
        if R19:                                             # round 19: the tournament's own numbers
            d["combo"]["on"] = True
            for path, v in (("tour.health", 60), ("tour.rounds.0.seconds", 25), ("tour.combo.on", False)):
                d = SB.set_path(d, path, v)
        if R20:
            d["simple_on"], d["simple_colors"] = True, ["#00ff00", "#ff4040"]
            if N_ROUNDS != 3:
                for path in ("n_rounds", "tour.n_rounds"):
                    d = SB.set_path(d, path, N_ROUNDS)
                for r in d["rounds"]:
                    r.update(seconds=35)
            d["helper_on"], d["helper"] = True, ["SHOOT FOR GREEN SHOTS", "SHOOT FOR RED SHOTS"]
        if PAD2257:
            # with --r20normal the longest message and word there can be: two lines
            d["helper"] = ["SHOOT FOR {COLOR} SHOTS", "HIT %s{COLOR} SHOTS TO HURT YOUR RIVAL" % ("ALL " if R20N else "")]
            for path, v in (("fighters.0.0.color_word", "ATOMIC BLUE"), ("fighters.1.1.color_word", "ULTRA DEEP GREEN"),
                            ("simple_words.1", "HOT MOLTEN MAGMA")):
                d = SB.set_path(d, path, v)
        SB.save(project, d)
        if "--map" in sys.argv or PR104 or PR107:                    # a start menu map holding the battle
            from pinball_decryptor.plugins.stern import practice_menu as PM
            result["r20_map"] = r20_map(PM, project)
            say("map:", result["r20_map"])
        got = SB.load(project, *BB.game_and_port(project))
        if R19:
            result["r19_cfg"] = {"normal": [got["health"], [r["seconds"] for r in got["rounds"]], got["combo"]["on"]],
                                 "tour": [SB.tour_of(got)[k] for k in ("health",)]
                                 + [[r["seconds"] for r in SB.tour_of(got)["rounds"]], SB.tour_of(got)["combo"]["on"]]}
        result["r18_cfg"] = {"allies": [[(a["name"], a["kind"], a["trigger"], a["tvalue"], bool(a["picture"]),
                                          bool(a["sound"])) for a in side] for side in got["allies"]],
                             "tournament": got["tournament"], "fighters": [len(x) for x in got["fighters"]]
                             if "fighters" in got else None}
    say("battle built:", BB.refresh(project, log=say), BB.game_and_port(project)[0])
    if ROWV:                                                # PAD-2169: the rows' values, on the Service menu tab
        from pinball_decryptor.plugins.stern import service_menu as SM
        d = SB.load(project, *BB.game_and_port(project))
        d["idle"] = 0                                       # the proof hits ramps, never a flipper: no auto quit
        SB.save(project, d)
        BB.refresh(project, log=say)
        SM.save(project, {"values": ROWV})
        result["rows"] = SM.load(project)["values"]
    with open(os.path.expandvars(r"%APPDATA%\pinball_decryptor\settings.json"), encoding="utf-8") as f:
        codes = json.load(f).get("preview_codes", [])
    launcher = os.path.join(scratch, "launch2078.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(P.LAUNCHER % REPO)
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern", "preview_codes": codes,
                   "emulate_card": CARD, "manufacturers": {"stern": {"extract_output": project,
                                                                     "write_assets": project}}}, f)
    cfgdir = os.path.join(scratch, "cfg", "pinball_decryptor")
    os.makedirs(cfgdir, exist_ok=True)
    with open(os.path.join(cfgdir, "audio_ctl.json"), "w", encoding="utf-8") as f:
        json.dump({"gain": 0.0, "muted": True}, f)
    import site
    tmp = os.path.join(scratch, "tmp")
    os.makedirs(tmp, exist_ok=True)
    env = {"PYTHONPATH": site.getusersitepackages(), "TEMP": tmp, "TMP": tmp, "PAD_UI_NO_RIG": "",
           "PAD_UI_NO_PREREQS": "1", "PAD_SLOT": slot, "PAD_TICKET": "", "PAD_LABEL": TICKET,
           "PAD_HIDDEN": "1", "PAD_AUDIO": "0", "PAD_PWLIB": r"C:\tmp\pwlib"}
    proc, url = P.webui_shot.start_server(settings, scratch, app_cmd=[sys.executable, launcher], extra_env=env)
    say("server", url.split("?")[0], "scratch", scratch)
    rc, keep = 1, []
    api = state = None
    n_shot = [0]

    def shot(name):
        n_shot[0] += 1
        rig.shot("%02d_%s.png" % (n_shot[0], name))

    pos = [0]

    def find(pat, secs):
        """the first line after the last one matched that matches, reading every new line into keep"""
        t0 = time.time()
        while True:
            keep.extend(rig.new_lines())
            for i in range(pos[0], len(keep)):
                m = re.search(pat, keep[i])
                if m:
                    pos[0] = i + 1
                    return keep[i], m
            if time.time() - t0 >= secs:
                return None, None
            time.sleep(0.5)

    def wait(pat, secs):
        ln, m = find(pat, secs)
        say("  %-28s %s" % (pat[:28], (ln or "(not seen)").strip()[-150:]))
        return ln, m

    def rules(tag):
        r = rig("rules").strip()
        result.setdefault("rules", {})[tag] = r
        say("  rules %s: %s" % (tag, r[-200:]))

    try:
        api, state = P.webui_shot.api, P.webui_shot.state
        api(url, "ui.pick_manufacturer", "stern")
        api(url, "ui.select_tab", "modes")
        time.sleep(3)
        say("rig before:", rig("ps").strip() or "(nothing running)")
        api(url, "modes.tryit")
        t0, last, ts = time.time(), None, {}
        while time.time() - t0 < 3600:
            ts = (state(url).get("modes", {}) or {}).get("tryit") or {}
            now = (ts.get("state"), (ts.get("reason") or "")[:300])
            if now != last:
                say("%5ds tryit %s" % (time.time() - t0, now))
                last = now
            if ts.get("state") in ("live", "ended", "failed"):
                break
            time.sleep(10)
        result["tryit"] = {"state": ts.get("state"), "reason": ts.get("reason")}
        if (ts.get("state") or "") != "live":
            return 2
        ln, _m = wait(r"battle: .+ on the Challenge list|battle: off", 3000)   # the card may queue for its copy
        result["listed"] = ln
        if not ln:                                           # why: the app's own log, and what is running
            with open(os.path.join(cfgdir, "logs", "session.log"), encoding="utf-8", errors="replace") as f:
                for x in [x for x in f if "[emulate]" in x][-60:]:
                    say("app:", x.strip()[:400])
            say("running:", rig("ps").strip() or "(nothing)")
        if not ln or "Challenge list" not in ln:
            return 1
        time.sleep(60)                                       # into attract
        shot("attract")
        if ROWV.get("battle_menu") == 1:                     # PAD-2169: SPLIT FLIPPER BATTLE Off
            rc = rows_menu_off(rig, wait, shot, result, keep, pos)
            return rc
        def pick_battle(tag="", second_start=False):
            for _ in range(3):
                rig("coin")
            time.sleep(3)
            rig("both", 3500)                                # both flipper buttons held: the start menu
            time.sleep(2)
            shown = None
            for k in range(60):
                rig("press", LEFT, 150)
                time.sleep(1.2)
                new = rig.new_lines()
                keep.extend(new)
                pos[0] = len(keep)
                for ln2 in new:
                    m = re.search(r"MODE CHALLENGE shows (.+?)(?:, a folder.*)? \((\d+) of (\d+)", ln2)
                    if m:
                        shown = m.group(1)
                if shown and shown.upper() == NAME:
                    break
            shot("menu" + tag)
            result["menu" + tag] = shown
            if (shown or "").upper() != NAME:
                return False
            rig("press", START, 200)
            result["picked" + tag] = wait(r"battle: picked", 60)[0]
            if second_start:     # PAD-2222: player 2 logs in (the game's count of players 1 -> 2), as Insider does
                result["players" + tag] = rig("players", "0x007b845c", "2")
            if LOADING:                                      # PAD-2200: up from the pick (logged before "begins")
                result["loading_up" + tag] = wait(r"battle: loading picture up", 60)[0]
            result["begins" + tag] = wait(r"battle: .+ begins", 120)[0]
            if LOADING:                                      # flippers ignored while it is up
                time.sleep(0.6)
                shot("loading" + tag)
                rig("press", RIGHT, 150)                     # does nothing on the loading picture
                result["loading_down" + tag] = wait(r"battle: loading picture down", 30)[0]
                time.sleep(0.8)
                shot("loading_gone" + tag)
            return True

        if PAD2222:
            rc = pad2222_games(rig, wait, shot, result, keep, pick_battle)
            return rc
        if PR107:
            rc = pr107_walk(rig, wait, shot, result, keep)
            if rc == 0 and "--play" in sys.argv:             # PAD-2791: and the whole fight, balls drained on the way
                pos[0] = len(keep)
                rc = r20_play(rig, wait, shot, result, keep, pos, PR107 == "tournament", result["checks"], drains=True)
            return rc
        if PR104:
            rc = pr104_walk(rig, wait, shot, result, keep)
            return rc
        if R20:
            rc = r20_walk(rig, wait, find, shot, result, keep, pos)
            return rc
        if R18:
            rc = r18_walk(rig, wait, find, shot, rules, result, keep, pos)   # the finally reports it
            return rc
        reset_at = 0
        if RESET_FIRST:
            if not pick_battle("_reset"):
                return 1
            time.sleep(4)
            shot("select_before_reset")
            say("reset: Start + left flipper held 3 s", rig("startleft", 3000).strip()[-80:])
            result["reset_over"] = wait(r"battle: over", 60)[0]
            time.sleep(25)                                   # back in attract
            shot("attract_after_reset")
            reset_at = len(keep)
        if not pick_battle():
            return 1
        time.sleep(4)
        shot("select_p1")
        rig("press", RIGHT, 150)                             # player 1: the second Godzilla (KINGOJI, freeze)
        time.sleep(1)
        shot("select_p1_moved")
        rig("press", ACTION, 150)
        result["p1"] = wait(r"battle: player 1 picks", 20)[0]
        time.sleep(1.5)
        for _ in range(2):                                   # player 2: the third rival (RODAN, freeze)
            rig("press", RIGHT, 150)
            time.sleep(0.8)
        shot("select_p2")
        rig("press", ACTION, 150)
        result["p2"] = wait(r"battle: player 2 picks", 20)[0]
        time.sleep(1.5)
        shot("place")
        rig("press", RIGHT, 150)
        time.sleep(0.8)
        if R14 and not R16:                                  # round 14: the VS screen is 6.5 s, slow it to catch the map
            result["slow"] = rig("speed", 0.2).strip()[-120:]
        rig("press", ACTION, 150)
        result["place"] = wait(r"battle: the fight is at", 20)[0]
        if ROWV:
            rc = rows_fight(rig, wait, shot, result, keep)
            return rc
        if SWAP:
            rc = swap_proof(rig, wait, shot, result)
            return rc
        if IDLEQ:                                            # nobody touches a flipper from here
            result["auto_quit"] = wait(r"battle: auto quit - no flipper pressed for \d+ s", IDLEQ + 90)[0]
            time.sleep(1.0)
            shot("auto_quit")
            time.sleep(4.0)                                  # a ball with dead flippers drains (the rig has no physics)
            result["auto_quit_drain"] = rig("drain").strip()[-200:]
            time.sleep(1.0)
            shot("auto_quit_count")                          # round 12: the countdown, 8 s from the quit screen
            result["auto_quit_home"] = wait(r"battle: auto quit - (a player skips|the count is over)", 40)[0]
            shot("auto_quit_home")
            result["auto_quit_end"] = wait(r"battle: nobody is playing.* - the game ends", 40)[0]
            for k, gap in enumerate((6, 10, 15, 30, 40)):
                time.sleep(gap)
                shot("after_quit_%d" % k)
            result["over"] = wait(r"battle: over", 60)[0]
            rc = 0 if result["auto_quit"] and result.get("auto_quit_home") and result["auto_quit_end"] and result["over"] else 1
            return rc
        if "--intros" in sys.argv:
            for side in (1, 2):
                result["intro%d" % side] = wait(r"battle: player %d's intro video \(" % side, 20)[0]
                time.sleep(2.5)
                shot("intro_video_p%d" % side)
                if "--skip-intros" in sys.argv:              # Start and Action never skip; both flippers do
                    if side == 1:
                        rig("press", START, 150)
                        time.sleep(0.6)
                        rig("press", ACTION, 150)
                        result["intro1_after_start_action"] = wait(
                            r"battle: player 1's intro video (ended|skipped|was|ran)", 2)[0]
                    rig("both", 300)
                result["intro%d_end" % side] = wait(r"battle: player %d's intro video (ended|skipped|was|ran)" % side,
                                                   40)[0]
        if R16:                                              # round 16: both flippers skip the VS screen, then the card
            time.sleep(2.0)
            shot("vs_skip_hint")
            t_vs = time.monotonic()
            rig("both", 300)
            result["r16_vs_skip"] = wait(r"battle: a player skips the VS screen", 10)[0]
            result["served_at_card"] = wait(r"battle: round 1's card - the ball is served", 10)[0]
            result["r16_vs_skip_s"] = round(time.monotonic() - t_vs, 1)
            time.sleep(1.5)
            shot("card_skip_hint")
            t_card = time.monotonic()
            rig("both", 300)
            result["r16_card_skip"] = wait(r"battle: a player skips round 1's card", 10)[0]
            result["round1"] = wait(r"battle: round 1 - ", 10)[0]
            result["r16_card_skip_s"] = round(time.monotonic() - t_card, 1)
            say("  skips:", result["r16_vs_skip"], "|", result["r16_card_skip"], result["r16_card_skip_s"], "s")
        elif R14:
            t_vs = time.monotonic()
            for k in range(6):
                shot("intro_vs_%d" % k)
                result["intro_vs_%d_s" % k] = round(time.monotonic() - t_vs, 1)
                time.sleep(3)
            result["fast"] = rig("speed", 1).strip()[-120:]
        else:
            time.sleep(2.5)
            shot("intro")
            time.sleep(3)
            shot("intro_vs")
        if (R6 or R14) and not R16:
            result["served_at_card"] = wait(r"battle: round 1's card - the ball is served", 30)[0]
            t_card = time.monotonic()
            time.sleep(1.0)
            shot("round1_card")                              # round 7: a line for the 2x shots, one for the 3x
            if R14:                                          # round 14: an 8 s card is still up after the old 3 s
                time.sleep(5.0)
                shot("round1_card_6s")
        result["round1"] = wait(r"battle: round 1 - ", 30)[0]
        if R14 and not R16:
            result["card_secs_wall"] = round(time.monotonic() - t_card, 1)
        time.sleep(3)
        for _ in range(3):                                   # Godzilla 1.17 serves the ball to the lane later
            pl = rig("plunge").strip()[-100:]
            if "launched" in pl:
                break
            time.sleep(2)
        else:                                                # 1.17: the game counts a ball in the lane the switch
            rig("press", 62, 600)                            # model has already let go: the lane made then opened
            pl += " / lane switch made and opened"
        say("plunge", pl)
        time.sleep(4)
        shot("round1_hud")
        rules("before")
        if START_IN_ROUND:                                   # PAD-2200: a Start in the battle adds nobody
            mark = len(keep)
            rig("press", 36, 150)
            time.sleep(2.0)
            keep.extend(rig.new_lines())
            result["start_in_round"] = [x.strip()[-160:] for x in keep[mark:]
                                        if re.search(r"add a player|player 2|add_player|own game", x)][:8]
            say("  Start in round 1:", result["start_in_round"])
        if R12:                                              # the pop bumper is player 1's shot: player 2 is hurt
            mark = len(keep)
            rig("press", POP_BUMPER, 150)
            time.sleep(0.35)
            shot("pop_hurt")
            time.sleep(2.0)
            keep.extend(rig.new_lines())
            result["pop_hit"] = [x.strip()[-140:] for x in keep[mark:] if re.search(r"loses|shot|hits", x)][:6]
            say("  pop bumper:", result["pop_hit"])
        for k in range(5):                                   # player 1's side: the right ramp
            rig("press", RIGHT_RAMP, 150)
            if R13 and k == 4:                               # the fifth fills the bar and fires: the still's time
                t0, times = time.monotonic(), {}             # on screen, and its shake (the mode log lags seconds)
                for name, at in (("sp_a", 0.3), ("sp_b", 0.35), ("sp_c", 1.5), ("sp_d", 2.6), ("sp_e", 3.4),
                                 ("sp_gone", 5.5)):
                    time.sleep(max(0.0, t0 + at - time.monotonic()))
                    times[name] = round(time.monotonic() - t0, 2)
                    shot(name)
                result["r13_shot_times"] = times
                say("  special shots at:", times)
                continue
            if k == 0:
                time.sleep(0.25)
                shot("p1_hit")                               # player 1's hit animation, player 2 flinching
            time.sleep(2.5)
            if R14KO:
                keep.extend(rig.new_lines())
                if any("battle: the end" in x for x in keep):
                    break
        if R14KO:                                            # the ball drains for good while the winner is on screen
            result["ko_end"] = next((x.strip() for x in keep if "battle: the end" in x), "") or wait(r"battle: the end", 20)[0]
            time.sleep(0.3 if R17 else 2.0)
            if not R17:
                result["ko_drain"] = rig("drain").strip()[-200:]
            if R17:                                          # the balls drain under K.O.!, then the victory screen
                shot("ko_finale")
                result["ko_drain"] = rig("drain").strip()[-200:]
                result["ko_victory"] = wait(r"battle: the victory screen", 60)[0]
            t0 = time.monotonic()
            for k in range(14 if R17 else 12):
                shot("ko_%02d" % k)
                result["ko_%02d_s" % k] = round(time.monotonic() - t0, 1)
                time.sleep(0.25 if R17 and k < 8 else 1.2)
            result["ko_over"] = wait(r"battle: over", 60)[0]
            time.sleep(3)
            shot("ko_after")
            keep.extend(rig.new_lines())                     # round 14: the cover stays up to the game's own end of ball
            result["ko_ball_end"] = next((x.strip() for x in keep if "the game's end of ball" in x), "")
            if R15:                                          # round 15: the victory screen's length, the looks
                def ms(line):
                    m = re.search(r"(\d+) \[BATTLE\]", line or "")
                    return int(m.group(1)) if m else None
                over = next((x.strip() for x in keep if "battle: the ending is over" in x), "")
                result["r15_over"] = over
                a, b2 = ms(result["ko_end"]), ms(over)
                result["r15_victory_s"] = round((b2 - a) / 1000.0, 2) if a is not None and b2 is not None else None
                result["r15_lamps"] = [x.strip()[-150:] for x in keep if "battle: lamps -" in x][:14]
                say("  victory screen s:", result["r15_victory_s"], "lamp paints:", len(result["r15_lamps"]))
            if R16:
                keep.extend(rig.new_lines())
                snd = [x.strip()[-120:] for x in keep if re.search(r"battle: player \d's (special move|victory|pick) sound", x)]
                result["r16_sounds"] = snd
                result["r16_calls"] = [x.strip()[-140:] for x in keep if re.search(r"own sound: call [swp]\d_\d+ ", x)]
                say("  fighter calls:", result["r16_calls"])
                say("  fighter sounds:", snd)
            rc = 0 if result["ko_end"] and result["ko_over"] and result["ko_ball_end"] else 1
            if RESET_FIRST or START_IN_ROUND:                # PAD-2200: the game (after the reset) ends once
                time.sleep(20)
                keep.extend(rig.new_lines())
                later = keep[reset_at:]
                result["picks_after_reset"] = [x.strip()[-160:] for x in later if "battle: picked" in x]
                result["challenge_lines_after_reset"] = [x.strip()[-200:] for x in later
                                                         if re.search(r"challenge|battle: over|game_over|ball_start", x)][:40]
                say("  picks after the reset:", result["picks_after_reset"])
                if len(result["picks_after_reset"]) != 1:
                    rc = 1
            if R16 and not (result.get("r16_vs_skip") and result.get("r16_card_skip")
                            and any("special move sound" in x for x in result["r16_sounds"])
                            and any("victory sound" in x for x in result["r16_sounds"])
                            and (not R17 or any("pick sound" in x for x in result["r16_sounds"]))):
                rc = 1
            return rc
        result["p1_full"] = wait(r"battle: player 1's power is full", 10)[0]
        if R6:
            result["bonus_hits_r1"] = [x.strip()[-120:] for x in keep if "hits a bonus shot" in x][:6]
        result["p1_fires"] = wait(r"battle: player 1 fires", 3)[0]          # by itself: no Action pressed
        time.sleep(0.3)
        shot("p1_special")
        result["freeze1"] = wait(r"flippers: .*frozen|flipper freeze was refused", 10)[0]
        time.sleep(1)
        rules("p2_frozen")
        shot("p2_frozen")
        result["thaw1"] = wait(r"flipper\(s\) 0x0 frozen|froze flipper", 12)[0]
        rules("p2_back")
        for _ in range(5):                                   # player 2's side: the left ramp
            rig("press", LEFT_RAMP, 150)
            time.sleep(2.5)
        result["p2_full"] = wait(r"battle: player 2's power is full", 10)[0]
        result["p2_fires"] = wait(r"battle: player 2 fires", 3)[0]
        result["freeze2"] = wait(r"flippers: .*frozen \(was 0x0\)|flipper freeze was refused", 10)[0]
        time.sleep(1)
        rules("p1_frozen")
        shot("p1_frozen")
        result["thaw2"] = wait(r"flipper\(s\) 0x0 frozen|froze flipper", 12)[0]
        rules("p1_back")
        mark = len(keep)                                     # the ramps were hit 10 times: the game's battle is lit
        for _ in range(2):
            rig("press", SCOOP, 300)
            time.sleep(2.5)
        keep.extend(rig.new_lines())
        shot("after_scoop")
        result["scoop_lines"] = [ln.strip()[-160:] for ln in keep[mark:]
                                 if re.search(r"roster|select|block|battle_start|mode \d+ start", ln)
                                 and "battle: " not in ln][:12]
        say("  after the scoop:", result["scoop_lines"] or "(nothing of the game's)")

        def drains(n, first=2.0, gap=1.5):                   # the balls drain behind the next screen, as on a table
            def go():
                time.sleep(first)
                for _ in range(n):
                    rig("drain")
                    time.sleep(gap)
            th = threading.Thread(target=go, daemon=True)
            th.start()
            return th

        result["round1_over"] = wait(r"battle: round 1 over", 90)[0]
        drains(1)
        time.sleep(1.0)
        shot("round1_over_next_screen")                      # the next round's card at once, not a stopped clock
        for rnd in (2, 3):
            if rnd == 3:                                     # the combo phase comes first
                first = True
                if R6:
                    result["combo_intro"] = wait(r"battle: the combo battle's intro", 90)[0]
                    time.sleep(0.5)
                    shot("combo_intro")
                for k in range(12):
                    if R6 and not first:                     # the pause between turns, the next player's portrait
                        ln, m = wait(r"battle: the combos - player (\d)'s turn next|battle: the combos are over", 60)
                        if not ln or "combos are over" in ln:
                            result["combo_over"] = ln
                            break
                        result.setdefault("combo_pauses", []).append(ln.strip()[-90:])
                        time.sleep(0.5)
                        if len(result["combo_pauses"]) <= 2:
                            shot("combo_turn_p%s" % m.group(1))
                    ln, m = wait(r"battle: player (\d)'s turn at combo (\d+): (\w+) \(shown (\d+) s"
                                 r"|battle: the combos are over", 60)
                    if not m or not m.group(0).startswith("battle: player"):
                        result["combo_over"] = ln
                        break
                    seen = time.time()
                    if R13:                                  # no ball waits in the shooter lane while combos play
                        result.setdefault("r13_combo_where", []).append(rig("where").strip()[-40:])
                        say("  combo: where the balls are:", result["r13_combo_where"][-1])
                        if first:
                            result["r13_trough"] = [x.strip()[-130:] for x in keep
                                                    if "trough" in x or "ball is home" in x][-6:]
                    if R12 and first:                        # the flippers stay dead while the combos play
                        rules("combo")
                        result["combo_flips"] = [x.strip()[-120:] for x in keep if "flippers are off" in x
                                                 or "flippers: " in x][-6:]
                    who, seq, show = int(m.group(1)), m.group(3), int(m.group(4))
                    if first:
                        time.sleep(0.3)
                        wrong = {"L": "R", "R": "A", "A": "L"}[seq[0]]
                        rig("press", {"L": LEFT, "R": RIGHT, "A": ACTION}[wrong], 120)   # while it shows: no count
                        result["show_press_at"] = round(time.time() - seen, 2)
                        shot("combo_show")
                    time.sleep(max(0.0, show + 0.4 - (time.time() - seen)))
                    if first:
                        shot("combo_hidden")
                    first = False
                    for i, c in enumerate(seq):
                        if who == 2 and i == 1:
                            c = "R" if c != "R" else "L"         # player 2 gets one wrong, and stops there
                        rig("press", {"L": LEFT, "R": RIGHT, "A": ACTION}[c], 120)
                        time.sleep(0.25)
                        if who == 2 and i == 1:
                            break
                time.sleep(0.8)
                shot("combo_over")
                result["combo"] = [x for x in keep if "combo" in x or "gets back" in x][-16:]
            result["round%d" % rnd] = wait(r"battle: round %d - " % rnd, 90)[0]
            if R13 and rnd == 3:                             # the kept ball is served as round 3 begins
                time.sleep(1.5)
                result["r13_round3_where"] = rig("where").strip()[-40:]
                result["r13_out"] = wait(r"the ball comes out of the trough|the hold let go|the drain is the game's again", 10)[0]
                say("  round 3: where the balls are:", result["r13_round3_where"])
            time.sleep(3)
            say("plunge", rig("plunge").strip()[-100:])
            time.sleep(4)
            shot("round%d_hud" % rnd)
            if R6 and rnd == 3:                              # round 7: hit the right ramp until it is the 3x shot
                for _ in range(16):
                    if result.get("r3_3x_hit"):
                        break
                    rig("press", RIGHT_RAMP, 150)
                    result["r3_3x_hit"] = wait(r"player 1 hits a bonus shot \(3x, blink\)", 0.9)[0]
                result["r3_3x_moves"] = wait(r"player 1's 3x bonus shot moves on once hit", 3)[0]
            for sw in (RIGHT_RAMP, LEFT_RAMP, RIGHT_RAMP, 48):
                rig("press", sw, 150)
                time.sleep(2)
            if R6 and rnd == 2:
                result["bonus_moves_r2"] = wait(r"battle: the 2x bonus shots move on", 10)[0]
            if rnd == 2:
                result["round2_add"] = wait(r"battle: round 2 - \d+ balls added|added balls were refused", 40)[0]
                shot("round2_multiball")
            result["round%d_over" % rnd] = wait(r"battle: round %d over" % rnd, 90)[0]
            drains(3)
            if rnd == 2:
                time.sleep(1.0)
                shot("round2_over_next_screen")
        result["the_end"] = wait(r"battle: the end", 60)[0]
        for name, gap in (() if R12 else (("ending_hit", 1.2), ("ending_fall", 1.5), ("ending_win", 2.5),
                                           ("ending_rubble", 2.5))):
            time.sleep(gap)
            shot(name)
        if R6:
            result["win_points"] = wait(r"battle: player \d wins \d+ points|battle: the end", 5)[0]
            result["own_end"] = wait(r"the game ends (as its own challenges do|\(refused)", 40)[0]
            result["over"] = wait(r"battle: over", 40)[0]      # the game ends before its ball end
            result["no_bonus"] = wait(r"plays no bonus at its end", 40)[0]
            for k in range(4):                               # the game's own end: initials, then attract
                time.sleep(3)
                shot("after_end_%d" % k)
            for _ in range(4):                               # initials: Start takes each letter
                rig("press", START, 150)
                time.sleep(1.5)
            shot("after_initials")
            time.sleep(20)
            shot("attract_after")
            log = rig("modelog")
            at = log.find("the game ends as its own")
            result["after_end_lines"] = [x.strip()[-140:] for x in log[at:].splitlines()
                                         if re.search(r"(?i)bonus|game.?over|initial|high.?score|attract|ball_end",
                                                      x)][:30] if at >= 0 else []
            result["held_lines"] = [x.strip()[-140:] for x in log.splitlines()
                                    if re.search(r"challenge's ball|ball is served|served from|not served", x)][:8]
            log_all = log.splitlines()
            result["bonus_groups"] = [x.strip()[-100:] for x in log_all if re.search(r"bonus shot\(s\) (fade|blink)", x)]
            result["bonus_hits"] = [x.strip()[-100:] for x in log_all if re.search(r"hits a bonus shot|bonus shot moves on|bonus shots move on", x)][:40]
            groups = " | ".join(result["bonus_groups"])
            result["both_groups"] = all(g in groups for g in ("round 1 - 1 2x bonus shot(s) blink stay",
                                                               "round 1 - 4 3x bonus shot(s) fade stay",
                                                               "round 3 - 2 2x bonus shot(s) fade move in time",
                                                               "round 3 - 1 3x bonus shot(s) blink move once hit"))
            mus = [x.strip()[-90:] for x in log_all if re.search(r"battle: \w+'s music |player \d picks", x)]
            result["music"] = mus[:8]
            order = [("select's music" in x and "s") or ("picks" in x and "p") or ("intro's music" in x and "i") or "o"
                     for x in mus]
            result["music_order"] = "".join(order)
            result["r1_3x"] = [x for x in result["bonus_hits"] if "player 1 hits a bonus shot (3x, fade)" in x][:3]
            result["damage_3x"] = [x.strip()[-90:] for x in log_all if "loses 15 (a bonus hit)" in x][:4]
            rc = 0 if (result.get("music_order", "").startswith("sppi") and result.get("both_groups") and result["r1_3x"] and result.get("r3_3x_hit") and result["damage_3x"]
                       and result.get("r3_3x_moves") and result.get("over") and result.get("served_at_card") and result.get("no_bonus") and result.get("bonus_hits_r1")
                         and result.get("combo_intro") and "as its own" in (result.get("own_end") or "")) else 1
            return rc
        if R12:                                              # the victory screen: Action goes to the start menu
            t_end = time.time()
            time.sleep(2.5)                                  # a shot takes seconds on a busy rig: press first
            rig("press", ACTION, 150)
            result["end_skip"] = wait(r"battle: a player skips the ending - the game ends", 5)[0]
            result["end_skip_at"] = round(time.time() - t_end, 1)
            shot("ending_skipped")
            time.sleep(2.0)
            rig("press", ACTION, 150)
            result["over"] = wait(r"battle: over", 25)[0]
            result["over_at"] = round(time.time() - t_end, 1)
            for k in range(3):
                time.sleep(4)
                shot("after_over_%d" % k)
            log = rig("modelog")
            result["serve_lines"] = [x.strip()[-140:] for x in log.splitlines()
                                     if re.search(r"multiball|balls added|serves end|ball save", x)][:10]
            result["flip_lines"] = [x.strip()[-120:] for x in log.splitlines() if "flippers" in x][:20]
            rc = 0 if result.get("end_skip") and result.get("over") and result.get("pop_hit") else 1
            return rc
        result["over"] = wait(r"battle: over", 30)[0]
        time.sleep(8)
        shot("after")
        log = rig("modelog")
        result["game_over"] = [x for x in log.splitlines() if re.search(r"game over|GAME OVER|game ended", x)][-3:]
        rc = 0 if result.get("over") and result.get("freeze1") and result.get("freeze2") else 1
        return rc
    finally:
        log = rig("modelog")
        with open(os.path.join(out, "mode.log"), "w", encoding="utf-8") as f:
            f.write(log)
        result["intro_lines"] = [x for x in log.splitlines() if re.search(r"intro video|own clip f|call f\d_", x)]
        result["battle_lines"] = [x for x in log.splitlines() if "battle:" in x or "flippers:" in x][-80:]
        with open(os.path.join(out, "result.json"), "w", encoding="utf-8") as f:
            json.dump(result, f, indent=1, default=str)
        try:
            api(url, "ui.select_tab", "emulate")
            st = state(url).get("emulate", {})
            if st.get("up") or st.get("running"):
                api(url, "emulate.toggle")
                time.sleep(20)
        except Exception as e:                        # noqa: BLE001
            print("stop:", e, flush=True)
        proc.terminate()
        say("rig after:", rig("ps").strip() or "(nothing running)")
        say("DONE rc=%s" % rc)


def pad2222_games(rig, wait, shot, result, keep, pick_battle):
    """PAD-2222: three battle games in one boot. Game 1 has two players (a second Start straight after the pick, as
    two Insider logins give): after the victory the game must end - no second fighter select - with the battle's cover
    up until attract (a frame a second). Games 2 and 3: the loading picture up promptly after each pick, the set read
    ahead again after each game. The times are mode.log's own (ms)."""
    def ms(line):
        m = re.search(r"(\d{3,})", line or "")
        return int(m.group(1)) if m else None

    def gap(a, b):
        x, y = ms(a), ms(b)
        return (y - x) if x is not None and y is not None else None

    rc = 0
    for g in (1, 2, 3):
        tag = "_g%d" % g
        mark = len(keep)
        say("PAD-2222 game %d (%s)" % (g, "two players" if g == 1 else "one player"))
        if not pick_battle(tag, second_start=(g == 1)):
            result["fail" + tag] = "the battle was not picked"
            return 1
        result["pick_to_loading_ms" + tag] = gap(result.get("picked" + tag), result.get("loading_up" + tag))
        result["pick_to_begins_ms" + tag] = gap(result.get("picked" + tag), result.get("begins" + tag))
        result["gfx" + tag] = [x.strip()[-170:] for x in keep[mark:] if re.search(r"gfx|read ahead|preload", x)][:12]
        say("  pick -> loading up %s ms, -> begins %s ms" % (result["pick_to_loading_ms" + tag],
                                                          result["pick_to_begins_ms" + tag]))
        time.sleep(3)
        shot("select" + tag)
        rig("press", RIGHT, 150)
        time.sleep(1)
        rig("press", ACTION, 150)
        result["p1" + tag] = wait(r"battle: player 1 picks", 20)[0]
        time.sleep(1.5)
        for _ in range(2):
            rig("press", RIGHT, 150)
            time.sleep(0.8)
        rig("press", ACTION, 150)
        result["p2" + tag] = wait(r"battle: player 2 picks", 20)[0]
        time.sleep(1.5)
        rig("press", RIGHT, 150)
        time.sleep(0.8)
        rig("press", ACTION, 150)
        result["place" + tag] = wait(r"battle: the fight is at", 20)[0]
        time.sleep(2.0)
        rig("both", 300)
        wait(r"battle: a player skips the VS screen", 10)
        wait(r"battle: round 1's card - the ball is served", 10)
        time.sleep(1.5)
        rig("both", 300)
        wait(r"battle: a player skips round 1's card", 10)
        result["round1" + tag] = wait(r"battle: round 1 - ", 15)[0]
        time.sleep(3)
        pl = ""
        for _ in range(3):
            pl = rig("plunge").strip()[-100:]
            if "launched" in pl:
                break
            time.sleep(2)
        else:
            rig("press", 62, 600)
        time.sleep(4)
        shot("round1" + tag)
        for _ in range(8):                                   # the right ramp: player 2 knocked out on hit 4
            rig("press", RIGHT_RAMP, 150)
            time.sleep(2.5)
            keep.extend(rig.new_lines())
            if any("battle: the end" in x for x in keep[mark:]):
                break
        result["ko_end" + tag] = next((x.strip() for x in keep[mark:] if "battle: the end" in x), "") or \
            wait(r"battle: the end", 20)[0]
        t0, drained, over_at = time.monotonic(), False, None
        while time.monotonic() - t0 < (80 if g == 1 else 60):
            if g == 1:
                shot("victory%s_%03d" % (tag, int(time.monotonic() - t0)))
            if not drained and time.monotonic() - t0 > 3.0:
                result["drain" + tag] = rig("drain").strip()[-160:]
                drained = True
            keep.extend(rig.new_lines())
            if over_at is None and any("battle: over" in x for x in keep[mark:]):
                over_at = time.monotonic()
            if over_at is not None and time.monotonic() - over_at > (25 if g == 1 else 5):
                break
            time.sleep(1.0 if g == 1 else 2.0)
        result["over" + tag] = next((x.strip() for x in keep[mark:] if "battle: over" in x), "")
        result["reread" + tag] = wait(r"battle: the pictures read ahead again", 30)[0]
        time.sleep(20 if g == 1 else 25)                     # into attract
        shot("attract_after" + tag)
        keep.extend(rig.new_lines())
        part = keep[mark:]
        result["lines" + tag] = [x.strip()[-200:] for x in part if re.search(
            r"challenge:|battle: (over|picked|the end|the ending|the game ended|player \d picks|nobody)|own game|"
            r"game over|game_over", x)][:50]
        picks = [x for x in part if re.search(r"battle: picked \(challenge \d+\)\s*$", x)]
        selects = [x for x in part if "battle: player 1 picks" in x]
        result["picks" + tag], result["selects" + tag] = len(picks), len(selects)
        result["building" + tag] = next((x.strip()[-160:] for x in part if "battle: the ending - " in x), "")
        say("  picks %d, fighter selects %d, over: %s" % (len(picks), len(selects), result["over" + tag][-80:]))
        if len(picks) != 1 or len(selects) != 1 or not result["over" + tag] or not result["reread" + tag]:
            rc = 1
        if g == 1 and not any("ends the game for all 2 players" in x for x in part):
            result["fail_g1"] = "no two-player whole-game end in the log"
            rc = 1
    return rc


def r18_walk(rig, wait, find, shot, rules, result, keep, pos):
    """round 18: the folder holds the battle and the tournament; 3 picks each, player 1 picks an ally (player 2's one
    is theirs), the ally comes in after 10 s with Mind Control, and the tournament runs to its end"""
    for _ in range(3):
        rig("coin")
    time.sleep(3)
    rig("both", 3500)                                        # both flipper buttons held: the start menu
    time.sleep(2)
    seen = []

    def step(btn, want, tries):
        shown = None
        for _k in range(tries):
            rig("press", btn, 150)
            time.sleep(1.2)
            new = rig.new_lines()
            keep.extend(new)
            pos[0] = len(keep)
            for ln2 in new:
                m = re.search(r"MODE CHALLENGE shows (.+?) \((\d+) of (\d+)", ln2)
                if m:
                    shown = m.group(0)
                    seen.append(ln2.strip()[-140:])
            if shown and re.search(want, shown):
                return shown
        return None

    result["r18_folder"] = step(LEFT, r"SPLIT FLIPPER.*a folder", 60)
    shot("r18_menu_folder")
    if not result["r18_folder"]:
        result["r18_menu_seen"] = seen[-6:]
        return 1
    rig("press", ACTION, 200)                                # Action opens the folder
    time.sleep(1.5)
    keep.extend(rig.new_lines())
    seen.extend(x.strip()[-140:] for x in keep[pos[0]:] if "MODE CHALLENGE shows" in x)
    pos[0] = len(keep)
    shot("r18_folder_open")
    if R19N:
        return r19_normal(rig, wait, shot, result, keep, pos)
    result["r18_tourney_entry"] = step(RIGHT, r"BATTLE TOURNAMENT \(\d+ of 2", 4)
    shot("r18_menu_tournament")
    result["r18_menu_seen"] = seen[-6:]
    if not result["r18_tourney_entry"]:
        return 1
    rig("press", START, 200)
    result["r18_picked"] = wait(r"battle: picked .*the tournament", 60)[0]
    if R19:
        result["r19_set"] = next((x.strip()[-160:] for x in keep if "battle: tournament set - " in x), None) \
            or wait(r"battle: tournament set - ", 10)[0]
    result["r18_setup"] = wait(r"battle: the tournament - three fighters each", 30)[0]
    time.sleep(4)
    shot("r18_select_p1")
    picks = []
    for side in (1, 2):
        for k in range(3):
            rig("press", ACTION, 150)
            picks.append(wait(r"battle: player %d's fighter %d of 3 is" % (side, k + 1), 20)[0])
            time.sleep(1.2)
            if k == 1:
                shot("r18_select_p%d_order" % side)
        if side == 1:                                        # player 1's ally: the second, PSYCHIC
            time.sleep(1.0)
            shot("r18_ally_pick")
            rig("press", RIGHT, 150)
            time.sleep(0.8)
            shot("r18_ally_pick_psychic")
            rig("press", ACTION, 150)
            result["r18_ally_p1"] = wait(r"battle: player 1's ally is", 20)[0]
            time.sleep(1.5)
    result["r18_picks"] = picks
    result["r18_ally_p2"] = next((x.strip() for x in keep if "battle: player 2's ally is" in x), None)
    time.sleep(1.0)
    shot("r18_place")
    rig("press", RIGHT, 150)
    time.sleep(0.8)
    rig("press", ACTION, 150)
    result["place"] = wait(r"battle: the fight is at", 20)[0]
    result["r18_round1"] = wait(r"battle: tournament round 1 - ", 60)[0]
    result["round1"] = wait(r"battle: round 1 - ", 60)[0]
    time.sleep(2)
    for _ in range(3):
        pl = rig("plunge").strip()[-100:]
        if "launched" in pl:
            break
        time.sleep(2)
    else:
        rig("press", 62, 600)
    shot("r18_round1_hud")
    rules("before")
    result["r18_ally_in"] = wait(r"battle: player 1's ally PSYCHIC comes in", 30)[0]
    time.sleep(0.3)
    shot("r18_ally_in")
    result["r18_mind_on"] = wait(r"battle: player 1 controls player 2's flipper", 10)[0]
    rules("during")
    rig("press", LEFT, 300)                                  # player 1's button: both flippers now
    time.sleep(0.2)
    shot("r18_mind_flip")
    result["r18_mind_off"] = wait(r"battle: player 2's flipper is theirs again", 20)[0]
    time.sleep(0.5)
    rules("after")
    ends = []
    t0 = time.time()
    while time.time() - t0 < 420:                            # player 1 hits their ramp: the tournament goes their way
        rig("press", RIGHT_RAMP, 150)
        time.sleep(2.0)
        keep.extend(rig.new_lines())
        for x in keep[pos[0]:]:
            if re.search(r"battle: (tournament round \d|player \d wins the tournament|the tournament is a draw|"
                         r"player 1's ally .* comes in|over)", x):
                ends.append(x.strip()[-150:])
        pos[0] = len(keep)
        if any(re.search(r"wins the tournament|is a draw", x) for x in ends):
            break
    result["r18_rounds"] = ends
    time.sleep(1.5)
    shot("r18_tournament_end")
    time.sleep(6)
    shot("r18_tournament_end_b")
    result["over"] = wait(r"battle: over", 90)[0]
    r = result.get("rules", {})
    ok = all(result.get(k) for k in ("r18_folder", "r18_tourney_entry", "r18_picked", "r18_ally_p1", "r18_ally_in",
                                     "r18_mind_on", "r18_mind_off")) and len([x for x in picks if x]) == 6 \
        and any("wins the tournament" in x or "is a draw" in x for x in ends) and r.get("before") != r.get("during")
    if R19:
        result["r19_rounds"] = [x.strip()[-120:] for x in keep if re.search(r"battle: round \d - \d+ s, ", x)]
        result["r19_combo"] = [x.strip()[-120:] for x in keep if "the combo" in x][:3]
        ok = ok and "health 60" in str(result.get("r19_set")) and "rounds 25/35/35 s, combo off" in \
            str(result.get("r19_set")) and any("round 1 - 25 s" in x for x in result["r19_rounds"])
    return 0 if ok else 1


def r19_normal(rig, wait, shot, result, keep, pos):
    """round 19: the normal battle from the folder plays by the normal numbers (health 100, 35 s, combo on), while the
    same card's tournament has its own"""
    rig("press", START, 200)                                 # the folder's first entry: the normal battle
    result["r19n_picked"] = wait(r"battle: picked \(challenge \d+\)$|battle: picked \(challenge \d+\)\s*$", 60)[0] \
        or wait(r"battle: picked ", 5)[0]
    result["r19_set"] = next((x.strip()[-160:] for x in keep if re.search(r"battle: (normal|tournament) set - ", x)),
                             None) or wait(r"battle: (normal|tournament) set - ", 10)[0]
    time.sleep(4)
    for _ in range(3):              # player 1's fighter, their ally, player 2's fighter (player 2 has one ally)
        rig("press", ACTION, 150)
        time.sleep(1.5)
    result["r19n_picks"] = [x.strip()[-100:] for x in keep if re.search(r"battle: player \d picks |ally is", x)]
    time.sleep(1.0)
    rig("press", ACTION, 150)                                # the place
    result["place"] = wait(r"battle: the fight is at", 20)[0]
    result["round1"] = wait(r"battle: round 1 - \d+ s, ", 60)[0]
    for _ in range(3):
        if "launched" in rig("plunge").strip()[-100:]:
            break
        time.sleep(2)
    time.sleep(3)
    shot("r19n_round1_hud")
    result["over"] = None
    keep.extend(rig.new_lines())
    result["r19_rounds"] = [x.strip()[-120:] for x in keep if re.search(r"battle: round \d - \d+ s, ", x)]
    s = str(result.get("r19_set"))
    ok = "normal set - health 100" in s and "rounds 35/35/35 s, combo on" in s \
        and any("round 1 - 35 s" in x for x in result["r19_rounds"])
    return 0 if ok else 1


def r20_map(pm, project):
    """a start menu map with the battle first and, from before round 20, the tournament in a folder"""
    if PR107:                                                # PAD's own layout, SWAP TEXT on in every folder
        tree = pm.shown_tree(project)
        for _p, n in pm._walk(tree):
            if n["kind"] == "folder":
                n["alt"] = True
        pm.save(project, tree, from_map=True)
        return [(n["kind"], n["name"]) for _p, n in pm._walk(pm.shown_tree(project))]

    def pmode(name):
        return {"name": name, "kind": "pmode", "orig": name, "items": []}
    tree = [n for n in pm.shown_tree(project) if n["name"] != NAME]
    tour = pmode("BATTLE TOURNAMENT")
    if PR104 in ("timed", "off"):
        tour["times"] = [10, 5]
    tree = [pmode(NAME), {"name": "SPLIT FLIPPER KAIJU", "kind": "folder", "items": [tour]}] + tree
    if PR104 == "unused":
        del tree[1]
    pm.save(project, tree, from_map=True)
    return [(n["kind"], n["name"]) for _p, n in pm._walk(pm.shown_tree(project))]


def pr104_walk(rig, wait, shot, result, keep):
    """the tournament where the map put it: round the start menu's top, into its folder, and Start on it"""
    for _ in range(3):
        rig("coin")
    time.sleep(3)
    rig("both", 3500)                                        # both flipper buttons held: the start menu
    time.sleep(2)

    def press(btn):
        rig("press", btn, 150)
        time.sleep(1.2)
        new = rig.new_lines()
        keep.extend(new)
        said[:] = new
        return [m.group(1) for m in (re.search(r"MODE CHALLENGE shows (.+?) \(\d+ of", x) for x in new) if m]

    said = []

    def around(stop=None):
        """the entries met going round once (or up to `stop`)"""
        got = []
        for _k in range(40):
            for name in press(LEFT):
                if got and name == got[0]:
                    return got
                got.append(name)
                if stop and name.startswith(stop):
                    return got
        return got

    checks = []
    top = result["pr104_top"] = around()
    checks.append(("the battle listed", any(x.startswith(NAME) for x in top)))
    checks.append(("no tournament at the top", not any("TOURNAMENT" in x or "MINUTES" in x for x in top)))
    if PR104 == "off":
        checks.append(("its folder gone with it", not any(x.startswith("SPLIT FLIPPER KAIJU") and not x.startswith(NAME) for x in top)))
        shot("pr104_off")
    elif PR104 == "unused":                                  # left in Not used: a step behind the battle's Action
        checks.append(("no folder of its own", not any(x.startswith("SPLIT FLIPPER KAIJU") and not x.startswith(NAME)
                                                       for x in top)))
        around(NAME)
        for name, btn, want in (("Action opens its versions", ACTION, "its versions"),
                                ("a flipper shows it", RIGHT, "shows TOURNAMENT"),
                                ("Action takes it", ACTION, "TOURNAMENT taken")):
            press(btn)
            checks.append((name, any(want in x for x in said)))
        shot("pr104_step")                                   # one shot: the menu counts down meanwhile
        rig("press", START, 200)
        ln = result["pr104_picked"] = wait(r"battle: picked ", 60)[0]
        checks.append(("Start plays the tournament", bool(ln) and "the tournament" in ln))
    else:
        got = around("SPLIT FLIPPER KAIJU")
        checks.append(("its folder listed", bool(got) and got[-1].startswith("SPLIT FLIPPER KAIJU")))
        shot("pr104_folder")
        inside = press(ACTION)                                 # Start on a folder begins a standard game
        shot("pr104_inside")
        checks.append(("the tournament in it", any("BATTLE TOURNAMENT" in x for x in inside)))
        if PR104 == "timed":
            inside += press(ACTION)
            shot("pr104_lengths")
            inside += press(LEFT)
            checks.append(("both its lengths", all(any(w in x for x in inside) for w in ("10 MINUTES", "5 MINUTES"))))
        result["pr104_inside"] = inside
        rig("press", START, 200)
        ln = result["pr104_picked"] = wait(r"battle: picked ", 60)[0]
        checks.append(("Start plays the tournament", bool(ln) and "the tournament" in ln))
        time.sleep(6)
        shot("pr104_select")
        rig("press", ACTION, 150)
        ln = result["pr104_fighter"] = wait(r"battle: player 1's fighter 1 of 3 is", 20)[0]
        checks.append(("three fighters each", bool(ln)))
    result["checks"] = checks
    for name, ok in checks:
        say("  %-32s %s" % (name, "ok" if ok else "FAILED"))
    return 0 if all(ok for _n, ok in checks) else 1


def pr107_walk(rig, wait, shot, result, keep):
    """into the SPLIT FLIPPER folder (its text swapping every 3 s on the way), and Start on one of its two entries"""
    for _ in range(3):
        rig("coin")
    time.sleep(3)
    rig("both", 3500)
    time.sleep(2)

    def press(btn):
        rig("press", btn, 150)
        time.sleep(1.2)
        new = rig.new_lines()
        keep.extend(new)
        return [m.group(1) for m in (re.search(r"MODE CHALLENGE shows (.+?) \(\d+ of", x) for x in new) if m]
    top, checks = [], []
    for _k in range(12):
        top += press(LEFT)
        if top and top[-1].startswith("SPLIT FLIPPER"):
            break
    result["pr107_top"] = top
    checks.append(("the folder listed", bool(top) and top[-1].startswith("SPLIT FLIPPER") and "NORMAL" not in top[-1]
                   and "KAIJU" not in top[-1]))
    for k in range(2):                                       # both turns of the text, 3 s each: no more than two
        t0 = time.time()                                     # pictures, the menu's countdown starts a plain game
        shot("pr107_folder_%d" % k)
        time.sleep(max(0, 3.0 - (time.time() - t0)) if k == 0 else 0)
    inside = press(ACTION)
    shot("pr107_inside")
    inside += press(RIGHT)
    shot("pr107_inside_next")
    result["pr107_inside"] = inside
    for word in ("NORMAL", "TOURNAMENT"):
        checks.append((word + " in it", any(x.startswith("SPLIT FLIPPER " + word) for x in inside)))
    if inside and PR107.upper() not in inside[-1]:
        inside += press(RIGHT)
    rig("press", START, 200)
    ln = result["pr107_picked"] = wait(r"battle: picked ", 60)[0]
    checks.append(("Start plays it", bool(ln) and ("the tournament" in ln) == (PR107 == "tournament")))
    time.sleep(6)
    shot("pr107_select")
    result["checks"] = checks
    for name, good in checks:
        say("  %-32s %s" % (name, "ok" if good else "FAILED"))
    return 0 if all(good for _n, good in checks) else 1


def r20_walk(rig, wait, find, shot, result, keep, pos):
    """round 20: the tournament is a version of the battle's one entry (Action, flippers, Action, Start), the players'
    simplified colours on the screens and the inserts, the helper text in the rounds"""
    for _ in range(3):
        rig("coin")
    time.sleep(3)
    rig("both", 3500)                                        # both flipper buttons held: the start menu
    time.sleep(2)
    seen = result["r20_menu"] = []

    def lines(secs=1.2):
        time.sleep(secs)
        new = rig.new_lines()
        keep.extend(new)
        pos[0] = len(keep)
        got = [x.strip()[-150:] for x in new if "challenge menu:" in x or "MODE CHALLENGE shows" in x]
        seen.extend(got)
        return got

    def to_battle():
        for _k in range(60):
            rig("press", LEFT, 150)
            if any(re.search(r"MODE CHALLENGE shows " + NAME, x) for x in lines()):
                return True
        return False

    def press(btn, want=None):
        rig("press", btn, 150)
        got = lines()
        return next((x for x in got if want and re.search(want, x)), None)

    def leds(tag):
        result.setdefault("leds", {})[tag] = rig("leds").strip().splitlines()

    if not to_battle():
        return 1
    result["r20_one_entry"] = not any("BATTLE TOURNAMENT" in x for x in seen)
    shot("r20_menu")
    checks = []
    if R20OFF:
        checks.append(("off: no tournament", not any("the tournament is on" in x for x in keep)))   # Start (and Action) plays it
    elif not R20N:
        checks.append(("Action opens", bool(press(ACTION, r"its versions"))))
        shot("r20_step_normal")
        checks.append(("flipper shows it", bool(press(RIGHT, r"shows TOURNAMENT"))))
        shot("r20_step_tournament")
        checks.append(("Action takes it", bool(press(ACTION, r"TOURNAMENT taken"))))
        shot("r20_taken")
        rig("press", RIGHT, 150)                             # away: the choice is forgotten
        checks.append(("away: back to NORMAL", any("starts over - NORMAL" in x for x in lines())))
        checks.append(("the battle again", to_battle()))
        shot("r20_back_normal")
        press(ACTION)
        press(RIGHT)
        checks.append(("taken again", bool(press(ACTION, r"TOURNAMENT taken"))))
    rig("press", START, 200)
    tour = not (R20N or R20OFF)
    ln = wait(r"battle: picked ", 60)[0]
    result["r20_picked"] = ln
    checks.append(("picked the right one", bool(ln) and ("the tournament" in ln) == tour))
    ln = next((x for x in keep if "battle: colours " in x), None) or wait(r"battle: colours ", 60)[0]
    result["r20_colours"] = ln
    checks.append(("colours and helper", bool(ln) and (("each fighter's own, helper text off" if R20OFF else
                                                        "each fighter's own, helper text on"
                                                        if ROWV.get("battle_simple") == 1 else
                                                        "simple - one a player, helper text on") in ln)))
    time.sleep(5)
    return r20_play(rig, wait, shot, result, keep, pos, tour, checks)


def r20_play(rig, wait, shot, result, keep, pos, tour, checks, drains=False):
    """the fighter select to the battle's end. drains: a ball down the drain every few hits, so the ball save has to
    give it back (PAD-2791)"""
    def leds(tag):
        result.setdefault("leds", {})[tag] = rig("leds").strip().splitlines()

    shot("r20_select_p1")
    picks = []
    if tour:
        for side in (1, 2):
            for k in range(N_ROUNDS):
                rig("press", ACTION, 150)
                picks.append(wait(r"battle: player %d's fighter %d of %d is" % (side, k + 1, N_ROUNDS), 20)[0])
                time.sleep(1.2)
                if k == 1:
                    shot("r20_select_p%d" % side)
            if side == 1:
                time.sleep(1.0)
                rig("press", RIGHT, 150)
                time.sleep(0.8)
                shot("r20_ally_pick")
                rig("press", ACTION, 150)
                time.sleep(1.5)
    else:                                                    # player 1's fighter and ally, player 2's fighter
        rig("press", RIGHT, 150)                             # the second fighter: KINGOJI, freeze
        time.sleep(0.8)
        shot("r20_select_p1_moved")
        for tag in ("ally_pick", "select_p2", "place"):
            rig("press", ACTION, 150)
            time.sleep(1.8)
            shot("r20_" + tag)
    time.sleep(1.0)
    rig("press", ACTION, 150)
    result["place"] = wait(r"battle: the fight is at", 30)[0]
    time.sleep(2.5)
    shot("r20_vs")
    result["round1"] = wait(r"battle: round 1 - ", 60)[0]
    time.sleep(2)
    for _ in range(3):
        if "launched" in rig("plunge").strip()[-100:]:
            break
        time.sleep(2)
    time.sleep(1.0)
    shot("r20_round1_hud")
    leds("round1")
    if tour or R20OFF:
        result["r20_ally"] = wait(r"battle: player \d's ally .* comes in", 40)[0]
        time.sleep(0.4)
        shot("r20_ally_in")
        leds("ally")
    else:
        for _ in range(5):                                   # the power bar full: ACTION freezes player 2
            rig("press", RIGHT_RAMP, 150)
            time.sleep(1.2)
        shot("r20_power_full")
        rig("press", ACTION, 150)
        time.sleep(0.8)
        shot("r20_frozen")
        time.sleep(1.2)
        shot("r20_frozen_b")
    ends, t0, n = [], time.time(), 0
    while time.time() - t0 < (1200 if drains else 420):
        if drains and n % 8 == 7:
            rig("drain")
            time.sleep(3.0)
            rig("plunge")                                    # nothing to launch when the game launched it itself
        rig("press", RIGHT_RAMP, 150)
        time.sleep(2.0)
        keep.extend(rig.new_lines())
        if PAD2257 and any("player 2 helper text:" in x for x in keep[pos[0]:]):
            time.sleep(1.0)
            shot("r20_helper")
        for x in keep[pos[0]:]:
            if re.search(r"battle: (round \d |player \d wins|tournament round \d|the tournament is a draw|the end|over)", x):
                ends.append(x.strip()[-150:])
        pos[0] = len(keep)
        n += 1
        if n in (8, 20):
            shot("r20_fight_%d" % n)
            leds("fight_%d" % n)
        if any(re.search(r"wins the tournament|is a draw|: the end|: over", x) for x in ends):
            break
    result["r20_rounds"] = ends
    for k in range(3):
        time.sleep(2.5)
        shot("r20_ending_%d" % k)
    result["over"] = wait(r"battle: over", 120)[0] or next((x for x in ends if "battle: over" in x), None)
    checks.append(("every pick", len([x for x in picks if x]) == 2 * N_ROUNDS or not tour))
    checks.append(("over", bool(result["over"])))
    result["r20_checks"] = checks
    for c in checks:
        say("  %-26s %s" % (c[0], "ok" if c[1] else "FAILED"))
    return 0 if all(c[1] for c in checks) else 1


def rows_menu_off(rig, wait, shot, result, keep, pos):
    """PAD-2169: SPLIT FLIPPER BATTLE Off - taken off the start menu in attract; a whole lap of MODE CHALLENGE
    never shows it."""
    result["menu_off"] = wait(r"battle: SPLIT FLIPPER BATTLE Off - taken off the start menu", 60)[0]
    for _ in range(3):
        rig("coin")
    time.sleep(3)
    rig("both", 3500)
    time.sleep(2)
    seen, total = [], 0
    for k in range(40):
        rig("press", LEFT, 150)
        time.sleep(1.2)
        new = rig.new_lines()
        keep.extend(new)
        pos[0] = len(keep)
        for ln2 in new:
            m = re.search(r"MODE CHALLENGE shows (.+?)(?:, a folder.*)? \((\d+) of (\d+)", ln2)
            if m:
                seen.append(m.group(1))
                total = int(m.group(3))
        if total and len(set(seen)) >= total:
            break
        if k == 1:
            shot("menu_off")
    result["menu_seen"] = sorted(set(seen))
    rc = 0 if result["menu_off"] and NAME not in [x.upper() for x in seen] else 1   # none of ours: the stock entry
    say("PAD-2169 menu Off:", result["menu_off"], "- the start menu showed", result["menu_seen"])
    return rc


def rows_fight(rig, wait, shot, result, keep):
    """PAD-2169: the battle reads its rows as the fight starts; BATTLE ROUNDS 1 ends it after round 1, with no combo
    phase; BATTLE ABILITIES Off: ramps hit, no power, nothing fired."""
    want = ROWV
    result["rows_read"] = next((x.strip()[-160:] for x in keep if "battle: " in x and "round" in x and
                                "power bars and abilities" in x), None) or wait(
        r"battle: \d+ rounds?, combo phase \w+, power bars and abilities \w+", 20)[0]
    result["round1"] = wait(r"battle: round 1 - ", 30)[0]
    time.sleep(3)
    say("plunge", rig("plunge").strip()[-100:])
    time.sleep(4)
    shot("rows_round1_hud")
    mark = len(keep)
    for k in range(6):
        rig("press", RIGHT_RAMP, 150)
        time.sleep(2.5)
    keep.extend(rig.new_lines())
    tail = keep[mark:]
    result["power_lines"] = [x.strip()[-120:] for x in tail if re.search(r"power is full|fires", x)][:4]
    result["round1_over"] = wait(r"battle: round 1 over", 150)[0]
    rig("drain")
    rounds = [1]
    for _ in range(3):
        nxt, m = wait(r"battle: round (\d) - |the last round is over", 90)
        if not m or not m.group(1):
            result["ended_by"] = nxt
            break
        rounds.append(int(m.group(1)))
        time.sleep(3)
        rig("plunge")
        time.sleep(3)
        shot("rows_round%d" % rounds[-1])
        result["round%d_over" % rounds[-1]] = wait(r"battle: round %d over" % rounds[-1], 150)[0]
        rig("drain")
    result["rounds_played"] = rounds
    time.sleep(1.5)
    shot("rows_after_last_round")
    result["over"] = wait(r"battle: over", 180)[0]
    log = "\n".join(keep)
    result["combo_seen"] = bool(re.search(r"battle: the combo", log))
    ok = bool(result["rows_read"]) and bool(result["round1_over"]) and bool(result["over"])
    ok = ok and rounds == list(range(1, want.get("battle_rounds", 3) + 1))
    if want.get("battle_combo") == 1:
        ok = ok and not result["combo_seen"]
    if want.get("battle_power") == 1:
        ok = ok and not result["power_lines"]
    say("PAD-2169 rows:", json.dumps({k: result.get(k) for k in ("rows_read", "power_lines", "rounds_played", "ended_by",
                                                                  "over", "combo_seen")}))
    return 0 if ok else 1


def swap_proof(rig, wait, shot, result):
    """Round 9: the right ramp (player 1's) changes hands on its clock; a hit on it hurts whoever does not hold it."""
    names = {}
    for k in (1, 2):
        m = re.search(r"player %d picks (.+?) \(" % k, result.get("p%d" % k) or "")
        names[k] = m.group(1) if m else "?"
    checks = []

    def hit(rnd, holder):                                   # a hit by the holder hurts the other one
        rig("press", RIGHT_RAMP, 150)
        ln = wait(r"battle: .+ loses \d+ \(a lit hit\)", 4)[0] or ""
        ok = ("battle: %s loses" % names[3 - holder]) in ln
        checks.append({"round": rnd, "holder": holder, "line": ln.strip()[-110:], "ok": ok})
        say("  round %d, player %d holds the ramp: %s %s" % (rnd, holder, "OK" if ok else "WRONG", ln.strip()[-90:]))

    if wait(r"battle: round 1's card", 30)[0]:
        time.sleep(1.0)
    shot("swap_r1_card")                                     # the round's card: the swap line
    result["swap_r1"] = wait(r"battle: round 1 - shots 0x[0-9a-f]+ swap every 10 s, player 1 first", 60)[0]
    t1 = time.time()
    say("plunge", rig("plunge").strip()[-100:])
    time.sleep(1.5)
    shot("swap_r1_hud")
    hit(1, 1)
    time.sleep(max(0.0, t1 + 8.6 - time.time()))
    shot("swap_r1_warning")                                  # the last 2 s: the countdown blinks
    result["swap_r1_to2"] = wait(r"battle: round 1 - shots 0x[0-9a-f]+ swap to player 2", 6)[0]
    time.sleep(0.3)
    shot("swap_r1_note")
    hit(1, 2)
    result["swap_r1_to1"] = wait(r"battle: round 1 - shots 0x[0-9a-f]+ swap to player 1", 14)[0]
    time.sleep(0.5)
    hit(1, 1)
    result["round1_over"] = wait(r"battle: round 1 over", 40)[0]
    time.sleep(1.0)
    shot("swap_r2_card")                                     # the next round's card while the ball drains
    rig("drain")
    result["swap_r2"] = wait(r"battle: round 2 - shots 0x[0-9a-f]+ swap every 15 s, player 2 first", 90)[0]
    say("plunge", rig("plunge").strip()[-100:])
    time.sleep(1.5)
    hit(2, 2)
    result["swap_r2_to1"] = wait(r"battle: round 2 - shots 0x[0-9a-f]+ swap to player 1", 18)[0]
    time.sleep(0.5)
    shot("swap_r2_after")
    hit(2, 1)
    result["swap_hits"] = checks
    log_r1 = rig("modelog")
    r1 = log_r1[log_r1.find("round 1 - shots"):log_r1.find("round 1 over")]
    result["swap_r1_count"] = r1.count("swap to player")       # 40 s at 10 s each: 3 swaps, none as it ends
    lines = [x.strip()[-110:] for x in rig("modelog").splitlines() if "swap" in x and "battle:" in x]
    result["swap_lines"] = lines[:12]
    gap = [x for x in lines if "swap to player" in x]
    result["swap_count"] = len(gap)
    ok = (len(checks) == 5 and all(c["ok"] for c in checks) and result["swap_r1"] and result["swap_r2"]
          and result["swap_r1_to2"] and result["swap_r1_to1"] and result["swap_r2_to1"]
          and result["swap_r1_count"] == 3)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
