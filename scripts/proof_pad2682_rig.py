"""PAD-2682 emulator proof: a Blocks mode makes the pop bumpers kick softer or harder, on the game's own bus commands.

    python scripts/proof_pad2682_rig.py <out dir> <port key> <card .raw> --slot N

One blocks mode, POPS, through the app's Try it (Write's own code), hidden and muted on rig slot N (taken for PAD-2682).
Ball 1: every pop to 150 %, 3 s later the first one alone to 25 %, all back to normal, 150 % again, then the mode ends.
Then the mode starts again (50 %) and the ball is tilted; it starts once more on the next ball (50 %) and the ball drains.

The boards claim 1000 ticks a second (PAD_NB_HWID=3e8), so a rule's pulse time reads in ms. PAD_NB_TRACE=1 writes every
frame: cmd 41 is the rule a coil fires by (byte 3 the coil, 4 the power, 5-6 the pulse, 26 the switch input).

Saved in <out>: mode.log, rules.txt (every cmd 41 with what the mode log said between), result.json, rig_running.png."""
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

P.RIG_HELPER = P.RIG_HELPER.replace("PAD-1668", "PAD-2682").replace(
    "    modelog) cat",
    '    tilt)    python3 modes/newbuild/vmdrive.py tilt "$CFG" ;;\n'
    '    rules)   for f in "$PAD_HOME/padslots/%(slot)s/gzwatch.log" "$PAD_HOME/padslots/%(slot)s/root/dump/gzwatch.log"; do '
    '[ -f "$f" ] && { grep -aE "^\\[nbts\\] .*cmd=41 " "$f"; break; }; done ;;\n'
    '    pops)    grep -hiE "bumper" "$PAD_HOME/padslots/%(slot)s/root/dump/tables/$2/switch_list.txt" ;;\n'
    '    logs)    find "$PAD_HOME/padslots/%(slot)s" -maxdepth 2 -name "*.log" | head -20 ;;\n'
    "    modelog) bash riglock.sh use %(slot)s PAD-2682 pop bumper proof >/dev/null 2>&1; cat")
REPO, say, webui_shot, rig_scratch = P.REPO, P.say, P.webui_shot, P.rig_scratch


def program(first):
    n = lambda v: {"k": "num", "v": v}                                                     # noqa: E731
    var = lambda name: {"k": "var", "name": name}                                          # noqa: E731
    pops = lambda which, v: {"op": "pop_power", "which": which, "to": "set", "percent": n(v)}      # noqa: E731
    log = lambda t: {"op": "log", "text": t}                                               # noqa: E731
    wait = {"op": "timer_start", "timer": "t", "ms": n(3000)}
    step = lambda k, do: {"op": "if", "cond": {"k": "cmp", "op": "=", "a": var("step"), "b": n(k)},   # noqa: E731
                          "then": do, "else": []}
    return {
        "name": "POPS", "seconds": 0, "ends_on_drain": True, "game_modes": "block",
        "vars": [{"name": "step", "reset": "mode"}, {"name": "ran", "reset": "game"}], "timers": [{"name": "t"}],
        "scripts": [
            {"hat": {"kind": "switch", "when": "idle"}, "do": [{"op": "start_mode"}]},
            {"hat": {"kind": "any_shot", "when": "idle"}, "do": [{"op": "start_mode"}]},
            {"hat": {"kind": "mode_start"}, "do": [
                {"op": "if", "cond": {"k": "cmp", "op": "=", "a": var("ran"), "b": n(0)},
                 "then": [log("STEP all 150"), pops("all", 150), wait],
                 "else": [log("STEP all 50"), pops("all", 50)]},
                {"op": "change", "var": "ran", "how": "add", "by": n(1)}]},
            {"hat": {"kind": "timer_done", "timer": "t"}, "do": [
                {"op": "change", "var": "step", "how": "add", "by": n(1)},
                step(1, [log("STEP one 25"), pops(first, 25), wait]),
                step(2, [log("STEP normal"), {"op": "pop_power", "which": "all", "to": "normal"}, wait]),
                step(3, [log("STEP all 150 again"), pops("all", 150), wait]),
                step(4, [log("STEP mode ends"), {"op": "end_mode"}])]}]}


def main():
    out, key, card = os.path.abspath(sys.argv[1]), sys.argv[2], sys.argv[3]
    slot = sys.argv[sys.argv.index("--slot") + 1]
    held = subprocess.run([r"C:\Program Files\Git\bin\bash.exe", "tools/spike2_emu/riglock.sh", "list"], cwd=REPO,
                          capture_output=True, text=True).stdout
    if not re.search(r"^%s\s+PAD-2682\b" % slot, held, re.M):
        print("refused: slot %s is not held by PAD-2682:\n%s" % (slot, held))
        return 2
    os.makedirs(out, exist_ok=True)
    from pinball_decryptor.plugins.stern import block_modes as BM, mode_project as MP
    prof = MP.profiles()[re.sub(r"[-.]", "_", key)]
    result = {"title": prof.label, "pops": list(prof.pop_bumpers)}
    rig = P.Rig(slot, out)
    scratch = rig_scratch.make("pad2682rig-")
    project = os.path.join(scratch, "%s Extract" % prof.label)
    bdir = os.path.join(project, "modes", "pops")
    os.makedirs(bdir)
    with open(os.path.join(project, ".extract_source.json"), "w", encoding="utf-8") as f:
        json.dump({"input_path": card, "input_name": os.path.basename(card), "card_version": key.rsplit("-", 1)[1]}, f)
    with open(os.path.join(bdir, "blocks.json"), "w", encoding="utf-8") as f:
        json.dump(program(prof.pop_bumpers[0]), f, indent=1)
    BM.save(project, "pops", BM.load(project, "pops"))
    result["problems"] = BM.problems(BM.load(project, "pops"), **BM.card_checks(prof))
    say("problems", result["problems"])
    with open(os.path.expandvars(r"%APPDATA%\pinball_decryptor\settings.json"), encoding="utf-8") as f:
        codes = json.load(f).get("preview_codes", [])
    launcher, settings = os.path.join(scratch, "launch2682.py"), os.path.join(scratch, "settings.json")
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
           "PAD_SLOT": slot, "PAD_TICKET": "", "PAD_LABEL": "PAD-2682", "PAD_HIDDEN": "1", "PAD_AUDIO": "0",
           "PAD_PWLIB": r"C:\tmp\pwlib", "PAD_NB_TRACE": "1", "PAD_NB_HWID": "3e8",
           "WSLENV": (os.environ.get("WSLENV", "") + ":PAD_NB_TRACE/u:PAD_NB_HWID/u").lstrip(":")}
    proc, url = webui_shot.start_server(settings, scratch, app_cmd=[sys.executable, launcher], extra_env=env)
    log, pop_sw = "", []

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
        for sw in pop_sw * 6:                          # the pop bumpers' own switches: each hit starts it and scores
            if wait_for(pat, 1, 0.5, n):
                return True
            rig("press", sw, 60)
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
            table = rig("pops", key.rsplit("-", 1)[0])
            if re.search(r"^\s*\d+\s", table, re.M):
                break
            time.sleep(5)
        pop_sw = [ln.split()[0] for ln in table.splitlines() if re.match(r"\s*\d+\s", ln) and "arget" not in ln]
        say("pop switches", table)
        for _ in range(6):
            say("coin", rig("coin").strip()[-80:])
            say("game", rig("game").strip()[-120:])
            if wait_for(r"in_game 0 -> 1", 45):
                break
        result["game_started"] = "in_game 0 -> 1" in log
        say("plunge", rig("plunge").strip()[-80:])
        time.sleep(6)
        result["started"] = start_mode("STEP all 150")
        rig.shot("rig_running.png")
        for sw in pop_sw * 2:                              # hits while each strength is on: they still score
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
        say("drain", rig("drain").strip()[-80:])
        wait_for("the ball ended", 60)
        time.sleep(5)
        log = rig("modelog")
        rules = rig("rules")
        say("logs", rig("logs"))
        with open(os.path.join(out, "mode.log"), "w", encoding="utf-8") as f:
            f.write(log)
        with open(os.path.join(out, "rules.txt"), "w", encoding="utf-8") as f:
            f.write(rules)
        result["pops_log"] = [ln[-150:] for ln in log.splitlines() if "pops:" in ln or "STEP" in ln]
        result["rule_frames"] = len(rules.splitlines())
        print("\n".join(result["pops_log"]))
        return 0
    finally:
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
        say("FINISHED")


if __name__ == "__main__":
    sys.exit(main())
