"""PAD-1834 emulator proof: does a mode hear Godzilla's Mecha lane (its "Mecha exit bottom" shot) while it runs?

David's Godzilla (2026-12-02): KING CAESAR waited on "Mecha exit bottom" and the machine's switch record shows the
lane's bottom exit (switch 51) closing four times while it ran - the mode never moved on.

The project: one blocks mode, MECHA CHECK (game_modes block, 40 s): the Building starts it; while idle and while
running, "Mecha exit bottom" and "Mecha exit top" each log a line of their own. On Godzilla LE 1.16, hidden and muted on
a rig slot taken for PAD-1834: a game, the ball plunged, then
  idle:    switch 51 (Mecha exit bottom), switch 50 (Mecha exit top)
  running: the Building opto (77) starts it, then switch 51 three times, switch 50 once
and mode.log says which the mode heard.

    python scripts/proof_pad1834_rig.py <out dir> --slot N

Saved in <out>: rig shots, mode.log, result.json."""

import json
import os
import re
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import proof_pad1668_rig as P  # noqa: E402

P.RIG_HELPER = P.RIG_HELPER.replace("PAD-1668", "PAD-1834").replace(
    "    press)   python3 swpoke.py \"$2\" \"$3\" ;;",
    "    press)   python3 swpoke.py \"$2\" \"$3\" ;;\n"
    "    pass)    python3 swpoke.py 50 70; sleep 0.08; python3 swpoke.py 51 60 ;;   # the ball down the lane: top, then bottom")
REPO, say, webui_shot, rig_scratch = P.REPO, P.say, P.webui_shot, P.rig_scratch
CARD, VER, LABEL = P.CARDS["godzilla"][:3]
BLOCKS = "mecha_check"
BOTTOM, TOP, BUILDING = 51, 50, 77
PASS = "--pass" in sys.argv     # also the lane as the ball runs it: top, then bottom


def program():
    def log(text):
        return {"op": "log", "text": text}
    return {
        "name": "MECHA CHECK", "seconds": 40, "ends_on_drain": False, "game_modes": "block",
        "vars": [], "timers": [],
        "scripts": [
            {"hat": {"kind": "shot", "shot": "Building", "when": "idle"}, "do": [log("CHECK building - start"), {"op": "start_mode"}]},
            {"hat": {"kind": "shot", "shot": "Mecha exit bottom", "when": "idle"}, "do": [log("CHECK bottom idle")]},
            {"hat": {"kind": "shot", "shot": "Mecha exit top", "when": "idle"}, "do": [log("CHECK top idle")]},
            {"hat": {"kind": "shot", "shot": "Mecha exit bottom", "when": "running"}, "do": [log("CHECK bottom running")]},
            {"hat": {"kind": "shot", "shot": "Mecha exit top", "when": "running"}, "do": [log("CHECK top running")]},
        ],
    }


def main():
    out = os.path.abspath(sys.argv[1])
    slot = sys.argv[sys.argv.index("--slot") + 1] if "--slot" in sys.argv else ""
    if slot not in ("1", "2", "3", "4", "5"):
        print("refused: --slot must be a rig slot of 1 to 5 taken for PAD-1834, not %r" % slot)
        return 2
    os.makedirs(out, exist_ok=True)
    result = {"card": LABEL}
    rig = P.Rig(slot, out)
    scratch = rig_scratch.make("pad1834rig-")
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
    launcher = os.path.join(scratch, "launch1834.py")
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
           "PAD_UI_NO_PREREQS": "1", "PAD_SLOT": slot, "PAD_TICKET": "", "PAD_LABEL": "PAD-1834",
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
        for sw in (BOTTOM, TOP):
            say("idle press", sw, rig("press", sw, 150).strip()[-80:])
            time.sleep(4)
        if PASS:                                       # as David's machine: switch 50 then 51 about 0.2 s later
            say("idle pass", rig("pass").strip()[-80:])
            time.sleep(4)
        say("building", rig("press", BUILDING, 150).strip()[-80:])
        time.sleep(6)
        for sw in (BOTTOM, BOTTOM, BOTTOM, TOP):
            say("running press", sw, rig("press", sw, 150).strip()[-80:])
            time.sleep(3)
        for _ in range(3 if PASS else 0):
            say("running pass", rig("pass").strip()[-80:])
            time.sleep(3)
        rig.shot("rig_after.png")
        log = rig("modelog")
        with open(os.path.join(out, "mode.log"), "w", encoding="utf-8") as f:
            f.write(log)
        checks = [ln for ln in log.splitlines() if "CHECK " in ln or "MECHA CHECK] START" in ln or "MECHA CHECK] END" in ln]
        result["checks"] = checks
        result["heard"] = {k: sum(1 for ln in checks if k in ln) for k in
                           ("bottom idle", "top idle", "building - start", "bottom running", "top running")}
        say(json.dumps(result["heard"]))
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
