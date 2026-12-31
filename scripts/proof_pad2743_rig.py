"""PAD-2743 emulator proof: the Ball save block, every option of it, on a Spike 2 or Spike 3 game's own ball save.

    python scripts/proof_pad2743_rig.py <out dir> <port key> <card .raw> --slot N [--only 2,9]

One blocks mode, SAVES, through the app's Try it (Write's own code), hidden and muted on rig slot N (taken for PAD-2743, or for
the ticket in PAD_PROOF_WHO).
A slingshot hit starts the next case, once no ball save is on; the game's timers stand still with no switch hit, so a pop
bumper is hit all the while. The driver drains the ball where the case says to (CASES), reading the mode's log.

Saved in <out>: mode.log, ballfeed.log, led.csv (the shoot again insert's level, 40 times a second), result.json."""
import json
import os
import re
import site
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import proof_pad1668_rig as P  # noqa: E402

LED_PY = r'''
import struct, sys, time
root, idx, out = sys.argv[1], int(sys.argv[2]), sys.argv[3]
t0, last = time.time(), None
with open(out, "w") as f:
    while time.time() - t0 < 2400:
        try:
            d = open(root + "/dump/padled", "rb").read(1556)
            v = [d[20 + n * 96 + idx] for n in range(16)]
        except (OSError, IndexError):
            v = None
        if v and v != last:
            f.write("%.3f %s\n" % (time.time(), " ".join(map(str, v)))); f.flush(); last = v
        time.sleep(0.025)
'''
WHO = os.environ.get("PAD_PROOF_WHO", "PAD-2743")    # the ticket whose rig slot this is (a closed one's is taken away)
P.RIG_HELPER = P.RIG_HELPER.replace("PAD-1668", WHO).replace(
    "    modelog) cat",
    '    tilt)    python3 modes/newbuild/vmdrive.py tilt "$CFG" ;;\n'
    '    sw)      grep -hiE "bumper|sling" "$PAD_HOME"/padslots/%(slot)s/root/dump/tables/$2/switch_list.txt | sort -u ;;\n'
    '    field)   grep -hiE "ramp|orbit|loop|target|spinner|inlane" "$PAD_HOME"/padslots/%(slot)s/root/dump/tables/$2/switch_list.txt | grep -viE "shooter|trough|motor|home|bank" | sort -u ;;\n'
    '    feed)    cat "$PAD_HOME/padslots/%(slot)s/padball.log" 2>/dev/null | tail -400 ;;\n'
    '    led)     nohup python3 "$2" "$ROOT" "$3" "$4" >/dev/null 2>&1 & ;;\n'
    '    ledoff)  pkill -f "$2 $ROOT" ;;\n'
    '    hold)    bash riglock.sh use %(slot)s ' + WHO + ' ball save proof ;;\n'
    "    modelog) bash riglock.sh use %(slot)s " + WHO + " ball save proof >/dev/null 2>&1; cat")
REPO, say, webui_shot, rig_scratch = P.REPO, P.say, P.webui_shot, P.rig_scratch


def n(v):
    return {"k": "num", "v": v}


def bs(seconds, **more):
    return dict({"op": "ball_save", "seconds": seconds, "flash_ms": 4000, "grace_ms": 4000, "launch": "auto",
                 "again": "restart", "max_saves": 0, "insert": ""}, **more)


STOP, END = {"op": "ball_save_stop"}, {"op": "end_mode"}
MB = {"op": "multiball", "balls": 2, "save": 8}
BLINK, OUT, OVER = r"ball save: the light blinks", r"ball save: the light is out", r"ball save: over"
SAVED, LOST = r"HAT saved", r"the ball ended|ball end"
AT = "at "          # AT+"3": that many seconds after the case began
#: (name, blocks at the start, [(ms after it, blocks)], the driver's [(wait for, do)], the lines it must log in order,
#:  those it must not)
UNPLAYED = "stopped before the ball is launched"
CASES = [
    ("runs out by itself", [bs(10)], [], [(OVER, "")], [BLINK, OUT, r"over \(its time is up\), 0 ball"], [SAVED]),
    ("drained while the light is on", [bs(20)], [], [(AT + "2", "drain"), (SAVED, ""), (OVER, "")],
     [SAVED, BLINK, OUT, r"over \(its time is up\), 1 ball"], [LOST]),
    ("drained in the grace", [bs(6)], [], [(OUT, "drain"), (SAVED, "")], [BLINK, OUT, SAVED], [LOST]),
    ("stopped, drained while it blinks", [bs(60)], [(4000, [STOP])], [(BLINK, "drain"), (SAVED, ""), (OVER, "")],
     [r"stopped", BLINK, SAVED, OUT, r"over \(its time is up\), 1 ball"], [LOST]),
    ("started over, shorter", [bs(60)], [(4000, [bs(8)])], [(OVER, "")], [BLINK, OUT, OVER], [SAVED]),
    ("started over, longer", [bs(6)], [(4000, [bs(12)])], [(OVER, "")], [BLINK, OUT, OVER], [SAVED]),
    ("let run on", [bs(8)], [(3000, [bs(60, again="keep")])], [(OVER, "")], [r"keeps its time", BLINK, OUT, OVER], [SAVED]),
    ("the player launches it", [bs(40, launch="manual")], [], [(AT + "2", "drain"), (SAVED, "lane")],
     [SAVED], [LOST]),
    ("the mode ends first", [bs(25)], [(3000, [END])], [(AT + "6", "drain"), (SAVED, ""), (OVER, "")],
     ["MODE over", SAVED, OVER], [LOST]),
    ("a multiball's balls are not saves", [bs(30)], [(2000, [MB])], [(AT + "12", "drain"), (SAVED, "")], [SAVED], [LOST]),
    ("no light", [bs(8, insert="none")], [], [(OVER, "")], [OVER], [SAVED]),
    ("two saves at most", [bs(90, max_saves=2)], [],
     [(AT + "2", "drain"), (SAVED, "drain8"), (SAVED + "#2", "drain8"), (LOST, "")],
     [SAVED, r"over \(it saved all it was to\), 2 ball", SAVED, LOST], []),       # its hat runs just after
    ("stopped, drained after it", [bs(60)], [(3000, [STOP])], [("", "play"), (OVER, "drain"), (LOST, "")],
     ["stopped", BLINK, OUT, OVER, LOST], [SAVED]),
    ("tilted", [bs(60)], [], [(AT + "3", "tilt"), (OVER, "tiltdrain"), (LOST, "")], [LOST, r"over \(the ball (was tilted|ended)\)"], [SAVED]),
    ("no block at all", [], [], [("", "play"), (AT + "2", "drain"), (LOST, "")], [LOST], [SAVED]),
    (UNPLAYED, [bs(60)], [(3000, [STOP])], [(OVER, "")],              # run it right after a case that ends the ball
     ["shooter lane is out", "stopped", BLINK, OUT, r"over \(its time is up\), 0 ball"], [SAVED, "the ball is out"]),
]


SLING = {"shot": "Slingshot"}                    # the shot that starts and ends the mode, as the game names it


def program(cases):
    var = lambda name: {"k": "var", "name": name}                                          # noqa: E731
    log = lambda t: {"op": "log", "text": t}                                               # noqa: E731
    on = lambda k, do, name="case": {"op": "if", "cond": {"k": "cmp", "op": "=", "a": var(name), "b": n(k)},   # noqa: E731
                                     "then": do, "else": None}
    start = {"op": "if", "cond": {"k": "not", "a": {"k": "ball_save_on"}}, "then": [{"op": "start_mode"}],
             "else": [log("not yet: ball save is on")]}
    begin, later = [], []
    for k, c in enumerate(cases, 1):
        begin.append(on(k, [log("CASE %d %s" % (k, c[0]))] + c[1]
                        + ([{"op": "timer_start", "timer": "t", "ms": n(c[2][0][0])}] if c[2] else [])))
        if c[2]:
            later.append(on(k, [log("STEP %d" % k)] + c[2][0][1]))
    return {
        "name": "SAVES", "seconds": 0, "ends_on_drain": True, "game_modes": "block",
        "vars": [{"name": "case", "reset": "saved_all"}], "timers": [{"name": "t"}],
        "scripts": [
            {"hat": {"kind": "shot", "shot": SLING["shot"], "when": "idle"}, "do": [start]},
            {"hat": {"kind": "shot", "shot": SLING["shot"], "when": "running"}, "do": [END]},
            {"hat": {"kind": "mode_start"}, "do": [{"op": "change", "var": "case", "how": "add", "by": n(1)}] + begin},
            {"hat": {"kind": "timer_done", "timer": "t"}, "do": later or [log("-")]},
            {"hat": {"kind": "ball_saved", "when": "any"}, "do": [log("HAT saved")]},
            {"hat": {"kind": "mode_end"}, "do": [log("MODE over")]}]}


def main():
    out, key, card = os.path.abspath(sys.argv[1]), sys.argv[2], sys.argv[3]
    slot = sys.argv[sys.argv.index("--slot") + 1]
    cases = CASES
    if "--only" in sys.argv:
        want = [int(x) for x in sys.argv[sys.argv.index("--only") + 1].split(",")]
        cases = [CASES[i - 1] for i in want]
    held = subprocess.run([r"C:\Program Files\Git\bin\bash.exe", "tools/spike2_emu/riglock.sh", "list"], cwd=REPO,
                          capture_output=True, text=True).stdout
    if not re.search(r"^%s\s+%s\b" % (slot, WHO), held, re.M):
        print("refused: slot %s is not held by %s:\n%s" % (slot, WHO, held))
        return 2
    os.makedirs(out, exist_ok=True)
    from pinball_decryptor.plugins.stern import block_modes as BM, mode_project as MP
    prof = MP.profiles()[re.sub(r"[-.]", "_", key)]
    result = {"title": prof.label, "cases": []}
    SLING["shot"] = next((s[0] for s in prof.shots if s[0].lower() in ("slingshot", "right slingshot")), "Slingshot")
    rig = P.Rig(slot, out)
    scratch = rig_scratch.make("pad2743rig-")
    project = os.path.join(scratch, "%s Extract" % prof.label)
    bdir = os.path.join(project, "modes", "saves")
    os.makedirs(bdir)
    with open(os.path.join(project, ".extract_source.json"), "w", encoding="utf-8") as f:
        json.dump({"input_path": card, "input_name": os.path.basename(card), "card_version": key.rsplit("-", 1)[1]}, f)
    with open(os.path.join(bdir, "blocks.json"), "w", encoding="utf-8") as f:
        json.dump(program(cases), f, indent=1)
    BM.save(project, "saves", BM.load(project, "saves"))
    result["problems"] = BM.problems(BM.load(project, "saves"), **BM.card_checks(prof))
    say("problems", result["problems"])
    with open(os.path.expandvars(r"%APPDATA%\pinball_decryptor\settings.json"), encoding="utf-8") as f:
        codes = json.load(f).get("preview_codes", [])
    launcher, settings = os.path.join(scratch, "launch2743.py"), os.path.join(scratch, "settings.json")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(P.LAUNCHER % REPO)
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern", "preview_codes": codes, "emulate_card": card,
                   "manufacturers": {"stern": {"extract_output": project, "write_assets": project}}}, f)
    cfgdir, tmp = os.path.join(scratch, "cfg", "pinball_decryptor"), os.path.join(scratch, "tmp")
    os.makedirs(cfgdir, exist_ok=True)
    os.makedirs(tmp, exist_ok=True)
    with open(os.path.join(cfgdir, "audio_ctl.json"), "w", encoding="utf-8") as f:
        json.dump({"gain": 0.0, "muted": True}, f)
    with open(os.path.join(out, "led.py"), "w", encoding="utf-8", newline="\n") as f:
        f.write(LED_PY)
    env = {"PYTHONPATH": site.getusersitepackages(), "TEMP": tmp, "TMP": tmp, "PAD_UI_NO_RIG": "", "PAD_UI_NO_PREREQS": "1",
           "PAD_SLOT": slot, "PAD_TICKET": "", "PAD_LABEL": WHO, "PAD_HIDDEN": "1", "PAD_AUDIO": "0",
           "PAD_PWLIB": r"C:\tmp\pwlib"}
    proc, url = webui_shot.start_server(settings, scratch, app_cmd=[sys.executable, launcher], extra_env=env)
    lines = []

    def read():
        lines[:] = rig("modelog").splitlines()
        return lines

    def plunge():
        """Action (switch 34) launches as a player does, through the game's own coil; the rig's plunger moves only the
        lane switch, and Godzilla serves a ball again that its launcher never sent."""
        rig("press", "34", 100)
        time.sleep(1.5)
        return rig("plunge")

    def wait_for(pat, secs, since=0, count=1, hit=None):
        """Waits for ``count`` lines of the log past ``since`` that match, a pop bumper hit every pass."""
        t = time.time()
        while time.time() - t < secs:
            if len([ln for ln in read()[since:] if re.search(pat, ln)]) >= count:
                return True
            rig("press", hit or pops[0], 60) if pops else time.sleep(2)
        return False

    pops, slings = [], []
    try:
        webui_shot.api(url, "ui.pick_manufacturer", "stern")
        webui_shot.api(url, "ui.select_tab", "modes")
        time.sleep(3)
        webui_shot.api(url, "modes.tryit")
        t0, last, ts = time.time(), None, {}
        while time.time() - t0 < 2400:
            ts = (webui_shot.state(url).get("modes", {}) or {}).get("tryit") or {}
            now = (ts.get("state"), (ts.get("reason") or "")[:300])
            if now != last:
                say("%5ds tryit %s" % (time.time() - t0, now))
                last = now
            if ts.get("state") in ("live", "ended", "failed"):
                break
            time.sleep(3)
        result["tryit"] = {"state": ts.get("state"), "reason": ts.get("reason")}
        if ts.get("state") != "live":
            return 2
        result["game_up"] = wait_for(r"in_game 0, player 1", 900)
        table = ""
        for _ in range(14):
            table = rig("sw", key.rsplit("-", 1)[0])
            if re.search(r"^\s*\d+\s", table, re.M):
                break
            time.sleep(5)
        rows = [ln for ln in table.splitlines() if re.match(r"\s*\d+\s", ln) and "arget" not in ln]
        if not rows:
            say("no switch table", table[-200:])
            return 3
        slings = [ln.split()[0] for ln in rows if "SLING" in ln.upper()
                  and ("RIGHT" in ln.upper() or SLING["shot"] == "Slingshot")]
        field = [ln.split()[0] for ln in rig("field", key.rsplit("-", 1)[0]).splitlines() if re.match(r"\s*\d+\s", ln)][:8]
        say("switches", rows, "swept", field)
        for _ in range(6):
            say("coin", rig("coin").strip()[-80:])
            say("game", rig("game").strip()[-120:])
            if wait_for(r"in_game 0 -> 1", 30):
                break
        result["game_started"] = any("in_game 0 -> 1" in ln for ln in lines)
        pops[:] = [ln.split()[0] for ln in rows if "SLING" not in ln.upper()]
        rig("press", "36", 100)                            # three more players: enough balls for the cases that lose one
        time.sleep(1.5)
        rig("press", "36", 100)
        led = os.path.join(out, "led.csv")
        rig("led", P.win_to_wsl(os.path.join(out, "led.py")), 53, P.win_to_wsl(led))
        time.sleep(3)
        say("plunge", plunge().strip()[-80:])
        for go in range(2 if "--bare" in sys.argv else 0):               # what the game does with a drained ball and no mode at all
            for _ in range(8):
                rig("press", pops[0], 60)
                time.sleep(6)
            was = len(read())
            say("bare drain", go + 1, rig("drain").strip()[-120:])
            time.sleep(14)
            say("  then", [ln[:150] for ln in read()[was:] if re.search(r"game:|ball|player|draws", ln)][:12])
            say("  lane", rig("feed").splitlines()[-4:])
            say("  plunge", plunge().strip()[-60:])
        for k, (name, _do, _steps, drive, must, never) in enumerate(cases, 1):
            here = {"case": k, "name": name, "ok": False}
            result["cases"].append(here)
            began = False
            if any(d == "play" for _p, d in drive):        # the ball is to be lost: the game's own save runs out first,
                plunge()                              # and it counts only once it sees a hit
                for _ in range(5):
                    rig("press", pops[0], 60)
                    time.sleep(8)
            for tries in range(70):                        # the game's own ball save runs out first
                if any(re.search(r"CASE %d " % k, ln) for ln in read()):
                    began = True
                    break
                if tries % 6 == 5:
                    plunge()
                rig("press", pops[0], 60)
                rig("press", slings[0], 60)
            if not began:
                here["why"] = "did not start"
                say(here)
                continue
            since = max(i for i, ln in enumerate(lines) if re.search(r"CASE %d " % k, ln))
            time.sleep(1.5)
            if name != UNPLAYED:
                here["launched"] = plunge().strip()[-80:]     # a save begun with the ball in the lane leaves it there
            if name != UNPLAYED and any("shooter lane is out" in ln for ln in lines[since:]):
                for _ in range(8):                             # the launch may have come before the ball did
                    if wait_for(r"ball save: (the ball is out|over)", 6, since):
                        break
                    here["launched"] = plunge().strip()[-80:]
            for sw in field if name != UNPLAYED else ():       # the game counts a ball as played once it hits a few things
                rig("press", sw, 60)
            t0, drained = time.time(), False
            for pat, do in [d for d in drive if d[1] != "play"]:
                if pat.startswith(AT):
                    while time.time() - t0 < float(pat[3:]):
                        rig("press", pops[0], 60)
                else:
                    pat, _, c = pat.partition("#")
                    seen = drained and pat in (SAVED, LOST) and wait_for(pat, 15, since, int(c or 1))
                    if drained and pat in (SAVED, LOST) and not seen:      # the one drained was a stray of the rig's
                        here.setdefault("drain", []).append("again: " + rig("drain").strip()[-100:])
                    if not seen and not wait_for(pat, 100, since, int(c or 1)):
                        here["why"] = "never logged %s" % pat
                        break
                if do == "lane":                           # nobody launched it: it is still there 6 s later
                    time.sleep(6)
                    here["feed"] = rig("feed").splitlines()[-12:]
                    here["plunge"] = plunge().strip()[-200:]
                    time.sleep(3)
                elif do == "tilt":
                    say(rig("tilt").strip()[-100:])
                elif do:
                    time.sleep({"drain8": 6, "tiltdrain": 1}.get(do, 0))
                    here.setdefault("drain", []).append(rig("drain").strip()[-120:])
                    drained = True
            time.sleep(2)
            read()
            got = lines[since:]
            at = 0
            for pat in must:
                j = next((i for i in range(at, len(got)) if re.search(pat, got[i])), None)
                if j is None:
                    here.setdefault("why", "never logged %s after line %d" % (pat, at))
                    break
                at = j + 1
            bad = [p for p in never if any(re.search(p, ln) for ln in got)]
            if bad:
                here["why"] = "logged %s" % bad
            here["ok"] = "why" not in here
            say("CASE", k, name, "OK" if here["ok"] else here["why"])
            if not any("MODE over" in ln for ln in got):   # end it: the next slingshot hit starts the next case
                rig("press", slings[0], 60)
                wait_for("MODE over", 10, since)
        rig("ledoff", "led.py")
        return 0
    finally:
        with open(os.path.join(out, "mode.log"), "w", encoding="utf-8") as f:
            f.write("\n".join(lines))
        with open(os.path.join(out, "ballfeed.log"), "w", encoding="utf-8") as f:
            f.write(rig("feed"))
        with open(os.path.join(out, "result.json"), "w", encoding="utf-8") as f:
            json.dump(result, f, indent=1, default=str)
        try:
            webui_shot.api(url, "ui.select_tab", "emulate")
            st = webui_shot.state(url).get("emulate", {})
            if st.get("up") or st.get("running"):
                webui_shot.api(url, "emulate.toggle")
                time.sleep(15)
        except Exception as e:                        # noqa: BLE001
            print("stop:", e, flush=True)
        proc.terminate()
        say("rig after:", rig("ps").strip() or "(nothing running)")
        say("PASSED %d of %d" % (sum(c["ok"] for c in result["cases"]), len(cases)))
        say("FINISHED")


if __name__ == "__main__":
    sys.exit(main())
