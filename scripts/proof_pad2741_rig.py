"""PAD-2741 emulator proof: a Blocks mode makes the slingshots kick softer or harder, on the game's own bus commands.

    python scripts/proof_pad2741_rig.py <out dir> <port key> <card .raw> --slot N [--drain]

One blocks mode, SLINGS, through the app's Try it (Write's own code), hidden and muted on rig slot N (taken for PAD-2741).
Ball 1: every slingshot to 150 %, 3 s later the first one alone to 25 %, all back to normal while the pop bumpers go to 75 %,
150 % again, then the mode ends. Then it starts again (50 %) and the ball is tilted; once more on the next ball and it drains.
--drain is the ball's end alone, on ball 1: 50 % beside the game's own modes (so its ball save runs out), then drains.

The boards claim 1000 ticks a second (PAD_NB_HWID=3e8), so a rule's pulse time reads in ms. PAD_NB_TRACE=1 writes every
frame: cmd 41 is the rule a coil fires by (byte 3 the coil, 4 the power, 5-6 the pulse, 26 the switch input).
Each change the mode log tells is looked up on the bus: that pulse time within a second, on the same coil every time, at
the power the game had. No coil but those may change.

Saved in <out>: mode.log, rules.txt (every cmd 41), result.json (with "checks" and "bad"), rig_running.png."""
import json
import os
import re
import site
import subprocess
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import proof_pad1668_rig as P  # noqa: E402

TICKET = os.environ.get("PAD_PROOF_TICKET", "PAD-2741")            # who holds the rig
P.RIG_HELPER = P.RIG_HELPER.replace("PAD-1668", TICKET).replace(
    "    modelog) cat",
    '    tilt)    python3 modes/newbuild/vmdrive.py tilt "$CFG" ;;\n'
    '    rules)   for f in "$PAD_HOME/padslots/%(slot)s/gzwatch.log" "$PAD_HOME/padslots/%(slot)s/root/dump/gzwatch.log"; do '
    '[ -f "$f" ] && { grep -aE "^\\[nbts\\] .*cmd=41 " "$f"; break; }; done ;;\n'
    '    slings)  grep -hiE "sling" "$PAD_HOME/padslots/%(slot)s/root/dump/tables/$2/switch_list.txt" ;;\n'
    '    shots)   grep -iE "target|spinner|orbit|ramp made" "$PAD_HOME/padslots/%(slot)s/root/dump/tables/$2/switch_list.txt" '
    '| grep -viE "lower|opto|x2|motor|kicker|eject" ;;\n'
    '    logs)    find "$PAD_HOME/padslots/%(slot)s" -maxdepth 2 -name "*.log" | head -20 ;;\n'
    "    hold)    ;;\n    modelog) cat").replace(
    'case "$1" in', "bash riglock.sh use %(slot)s " + TICKET + ' pop and sling power proof >/dev/null 2>&1 || '
    '{ echo LOCK-LOST; exit 75; }\ncase "$1" in', 1)               # no command reaches a rig that is not ours
REPO, say, webui_shot, rig_scratch = P.REPO, P.say, P.webui_shot, P.rig_scratch


class OurRig(P.Rig):
    """The rig, held for as long as the proof runs: a lock lapses after 5 idle minutes, and a card's copy takes longer."""

    def __init__(self, slot, out):
        super().__init__(slot, out)
        self.over = threading.Event()
        threading.Thread(target=self._hold, daemon=True).start()

    def _hold(self):
        while not self.over.wait(60):
            super().__call__("hold")

    def __call__(self, *args, **kw):
        got = super().__call__(*args, **kw)
        if "LOCK-LOST" in got:
            raise SystemExit("slot %s is someone else's now: stopped" % self.slot)
        return got


def program(first, pop, drain=False):                              # pop: the name of the first pop bumper, "" = none
    n = lambda v: {"k": "num", "v": v}                                                     # noqa: E731
    var = lambda name: {"k": "var", "name": name}                                          # noqa: E731
    slings = lambda which, v, op="sling_power": {"op": op, "which": which, "to": "set", "percent": n(v)}   # noqa: E731
    pops = lambda which, v: [slings(which, v, "pop_power")] if pop else []                 # noqa: E731
    log = lambda t: {"op": "log", "text": t}                                               # noqa: E731
    wait = {"op": "timer_start", "timer": "t", "ms": n(3000)}
    step = lambda k, do: {"op": "if", "cond": {"k": "cmp", "op": "=", "a": var("step"), "b": n(k)},   # noqa: E731
                          "then": do, "else": []}
    if drain:
        return {"name": "SLINGS", "seconds": 0, "ends_on_drain": True, "game_modes": "stack", "scripts": [
            {"hat": {"kind": "switch", "when": "idle"}, "do": [{"op": "start_mode"}]},
            {"hat": {"kind": "any_shot", "when": "idle"}, "do": [{"op": "start_mode"}]},
            {"hat": {"kind": "mode_start"}, "do": [log("STEP all 50"), slings("all", 50), *pops("all", 50)]}]}
    return {
        "name": "SLINGS", "seconds": 0, "ends_on_drain": True, "game_modes": "block",
        "vars": [{"name": "step", "reset": "mode"}, {"name": "ran", "reset": "game"}], "timers": [{"name": "t"}],
        "scripts": [
            {"hat": {"kind": "switch", "when": "idle"}, "do": [{"op": "start_mode"}]},
            {"hat": {"kind": "any_shot", "when": "idle"}, "do": [{"op": "start_mode"}]},
            {"hat": {"kind": "mode_start"}, "do": [
                {"op": "if", "cond": {"k": "cmp", "op": "=", "a": var("ran"), "b": n(0)},
                 "then": [log("STEP all 150"), slings("all", 150), *pops("all", 150), wait],
                 "else": [log("STEP all 50"), slings("all", 50), *pops("all", 50)]},
                {"op": "change", "var": "ran", "how": "add", "by": n(1)}]},
            {"hat": {"kind": "timer_done", "timer": "t"}, "do": [
                {"op": "change", "var": "step", "how": "add", "by": n(1)},
                step(1, [log("STEP one 25"), slings(first, 25), *pops(pop, 25), wait]),
                step(2, [log("STEP normal"), {"op": "sling_power", "which": "all", "to": "normal"},
                         *pops("all", 75), wait]),
                step(3, [log("STEP all 150 again"), slings("all", 150), wait]),
                step(4, [log("STEP mode ends"), {"op": "end_mode"}])]}]}


def check(log, rules):
    """(what held, what did not): the mode log's changes against the rules the game sent its node boards."""
    ok, bad, frames = [], [], []
    for m in re.finditer(r"t=(\d+) node=(\d+) cmd=41 len=\d+ ([0-9a-f]{12,})", rules):
        d = bytes.fromhex(m[3])
        frames.append((int(m[1]), (int(m[2]), d[3]), *((d[4], d[5] | d[6] << 8) if len(d) > 25 else (0, 0))))   # when, coil, power, ms (a short one clears it)
    coil, stock = {}, {}
    told = [(int(m[1]), m[2], int(m[3])) for m in re.finditer(
        r"^\s*(\d+) \[pad\] ((?:slings|pops): [a-z ]+\d+) (?:back )?to (\d+) ms", log, re.M)]
    first = min([t for t, _w, _ms in told], default=0)
    for t, c, power, ms in frames:
        if t < first - 50:
            stock[c] = (power, ms)

    def near(t, ms, c):
        """The frame that put coil `c` at `ms` for the log's line at `t`, or None."""
        off = [f for f in frames if f[1] == c and f[0] <= t + 1000]
        after = [f[0] for f in frames if f[1] == c and f[0] > t + 1000 and f[3]]
        until = after[0] if off and not off[-1][3] and after else t + 1000     # between balls the game clears its rules: its next counts
        return next((f for f in frames if f[1] == c and t - 50 <= f[0] <= until and f[3] == ms), None)

    # which coil is whose: the one that did all the log says of it (several change in one tick, in the boards' own order)
    fits = {who: {c for c in stock if stock[c][1] and all(near(t, ms, c) for t, w, ms in told if w == who)} for _t, who, _ms in told}
    for who in sorted(fits, key=lambda w: len(fits[w])):
        free = sorted(fits[who] - set(coil.values()))
        if free:
            coil[who] = free[0]
        else:
            bad.append("%s: no coil did all the log says of it" % who)
    for t, who, ms in told:
        if who in coil:
            same = near(t, ms, coil[who])[2] == stock[coil[who]][0]
            (ok if same else bad).append("%d %s to %d ms: node %d coil %d%s" % ((t, who, ms) + coil[who] + ("" if same else ", its power changed",)))
    for i, (t, c, power, ms) in enumerate(frames):
        if t > first and ms and c not in coil.values() and stock.get(c, (0, 0))[1] and stock[c] != (power, ms):
            bad.append("%d node %d coil %d changed: %s -> %s" % ((t,) + c + (stock[c], (power, ms))))
    for who, c in sorted(coil.items()):                    # the last word: what the log told last (its own, or a mode still up)
        last, want = [f for f in frames if f[1] == c and f[3]][-1], [ms for _t, w, ms in told if w == who][-1]
        (ok if last[2:] == (stock[c][0], want) else bad).append("%s: node %d coil %d ends at %s, asked %d ms" % ((who,) + c + (last[2:], want)))
    return ok, bad


def main():
    out, key, card = os.path.abspath(sys.argv[1]), sys.argv[2], sys.argv[3]
    slot = sys.argv[sys.argv.index("--slot") + 1]
    drain_only = "--drain" in sys.argv
    held = subprocess.run([r"C:\Program Files\Git\bin\bash.exe", "tools/spike2_emu/riglock.sh", "list"], cwd=REPO,
                          capture_output=True, text=True).stdout
    if not re.search(r"^%s\s+%s\b" % (slot, TICKET), held, re.M):
        print("refused: slot %s is not held by %s:\n%s" % (slot, TICKET, held))
        return 2
    os.makedirs(out, exist_ok=True)
    from pinball_decryptor.plugins.stern import block_modes as BM, mode_project as MP
    want = re.sub(r"[-.]", "_", key)
    if want not in MP.profiles():                          # no shipped port: the one the app works out for itself
        from pinball_decryptor.plugins.stern import port_derive, title_reader
        game, version, elf = title_reader.game_program(card)
        got = port_derive.ensure_port(elf, game, version)
        say("derived", got.path or got.missing)
    prof = MP.profiles()[want]
    result = {"title": prof.label, "slings": list(prof.slingshots), "pops": list(prof.pop_bumpers)}
    rig = OurRig(slot, out)
    scratch = rig_scratch.make("pad2741rig-")
    project = os.path.join(scratch, "%s Extract" % prof.label.replace(":", ""))
    bdir = os.path.join(project, "modes", "slings")
    os.makedirs(bdir)
    with open(os.path.join(project, ".extract_source.json"), "w", encoding="utf-8") as f:
        json.dump({"input_path": card, "input_name": os.path.basename(card), "card_version": key.rsplit("-", 1)[1]}, f)
    with open(os.path.join(bdir, "blocks.json"), "w", encoding="utf-8") as f:
        json.dump(program(prof.slingshots[0], (prof.pop_bumpers or ("",))[0], drain_only), f, indent=1)
    BM.save(project, "slings", BM.load(project, "slings"))
    result["problems"] = BM.problems(BM.load(project, "slings"), **BM.card_checks(prof))
    say("problems", result["problems"])
    with open(os.path.expandvars(r"%APPDATA%\pinball_decryptor\settings.json"), encoding="utf-8") as f:
        codes = json.load(f).get("preview_codes", [])
    launcher, settings = os.path.join(scratch, "launch2741.py"), os.path.join(scratch, "settings.json")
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
    env = {"PYTHONPATH": site.getusersitepackages(), "TEMP": tmp, "TMP": tmp, "PAD_UI_NO_RIG": "", "PAD_UI_NO_PREREQS": "1",
           "PAD_SLOT": slot, "PAD_TICKET": "", "PAD_LABEL": TICKET, "PAD_HIDDEN": "1", "PAD_AUDIO": "0",
           "PAD_PWLIB": r"C:\tmp\pwlib", "PAD_NB_TRACE": "1", "PAD_NB_HWID": "3e8",
           "PAD_PF_WAIT": "600",  # a first boot on a busy PC names its switches later than the usual 120 s
           "WSLENV": (os.environ.get("WSLENV", "") + ":PAD_NB_TRACE/u:PAD_NB_HWID/u:PAD_PF_WAIT/u").lstrip(":")}
    proc, url = webui_shot.start_server(settings, scratch, app_cmd=[sys.executable, launcher], extra_env=env)
    log, sling_sw, shot_sw = "", [], []

    def wait_for(pat, secs, every=2.0, n=1):
        nonlocal log
        t = time.time()
        while time.time() - t < secs:
            log = rig("modelog")
            if len(re.findall(pat, log)) >= n:
                return True
            time.sleep(every)
        return False

    def start_mode(pat, n=1):
        for k in range(4):
            # the slingshots' own switches: each hit starts it and scores; then real shots, for a game (The Munsters)
            # that tells a mode of its shots only
            for sw in sling_sw * 2 + shot_sw[:6]:
                if wait_for(pat, 1, 0.5, n):
                    return True
                rig("press", sw, 60)
            if k < 3:                                    # a game that first asks which character to play: launch picks it
                say("plunge", rig("plunge").strip()[-80:])
        return wait_for(pat, 5, 1, n)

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
            time.sleep(5)
        result["tryit"] = {"state": ts.get("state"), "reason": ts.get("reason")}
        if ts.get("state") != "live":
            return 2
        result["game_up"] = wait_for(r"in_game 0, player 1", 900, 5)        # a first run copies the card off its drive
        time.sleep(15)
        for _ in range(30):                               # the game's first run here publishes its table a minute in
            table = rig("slings", key.rsplit("-", 1)[0])
            if re.search(r"^\s*\d+\s", table, re.M):
                break
            time.sleep(5)
        sling_sw = [ln.split()[0] for ln in table.splitlines() if re.match(r"\s*\d+\s", ln) and "arget" not in ln]
        say("slingshot switches", table)
        shot_sw = [ln.split()[0] for ln in rig("shots", key.rsplit("-", 1)[0]).splitlines() if re.match(r"\s*\d+\s", ln)]
        for _ in range(6):
            say("coin", rig("coin").strip()[-80:])
            say("game", rig("game").strip()[-120:])
            if wait_for(r"in_game 0 -> 1", 45):
                break
        result["game_started"] = "in_game 0 -> 1" in log
        say("plunge", rig("plunge").strip()[-80:])
        time.sleep(40 if key.startswith("turtles") else 6)  # a switch hit while the turtle is picked is ignored for good
        if drain_only:
            result["started"] = start_mode("STEP all 50")
        else:
            result["started"] = start_mode("STEP all 150")
            rig.shot("rig_running.png")
            for sw in sling_sw * 2:                              # hits while each strength is on: they still score
                rig("press", sw, 60)
            result["ended"] = wait_for("STEP mode ends", 60)
            time.sleep(3)
            result["started_2"] = start_mode("STEP all 50")
            time.sleep(3)
            say("tilt", rig("tilt").strip()[-120:])
            time.sleep(20)
            for _ in range(3):
                say("plunge", rig("plunge").strip()[-80:])
                time.sleep(8)
                if start_mode("STEP all 50", 2):
                    break
            result["started_3"] = len(re.findall("STEP all 50", log)) >= 2
        time.sleep(3)
        for _ in range(6):                                 # the ball save may serve it again
            say("drain", rig("drain").strip()[-80:])
            if wait_for(r"back to \d+ ms \(the ball ended", 12):
                break
            say("plunge", rig("plunge").strip()[-80:])
            for k in range(20):
                rig("press", sling_sw[k % len(sling_sw)], 60)
                time.sleep(1)
        time.sleep(8)
        say("plunge", rig("plunge").strip()[-80:])         # the next ball: the game sends its rules again
        time.sleep(8)
        log = rig("modelog")
        rules = rig("rules")
        say("logs", rig("logs"))
        with open(os.path.join(out, "mode.log"), "w", encoding="utf-8") as f:
            f.write(log)
        with open(os.path.join(out, "rules.txt"), "w", encoding="utf-8") as f:
            f.write(rules)
        result["log"] = [ln[-150:] for ln in log.splitlines() if "slings:" in ln or "pops:" in ln or "STEP" in ln]
        result["rule_frames"] = len(rules.splitlines())
        result["checks"], result["bad"] = check(log, rules)
        if not result.get("started") or not result["log"]:
            result["bad"].append("the mode never started: nothing was proven")
        if prof.pop_bumpers and not any("pops: " in ln for ln in result["log"]):
            result["bad"].append("no pop bumper changed")
        print("\n".join(result["log"] + result["checks"] + ["BAD " + b for b in result["bad"]]))
        return 1 if result["bad"] else 0
    finally:
        with open(os.path.join(out, "result.json"), "w", encoding="utf-8") as f:
            json.dump(result, f, indent=1, default=str)
        try:
            rig("hold")                                # a game that is someone else's now is not ours to stop
            webui_shot.api(url, "ui.select_tab", "emulate")
            st = webui_shot.state(url).get("emulate", {})
            if st.get("up") or st.get("running"):
                webui_shot.api(url, "emulate.toggle")
                time.sleep(15)
        except (Exception, SystemExit) as e:          # noqa: BLE001
            print("stop:", e, flush=True)
        proc.terminate()
        rig.over.set()
        say("rig after:", rig("ps").strip() or "(nothing running)")
        say("FINISHED")


if __name__ == "__main__":
    sys.exit(main())
