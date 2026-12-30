"""PAD-2740 emulator proof: the brightness of a one-color light in Mode Blocks is the level the game's light board gets.

    python scripts/proof_pad2740_rig.py <out dir> <port key> <card .raw> --slot N --lights "MASER,POWERLINE CENTER"

One blocks mode, LEVELS, through the app's Try it (Write's own code), hidden and muted on rig slot N (taken for
PAD-2740). Once it runs, the lights are held at 25, 60 and 100 %, then pulse at 60 %, then are off, 2 s each, with the
colors the page keeps for those percents. Their levels are read off the shim's LED view (dump/padled) 25 times a second
in the rig, next to the mode log's last STEP line. Saved in <out>: levels.json, mode.log, result.json, rig_running.png.
"""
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

SAMPLER = r'''
import json, re, sys, time
sys.path.insert(0, "modes/newbuild")
import lightcheck as L
dump, io, names = sys.argv[1], sys.argv[2], sys.argv[3].split(",")
at = {k: v for k, v in L.leds(io).items() if k in names}
out, end, last = [], time.time() + float(sys.argv[4]), ""
while time.time() < end:
    steps = re.findall(r"STEP (.*)", open(dump + "/mode.log", errors="replace").read())
    b = open(dump + "/padled", "rb").read()
    got = {n: max(b[L.HDR + L.IDX * node + i] for node, i in where) for n, where in at.items()}
    out.append([round(time.time(), 2), steps[-1].strip() if steps else "", got])
    if steps and steps[-1].startswith("over"):
        break
    time.sleep(0.04)
print("LEVELS " + json.dumps({"at": at, "samples": out}))
'''
P.RIG_HELPER = P.RIG_HELPER.replace("PAD-1668", "PAD-2740").replace(
    "    modelog) cat",
    '    levels)  python3 "$2" "$ROOT/dump" "$ROOT/dump/tables/$3/led_io.txt" "$4" "$5" ;;\n'
    '    pops)    grep -hiE "bumper" "$ROOT/dump/tables/$2/switch_list.txt" ;;\n'
    "    modelog) bash riglock.sh use %(slot)s PAD-2740 light level proof >/dev/null 2>&1; cat")
REPO, say, webui_shot, rig_scratch = P.REPO, P.say, P.webui_shot, P.rig_scratch
#: what the page keeps for each percent (lightfx.js pctColour), and the level the board must get
STEPS = [("25", "#404040", "solid"), ("60", "#999999", "solid"), ("100", "#ffffff", "solid"), ("pulse 60", "#999999", "pulse"),
         ("off", "#000000", "solid")]


def program(lights):
    n = lambda v: {"k": "num", "v": v}                                                     # noqa: E731
    wait = {"op": "timer_start", "timer": "t", "ms": n(2000)}
    do = [[{"op": "log", "text": "STEP " + word}] + [{"op": "light_shot", "shot": "", "insert": x, "color": color, "pattern": pat, "rate": None}
                                                    for x in lights] + [wait] for word, color, pat in STEPS]
    do.append([{"op": "log", "text": "STEP over"}, {"op": "end_mode"}])
    when = lambda k, body: {"op": "if", "cond": {"k": "cmp", "op": "=", "a": {"k": "var", "name": "step"}, "b": n(k)},   # noqa: E731
                            "then": body, "else": []}
    return {"name": "LEVELS", "seconds": 0, "ends_on_drain": True, "game_modes": "block",
            "vars": [{"name": "step", "reset": "mode"}], "timers": [{"name": "t"}],
            "scripts": [{"hat": {"kind": "switch", "when": "idle"}, "do": [{"op": "start_mode"}]},
                        {"hat": {"kind": "any_shot", "when": "idle"}, "do": [{"op": "start_mode"}]},
                        {"hat": {"kind": "mode_start"}, "do": do[0]},
                        {"hat": {"kind": "timer_done", "timer": "t"}, "do": [{"op": "change", "var": "step", "how": "add", "by": n(1)}]
                         + [when(k, body) for k, body in enumerate(do) if k]}]}


def judge(levels):
    """{light: {step: (lowest, highest) level once the change has settled (0.5 s in)}}"""
    got, began = {}, {}
    for t, step, by in levels["samples"]:
        if t - began.setdefault(step, t) >= 0.5:
            for name, v in by.items():
                lo, hi = got.setdefault(name, {}).get(step, (v, v))
                got[name][step] = (min(lo, v), max(hi, v))
    return got


def main():
    out, key, card = os.path.abspath(sys.argv[1]), sys.argv[2], sys.argv[3]
    slot, lights = (sys.argv[sys.argv.index(k) + 1] for k in ("--slot", "--lights"))
    lights = lights.split(",")
    held = subprocess.run([r"C:\Program Files\Git\bin\bash.exe", "tools/spike2_emu/riglock.sh", "list"], cwd=REPO,
                          capture_output=True, text=True).stdout
    if not re.search(r"^%s\s+PAD-2740\b" % slot, held, re.M):
        print("refused: slot %s is not held by PAD-2740:\n%s" % (slot, held))
        return 2
    os.makedirs(out, exist_ok=True)
    from pinball_decryptor.plugins.stern import block_modes as BM, mode_project as MP
    prof = MP.profiles()[re.sub(r"[-.]", "_", key)]
    assert set(lights) <= set(prof.one_colour), (lights, prof.one_colour)
    result, rig = {"title": prof.label, "lights": lights, "passed": False}, P.Rig(slot, out)
    scratch = rig_scratch.make("pad2740rig-")
    project = os.path.join(scratch, "%s Extract" % prof.label)
    bdir = os.path.join(project, "modes", "levels")
    os.makedirs(bdir)
    with open(os.path.join(project, ".extract_source.json"), "w", encoding="utf-8") as f:
        json.dump({"input_path": card, "input_name": os.path.basename(card), "card_version": key.rsplit("-", 1)[1]}, f)
    with open(os.path.join(bdir, "blocks.json"), "w", encoding="utf-8") as f:
        json.dump(program(lights), f, indent=1)
    BM.save(project, "levels", BM.load(project, "levels"))
    result["problems"] = BM.problems(BM.load(project, "levels"), **BM.card_checks(prof))
    say("problems", result["problems"])
    sampler = os.path.join(out, "sampler.py")
    with open(sampler, "w", encoding="utf-8", newline="\n") as f:
        f.write(SAMPLER)
    with open(os.path.expandvars(r"%APPDATA%\pinball_decryptor\settings.json"), encoding="utf-8") as f:
        codes = json.load(f).get("preview_codes", [])
    launcher, settings = os.path.join(scratch, "launch2740.py"), os.path.join(scratch, "settings.json")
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
           "PAD_SLOT": slot, "PAD_TICKET": "", "PAD_LABEL": "PAD-2740", "PAD_HIDDEN": "1", "PAD_AUDIO": "0", "PAD_PWLIB": r"C:\tmp\pwlib"}
    proc, url = webui_shot.start_server(settings, scratch, app_cmd=[sys.executable, launcher], extra_env=env)
    log = ""

    def wait_for(pat, secs, every=1.0):
        nonlocal log
        end = time.time() + secs
        while time.time() < end:
            log = rig("modelog")
            if re.search(pat, log):
                return True
            time.sleep(every)
        return False

    try:
        webui_shot.api(url, "ui.pick_manufacturer", "stern")
        webui_shot.api(url, "ui.select_tab", "modes")
        time.sleep(3)
        webui_shot.api(url, "modes.tryit")
        t0, last, ts = time.time(), None, {}
        while time.time() - t0 < 1500:
            ts = (webui_shot.state(url).get("modes", {}) or {}).get("tryit") or {}
            now = (ts.get("state"), (ts.get("reason") or "")[:300])
            if now != last:
                say("%5ds tryit %s" % (time.time() - t0, now))
                last = now
            if ts.get("state") in ("live", "ended", "failed"):
                break
            time.sleep(2)
        if ts.get("state") != "live":
            return 2
        result["game_up"] = wait_for(r"in_game 0, player 1", 600, 3)
        title, table = key.rsplit("-", 1)[0], ""
        for _ in range(60):
            table = rig("pops", title)
            if re.search(r"^\s*\d+\s", table, re.M):
                break
            time.sleep(3)
        pops = [ln.split()[0] for ln in table.splitlines() if re.match(r"\s*\d+\s", ln) and "arget" not in ln]
        for _ in range(6):
            rig("coin")
            rig("game")
            if wait_for(r"in_game 0 -> 1", 30):
                break
        say("game started", "in_game 0 -> 1" in log)
        rig("plunge")
        time.sleep(4)
        import threading
        got = {}
        th = threading.Thread(target=lambda: got.update(text=rig("levels", P.win_to_wsl(sampler), title, ",".join(lights), 60)))
        th.start()                                     # reading before the mode starts: the levels it finds there too
        for sw in pops * 6:
            rig("press", sw, 60)
            if wait_for("STEP", 1, 0.5):
                break
        say("mode started", "STEP" in log)
        rig.shot("rig_running.png")
        th.join()
        m = re.search(r"LEVELS (.*)", got["text"])
        if not m:
            say("no levels:", got["text"][-600:])
            return 2
        levels = json.loads(m.group(1))
        with open(os.path.join(out, "levels.json"), "w", encoding="utf-8") as f:
            json.dump(levels, f)
        result["levels"] = seen = judge(levels)
        for name, by in seen.items():
            say(name, by)
        want = {"25": 64, "60": 153, "100": 255, "off": 0}
        result["passed"] = set(seen) == set(lights) and all(
            all(by.get(k) == (v, v) for k, v in want.items()) and by["pulse 60"][0] < 60 < 130 < by["pulse 60"][1] <= 153
            for by in seen.values())
        say("PASSED" if result["passed"] else "NOT PASSED")
        return 0 if result["passed"] else 1
    finally:
        with open(os.path.join(out, "mode.log"), "w", encoding="utf-8") as f:
            f.write(rig("modelog"))
        with open(os.path.join(out, "result.json"), "w", encoding="utf-8") as f:
            json.dump(result, f, indent=1, default=str)
        try:
            webui_shot.api(url, "ui.select_tab", "emulate")
            st = webui_shot.state(url).get("emulate", {})
            if st.get("up") or st.get("running"):
                webui_shot.api(url, "emulate.toggle")
                time.sleep(10)
        except Exception as e:                        # noqa: BLE001
            print("stop:", e, flush=True)
        proc.terminate()
        say("rig after:", rig("ps").strip() or "(nothing running)")
        say("FINISHED")


if __name__ == "__main__":
    sys.exit(main())
