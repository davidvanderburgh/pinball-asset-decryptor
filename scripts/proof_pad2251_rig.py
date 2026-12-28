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
"""
import json
import os
import re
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
    '    film)    bash ' + P.win_to_wsl(HERE) + '/pad2078_film.sh "$ROOT" "$2" "$3" ;;\n'
    '    swlist)  cat "$(python3 -c \'import gameinfo; print(gameinfo.table("switch_list.txt"))\')" ;;\n'
    '    modelog) bash riglock.sh use %(slot)s ' + TICKET + ' battle proof >/dev/null 2>&1; cat')

S3_HELPER = """#!/bin/bash
S=%(s3)s
SD=/var/tmp/pad-s3/slot%(slot)s
cd "$S" || exit 9
case "$1" in
    shot)    f=$(ls "$SD/frames" 2>/dev/null | sed 's/[^0-9]//g' | sort -n | tail -2 | head -1)
             [ -n "$f" ] && cp "$SD/frames/frame_$f.png" "$2" ;;
    coin)    python3 -c 'import sys, s3press as P; f = P.newest_frame(int(sys.argv[1])); sys.exit(0 if f and P.is_guided_setup(f) else 1)' %(slot)s \
                 && { python3 s3press.py guided %(slot)s; sleep 5; }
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
    # parity: the app runs every Spike 3 card on that rig's slot 5; --slot is only the number the app is told
    rig = S3Rig("5", out) if s3 else P.Rig(slot, out)
    scratch = P.rig_scratch.make("pad2251rig-")
    project = os.path.join(scratch, "Battle Extract")
    os.makedirs(os.path.join(project, "modes"))
    P.PROJ.make(project, "Right scoop", media=False)
    with open(os.path.join(project, ".extract_source.json"), "w", encoding="utf-8") as f:
        json.dump({"input_path": card, "input_name": os.path.basename(card), "card_version": ver}, f)
    from pinball_decryptor.plugins.stern import battle_build as BB, split_battle as SB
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
    SB.save(project, d)
    if R21:
        d = SB.load(project, game, port_text)
        say("r21:", R21, {k: d[k] for k in ("health", "damage", "win_wait", "win_speed", "victory")},
            [r["seconds"] for r in d["rounds"]])
    say("battle built:", BB.refresh(project, log=say), game)
    name = (d.get("title") or "SPLIT FLIPPER BATTLE").upper()
    result.update(game=game, title=name,
                  fighters=[[x.get("name") for x in side] for side in d.get("fighters", [])])
    with open(os.path.expandvars(r"%APPDATA%\pinball_decryptor\settings.json"), encoding="utf-8") as f:
        codes = json.load(f).get("preview_codes", [])
    launcher = os.path.join(scratch, "launch2251.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(P.LAUNCHER % REPO)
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
    proc, url = P.webui_shot.start_server(settings, scratch, app_cmd=[sys.executable, launcher], extra_env=env)
    say("server", url.split("?")[0], "scratch", scratch)
    rc, keep, pos, n_shot = 1, [], [0], [0]
    api, state = P.webui_shot.api, P.webui_shot.state

    def shot(tag):
        n_shot[0] += 1
        rig.shot("%02d_%s.png" % (n_shot[0], tag))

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
        result["listed"] = wait(r"battle: .+ on the Challenge list|battle: off|champion page 0 showed category 2", 900)[0]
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
        L, R, S = b["left"], b["right"], b["start"]
        time.sleep(60)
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
        entry = "SPLIT FLIPPER" if R21 and R21["tour"] else name       # with a tournament, the folder of the two
        for k in range(60):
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
            if shown and shown.upper() == entry:
                break
        result["menu_seen"] = sorted(seen)
        shot("menu")
        if (shown or "").upper() != entry:
            return 1
        if R21 and R21["tour"]:                          # the tournament: Action opens, a flipper moves, Action takes it
            for sw in (b["action"], R, b["action"]):
                rig("press", sw, 150)
                time.sleep(1.2)
        rig("press", S, 200)
        result["picked"] = wait(r"battle: picked", 60)[0]
        result["begins"] = wait(r"battle: .+ begins", 120)[0]
        time.sleep(4)
        shot("select_p1")
        rig("press", R, 150)
        time.sleep(1)
        shot("select_p1_moved")
        for _ in range(2 if R21 and R21["tour"] else 0):  # three fighters each, in order
            rig("press", S, 150)
            time.sleep(1.2)
        rig("press", S, 150)
        result["p1"] = wait(r"battle: player 1 picks", 40)[0]
        time.sleep(1.5)
        shot("select_p2")
        for _ in range(2 if R21 and R21["tour"] else 0):
            rig("press", S, 150)
            time.sleep(1.2)
        rig("press", S, 150)
        result["p2"] = wait(r"battle: player 2 picks", 40)[0]
        time.sleep(1.5)
        shot("place")
        rig("press", S, 150)
        result["place"] = wait(r"battle: the fight is at|battle: .*intro", 40)[0]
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
