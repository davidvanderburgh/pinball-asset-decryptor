"""PAD-2078 round 26's scenarios for proof_pad2251_rig.py --r26 <key=value,...>: the countdown and time-up sounds, the
flashing timer, the dark GI, the tiebreaker and the tournament's one building. The same file drives an older checkout
(copied beside its proof_pad2251_rig.py) for the shots of how it was: what that engine does not know is left out.

tour=1       the tournament (0: the normal battle)        n=2      rounds
secs=15      seconds a round                              wins=12  who is hit for each round's win (0: nobody hits)
tie=p1.p2    one battle after the other in the one boot, each tiebreaker decided so: p1 p2 (first after ATTACK),
             e1 e2 (too soon), same (both at once, then p1), none (nobody presses), tilt; x: no tiebreaker expected
film=1       slow motion of the first battle's VS screen, last seconds, tiebreaker and victory
end=3        1: countdown and time-up sound, 2: dark GI       quick=1  short tiebreaker texts, ATTACK in 3 to 5 s
music=4      the machine on that Music Mode, the battle with music of its own in modes 1 and 5
song=125     and the game's sound of that number has a file of its own in that Music Mode
mb=2         balls in play each round
tmusic=1     music (660 Hz) for the tiebreaker alone; 2: round 1 440, tiebreaker 660 and in mode 5 990, ending 1320 Hz
own=0          with song=: the song itself stays the game's (only the Music Mode has a file)
edge=1       PAD-2844: the ball drains about when the round's time runs out: before it, then after it, turn about
boost=8      PAD-2844: the countdown and time-up sounds play that many dB louder; cues=1: GET READY's and ATTACK's sounds
p2=1         PAD-2844: player 2 is logged in to Insider Connected, as by phone, from the attract on
fv=1         round 28: every fighter freezes 5 s, its bar fills at 10; in the tournament 2 s, 5 and size 60
"""
import os
import re
import threading
import time

R = dict(tour=1, n=2, secs=15, wins="12", tie="p1", film=0, end=3, quick=1, play=0, min=0, music=0, song=-1, own=1, mb=1, tmusic=0, fv=0, edge=0, p2=0, boost=0, cues=0)
WORDS = ("wins", "tie")
SIDES = (("Maser target", "Powerline left", "Left ramp", "Top spinner"),
         ("Shield target left", "Shield target center", "Godzilla target"))
LONG = (("MECHAGODZILLA (SHOWA)", "SPACEGODZILLA", "KIRYU SAGA", "SHIN GODZILLA", "BIOLLANTE"),
        ("DESTOROYAH THE LAST", "MECHA-KING GHIDORAH", "GIGAN", "MEGAGUIRUS", "MONSTER X"))


def args(text):
    R.update((k, v if k in WORDS else int(v)) for k, v in (x.split("=") for x in text.split(",") if x))


def monster(col, seed, glow=0.0, flip=False):
    """A made-up monster, drawn here: tail, legs, body, back plates, head."""
    import random
    from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageOps
    rnd, s = random.Random(seed), 2
    im = Image.new("L", (420 * s, 520 * s), 0)
    d = ImageDraw.Draw(im)
    P = lambda *p: [(x * s, y * s) for x, y in p]                                                       # noqa: E731
    d.polygon(P((150, 330), (20, 470), (4, 500), (60, 498), (210, 430)), fill=255)                      # tail
    for x in (150, 235):
        d.polygon(P((x, 340), (x - 12, 490), (x - 22, 512), (x + 74, 512), (x + 62, 480), (x + 66, 340)), fill=255)
    d.ellipse([130 * s, 170 * s, 310 * s, 430 * s], fill=255)
    d.polygon(P((180, 240), (205, 90), (285, 90), (300, 240)), fill=255)
    d.polygon(P((205, 60), (270, 38), (345, 78), (372, 100), (366, 122), (300, 140), (215, 130)), fill=255)   # head
    d.polygon(P((285, 215), (372, 232 - 60 * glow), (380, 254 - 60 * glow), (292, 262)), fill=255)       # arm
    for k in range(7):                                                                                   # back plates
        y, h = 110 + k * 42, 34 + rnd.random() * 36
        x = 200 - 62 * (k / 6)
        d.polygon(P((x + 14, y), (x - h, y - 18), (x + 6, y + 38)), fill=255)
    for k in range(3):
        d.polygon(P((222 + k * 14, 50), (214 + k * 14 - rnd.randint(4, 26), 8), (240 + k * 14, 44)), fill=255)
    shape = im.resize((420, 520), Image.LANCZOS)
    light = Image.linear_gradient("L").rotate(140).resize((420, 520))
    skin = ImageOps.colorize(light, [c // 6 for c in col], [min(255, int(c * 1.15) + 30) for c in col])
    noise = Image.effect_noise((105, 130), 70).resize((420, 520), Image.BICUBIC)
    skin = Image.blend(skin, ImageChops.multiply(skin, ImageOps.colorize(noise, "black", "white")), 0.55)
    out = Image.new("RGBA", (420, 520), (0, 0, 0, 0))
    if glow:
        halo = shape.filter(ImageFilter.GaussianBlur(22)).point(lambda v: int(v * glow))
        out.paste(Image.new("RGBA", out.size, (120, 220, 255, 255)), (0, 0), halo)
    body = skin.convert("RGBA")
    body.putalpha(shape)
    out = Image.alpha_composite(out, body)
    ImageDraw.Draw(out).ellipse([306, 74, 322, 86], fill=(255, 240, 120, 255))
    return ImageOps.mirror(out) if flip else out


def art(folder, fighters):
    """Pictures for every fighter that can be picked, so the shots show figures and not name cards."""
    os.makedirs(folder, exist_ok=True)
    for s, side in enumerate(fighters):
        for i, f in enumerate(side[:9]):
            col = tuple(int((f.get("color") or "#808080")[k:k + 2], 16) for k in (1, 3, 5))
            col = tuple(max(60, c) for c in col)
            for tag, im in (("", monster(col, s * 20 + i, 0, s == 1).crop((60, 0, 400, 400))), ("_idle", monster(col, s * 20 + i, 0, s == 1)),
                            ("_special", monster(col, s * 20 + i, 1.0, s == 1))):
                im.save(os.path.join(folder, "m%d_%d%s.png" % (s, i, tag)))
            f["picture"] = "battle/m%d_%d.png" % (s, i)
            f["sprite"] = dict(f.get("sprite") or {}, idle="battle/m%d_%d_idle.png" % (s, i),
                               special="battle/m%d_%d_special.png" % (s, i))


def tone(path, hz, secs=20, rate=44100):
    import math
    import struct
    import wave
    with wave.open(path, "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(rate)
        one = [int(6000 * math.sin(2 * math.pi * hz * k / rate)) for k in range(rate)]
        w.writeframes(b"".join(struct.pack("<hh", v, v) for v in one) * secs)
    return path


def music(SB, d, project):
    """The battle's music in modes 1 and 5, and the game's own song with a file for the mode the machine is on."""
    from pinball_decryptor.core import staged_changes
    os.makedirs(os.path.join(project, "battle"), exist_ok=True)
    for key, hz in (("round1", 440), ("round1@5", 880)):
        wav = tone(os.path.join(project, "battle", "tone%d.wav" % hz), hz)
        d["music"][key] = SB.store_file(project, wav, "music_" + key.replace("@", "_m"))
    if R["song"] >= 0:
        os.makedirs(os.path.join(project, "audio"), exist_ok=True)
        rel = "audio/idx%04d - song.wav" % R["song"]
        if R["own"]:
            tone(os.path.join(project, rel), 220)
        data = staged_changes.load(project)
        data["sound_modes"] = {"names": [], "slots": {rel: {str(R["music"]): tone(
            os.path.join(project, "battle", "mode.wav"), 1760)}}}
        staged_changes.save(project, data)
    from pinball_decryptor.plugins.stern import service_menu as SM
    SM.save(project, {"on": ["music_mode"]})              # its row ticked: without it the build leaves the modes out


def launcher(text):
    """The Music Mode the machine is on, said by sounds.cfg."""
    return text if not R["music"] else text.replace(
        "sys.exit(host.main())", "from pinball_decryptor.plugins.stern import sound_modes as _s\n    _c = _s.cfg_text\n"
        "    _s.cfg_text = lambda *a, **k: _c(*a, **k).rstrip('\\n') + '\\nforce\\t%d\\n'\n    sys.exit(host.main())" % R["music"])


def setup(SB, d, names, folder):
    sides = SIDES
    if not all(x in names for s in SIDES for x in s):        # another title: its first shots, turn about
        play = [x for x in names if not re.search(r"button|flipper|skill|slingshot|return|start|outlane|vuk|eject|saucer|scoop|lock", x, re.I)]
        play.sort(key=lambda x: bool(re.search(r"spinner|radio|overlord|flash|ramp$", x, re.I)))    # one press rarely scores these
        sides = (play[0:8:2], play[1:8:2])
    d.update(tournament=bool(R["tour"]), win_wait=1, health=100, damage=5, power_fill=1000, tour_set={},
             n_rounds=R["n"], min_rounds=R["n"], victory=10)
    d["combo"]["on"] = False
    for side, shots in zip(d["sides"], sides):
        side["shots"] = list(shots)
    for r in d["rounds"]:
        r.update(seconds=R["secs"], balls=R["mb"], add_balls=0, lit="all", bonus=0, bonus3=0, bonus4=0, swap=[])
    for side, said in zip(d["fighters"], LONG):
        for f, n in zip(side, said):
            f["name"] = n[:SB.NAME_MAX]
    art(folder, d["fighters"])
    if R["fv"]:                                            # round 28: fighters with values of their own in the tournament
        d["power_fill"] = 10
        for side in d["fighters"]:
            for f in side:
                f.update(size=100, ability={"name": "ICE BREATH", "kind": "freeze", "value": 5},
                         tour={"ability": {"kind": "freeze", "value": 2}, "ability_name": "COLD SNAP", "size": 60,
                               "power": {"own": True, "fill": 5}})
    if R["music"]:
        music(SB, d, os.path.dirname(folder))
    if R["tmusic"]:
        project = os.path.dirname(folder)
        for key, hz in (("tie", 660),) if R["tmusic"] == 1 else (("round1", 440), ("tie", 660), ("tie@5", 990), ("ending", 1320)):
            d["music"][key] = SB.store_file(project, tone(os.path.join(folder, "tone%d.wav" % hz), hz),
                                            "music_" + key.replace("@", "_m"))
        if R["tmusic"] == 1:
            d["music"] = {"tie": d["music"]["tie"]}
    if "tie" in d:
        if R["end"]:
            d["tick"].update(on=bool(R["end"] & 1), secs=8)
            d["timeup"]["on"] = bool(R["end"] & 1)
            if R["boost"]:
                d["tick"]["boost"] = d["timeup"]["boost"] = R["boost"]
            if R["cues"]:
                d["tieready"]["on"] = d["tieattack"]["on"] = True
            d["gi_dark"] = bool(R["end"] & 2)
        if R["quick"]:
            d["tie"].update(min=3, max=5)
            for k, v in (("title", 2.5), ("how", 3), ("ready", 1.5)):
                d["tie"][k]["secs"] = v
    return sides


def play(rig, find, wait, shot, film, result, swl, L, S, say, sides, slow, RB, entry):
    import pad2078_r23 as R23M
    checks, sw, gi = result.setdefault("checks", []), {}, result.setdefault("gi", {})
    pats = dict(R23M.SWITCH)
    tilt = None
    for ln in swl.splitlines():
        f = ln.split(None, 4)
        if len(f) < 5:
            continue
        at = f[4].strip() if f[0] == "0" else int(f[0]) if f[0].isdigit() else None
        for side in sides:
            for name in side:
                if name not in sw and at is not None and (re.search(pats[name], f[4], re.I) if name in pats
                                                          else f[4].strip().lower().startswith(name.lower())):
                    sw[name] = at
        if tilt is None and re.search(r"TILT", f[4], re.I) and not re.search(r"SLAM", f[4], re.I):
            tilt = at
    mine = [[sw[x] for x in side if x in sw] for side in sides]
    say("switches", sw, "tilt", tilt)
    lights = lambda k: gi.setdefault(k, rig("gi").splitlines()[1:9])                                     # noqa: E731

    def home(more=""):
        """The one ball drains, once: a second drain fired while the first is on its way back puts a ball the machine
        does not have in the trough, and the game ends the ball for it."""
        for _ in range(6):
            rig("drain")
            if find(r"battle: (?:the|every) ball is home" + more, 9)[0]:
                return
    for no, how in enumerate(R["tie"].split("."), 1):
        name, ok = "battle %d (%s)" % (no, how), lambda what, good: checks.append(("%s: %s" % (name, what), bool(good)))  # noqa: B023
        if no > 1 and not again(rig, find, wait, L, S, RB, entry, say):
            ok("starts", False)
            break
        filmed, films = R["film"] and no == 1, []
        end = None
        for rnd in range(1, R["n"] + 1):
            ln, _m = find(r"battle: round %d - (\d+) s|battle: the end" % rnd, 150)
            if not ln or "the end" in ln:
                end = ln
                break
            t0 = time.time()
            time.sleep(1)
            for _ in range(3):
                if "launched" in rig("plunge"):
                    break
                time.sleep(1)
            want = int(R["wins"][(rnd - 1) % len(R["wins"])]) - 1
            if R["p2"] and rnd == 1:
                shot("panel")
                if R["fv"]:                                  # the timed ability, as it runs
                    films.append(threading.Thread(target=film, args=("ability", 14)))
                    films[-1].start()
                    time.sleep(1)
            if want >= 0:
                for k in (0, -1) * (4 if R["p2"] and R["fv"] and rnd == 1 else 1):
                    rig("press", mine[want][k], 100)
                    time.sleep(0.6)
            if no == 1 and rnd == 1:
                lights("round")
            last = rnd == R["n"]
            if last and filmed:                              # the last seconds of the round, slowly
                time.sleep(max(0, R["secs"] - 7 - (time.time() - t0)))
                rig("speed", slow)
                films.append(threading.Thread(target=film, args=("end", 50)))
                films[-1].start()
            elif no == 1:
                time.sleep(max(0, R["secs"] - 4 - (time.time() - t0)))
                for k in range(4 if not R["edge"] else 0):
                    shot("timer%d" % k)
            if R["edge"]:
                time.sleep(max(0, R["secs"] - (2.2 if rnd % 2 else 0.6) - (time.time() - t0)))
                say("   edge drain:", rig("drain").strip()[-80:])
            ln, _m = find(r"battle: (?:tournament )?round %d (?:goes to|is a draw|over)|battle: the end|a tie - " % rnd, 90)
            end = ln if ln and "battle: the end" in ln else None
            for t in films:
                t.join()
            films = []
            if last:
                break
            shot("between")
            if no == 1 and rnd == 1:
                lights("between")
            home()
        if how != "x":
            home(r"|battle: the tiebreaker - ATTACK comes")
            if filmed:
                rig("speed", 0.5)
                films.append(threading.Thread(target=film, args=("tie", 66)))
                films[-1].start()
            elif no == 1:
                for k in range(8):
                    shot("tie%d" % k)
                    time.sleep(0.5)
            result.setdefault("ties", []).append({"how": how})
            said, m = find(r"the tiebreaker - ATTACK comes in (\d+) ms", 90)
            ok("the tiebreaker comes", said)
            if no == 1:
                for k in range(3):
                    lights("glow%d" % k)
            if how in ("e1", "e2"):
                rig("press", L if how == "e1" else RB, 100)
            elif how == "tilt" and tilt:
                for _ in range(4):
                    rig("press", tilt, 100)
                    time.sleep(1.2)
            else:
                a, _m = find(r"the tiebreaker - ATTACK\s*$", 40)
                ok("ATTACK shows", a)
                if how != "none":
                    time.sleep(1.2 if filmed else 0.2)
                    if not filmed:
                        shot("attack")
                    if how == "same":
                        rig("both", L, RB, 100)
                    else:
                        rig("press", L if how == "p1" else RB, 100)
            if how != "tilt":
                d, _m = find(r"the tiebreaker - (?:player|nobody|both)", 80)
                say("  ", (d or "(nothing)").strip()[-110:])
                result["ties"][-1]["said"] = d
                if how == "same" and d and "both" in d:
                    find(r"the tiebreaker - ATTACK\s*$", 60)
                    rig("press", L, 100)
                    d, _m = find(r"the tiebreaker - player", 20)
                want = {"p1": "player 1 is first", "p2": "player 2 is first", "e1": "player 1 is too soon",
                        "e2": "player 2 is too soon", "none": "nobody", "same": "player"}[how]
                ok(want, d and want in d)
        for t in films:
            t.join()
        if not end:
            end, _m = find(r"battle: the end \(", 60)
        ok("the battle ends", end)
        say("  end:", (end or "(not seen)").strip()[-110:])
        if how in ("p1", "p2", "e1", "e2"):
            ok("the right one wins", end and ("player %d wins" % {"p1": 1, "p2": 2, "e1": 2, "e2": 1}[how]) in end)
        if how == "x":
            home(r"|battle: the balls are home|battle: the victory screen")
        if filmed:
            rig("speed", slow)
        wait(r"battle: the victory screen", 90)
        if no == 1:
            lights("victory")
        if filmed:
            film("victory", 50)
            rig("speed", 1)
        else:
            for k in range(6 if no == 1 else 1):
                shot("victory%d" % k)
                time.sleep(0.3)
        if R["p2"]:                                          # the game's own Match, with player 2's name
            for k in range(36):
                shot("match%02d" % k)
                time.sleep(0.7)
        over = wait(r"battle: over", 60)[0]
        if no == 1:                                          # PAD-2844: what the machine played, for its loudness
            rig("audio", R["out"])
        ok("the game is over", over)
        time.sleep(8)
        shot("after%d" % no)
        if no == 1:
            lights("after")
    for k, v in gi.items():
        say("  GI %-8s %s" % (k, "  ".join(v)[:230]))
    for c in checks:
        say("  %-52s %s" % (c[0], "ok" if c[1] else "FAILED"))
    return 0 if checks and all(c[1] for c in checks) else 1


def again(rig, find, wait, L, S, RB, entry, say):
    """From attract: a credit, the start menu, the battle, a fighter a round for each player, the place."""
    time.sleep(6)
    for _ in range(3):
        rig("coin")
    time.sleep(2)
    for _try in range(4):
        rig("both", L, RB, 3500)
        shown = None
        for _ in range(26):
            rig("press", L, 150)
            ln, m = find(r"MODE CHALLENGE shows (.+?)(?:, a folder.*)? \((\d+) of (\d+)", 1.2)
            if m:
                shown = m.group(1)
            if shown and shown.upper() == entry:
                break
        if shown and shown.upper() == entry:
            break
        time.sleep(8)
    else:
        return False
    if R["tour"]:
        for sw in (R["action"], RB, R["action"]):
            rig("press", sw, 150)
            time.sleep(1.2)
    rig("press", S, 200)
    if not wait(r"battle: .+ begins", 120)[0]:
        return False
    time.sleep(3)
    for side in (1, 2):
        for _ in range(R["n"] if R["tour"] else 1):
            rig("press", S, 150)
            time.sleep(1.2)
        wait(r"battle: player %d picks" % side, 40)
        time.sleep(1.5)
    rig("press", S, 150)
    return bool(wait(r"battle: the fight is at|battle: .*intro", 40)[0])
