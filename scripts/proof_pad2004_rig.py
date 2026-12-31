"""PAD-2004 emulator proof: MODE SELECT puts the game's own modes on Godzilla Pro 1.16's start menu, and a pick starts.

    python scripts/proof_pad2004_rig.py <out> --slot N [--step-to "Battle vs Ebirah"] [--title deadpool_pro|venom_le]

--title deadpool_pro: Deadpool Pro 1.16, whose start menu has no room for the modes (the same project, on Left orbit):
coins, Start, and as ball 1 waits in the lane the BALL line's pick (PICK A MODE, then the modes) is stepped with the
right flipper to a mode (the third, or --step-to's), then the ball is launched; mode.log must say the pick was taken
as the ball was launched and the game's own start of that mode.

PAD-1668's project (scripts/pad1668_project.py: a blocks mode and a video mode) against the stock Godzilla Pro 1.16
card, with MODE SELECT ticked on the Service menu tab, through the app's Try it (Write's own code), served headless
from this tree on rig slot N (muted, hidden). In attract: coins, both flippers held 3.5 s (the start menu), then the
right flipper steps until MODE CHALLENGE shows one of the game's own modes (the first, or --step-to's), and Start.
mode.log must say MODE SELECT armed, the pick, and the game's own start of that mode in the game it began.

--practice (round 2): the practice game played on - the mode's end (or the ball's drain) ends the ball, and at the
last player's end of ball the menu on the BALL line is driven: REPLAY (both flippers), then NEW MODE and the next mode,
then START MENU, and the game must end. --players 2 adds a second player at the start (Start again, on either title).

--arrival (round 4, DoomWalrus666: "when you scroll over to practice, it says challenges and then the text flips to
practice"): each step until the cursor reaches the entry runs at 0.05x with 12 screenshots back to back (b<step>_NN.png),
so the frame it arrives on is caught; its caption must read PRACTICE from the first frame.

--save-most <s> / --save-start <n> (PAD-2068): PRACTICE BALL SAVE's top on the machine and its start (1 = Off); with
--practice, mode.log's "ball save" line shows the seconds a practice ball got.

--idle-most <s> / --idle-start <n> (PAD-2069 round 2): with --idle, PRACTICE AUTO QUIT's top on the machine and its
start (1 = 0 s, 4 = 15 s); mode.log's AUTO QUIT line shows the seconds the clock waited.

--slow [speed] (round 9, with --gap): the gap shot at 0.2x speed (or the one given) for 5 s of the game's time, about 65 ms of the game's time a frame, so a
flash between the cover and the battle's intro (DoomWalrus666's video on v1.794.3: the attract's Insider slide) is caught.

--gap (round 8, DoomWalrus666: "if a new mode is selected, the main menu attract mode is shown briefly before the new
mode is started"): after REPLAY and NEW MODE are picked the screen is shot back to back for 9 s
(12_gap_<round>_<n>_<ms>.png): no frame may show the attract, only the cover (PRACTICE and the mode's name), then ball 1.

--scoop (round 7, DoomWalrus666: REPLAY / NEW MODE "should both be treated like a brand new game", and "City Select should
never be available ... during Practice"): after REPLAY and NEW MODE the next game is filmed (10_next_N.png: BALL 1, score
0) and the scoop (switch 53) closed 1.5 s; mode.log must say the battle rule did not hear it (11_scoop_N.png).

Saved in <out>: result.json, mode.log, frames (attract, menu, picked, started, the practice menus).
"""
import json
import os
import re
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import proof_pad1668_rig as P  # noqa: E402

P.RIG_HELPER = P.RIG_HELPER.replace("PAD-1668", "PAD-2004").replace(
    '    modelog) cat',
    '    both)    python3 swpoke.py ${3:-59} "$2" & python3 swpoke.py ${4:-60} "$2"; wait ;;\n'
    '    tilt)    python3 modes/newbuild/vmdrive.py tilt "$CFG" ;;\n'
    '    endmode) touch "$ROOT/dump/practice.end" && chmod 666 "$ROOT/dump/practice.end" && echo asked ;;\n'
    '    start)   python3 plunge.py start ;;\n'
    '    door)    python3 -c "import sys, padsw; m = padsw.open_block(); padsw.take(m, [33]); '
    'print(\\"door closed\\" if sys.argv[1] == \\"1\\" else \\"door open\\", padsw.set_confirmed(m, 33, int(sys.argv[1])))" "$2" ;;\n'
    '    alive)   ps -eo pid,stat,etime,args | grep -E "qemu" | grep "padslots/%(slot)s" | grep -v grep | cut -c1-90 ;;\n'
    '    speed)   python3 padspeed.py "$2" >/dev/null; echo speed $2 ;;\n'
    '    burst)   python3 padspeed.py 0.05 >/dev/null; python3 swpoke.py 60 2500 & '
    'for i in 01 02 03 04 05 06 07 08 09 10 11 12; do bash glshot.sh "$2/b${3}_$i.png"; done; wait; '
    'python3 padspeed.py 1 >/dev/null ;;\n'
    '    modelog) bash riglock.sh use %(slot)s PAD-2004 mode-select proof >/dev/null 2>&1; cat')
REPO, say = P.REPO, P.say
CARD = r"D:\Pinball\images\Stern\spike2\godzilla_pro-1_16_0_spike2.Release.8G.sdcard.raw"
LOCK, ARM_WAIT = "PAD-2004", 300   # the name the slot is locked under; s the card may take to be copied and boot
VER, LABEL = "1.16", "Godzilla Pro 1.16"
PORT = os.path.join(REPO, "tools", "spike2_emu", "modes", "sdk", "ports", "godzilla_pro-1.16.port")
TITLE = sys.argv[sys.argv.index("--title") + 1] if "--title" in sys.argv else ""
BALL = TITLE in ("deadpool_pro", "venom_le")
SHOT = "Right scoop"
if TITLE == "deadpool_pro":
    CARD = r"D:\Pinball\images\Stern\spike2\deadpool_pro-1_16_0.Release.8G.sdcard.raw"
    VER, LABEL = "1.16", "Deadpool Pro 1.16"
    PORT = os.path.join(REPO, "tools", "spike2_emu", "modes", "sdk", "ports", "deadpool_pro-1.16.port")
    SHOT = "Left orbit"
elif TITLE == "godzilla_le":
    # PAD-2021: the LE / Premium program (DoomWalrus666's card is a Godzilla Premium 1.16)
    CARD = r"D:\Pinball\images\Stern\spike2\godzilla_le-1_16_0_spike2.Release.8G.sdcard.raw"
    VER, LABEL = "1.16", "Godzilla LE 1.16"
    PORT = os.path.join(REPO, "tools", "spike2_emu", "modes", "sdk", "ports", "godzilla_le-1.16.port")
elif TITLE == "venom_le":
    # an older build whose port places no message table: the Write reads it off the card's program (modeselect.cfg)
    CARD = r"D:\Pinball\images\Stern\spike2\venom_le-1_07_0.Release.8G.sdcard.raw"
    VER, LABEL = "1.07", "Venom LE 1.07"
    PORT = os.path.join(REPO, "tools", "spike2_emu", "modes", "sdk", "ports", "venom_le-1.07.port")
    SHOT = "Left target"


def main():
    out = os.path.abspath(sys.argv[1])
    slot = sys.argv[sys.argv.index("--slot") + 1] if "--slot" in sys.argv else ""
    want = sys.argv[sys.argv.index("--step-to") + 1] if "--step-to" in sys.argv else ""
    if slot not in ("1", "2", "3", "4", "5"):
        print("refused: --slot must be a rig slot of 1 to 5 taken for PAD-2004, not %r" % slot)
        return 2
    os.makedirs(out, exist_ok=True)
    sys.path.insert(0, REPO)
    from pinball_decryptor.plugins.stern import game_mode_start as GMS, service_menu as SM
    with open(PORT, encoding="utf-8") as f:
        stock = [" ".join(m["label"].split())[:39] for m in GMS.modes(f.read())]
    result = {"card": LABEL, "stock_modes": len(stock)}
    rig = P.Rig(slot, out)
    scratch = P.rig_scratch.make("pad2004rig-")
    project = os.path.join(scratch, "%s Extract" % LABEL)
    os.makedirs(os.path.join(project, "modes"))
    P.PROJ.make(project, SHOT, media=False)   # Try it wants a mode to try
    from pinball_decryptor.plugins.stern import block_modes as BM, video_mode_build as VMB
    BM.save(project, P.PROJ.BLOCKS, BM.load(project, P.PROJ.BLOCKS))
    VMB.refresh(project, log=say)
    with open(os.path.join(project, ".extract_source.json"), "w", encoding="utf-8") as f:
        json.dump({"input_path": CARD, "input_name": os.path.basename(CARD), "card_version": VER}, f)
    # round 7: 15 s; PAD-2068: --save-most <s> (the row's top) and --save-start <n> (the row's start, 1 = Off)
    psave = {"on": ["mode_select", "practice_save"], "values": {"practice_save": int(
        sys.argv[sys.argv.index("--save-start") + 1]) if "--save-start" in sys.argv else 4}}
    if "--save-most" in sys.argv:
        psave["most"] = {"practice_save": int(sys.argv[sys.argv.index("--save-most") + 1])}
    if "--idle" in sys.argv:                   # PAD-2069: PRACTICE AUTO QUIT at 15 s (index 4), nothing pressed
        psave["on"].append("practice_idle")
        psave["values"]["practice_idle"] = (int(sys.argv[sys.argv.index("--idle-start") + 1])
                                            if "--idle-start" in sys.argv else 4)
        if "--idle-most" in sys.argv:          # PAD-2069 round 2: the row's top, the owner's pick
            psave.setdefault("most", {})["practice_idle"] = int(sys.argv[sys.argv.index("--idle-most") + 1])
    SM.save(project, psave)
    result["practice_save"] = SM.load(project)["values"].get("practice_save"), SM.most_of(project, "practice_save")
    result["practice_idle"] = SM.load(project)["values"].get("practice_idle"), SM.most_of(project, "practice_idle")
    result["ticked"] = SM.MSEL_KEY in SM.on_keys(project)
    with open(os.path.expandvars(r"%APPDATA%\pinball_decryptor\settings.json"), encoding="utf-8") as f:
        codes = json.load(f).get("preview_codes", [])
    launcher = os.path.join(scratch, "launch2004.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(P.LAUNCHER % REPO)
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern", "preview_codes": codes,
                   "emulate_card": CARD, "manufacturers": {"stern": {"extract_output": project, "write_assets": project}}}, f)
    cfgdir = os.path.join(scratch, "cfg", "pinball_decryptor")
    os.makedirs(cfgdir, exist_ok=True)
    with open(os.path.join(cfgdir, "audio_ctl.json"), "w", encoding="utf-8") as f:
        json.dump({"gain": 0.0, "muted": True}, f)
    import site
    tmp = os.path.join(scratch, "tmp")
    os.makedirs(tmp, exist_ok=True)
    env = {"PYTHONPATH": site.getusersitepackages(), "TEMP": tmp, "TMP": tmp, "PAD_UI_NO_RIG": "",
           "PAD_UI_NO_PREREQS": "1", "PAD_SLOT": slot, "PAD_TICKET": "", "PAD_LABEL": LOCK,
           "PAD_HIDDEN": "1", "PAD_AUDIO": "0", "PAD_PWLIB": r"C:\tmp\pwlib"}
    if os.environ.get("PAD_RIG_DISTRO", "PAD-Runtime") != "PAD-Runtime":
        env["PAD_RUNTIME"] = "0"                   # PAD-2021: the rig in the default distro (PAD-Runtime down)
    proc, url = P.webui_shot.start_server(settings, scratch, app_cmd=[sys.executable, launcher], extra_env=env)
    say("server", url.split("?")[0], "scratch", scratch)
    rc, keep = 1, []
    api = state = None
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
        if "--door" in sys.argv:                             # PAD-2193: what the Emulate tab says once Try it is live
            try:
                em = state(url).get("emulate", {}) or {}
                say("emulate:", json.dumps(em, default=str)[:900])
            except Exception as e:                           # noqa: BLE001
                say("emulate state:", e)
        ln, _m = P.wait_line(rig, r"practice mode: (armed|off)", ARM_WAIT, keep)
        result["armed"] = ln
        say("armed:", ln)
        if not ln or "armed" not in ln:
            return 1
        time.sleep(60)                                       # into attract
        rig.shot("1_attract.png")
        if BALL:
            rc = ball_way(rig, result, keep, stock, want)
            return rc
        if "--door-stock" in sys.argv:                       # PAD-2193 control: no practice game at all
            return door_stock(rig, result, keep)
        for _ in range(3):
            say("coin", rig("coin").strip()[-80:])
        time.sleep(3)
        rig("both", 3500)                                    # both flippers held: the start menu
        time.sleep(2)
        rig.shot("2_menu.png")
        shown, target = None, None
        arrival = "--arrival" in sys.argv                    # round 4: every step to the entry filmed at 0.05x
        for k in range(60):
            if arrival and not shown:
                rig("burst", P.win_to_wsl(out), "%02d" % (k + 1))
            else:
                rig("press", 60, 150)
            time.sleep(1.2)
            for ln2 in rig.new_lines():
                keep.append(ln2)
                m = re.search(r"MODE CHALLENGE shows (.+?)(?:, a folder.*)? \((\d+) of (\d+)", ln2)
                if m:
                    shown = m.group(1)
                    say("step %d: %s" % (k + 1, ln2.strip()[-140:]))
            if shown and (shown.upper() == want.upper() if want else shown.upper() in {x.upper() for x in stock}):
                target = shown
                break
        result["shown"] = target
        rig.shot("3_picked.png")
        if not target:
            say("no stock mode came up on MODE CHALLENGE")
            return 1
        rig("press", 36, 200)                                # Start: the game begins from the menu
        ln, _m = P.wait_line(rig, r"practice mode: .+ picked on the start menu", 120, keep)
        result["picked"] = ln
        say("picked:", ln)
        if "--players" in sys.argv and sys.argv[sys.argv.index("--players") + 1] == "2":
            time.sleep(3)                                # ball 1 begun: Start again adds player 2, as in any game
            say("start (player 2)", rig("press", 36, 200).strip()[-120:])
        ln, _m = P.wait_line(rig, r"start a mode: .+ (started|not started)", 180, keep)
        if not ln:                                       # it can come in with the pick's line, already read
            log = rig("modelog")
            ln = next((x for x in log.splitlines() if re.search(r"start a mode: .+ (started|not started)", x)), None)
        result["started"] = ln
        say("started:", ln)
        time.sleep(4)
        rig.shot("4_started.png")
        rc = 0 if ln and " started (" in ln and target.upper() in ln.upper() else 1
        if rc == 0 and "--reset" in sys.argv:
            say("plunge", rig("plunge").strip()[-120:])
            rc = reset_flow(rig, result, keep)
            return rc
        if rc == 0 and "--practice" in sys.argv:
            say("plunge", rig("plunge").strip()[-120:])      # Godzilla's ball waits in the lane for the player
            rc = practice_flow(rig, result, keep, 60, 59)   # the card cfg: left flipper button 60, right 59
        return rc
    finally:
        log = rig("modelog")
        with open(os.path.join(out, "mode.log"), "w", encoding="utf-8") as f:
            f.write(log)
        result["insider"] = [x for x in log.splitlines() if re.search(r"insider|Insider", x)][:12]
        result["menu"] = [x for x in log.splitlines() if "challenge menu:" in x][:8]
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


def ball_way(rig, result, keep, stock, want):
    """Deadpool: the pick on the BALL line as ball 1 waits, stepped, then the launch takes it."""
    fl = re.search(r"flippers (\d+)/(\d+) step", result.get("armed") or "")
    if not fl:
        say("the armed line names no flipper buttons")
        return 1
    right = int(fl.group(2))
    for _ in range(2):
        say("coin", rig("coin").strip()[-80:])
    say("start", rig("start").strip()[-120:])
    if "--players" in sys.argv and sys.argv[sys.argv.index("--players") + 1] == "2":
        time.sleep(3)
        say("start (player 2)", rig("start").strip()[-120:])
    ln, _m = P.wait_line(rig, r"practice mode: (the BALL line picks|PRACTICE MODE is Off)", 240, keep)
    result["pick_open"] = ln
    say("pick:", ln)
    if not ln or "picks" not in ln:
        return 1
    time.sleep(2)
    rig.shot("2_pick.png")
    shown, target, at = None, None, 0
    for k in range(60):
        rig("press", right, 150)
        time.sleep(1.2)
        for ln2 in rig.new_lines():
            keep.append(ln2)
            m = re.search(r"the BALL line shows (.+?) \((\d+) of (\d+)\)", ln2)
            if m:
                shown, at = m.group(1), int(m.group(2))
                say("step %d: %s" % (k + 1, ln2.strip()[-120:]))
        if shown and (shown.upper() == want.upper() if want else at >= 3):
            target = shown
            break
    result["shown"] = target
    rig.shot("3_picked.png")
    if not target:
        return 1
    say("plunge", rig("plunge").strip()[-120:])
    ln, _m = P.wait_line(rig, r"practice mode: .+ taken as the ball was launched|practice mode: .+ on the BALL line", 120, keep)
    result["picked"] = ln
    say("picked:", ln)
    ln, _m = P.wait_line(rig, r"start a mode: .+ (started|not started)", 180, keep)
    if not ln:                                           # it can come in with the pick's line (2 s on), already read
        log = rig("modelog")
        ln = next((x for x in log.splitlines() if re.search(r"start a mode: .+ (started|not started)", x)), None)
    result["started"] = ln
    say("started:", ln)
    time.sleep(4)
    rig.shot("4_started.png")
    rc = 0 if ln and " started (" in ln and target.upper()[:12] in ln.upper() else 1
    if rc == 0 and "--practice" in sys.argv:
        rc = practice_flow(rig, result, keep, int(fl.group(1)), right)
    return rc


def reset_flow(rig, result, keep):
    """PAD-2021 (DoomWalrus666: "During the battle, he used Start + Left Flipper to reset the game and the screen/game
    froze entirely"): the practice game's mode running, Start (36) held with the left flipper (60) as the game's own
    reset. The game must be out of its game within 60 s, with no practice menu, and the next game a plain one."""
    log = result.setdefault("reset", [])

    def lines():
        for ln in rig.new_lines():
            keep.append(ln)
            if re.search(r"practice mode:|start a mode:|in_game|handicap: Start|challenge: the ball|AUTO QUIT", ln):
                log.append(ln.strip()[-200:])
                say("  ", ln.strip()[-160:])
                yield ln

    t0 = time.time()
    running = None
    while time.time() - t0 < 90 and not running:
        running = next((x for x in list(lines()) if "is running" in x or "not seen running" in x), None)
        if "--idle" in sys.argv and "--menu-reset" in sys.argv:   # PAD-2069: flippers used in the ball, the menu's
            rig("press", 60, 120)                                  # own clock must end it
        time.sleep(2)
    result["running"] = running
    time.sleep(6)
    rig.shot("5_battle.png")
    if "--menu-reset" in sys.argv:                # the battle over first: the practice menu holds the game's thread
        say("  practice.end", rig("endmode").strip()[-60:])
        time.sleep(4)
        say("  drain", rig("drain").strip()[-80:])
        t0, shown = time.time(), None
        while time.time() - t0 < 60 and not shown:
            shown = next((x for x in list(lines()) if "the menu shows" in x), None)
            time.sleep(2)
        result["menu_before_reset"] = shown
        if not shown:
            say("no practice menu came")
            return 1
        time.sleep(3)
        rig.shot("5_menu.png")
    if "--idle" in sys.argv:                      # PAD-2069: no button at all, the PRACTICE AUTO QUIT clock ends it
        say("idle: no flipper pressed, waiting for PRACTICE AUTO QUIT")
    else:
        say("reset: Start + left flipper held 3 s", rig("both", 3000, 36, 60).strip()[-80:])
    t1, out, menu, shots = time.time(), None, None, 0
    while time.time() - t1 < 75:
        for x in lines():
            if "the menu shows" in x and "--menu-reset" not in sys.argv:
                menu = menu or x
            if "in_game 1 -> 0" in x:
                out = out or x
        if shots < 3 and time.time() - t1 > (5, 25, 60)[shots]:
            rig.shot("6_after_reset_%02ds.png" % (5, 25, 60)[shots])
            shots += 1
        if out and shots >= 2:
            break
    if "--idle" in sys.argv:
        quit_ = [x for x in log if "AUTO QUIT" in x]
        result["auto_quit"] = quit_
        say("auto quit lines: %d" % len(quit_))
        out = next((x for x in log if "in_game 1 -> 0" in x), None) if quit_ else None   # it can beat the wait
        time.sleep(2)
    result["menu_after_reset"], result["out_of_game"] = menu, out
    say("after the reset: out of the game %s, practice menu %s" % (bool(out), bool(menu)))
    time.sleep(5)
    say("drain", rig("drain").strip()[-80:])          # the rig's ball never drains by itself: every ball home first
    time.sleep(10)
    for _ in range(2):
        say("coin", rig("coin").strip()[-80:])
    say("start (a plain game)", rig("press", 36, 200).strip()[-80:])   # free play: plunge.py start reads no credits
    t2, began = time.time(), None
    while time.time() - t2 < 60 and not began:
        began = next((x for x in list(lines()) if "in_game 0 -> 1" in x), None)   # every line read is kept
        time.sleep(2)
    if began:
        say("plunge", rig("plunge").strip()[-80:])
    t3, shot = time.time(), 0
    while time.time() - t3 < 90:                      # the next game played on: nothing of the practice game's in it
        for x in lines():
            pass
        if not shot and time.time() - t3 > 20:
            rig.shot("7_next_game.png")
            shot = 1
        time.sleep(3)
    rig.shot("8_next_game_90s.png")
    stray = [x for x in log[log.index(began.strip()[-200:]):]
             if re.search(r"practice mode:|challenge: the ball|in_game 1 -> 0", x)] if began else []
    result["next_game"], result["practice_in_next_game"] = began, stray
    say("next game: began %s, practice lines in it %d" % (bool(began), len(stray)))
    return 0 if out and not menu and began and not stray else 1


POP_BUMPER = 49                                           # Godzilla's pop bumper (switch_list.txt): scores, moves no shot


def practice_flow(rig, result, keep, left, right):
    """Round 2: the practice game to its menus - REPLAY, then NEW MODE (one step on), then START MENU (game over)."""
    seen = result.setdefault("practice", [])
    pend = []

    def watch(pattern, secs, tap=0, end_after=0, score=0):
        t0, last_tap, last_end, last_score = time.time(), 0, time.time(), 0
        while time.time() - t0 < secs:
            if score and time.time() - last_score > score:
                rig("press", POP_BUMPER, 40)              # a score now and then: the game holds its timers for an idle player
                last_score = time.time()
            if end_after and time.time() - last_end > end_after:
                last_end = time.time()                    # the rig's ball never drains: launch it, tilt it away, drain it
                say("  plunge", rig("plunge").strip()[-80:])
                time.sleep(2)
                if "--drain" in sys.argv:                 # a plain drain once the saver is long done: no TILT screen
                    time.sleep(40)
                elif "--tilt" not in sys.argv:            # the mode's end, asked for: the game's challenge end of ball
                    time.sleep(8)
                    say("  no menu after %ds: practice.end" % end_after, rig("endmode").strip()[-60:])
                    time.sleep(4)                         # flippers off: on a machine the ball rolls home by itself
                    say("  drain", rig("drain").strip()[-80:])
                    continue
                else:
                    say("  no menu after %ds: tilting the ball away" % end_after, rig("tilt").strip()[-120:])
                time.sleep(3)
                say("  drain", rig("drain").strip()[-120:])
            if tap and time.time() - t0 < tap and time.time() - last_tap > 20:
                rig("press", left, 100)                   # someone at the controls: the feeder keeps the ball up
                last_tap = time.time()
            fresh = rig.new_lines()
            keep.extend(fresh)
            lines = pend + list(fresh)                    # lines after an earlier match in its batch come first
            del pend[:]
            for i, ln in enumerate(lines):
                if "practice mode:" in ln or "start a mode:" in ln or "challenge: the ball ended" in ln:
                    seen.append(ln.strip()[-200:])
                    say("  ", ln.strip()[-160:])
                    if re.search(pattern, ln):
                        pend.extend(lines[i + 1:])
                        return ln
            time.sleep(1.5)
        return None

    if "--door" in sys.argv:                              # PAD-2193: the coin door on the practice menu
        return door_flow(rig, result, keep, watch, left, right)
    if "--timeout" in sys.argv:                           # round 8: the battle's timer alone ends it, then the menu
        t4 = time.time()
        ln = None
        for k in range(30):                               # the timer filmed every 10 s
            rig.shot("13_timer_%03ds.png" % int(time.time() - t4))
            ln = watch(r"practice mode: .+ (the battle's timer is at 0|ended - flippers off|every player has played)", 10,
                       tap=10, score=2)
            if ln:
                break
        result["timeout_end"] = ln.strip()[-220:] if ln else ""
        result["timeout_after_s"] = int(time.time() - t4)
        rig.shot("13_timeout_end.png")
        ln = watch(r"practice mode: the menu shows", 120)
        rig.shot("14_timeout_menu.png")
        result["timeout_menu"] = bool(ln)
        return 0 if ln and "the battle's timer is at 0" in result["timeout_end"] else 1
    for n, choice in enumerate(("REPLAY", "NEW", "START"), 1):
        ln = watch(r"practice mode: the menu shows", 480, tap=50, end_after=60)
        if not ln:
            say("no practice menu came (round %d)" % n)
            return 1
        time.sleep(1.5)
        rig.shot("5_menu_%d.png" % n)
        if choice == "NEW":
            rig("press", right, 150)
            if not watch(r"the menu shows NEW MODE", 20):
                return 1
            rig("both", 300, left, right)
            if not watch(r"the menu shows", 20):
                return 1
            rig("press", right, 150)
            if not watch(r"the menu shows", 20):
                return 1
            time.sleep(1.5)
            rig.shot("6_new_mode.png")
        elif choice == "START":
            for _ in range(2):
                rig("press", right, 150)
                if not watch(r"the menu shows", 20):
                    return 1
            time.sleep(1.5)
            rig.shot("7_start_menu.png")
        rig("both", 300, left, right)
        if choice == "START":
            after, t2 = [], time.time()                   # round 6: the game's own reset - no match, no game over
            while time.time() - t2 < 25:                  # the game ends to attract; a new game shows it is over
                for ln in rig.new_lines():
                    keep.append(ln)
                    if re.search(r"practice mode:|game_over|game over|match|in_game|reset", ln, re.I):
                        after.append(ln.strip()[-200:])
                        say("  ", ln.strip()[-160:])
                time.sleep(1)
                if time.time() - t2 > 6 and not result.get("after_shot"):
                    result["after_shot"] = 1
                    rig.shot("8_after_6s.png")
            result["after_start_menu"] = after
            result["reset_ran"] = any("the game's reset runs" in x for x in after)
            result["ball_end_left_running"] = any("left the ball's end running" in x for x in after)
            rig.shot("8_after.png")
            rig("coin")
            say("start", rig("start").strip()[-80:])
            time.sleep(10)
            rig.shot("9_next_game.png")
            result["game_over"] = [x for x in after if re.search(r"game_over|game over", x) and "no game over" not in x]
            return 0 if result["reset_ran"] and not result["ball_end_left_running"] and not result["game_over"] else 1
        if "--gap" in sys.argv:                           # round 8: no attract between the pick and ball 1
            slow = 0.0                                    # round 9: --slow [speed] (0.2x: a shot every ~65 ms of game time)
            if "--slow" in sys.argv:
                a = sys.argv[sys.argv.index("--slow") + 1:]
                slow = float(a[0]) if a and re.match(r"^0?\.\d+$", a[0]) else 0.2
                rig("speed", slow)
            t3, k = time.time(), 0
            while time.time() - t3 < (5.0 / slow if slow else 9):
                k += 1
                rig.shot("12_gap_%d_%02d_%05dms.png" % (n, k, int((time.time() - t3) * 1000)))
            if slow:
                rig("speed", 1)
        ln = watch(r"practice mode: (round \d+ - |a new game begins)", 40)   # round 7: a new game, from ball 1
        if not ln:
            return 1
        result.setdefault("next_round", []).append(ln.strip()[-200:])
        ln = watch(r"start a mode: .+ (started|not started)", 180)
        if not ln or " started (" not in ln:
            return 1
        time.sleep(4)
        rig.shot("10_next_%d.png" % n)                    # round 7: BALL 1, score 0
        if "--scoop" in sys.argv:                         # round 7: no city select at the scoop in a practice game
            say("  scoop", rig("press", 53, 1500).strip()[-60:])
            hit = watch(r"did not hear the scoop", 15)
            result.setdefault("scoop", []).append(hit.strip()[-160:] if hit else "")
            time.sleep(3)
            rig.shot("11_scoop_%d.png" % n)
        if not BALL:
            time.sleep(3)
            say("plunge", rig("plunge").strip()[-120:])
    return 1


def door_flow(rig, result, keep, watch, left, right):
    """PAD-2193 (DoomWalrus666: at the practice menu he opened the coin door and the service menu did not come up; he
    closed it, took START MENU, and at the start menu the coin door froze the machine): at the first practice menu the
    door is opened and Select pressed, then the door shut, START MENU taken, and at the start menu the door opened and
    Select pressed again. Each step shot; the game must stay alive (its frames change) and the service menu show."""
    import hashlib

    def frames(tag):
        rig.shot("%s_a.png" % tag)
        time.sleep(2.5)
        rig.shot("%s_b.png" % tag)
        h = []
        for k in "ab":
            try:
                with open(os.path.join(rig.out, "%s_%s.png" % (tag, k)), "rb") as f:
                    h.append(hashlib.md5(f.read()).hexdigest())
            except OSError:
                return False                               # no shot: the game's glass stopped (glshot timed out)
        return h[0] != h[1]

    def logs(secs):
        t0, got = time.time(), []
        while time.time() - t0 < secs:
            for ln in rig.new_lines():
                keep.append(ln)
                if re.search(r"practice mode:|service|coin door|door", ln, re.I):
                    got.append(ln.strip()[-200:])
                    say("  ", ln.strip()[-160:])
            time.sleep(1)
        return got

    d = result.setdefault("door", {})
    if not watch(r"practice mode: the menu shows", 480, tap=50, end_after=60):
        say("no practice menu came")
        return 1
    time.sleep(1.5)
    rig.shot("d0_menu.png")
    if "--no-menu-door" in sys.argv:                       # control: the menu left alone, the door only at attract
        d["menu_select_alive"] = True
    else:
        sel_only = "--menu-select-only" in sys.argv       # Select on the menu with the door left shut
        if not sel_only:
            say(rig("door", 0).strip())
        d["menu_door_open"] = logs(4)
        rig.shot("d1_menu_door_open.png")
        rig("press", 25, 300)                              # Service Select
        d["menu_select"] = logs(6)
        d["menu_select_alive"] = frames("d2_menu_select")
        for _ in range(6):                                 # Back out of whatever came up
            rig("press", 28, 200)
            time.sleep(0.8)
        if not sel_only:
            say(rig("door", 1).strip())
        d["menu_door_closed"] = logs(5)
        rig.shot("d3_menu_door_closed.png")
    for _ in range(2):                                     # START MENU, as he did
        rig("press", right, 150)
        watch(r"the menu shows", 20)
    time.sleep(1)
    rig("both", 300, left, right)
    d["start_menu"] = logs(25)
    return door_attract(rig, d, frames, logs)


def door_attract(rig, d, frames, logs):
    """PAD-2193: at attract after the game ended, the coin door opened and Select pressed; the game must go on."""
    d["attract_alive"] = frames("d4_attract")
    say(rig("door", 0).strip())
    d["attract_door_open"] = logs(4)
    rig.shot("d5_attract_door_open.png")
    rig("press", 25, 300)
    d["attract_select"] = logs(6)
    d["attract_select_alive"] = frames("d6_attract_select")
    for _ in range(6):
        rig("press", 28, 200)
        time.sleep(0.8)
    say(rig("door", 1).strip())
    d["attract_closed"] = logs(5)
    d["after_alive"] = frames("d7_after")
    d["qemu"] = rig("alive").strip()
    say("door result:", json.dumps({k: v for k, v in d.items() if not isinstance(v, list)}))
    return 0 if d["menu_select_alive"] and d["attract_select_alive"] and d["after_alive"] else 1


def door_stock(rig, result, keep):
    """PAD-2193 control: a stock game (coins, Start, the ball launched), ended by the game's own reset (Start held with
    the left flipper), then the coin door and Select at attract as door_flow does."""
    import hashlib
    d = result.setdefault("door", {})
    for _ in range(3):
        rig("coin")
    say("start", rig("start").strip()[-80:])
    time.sleep(15)
    say("plunge", rig("plunge").strip()[-80:])
    time.sleep(10)
    rig.shot("s1_game.png")
    say("reset", rig("both", 3000, 36, 60).strip()[-80:])  # Start + left flipper held 3 s
    t0 = time.time()
    while time.time() - t0 < 25:
        keep.extend(rig.new_lines())
        time.sleep(1)

    def frames(tag):
        rig.shot("%s_a.png" % tag)
        time.sleep(2.5)
        rig.shot("%s_b.png" % tag)
        h = []
        for k in "ab":
            try:
                with open(os.path.join(rig.out, "%s_%s.png" % (tag, k)), "rb") as f:
                    h.append(hashlib.md5(f.read()).hexdigest())
            except OSError:
                return False
        return h[0] != h[1]

    def logs(secs):
        t1 = time.time()
        while time.time() - t1 < secs:
            keep.extend(rig.new_lines())
            time.sleep(1)
        return []
    d["menu_select_alive"] = True
    return door_attract(rig, d, frames, logs)


if __name__ == "__main__":
    sys.exit(main() or 0)
