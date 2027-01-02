"""PAD-2251 rig proof: the Split Flipper Battle on any Spike 2 title with a preset, start to GAME OVER.

python scripts/proof_pad2251_rig.py <out> --slot N --card <sdcard.raw> [--version 1.12]

A project of the card with the battle ticked goes through Try it on rig slot N (taken for the ticket first). The
cabinet's buttons come from the title's own switch list on the slot. In attract the start menu's MODE CHALLENGE is
walked to the preset's title and Start picks it; Start picks each player's fighter and the place. Each round every
switch the port names is pressed once (both sides score), then the ball is drained until the round is over; a combo
phase is left to run out. Shots: attract, menu, select, place, intro, each round, the ending, after.
Saved in <out>: result.json, mode.log, frames.

--r21 ko=1,balls=3,wait=2,speed=100,skip=0,film=1,tour=0 (PAD-2078 round 21): the calm end. One lit hit knocks a side
out in round 1 (ko=1), or three 12 s rounds run out (ko=0); the balls are drained during the finale, the ending filmed
(film=1: slow motion, frames with their game times in film/), both flippers pressed once the victory screen is up
(skip=1). The order of mode.log's lines and the GI lamps before, during and after are checked.

--r22 win=112,how=kkt,film=1 (PAD-2078 round 22): a tournament with allies that have their own pictures and sound. The
player to win each round (win) and how, by knockout or on time (how), is steered through whose shots are pressed; every
round must be played, at 2-0 too. Filmed (film=1) in slow motion: the VS screen, an ally coming in, the victory.
p1=48+76,p2=89+90 name the switches (Spike 3: their names) that count for each player; without them every playfield
switch is tried in turn. --r23 <key=value,...>: round 23's scenarios, see pad2078_r23.py. --r26
<key=value,...>: round 26's, see pad2078_r26.py. --before <battle_mode.c>: builds with that engine instead, for the shots of how it was.
"""
import json
import os
import re
import shutil
import site
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import proof_pad1668_rig as P  # noqa: E402

REPO = os.path.dirname(HERE)
# The runs carry the OPEN ticket: the dashboard stops every rig run labelled with a closed one (PAD-2078 round 20).
TICKET = next((d for d in REPO.replace("\\", "/").split("/") if d.startswith("PAD-")), "PAD-2251")
P.RIG_HELPER = P.RIG_HELPER.replace("PAD-1668", TICKET).replace(
    '    modelog) cat',
    '    both)    python3 swpoke.py "$2" "$4" & python3 swpoke.py "$3" "$4"; wait ;;\n'
    '    gi)      python3 ' + P.win_to_wsl(HERE) + '/pad2078_leds.py "$ROOT/dump/padled" 8 GI ;;\n'
    '    speed)   python3 padspeed.py "$2" ;;\n'
    '    menu)    ROOT="$ROOT" JOB_WPID=0 python3 menuwalk.py "$2" $3 2>&1 ;;\n'
    '    film)    bash ' + P.win_to_wsl(HERE) + '/pad2078_film.sh "$ROOT" "$2" "$3" ;;\n'
    '    rules)   grep -a "^.nbts.*cmd=41" "$PAD_LOGDIR/gzwatch.log" ;;\n'
    '    lanes)   python3 ' + P.win_to_wsl(HERE) + '/pad2844_lane.py "$ROOT" "$2" "$3" ;;\n'
    '    audio)   cp "$ROOT/dump/audio.raw" "$2/audio.raw"; cat "$ROOT/dump/audio.fmt"; cp "$ROOT/dump/pad_crashes/hangs.log" "$2/" 2>/dev/null ;;\n'
    '    login)   python3 ' + P.win_to_wsl(HERE) + '/pad2844_login.py "$ROOT" 2 INSOMNIA "$2" ;;\n'
    '    guided)  LIST="$(python3 -c \'import gameinfo; print(gameinfo.table("switch_list.txt"))\')"; '
    'pad_gsleep() { sleep "$1"; }; eval "$(sed -n "/^job_guided_setup() {/,/^}/p" rigjob.sh)"; '
    'job_guided_setup 0 && echo "left Guided Setup" ;;\n'       # PAD-2844: a title's first boot on this slot
    '    swlist)  cat "$(python3 -c \'import gameinfo; print(gameinfo.table("switch_list.txt"))\')" ;;\n'
    '    modelog) bash riglock.sh use %(slot)s ' + TICKET + ' battle proof >/dev/null 2>&1; cat')

S3_HELPER = """#!/bin/bash
S=%(s3)s
SD=/var/tmp/pad-s3/slot%(slot)s
cd "$S" || exit 9
case "$1" in
    shot)    f=$(ls "$SD/frames" 2>/dev/null | sed 's/[^0-9]//g' | sort -n | tail -2 | head -1)
             [ -n "$f" ] && cp "$SD/frames/frame_$f.png" "$2" ;;
    coin)    python3 - %(slot)s <<'PY'
import sys, time, s3press as P
slot = int(sys.argv[1])
for _ in range(8):                       # Guided Setup, or a page of it the walk opened by mistake: out of it
    f = P.newest_frame(slot)
    if f and P.is_guided_setup(f):
        P.guided(slot)
    elif f and P.highlighted_row(f) is not None:
        P.press(slot, P.BACK)
    else:
        break
    time.sleep(6)
PY
             python3 s3press.py gamesetup %(slot)s >/dev/null 2>&1; python3 s3press.py coin %(slot)s 4 ;;
    plunge)  python3 s3press.py plunge %(slot)s && echo launched ;;
    drain)   python3 s3press.py drain %(slot)s ;;
    press)   python3 s3press.py sw %(slot)s "$2" "$3" ;;
    both)    python3 s3press.py sw %(slot)s "$2" "$4" & python3 s3press.py sw %(slot)s "$3" "$4"; wait ;;
    swlist)  python3 -c 'import json,sys; [print(0, 0, 0, 0, n) for n in json.load(open(sys.argv[1]))]' "$SD/switches.json" ;;
    modelog) cat "$SD/connectivity.up/dump/mode.log" 2>/dev/null ;;
    ps)      ps -eo pid,etime,args | grep -E "pad-s3/slot%(slot)s[/ ]" | grep -v grep | cut -c1-160 ;;
esac
"""


class S3Rig(P.Rig):
    """The Spike 3 slot's run, as Try it starts it (s3run.sh --window: --bridge --bus); switches pressed by name."""

    def __init__(self, slot, out):
        self.slot, self.out, self.seen = slot, out, 0
        self.win = os.path.join(out, "pad2251_s3.sh")
        with open(self.win, "w", encoding="utf-8", newline="\n") as f:
            f.write(S3_HELPER % {"slot": slot, "s3": P.win_to_wsl(os.path.join(REPO, "tools", "spike3_emu"))})
        self.sh = P.win_to_wsl(self.win)


WANT = {"left": ("LEFT FLIPPER BUTTON", "LEFT FLIPPER"), "right": ("RIGHT FLIPPER BUTTON", "RIGHT FLIPPER"),
        "start": ("START BUTTON",), "action": ("ACTION BUTTON", "FIRE BUTTON", "LAUNCH BUTTON")}


def buttons(text, by_name=False):
    by = {}
    for line in text.splitlines():
        f = line.split(None, 4)
        if len(f) >= 5 and f[0].isdigit():
            by.setdefault(f[4].strip().upper(), f[4].strip().upper() if by_name else int(f[0]))
    return {k: next((by[n] for n in names if n in by), None) for k, names in WANT.items()}


_NOT_PLAY = re.compile(r"(?i)trough|shooter|plunger|tilt|slam|coin|door|button|start|launch|flipper|eos|service|"
                       r"menu|select|enter|back|volume|dip|interlock|buy|jam|memory|ground|ticket|opto")


def play_switches(text, by_name=False):
    """The title's playfield switches (its switch list less the cabinet's, the trough's and the optos)."""
    out = []
    for line in text.splitlines():
        f = line.split(None, 4)
        if len(f) >= 5 and f[0].isdigit() and not _NOT_PLAY.search(f[4]):
            out.append(f[4].strip().upper() if by_name else int(f[0]))
    return sorted(set(out), key=str)


R21 = None
if "--r21" in sys.argv:
    R21 = dict(ko=1, balls=3, wait=2, speed=100, skip=0, film=1, tour=0)
    R21.update((k, int(v)) for k, v in (x.split("=") for x in sys.argv[sys.argv.index("--r21") + 1].split(",") if x))
R22 = None
if "--r22" in sys.argv:
    R22 = dict(win="112", how="kkt", film="1", p1="", p2="")
    R22.update(x.split("=") for x in sys.argv[sys.argv.index("--r22") + 1].split(",") if x)
R23 = "--r23" in sys.argv
if R23:
    import pad2078_r23 as R23M
    R23M.args(sys.argv[sys.argv.index("--r23") + 1])
R26 = "--r26" in sys.argv                            # round 26's go the same way through this script as round 23's
if R26:
    import pad2078_r26 as R23M
    R23M.args(sys.argv[sys.argv.index("--r26") + 1])
    R23 = True
SOUNDS = "--sounds" in sys.argv                       # no battle: one mode a shot starts, with four sounds of its own
TOUR = bool(R23 and R23M.R["tour"] or R22 or (R21 and R21["tour"]))
SLOW = 0.25                                          # the film's game speed


def r21_end(rig, find, wait, shot, say, result, sws, L, R, out):
    """PAD-2078 round 21: the last hit or the time, the drain, the winner's moment, the victory, the game's end."""
    import threading
    checks = result["checks"] = []
    result["round1"] = wait(r"battle: round 1 - ", 90)[0]
    time.sleep(2)
    for _ in range(3):
        if "launched" in rig("plunge"):
            break
        time.sleep(2)
    time.sleep(4)
    gi = result["gi"] = {"round": rig("gi").splitlines()}
    if R21["film"]:
        say("slow:", rig("speed", SLOW).strip()[-80:])
    films = []
    if R21["film"] and R21["ko"]:
        films.append(threading.Thread(target=rig, args=("film", P.win_to_wsl(os.path.join(out, "film")), 110),
                                      kwargs={"timeout": 200, "tries": 1}))
        films[0].start()
    end = None
    if R21["ko"]:
        for sw in sws * 3:
            rig("press", sw, 120)
            end = find(r"battle: the end", 0.1)[0]
            if end:
                break
            if R21["tour"] and not result.get("tour_home") and find(r"battle: round 1 goes to", 0.1)[0]:
                for _ in range(30):                      # round 1's balls down, one back in the lane, then round 2
                    rig("drain")
                    result["tour_home"] = find(r"battle: the ball is home", 0.5)[0]
                    if result["tour_home"]:
                        break
                wait(r"battle: round 2 - ", 60)
                rig("plunge")
                time.sleep(4)
    else:
        for rnd in (1, 2, 3):                        # nobody hits a thing; the drained ball starts the next round
            t0 = time.time()
            while time.time() - t0 < 90:
                ln = find(r"battle: round %d over|battle: the end" % rnd, 1)[0]
                if ln:
                    break
            if rnd < 3:
                t0 = time.time()
                while time.time() - t0 < 90 and not find(r"battle: round %d - \d+ s" % (rnd + 1), 1)[0]:
                    rig("drain")
                rig("plunge")
        end = ln or wait(r"battle: the end", 60)[0]
    result["end"] = end
    checks.append(("the fight ended", bool(end)))
    if not end:
        return 1
    if not R21["film"]:
        shot("draining")
    gi["finale"] = rig("gi").splitlines()
    home = None
    for _ in range(40):
        rig("drain")
        home = find(r"battle: the balls are home", 0.5)[0]
        if home:
            break
    result["home"] = home
    checks.append(("the balls drained first", bool(home)))
    if not R21["film"]:
        shot("winner")
    result["victory"] = wait(r"battle: the victory screen", 90)[0]
    checks.append(("then the victory screen", bool(result["victory"])))
    gi["victory"] = rig("gi").splitlines()
    if not R21["film"]:
        shot("victory")
    if R21["skip"]:
        time.sleep(1.2)
        rig("both", L, R, 200)
        ln = result["over"] = wait(r"a player skips the (?:ending|game's end)", 10)[0]
        checks.append(("both flippers skip it", bool(ln)))
    for t in films:
        t.join()
    if R21["film"]:
        rig("speed", 1)
    result["over"] = (result.get("over") if "battle: over" in (result.get("over") or "") else None) or wait(r"battle: over", 150)[0]
    checks.append(("the game is over", bool(result["over"]) and "did not end" not in result["over"]))
    log = rig("modelog")
    log = log[log.rfind("[pad] port "):]              # a Spike 3 slot keeps the runs before in the same file
    at = {k: re.search(r"^\s*(\d+) .*battle: " + k, log, re.M) for k in ("the victory screen", "over")}
    late = (int(at["over"].group(1)) - int(at["the victory screen"].group(1)) if all(at.values()) else 10 ** 6)
    m = [re.search(r"^\s*(\d+) .*battle: " + k, log, re.M) for k in ("the balls are home", "the victory screen")]
    checks.append(("the winner glows first", all(m) and int(m[1].group(1)) - int(m[0].group(1)) >= 1000 * R21["wait"] - 50))
    # a ball the game's own save had put back in the lane has no drain to end on: the battle ends the game itself
    lane = "the last ball waits in the shooter lane" in log
    checks.append(("the match follows at once", late < 1000 * max(8, 400 / R21["speed"]) + 6000
                   and (lane or "no end of ball came" not in log)))
    time.sleep(6)
    shot("after")
    time.sleep(12)
    shot("after_b")
    gi["after"] = rig("gi").splitlines()
    for k, v in gi.items():
        say("  GI %-8s %s" % (k, "  ".join(v[1:9])))
    for c in checks:
        say("  %-26s %s" % (c[0], "ok" if c[1] else "FAILED"))
    return 0 if all(c[1] for c in checks) else 1


def ally_art(folder):
    """Drawn here (nothing of anyone's): for each side's first ally a portrait, a standing GIF, a special move GIF, a sound."""
    import math
    import wave
    from PIL import Image, ImageDraw
    os.makedirs(folder, exist_ok=True)

    def bot(col, ang, glow):
        im = Image.new("RGBA", (300, 420), (0, 0, 0, 0))
        d = ImageDraw.Draw(im)
        dark = tuple(c // 2 for c in col)
        if glow:
            for r in range(5):
                d.ellipse((150 - 60 - r * 22 * glow, 40 - r * 14 * glow, 150 + 60 + r * 22 * glow, 330 + r * 14 * glow),
                          outline=(255, 255, 160, 230 - r * 40), width=7)
        for x in (100, 170):
            d.rounded_rectangle((x, 290, x + 34, 405), 10, fill=dark, outline="black", width=4)
        d.rounded_rectangle((80, 150, 220, 300), 24, fill=col, outline="black", width=5)
        d.rounded_rectangle((105, 50, 195, 135), 20, fill=col, outline="black", width=5)
        d.rounded_rectangle((118, 76, 182, 100), 8, fill=(255, 255, 160) if glow else (30, 40, 60))
        d.rectangle((138, 190, 162, 250), fill="white")
        d.rectangle((120, 208, 180, 232), fill="white")
        for sx, s in ((80, -1), (220, 1)):
            a = math.radians(ang)
            d.line((sx, 175, sx + s * 75 * math.cos(a), 175 - 95 * math.sin(a)), fill=dark, width=26)
        return im
    got = []
    for n, col in ((1, (70, 210, 130)), (2, (80, 150, 240))):
        bot(col, -30, 0).crop((60, 30, 240, 260)).save(os.path.join(folder, "ally%d_portrait.png" % n))
        for tag, frames in (("stand", [bot(col, -60 + 12 * math.sin(k * math.pi / 4), 0) for k in range(8)]),
                            ("special", [bot(col, 20 + 60 * k / 7, 0.3 + k / 7) for k in range(8)])):
            frames[0].save(os.path.join(folder, "ally%d_%s.gif" % (n, tag)), save_all=True, append_images=frames[1:],
                           duration=100, loop=0, disposal=2)
        with wave.open(os.path.join(folder, "ally%d.wav" % n), "wb") as w:
            w.setparams((1, 2, 44100, 0, "NONE", ""))
            w.writeframes(b"".join(int(9000 * math.sin(k / 44100 * 6.283 * (400 + 300 * n + k / 60))).to_bytes(2, "little", signed=True)
                                   for k in range(22050)))
        got.append(dict(picture="battle/ally%d_portrait.png" % n, stand="battle/ally%d_stand.gif" % n,
                        special="battle/ally%d_special.gif" % n, sound="battle/ally%d.wav" % n))
    for s, cols in enumerate((((220, 90, 60), (90, 120, 230), (160, 90, 210), (60, 170, 180)),
                              ((230, 180, 50), (230, 120, 180), (200, 80, 40), (140, 150, 160)))):
        for i, col in enumerate(cols):                   # the fighters picked, so the pictures tell them apart
            bot(col, -40, 0).crop((40, 30, 260, 300)).save(os.path.join(folder, "f%d_%d.png" % (s, i)))
            bot(col, -40, 0).save(os.path.join(folder, "f%d_%d_idle.png" % (s, i)))
            bot(col, 60, 0.8).save(os.path.join(folder, "f%d_%d_special.png" % (s, i)))
    return got


def r22_play(rig, find, wait, shot, film, result, sws, out):
    """PAD-2078 round 22: the tournament, each round to the player it is meant for, then its victory."""
    checks = result["checks"] = []
    say, whose, played = P.say, {}, []
    for by in (1, 2):
        whose.update((int(x) if x.isdigit() else x.upper(), by) for x in R22["p%d" % by].split("+") if x)
    sws = list(whose) or sws
    for rnd in (1, 2, 3):
        ln, m = find(r"battle: round %d - \d+ s|battle: the end" % rnd, 120)
        if not ln or "the end" in ln:
            say("  round %d is not played: %s" % (rnd, (ln or "").strip()[-120:]))
            break
        played.append(rnd)
        time.sleep(2)
        for _ in range(3):
            if "launched" in rig("plunge"):
                break
            time.sleep(2)
        want, how = int(R22["win"][rnd - 1]), R22["how"][rnd - 1]
        hits, over, health, ally = 0, None, None, rnd != 1
        t0, k = time.time(), 0
        while time.time() - t0 < 150 and not over:
            sw = sws[k % len(sws)]
            k += 1
            if sw in whose and whose[sw] != want:
                continue
            if how == "t" and hits >= 3 or rnd == 1 and hits >= 2 and not ally:
                time.sleep(0.5)
            else:
                rig("press", sw, 120)
            while True:
                ln, m = find(r"battle: (.+) loses \d+ \((a .*hit)\) - health (\d+) / (\d+)|battle: round %d (?:goes to|is a draw)|"
                             r"battle: the end|battle: player (\d)'s ally .+ comes in" % rnd, 0.3)
                if not ln:
                    break
                if m.group(5):
                    if not ally and R22["film"] == "1":
                        time.sleep(7)                    # it comes in every 10 s: the next time is filmed
                        rig("speed", SLOW)
                        film("ally", 24)
                        rig("speed", 1)
                    elif not ally:
                        time.sleep(0.6)
                        shot("ally")
                    ally = True
                elif m.group(3):
                    now = (int(m.group(3)), int(m.group(4)))
                    by = 1 if now[1] < (health or (10 ** 6, 10 ** 6))[1] and (health is None and now[0] > now[1]
                                                                              or health and now[0] == health[0]) else 2
                    whose[sw], health = by, now
                    hits += by == want
                else:
                    over = ln
                    break
            if hits == 2 and rnd == 1 and not result.get("fight_shot"):
                result["fight_shot"] = True
                shot("fight")
        result["round%d_over" % rnd] = over
        say("  round %d: %s" % (rnd, (over or "(not over)").strip()[-110:]))
        if over and "the end" in over:
            break
        if rnd < 3:
            t0 = time.time()
            while time.time() - t0 < 120:
                rig("drain")
                ln, m = find(r"battle: tournament round %d - |battle: the end" % (rnd + 1), 0.6)
                if ln:
                    if "the end" in ln:
                        result["end"] = ln
                    break
            if result.get("end"):
                break
            time.sleep(1.2)
            shot("card%d" % (rnd + 1))
    result["played"] = played
    checks.append(("all three rounds played", played == [1, 2, 3]))
    if not result.get("end"):
        result["end"] = wait(r"battle: the end", 60)[0]
    for _ in range(40):
        rig("drain")
        if find(r"battle: the balls are home", 0.5)[0]:
            break
    if R22["film"] == "1":
        rig("speed", SLOW)
    result["victory"] = wait(r"battle: the victory screen", 90)[0]
    if R22["film"] == "1":
        film("victory", 50)
        rig("speed", 1)
    else:
        for k in range(8):
            shot("victory%d" % k)
            time.sleep(0.4)
    result["over"] = wait(r"battle: over", 150)[0]
    log = rig("modelog")
    log = log[log.rfind("[pad] port "):]
    wins = [R22["win"].count(x) for x in "12"]
    for i, x in enumerate(R22["win"]):
        checks.append(("round %d is player %s's" % (i + 1, x),
                       bool(re.search(r"tournament round %d - .+: player %s's" % (i + 1, x), log))))
    checks.append(("won %d-%d on rounds" % tuple(wins), "wins the tournament (rounds %d-%d)" % tuple(wins) in log))
    checks.append(("three buildings", "three buildings, a loser through each" in log))
    checks.append(("the allies came in", "'s ally" in log and "comes in" in log))
    checks.append(("the game is over", bool(result["over"]) and "did not end" not in result["over"]))
    time.sleep(8)
    shot("after")
    for c in checks:
        say("  %-28s %s" % (c[0], "ok" if c[1] else "FAILED"))
    return 0 if all(c[1] for c in checks) else 1


def sound_mode(project, game, ver, say):
    """A mode with its own start, shot and end sound and music, each at a pitch of its own (a build whose start menu
    cannot offer the battle carries them the same way)."""
    from pinball_decryptor.plugins.stern import mode_project as MP
    import pad2078_r26 as T
    prof = MP.profile_for_card(game, ver)
    spec = MP.blank_spec(prof, "SOUND TEST")
    # one plain target starts it (a loop or a ramp may need two switches, or start one of the game's own modes)
    spec.start_shot = next((x[0] for x in prof.shots if "target" in x[0].lower()), spec.start_shot)
    spec.scoring_shots = [n for n in (x[0] for x in prof.shots) if n != spec.start_shot]   # a ramp needs two switches: score on any
    spec.start_count, spec.seconds, spec.countdown = 1, 20, False
    files = (("sound_start", 660, 1), ("sound_shot", 1100, 1), ("end_sound", 1760, 1), ("music", 440, 4))
    if "--no-music" in sys.argv:                      # a card whose image.bin leaves no room for a mode's music
        files = files[:3]
    for key, _hz, _secs in files:
        setattr(spec, key, key + ".wav")
    slug, spec = MP.new_mode(project, spec=spec)
    for key, hz, secs in files:
        T.tone(os.path.join(project, "modes", slug, key + ".wav"), hz, secs)
    say("sound mode:", slug, "started by", spec.start_shot, "scoring", spec.scoring_shots)
    return spec.start_shot


def nearest_first(sws, swl, shot):
    """*sws* with the switches named most like *shot* first: the mode starts before a sweep starts a multiball of
    the game's own (Turtles)."""
    words = set(shot.lower().split())
    names = {int(f[0]): set(re.findall(r"[a-z0-9]+", f[4].lower()))
             for f in (ln.split(None, 4) for ln in swl.splitlines()) if len(f) >= 5 and f[0].isdigit()}
    return sorted(sws, key=lambda sw: -len(words & names.get(sw, set())))


def sound_run(rig, b, sws, say, keep):
    """A game, a ball, every playfield switch in turn until the mode has started and ended: its sounds' log lines."""
    time.sleep(45)
    for _ in range(3):
        rig("coin")
    time.sleep(3)
    rig("press", b["start"], 200)
    time.sleep(12)
    said, t0 = [], time.time()
    say("plunge:", rig("plunge").strip()[-80:])
    while time.time() - t0 < 150:
        for sw in sws:
            rig("press", sw, 120)
            time.sleep(0.25)
            new = rig.new_lines()
            keep.extend(new)
            said += [x for x in new if "own sound" in x or "sound swap" in x or "SOUND TEST" in x]
        if any("own sound: end" in x or "ended" in x for x in said):
            break
        rig("plunge")
    time.sleep(6)
    said += [x for x in rig.new_lines() if "own sound" in x or "sound swap" in x or "SOUND TEST" in x]
    for x in said:
        say("  " + x.strip()[:200])
    swaps = {m.group(1) for x in said for m in [re.search(r"sound swap: request (\d+) .*took", x)] if m}
    say("swapped in:", sorted(swaps))
    return 0 if len(swaps) >= 3 else 1


def main():
    out = os.path.abspath(sys.argv[1])
    slot = sys.argv[sys.argv.index("--slot") + 1] if "--slot" in sys.argv else ""
    card = sys.argv[sys.argv.index("--card") + 1]
    ver = sys.argv[sys.argv.index("--version") + 1] if "--version" in sys.argv else ""
    s3 = "spike3" in card.lower()                    # parity: dispatch, each era's rig has its own tools
    if not slot.isdigit() or (not s3 and slot not in ("1", "2", "3", "4", "5")):
        print("refused: --slot must be a rig slot of your own (Spike 2: 1 to 5; Spike 3: s3slot.sh free)")
        return 2
    os.makedirs(out, exist_ok=True)
    sys.path.insert(0, REPO)
    say = P.say
    result = {"card": os.path.basename(card)}
    # parity: each era's rig has its own helper; both run in the slot the app is told
    rig = S3Rig(slot, out) if s3 else P.Rig(slot, out)
    scratch = P.rig_scratch.make("pad2251rig-")
    project = os.path.join(scratch, "Battle Extract")
    os.makedirs(os.path.join(project, "modes"))
    P.PROJ.make(project, "Right scoop", media=False)
    if "--r26" in sys.argv:                          # the battle alone: an older version may refuse the video mode
        for name in os.listdir(os.path.join(project, "modes")):
            path = os.path.join(project, "modes", name)
            shutil.rmtree(path) if os.path.isdir(path) else os.remove(path)
    with open(os.path.join(project, ".extract_source.json"), "w", encoding="utf-8") as f:
        json.dump({"input_path": card, "input_name": os.path.basename(card), "card_version": ver}, f)
    from pinball_decryptor.plugins.stern import battle_build as BB, split_battle as SB
    if "--before" in sys.argv:
        old = os.path.abspath(sys.argv[sys.argv.index("--before") + 1])
        BB.source_file = lambda: old
    SB.set_on(project, True)
    game, port_text = BB.game_and_port(project)
    d = SB.load(project, game, port_text)
    d["idle"] = 0                                    # the proof presses switches, not always a flipper: no auto quit
    if "--r20" in sys.argv:                          # PAD-2078 round 20: one colour a player, helper text, the tournament
        d.update(simple_on=True, simple_colors=["#00ff00", "#ff4040"], helper_on=True,
                 helper=["SHOOT FOR GREEN SHOTS", "SHOOT FOR RED SHOTS"], tournament=True)
    if R21:
        d.update(damage=50, health=20 if R21["ko"] else 1000, win_wait=R21["wait"], win_speed=R21["speed"],
                 tournament=bool(R21["tour"]))
        d["combo"]["on"] = False
        for r in d["rounds"]:
            r.update(seconds=75 if R21["ko"] else 12, balls=R21["balls"], add_balls=0)
    if R22:
        d.update(damage=50, health=300, power=1, tournament=True, allies_on=True)
        d["combo"]["on"] = False
        for r in d["rounds"]:
            r.update(seconds=45, balls=1, add_balls=0, lit="all", swap=[], bonus=0, bonus3=0, bonus4=0)
        for side, art in zip(d["allies"], ally_art(os.path.join(project, "battle"))):
            side[0].update(art, trigger="time", tvalue=10, kind="drain", uses=3)
        for k, side in enumerate(d["fighters"]):
            for i, f in enumerate(side[:4]):
                f["picture"] = "battle/f%d_%d.png" % (k, i)
                f["sprite"] = dict(f.get("sprite") or {}, idle="battle/f%d_%d_idle.png" % (k, i),
                                   special="battle/f%d_%d_special.png" % (k, i))
    if R23:
        sides23 = R23M.setup(SB, d, [n for n, _ in SB.port_shots(port_text)],
                             *([os.path.join(project, "battle")] if R26 else []))
    SB.save(project, d)
    if R23 and R23M.R["play"]:                       # the operator's rows, as the Service menu tab saves them (1-based)
        from pinball_decryptor.plugins.stern import service_menu as SM
        SM.save(project, {"values": {k: R23M.R["play"] - (R23M.R["min"] or 1) + 1
                                     for k in ("battle_rounds", "battle_trounds")}})
        result["rows"] = [SM.load(project)["values"], SB.row_keys_of(project)]
        say("operator rows:", result["rows"])
    if R21:
        d = SB.load(project, game, port_text)
        say("r21:", R21, {k: d[k] for k in ("health", "damage", "win_wait", "win_speed", "victory")},
            [r["seconds"] for r in d["rounds"]])
    if SOUNDS:
        SB.set_on(project, False)
    say("battle built:", BB.refresh(project, log=say), game)
    if SOUNDS:
        sound_start = sound_mode(project, game, ver, say)
    name = (d.get("title") or "SPLIT FLIPPER BATTLE").upper()
    result.update(game=game, title=name,
                  fighters=[[x.get("name") for x in side] for side in d.get("fighters", [])])
    with open(os.path.expandvars(r"%APPDATA%\pinball_decryptor\settings.json"), encoding="utf-8") as f:
        codes = json.load(f).get("preview_codes", [])
    launcher = os.path.join(scratch, "launch2251.py")
    with open(launcher, "w", encoding="utf-8") as f:
        text = P.LAUNCHER % REPO
        if R26:
            text = R23M.launcher(text)
        if "--before" in sys.argv:                       # the app builds the battle again as Try it starts
            text = text.replace("sys.exit(host.main())", "from pinball_decryptor.plugins.stern import battle_build as _bb\n"
                                "    _bb.source_file = lambda: %r\n    sys.exit(host.main())" % old)
            assert "_bb.source_file" in text
        f.write(text)
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern", "preview_codes": codes,
                   "emulate_card": card, "manufacturers": {"stern": {"extract_output": project,
                                                                     "write_assets": project}}}, f)
    cfgdir = os.path.join(scratch, "cfg", "pinball_decryptor")
    os.makedirs(cfgdir, exist_ok=True)
    with open(os.path.join(cfgdir, "audio_ctl.json"), "w", encoding="utf-8") as f:
        json.dump({"gain": 0.0, "muted": True}, f)
    tmp = os.path.join(scratch, "tmp")
    os.makedirs(tmp, exist_ok=True)
    env = {"PYTHONPATH": site.getusersitepackages(), "TEMP": tmp, "TMP": tmp, "PAD_UI_NO_RIG": "",
           "PAD_UI_NO_PREREQS": "1", "PAD_SLOT": slot, "PAD_TICKET": "", "PAD_LABEL": TICKET,
           "PAD_HIDDEN": "1", "PAD_AUDIO": "0", "PAD_PWLIB": r"C:\tmp\pwlib"}
    if R23:                                          # the node bus's flipper rules, in the slot's own log
        env.update(PAD_NB_TRACE="1", WSLENV="PAD_NB_TRACE")
    proc, url = P.webui_shot.start_server(settings, scratch, app_cmd=[sys.executable, launcher], extra_env=env)
    say("server", url.split("?")[0], "scratch", scratch)
    with open(os.path.join(out, "url.txt"), "w", encoding="utf-8") as f:      # to stop its game by hand
        f.write(url)
    rc, keep, pos, n_shot = 1, [], [0], [0]
    api, state = P.webui_shot.api, P.webui_shot.state

    def shot(tag):
        n_shot[0] += 1
        rig.shot("%02d_%s.png" % (n_shot[0], tag))

    def film(tag, secs):
        return rig("film", P.win_to_wsl(os.path.join(out, "film_" + tag)), secs, timeout=secs + 90, tries=1)

    def find(pat, secs):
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
        say("  %-30s %s" % (pat[:30], (ln or "(not seen)").strip()[-150:]))
        return ln, m

    try:
        api(url, "ui.pick_manufacturer", "stern")
        api(url, "ui.select_tab", "modes")
        time.sleep(3)
        if s3:                                           # parity: this slot's log keeps the runs before: past them
            rig.new_lines()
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
            if ts.get("state") in (None, "idle") and time.time() - t0 > 30 and int(time.time() - t0) % 30 < 10:
                api(url, "modes.tryit")                  # refused while the card is still being cached: again
            time.sleep(10)
        result["tryit"] = {"state": ts.get("state"), "reason": ts.get("reason")}
        if (ts.get("state") or "") != "live":
            return 2
        # the first-run card copy can take minutes; a boot whose line is missing (Avengers, twice) still has its entry:
        # the start menu below decides
        result["listed"] = wait(r"SOUND TEST" if SOUNDS else
                                r"battle: .+ on the Challenge list|battle: off|champion page 0 showed category 2|"
                                r"frames: the game built", 900)[0]   # a minute in, and no line: the log lost it
        if not result["listed"] or "battle: off" in result["listed"]:
            return 1
        for _ in range(12):                              # a card's first run: the list is still being written
            swl = rig("swlist")
            b = buttons(swl, s3)
            said = [m for m in (re.search(r"input: left flipper (\d+), right flipper (\d+)", ln) for ln in keep) if m]
            if said and not s3 and (b["left"], b["right"]) != tuple(int(x) for x in said[-1].groups()):
                time.sleep(5)                            # the list of the slot's last title: this one's is on its way
                continue
            if b["left"] and b["right"] and b["start"]:
                break
            time.sleep(5)
        sws = play_switches(swl, s3)
        result["buttons"], result["play_switches"] = b, sws
        say("buttons", b)
        if not (b["left"] and b["right"] and b["start"]):
            return 1
        if SOUNDS:
            rc = sound_run(rig, b, nearest_first(sws, swl, sound_start), say, keep)
            return rc
        L, R, S = b["left"], b["right"], b["start"]
        time.sleep(60)
        if not s3:
            left = rig("guided") or ""
            if "left" in left:
                say(left.strip())
                time.sleep(20)                           # its attract show starts
        shot("attract")
        for _ in range(3):
            rig("coin")
        time.sleep(3)
        rig("both", L, R, 3500)                          # both flipper buttons held: the start menu
        shot("start_menu")
        for k in range(4 if "--menu-idle" in sys.argv else 0):   # does the menu stay up with nothing pressed?
            time.sleep(0.6)
            shot("menu_idle%d" % (k + 1))
        shown, seen = None, set()
        entry = "SPLIT FLIPPER" if TOUR else name       # with a tournament, the folder of the two
        if R26 and R23M.R.get("p2"):                     # PAD-2844: player 2 logs in by phone
            import threading
            threading.Thread(target=lambda: say("login:", rig("login", 1200, timeout=1300, tries=1)), daemon=True).start()
            time.sleep(8)
        for k in range(60):
            if k in (9, 20, 35) and not seen:            # no menu yet (its first boot's setup page): asked again
                time.sleep(6)
                rig("both", L, R, 3500)
            rig("press", L, 150)
            time.sleep(1.2)
            if k in (0, 3, 8):
                shot("menu_press%d" % (k + 1))
            new = rig.new_lines()
            keep.extend(new)
            pos[0] = len(keep)
            for ln in new:
                m = re.search(r"MODE CHALLENGE shows (.+?)(?:, a folder.*)? \((\d+) of (\d+)", ln)
                m = m or re.search(r"challenge menu: (.+?) on the menu - picked", ln)
                if m:
                    shown = m.group(1)
                    seen.add(shown)
                elif re.search(r"challenge menu: .+ no longer picked", ln):
                    shown = None
            if shown and (shown.upper() == entry or TOUR and shown.upper() == "SPLIT FLIPPER TOURNAMENT"):
                entry = shown.upper()                    # (the folder, or on some games an entry of its own)
                break
        result["menu_seen"] = sorted(seen)
        shot("menu")
        if (shown or "").upper() != entry:
            return 1
        if entry == "SPLIT FLIPPER":                     # the tournament: Action opens, a flipper moves, Action takes it
            for sw in (b["action"], R, b["action"]):
                rig("press", sw, 150)
                time.sleep(1.2)
        rig("press", S, 200)
        result["picked"] = wait(r"battle: picked", 60)[0]
        result["begins"] = wait(r"battle: .+ begins", 120)[0]
        time.sleep(4)
        shot("select_p1")
        more = 0 if not TOUR else (R23M.R["play"] or R23M.R["n"]) - 1 if R23 else 2
        if not R23:                                      # (round 23 plays the first fighters, its dark names)
            rig("press", R, 150)
            time.sleep(1)
            shot("select_p1_moved")
        for _ in range(more):  # a tournament: one fighter a round each, in order
            rig("press", S, 150)
            time.sleep(1.2)
        rig("press", S, 150)
        result["p1"] = wait(r"battle: player 1 picks", 40)[0]
        time.sleep(1.5)
        if R22:
            shot("ally_pick")
            rig("press", S, 150)
            wait(r"battle: player 1's ally|battle: player 1 .*ally", 20)
            time.sleep(1)
        shot("select_p2")
        for _ in range(more):
            rig("press", S, 150)
            time.sleep(1.2)
        rig("press", S, 150)
        result["p2"] = wait(r"battle: player 2 picks", 40)[0]
        time.sleep(1.5)
        if R22:
            rig("press", S, 150)
            wait(r"battle: player 2's ally|battle: player 2 .*ally", 20)
            time.sleep(1)
        shot("place")
        filmed = R22 and R22["film"] == "1" or R23 and R23M.R["film"]
        if filmed:
            rig("speed", SLOW)
        vs = None
        if filmed:
            import threading
            vs = threading.Thread(target=film, args=("vs", 30))
            vs.start()
            time.sleep(1.5)
        rig("press", S, 500 if vs else 150)
        result["place"] = wait(r"battle: the fight is at|battle: .*intro", 40)[0]
        if R22 or R23:
            if filmed:
                vs.join()
                rig("speed", 1)
            else:
                for k in range(3):
                    time.sleep(1)
                    shot("vs%d" % k)
            if R23:
                R23M.R["action"], R23M.R["out"] = b["action"], P.win_to_wsl(out)
                if R26 and not s3:                       # PAD-2844: the shooter lane on the battle log's clock
                    import threading
                    threading.Thread(target=rig, args=("lanes", P.win_to_wsl(os.path.join(out, "lane.log")), 1500),
                                     kwargs={"timeout": 1600, "tries": 1}, daemon=True).start()
                rc = R23M.play(rig, find, wait, shot, film, result, swl, L, S, say, sides23, SLOW,
                               *([R, entry] if R26 else []))
                return rc
            rc = r22_play(rig, find, wait, shot, film, result, sws, out)
            return rc
        time.sleep(3)
        shot("intro")
        if R21:
            rc = r21_end(rig, find, wait, shot, say, result, sws, L, R, out)
            return rc
        done = False
        for rnd in (1, 2, 3):
            ln, m = find(r"battle: round %d - |battle: the end" % rnd, 240)
            say("  round %d:" % rnd, (ln or "(not seen)").strip()[-140:])
            result["round%d" % rnd] = ln
            if not ln or "the end" in ln:
                done = bool(ln)
                break
            time.sleep(3)
            for _ in range(3):
                if "launched" in rig("plunge"):
                    break
                time.sleep(2)
            shot("round%d_start" % rnd)                  # before the hits: they can knock a side out
            for k, sw in enumerate(sws):
                rig("press", sw, 120)
                time.sleep(0.4)
                if k == len(sws) // 2:
                    shot("round%d" % rnd)
            shot("round%d_scored" % rnd)
            t1 = time.time()
            while time.time() - t1 < 200:                # drain until the round is over
                ln, _m = find(r"battle: round %d over|battle: the end" % rnd, 6)
                if ln:
                    result["round%d_over" % rnd] = ln
                    break
                rig("drain")
            time.sleep(2)
            shot("round%d_over" % rnd)
        if not done:
            result["end"] = wait(r"battle: the end", 300)[0]
        for k in range(4):
            time.sleep(4)
            shot("ending_%d" % k)
        result["over"] = wait(r"battle: over", 120)[0]
        time.sleep(8)
        shot("after")
        rc = 0 if result.get("p2") and result.get("over") else 1
        return rc
    finally:
        log = rig("modelog")
        with open(os.path.join(out, "mode.log"), "w", encoding="utf-8") as f:
            f.write(log)
        result["battle_lines"] = [x for x in log.splitlines() if "battle:" in x or "flippers:" in x][-120:]
        result["ties"] = [x for x in log.splitlines() if "inserts tied" in x or "flippers by button" in x]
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


if __name__ == "__main__":
    sys.exit(main())
