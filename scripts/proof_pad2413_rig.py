"""PAD-2413 emulator proof: a Godzilla blocks mode writes data in the log.

One blocks mode, LOG DATA (60 s). The Building starts it. Each "Mecha exit bottom" hit while it runs adds 1 to the
variable shots, then writes shots, a sum of it with a name, two conditions and a line of text. Godzilla LE 1.16,
hidden and muted on rig slot N.

    python scripts/proof_pad2413_rig.py <out dir> --slot N

Saved in <out>: a rig shot, mode.log, result.json."""

import json
import subprocess
import os
import re
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import proof_pad1668_rig as P  # noqa: E402

P.RIG_HELPER = P.RIG_HELPER.replace("PAD-1668", "PAD-2413")
REPO, say, webui_shot, rig_scratch = P.REPO, P.say, P.webui_shot, P.rig_scratch
CARD, VER, LABEL = P.CARDS["godzilla"][:3]
if not os.path.isfile(CARD):
    CARD = os.path.join(os.path.dirname(CARD), "older versions", os.path.basename(CARD))
BLOCKS = "log_data"
BOTTOM, BUILDING = 51, 77


def program():
    n = lambda v: {"k": "num", "v": v}                                                     # noqa: E731
    shots = {"k": "var", "name": "shots"}
    data = lambda value, text="": {"op": "log", "what": "data", "text": text, "value": value}      # noqa: E731
    return {
        "name": "LOG DATA", "seconds": 60, "ends_on_drain": False, "game_modes": "block",
        "vars": [{"name": "shots", "reset": "mode"}], "timers": [],
        "scripts": [
            {"hat": {"kind": "shot", "shot": "Building", "when": "idle"}, "do": [{"op": "start_mode"}]},
            {"hat": {"kind": "mode_start"}, "do": [{"op": "log", "text": "Mode started"}, data(shots),
                                                   data({"k": "running"})]},
            {"hat": {"kind": "shot", "shot": "Mecha exit bottom", "when": "running"}, "do": [
                {"op": "change", "var": "shots", "how": "add", "by": n(1)}, data(shots),
                data({"k": "op", "op": "*", "a": shots, "b": n(-10)}, '5% of "it"'),
                data({"k": "cmp", "op": ">=", "a": shots, "b": n(2)}, "enough shots")]}]}


def main():
    out = os.path.abspath(sys.argv[1])
    slot = sys.argv[sys.argv.index("--slot") + 1] if "--slot" in sys.argv else ""
    if slot not in ("1", "2", "3", "4", "5"):
        print("refused: --slot must be a rig slot of 1 to 5 taken for PAD-2413, not %r" % slot)
        return 2
    held = subprocess.run([r"C:\Program Files\Git\bin\bash.exe", "tools/spike2_emu/riglock.sh", "list"], cwd=REPO,
                          capture_output=True, text=True).stdout
    if not re.search(r"^%s\s+PAD-2413\b" % slot, held, re.M):
        print("refused: slot %s is not held by PAD-2413:\n%s" % (slot, held))
        return 2
    os.makedirs(out, exist_ok=True)
    result = {"card": LABEL}
    rig = P.Rig(slot, out)
    scratch = rig_scratch.make("pad2413rig-")
    project = os.path.join(scratch, "%s Extract" % LABEL)
    bdir = os.path.join(project, "modes", BLOCKS)
    os.makedirs(bdir)
    with open(os.path.join(bdir, "blocks.json"), "w", encoding="utf-8") as f:
        json.dump(program(), f, indent=1)
    from pinball_decryptor.plugins.stern import block_modes as BM
    BM.save(project, BLOCKS, BM.load(project, BLOCKS))
    with open(os.path.join(project, ".extract_source.json"), "w", encoding="utf-8") as f:
        json.dump({"input_path": CARD, "input_name": os.path.basename(CARD), "card_version": VER}, f)
    real = os.path.expandvars(r"%APPDATA%\pinball_decryptor\settings.json")
    with open(real, encoding="utf-8") as f:
        codes = json.load(f).get("preview_codes", [])
    launcher = os.path.join(scratch, "launch2413.py")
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
           "PAD_UI_NO_PREREQS": "1", "PAD_SLOT": slot, "PAD_TICKET": "", "PAD_LABEL": "PAD-2413",
           "PAD_HIDDEN": "1", "PAD_AUDIO": "0", "PAD_PWLIB": r"C:\tmp\pwlib"}
    proc, url = webui_shot.start_server(settings, scratch, app_cmd=[sys.executable, launcher], extra_env=env)
    say("server", url.split("?")[0], "scratch", scratch)
    try:
        webui_shot.api(url, "ui.pick_manufacturer", "stern")
        webui_shot.api(url, "ui.select_tab", "modes")
        time.sleep(3)
        say("rig before:", rig("ps").strip() or "(nothing running)")
        webui_shot.api(url, "modes.tryit")
        t0, last, ts = time.time(), None, {}
        while time.time() - t0 < 3600:
            ts = (webui_shot.state(url).get("modes", {}) or {}).get("tryit") or {}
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
        time.sleep(90)
        for _ in range(6):
            say("coin", rig("coin").strip()[-80:])
            say("game", rig("game").strip()[-120:])
            time.sleep(25)
            if re.search(r"in_game 0 -> 1", rig("modelog")):
                break
            time.sleep(30)
        result["game_started"] = bool(re.search(r"in_game 0 -> 1", rig("modelog")))
        say("plunge", rig("plunge").strip()[-80:])
        time.sleep(8)
        say("building", rig("press", BUILDING, 150).strip()[-80:])
        time.sleep(6)
        for sw in (BOTTOM, BOTTOM, BOTTOM):
            say("running press", sw, rig("press", sw, 150).strip()[-80:])
            time.sleep(3)
        rig.shot("rig_after.png")
        log = rig("modelog")
        with open(os.path.join(out, "mode.log"), "w", encoding="utf-8") as f:
            f.write(log)
        want = ["Mode started", "shots = 0", "the mode is running = yes"]
        for k in (1, 2, 3):
            want += ["shots = %d" % k, '5%% of "it" = %d' % (-10 * k), "enough shots = %s" % ("yes" if k > 1 else "no")]
        pat = r'(Mode started|shots = \d+|the mode is running = \w+|5% of "it" = -?\d+|enough shots = \w+)\s*$'
        result["lines"] = [ln for ln in log.splitlines() if re.search(pat, ln)]
        got = [re.search(pat, ln).group(1) for ln in result["lines"]]
        result["passed"] = got == want
        say("passed", result["passed"], got)
        return 0
    finally:
        with open(os.path.join(out, "result.json"), "w", encoding="utf-8") as f:
            json.dump(result, f, indent=1, default=str)
        try:
            webui_shot.api(url, "ui.select_tab", "emulate")
            st = webui_shot.state(url).get("emulate", {})
            if st.get("up") or st.get("running"):
                webui_shot.api(url, "emulate.toggle")
                time.sleep(20)
        except Exception as e:                        # noqa: BLE001
            print("stop:", e, flush=True)
        proc.terminate()
        say("rig after:", rig("ps").strip() or "(nothing running)")


if __name__ == "__main__":
    sys.exit(main() or 0)
