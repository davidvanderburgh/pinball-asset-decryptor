"""PAD-2738 emulator proof: the Split Flipper Battle started with the app's own Try it on a rig slot, and kept running.

    python scripts/rig_pad2738.py <out dir> [--card <raw image>] [--ver 1.17] [--set <file>] [--no-try] [--who PAD-n]

--set: a JSON list of [setting, value] put into the battle before it is built. --no-try: only serves the app, for the
battle page's own bot, which starts the game itself. Writes <out>/live.json ({url, slot, project}) once the game (or
with --no-try the page) is up and waits for <out>/stop. Hidden and muted.
"""
import json
import os
import re
import site
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import rig_pad2338 as R  # noqa: E402

P, webui_shot, say, arg = R.P, R.webui_shot, R.say, R.arg
WHO = (arg("--who", "PAD-2738"), "a bot plays the split flipper battle")        # the open ticket the run is for
P.RIG_HELPER = P.RIG_HELPER.replace("PAD-2338", WHO[0])
CARD = (r"E:\D-drive backup 2026-12-23\Pinball\images\Stern\spike2"
        r"\godzilla_pro-1_17_0_spike2.Release.8G.sdcard.raw")


def main():
    out, card = os.path.abspath(sys.argv[1]), arg("--card", CARD)
    os.makedirs(out, exist_ok=True)
    m, end, claim = None, time.time() + 3600, None
    while not claim and time.time() < end:                  # other tickets' runs: wait for a slot of our own
        m = re.search(r"slot=([1-5])", R.riglock("take", "--any", *WHO))
        try:                                                # the lock gives us a slot of ours twice: one run a slot
            claim = m and os.path.join(os.path.dirname(out), "slot%s.claim" % m.group(1))
            if claim:
                os.close(os.open(claim, os.O_CREAT | os.O_EXCL))
        except FileExistsError:
            claim = None
        time.sleep(0 if claim else 10)
    if not claim:
        print("refused: no rig slot for PAD-2738")
        return 2
    slot, done = m.group(1), threading.Event()
    say("slot", slot)

    def keep():
        while not done.wait(60):
            R.riglock("use", slot, *WHO)
    threading.Thread(target=keep, daemon=True).start()
    stop, live = os.path.join(out, "stop"), os.path.join(out, "live.json")
    for f in (stop, live):
        if os.path.exists(f):
            os.remove(f)
    rig = P.Rig(slot, out)
    scratch = R.rig_scratch.make("PAD-2738-rig-")
    project = os.path.join(scratch, "Battle Extract")
    os.makedirs(os.path.join(project, "modes"))
    with open(os.path.join(project, ".extract_source.json"), "w", encoding="utf-8") as f:
        json.dump({"input_path": card, "input_name": os.path.basename(card), "card_version": arg("--ver", "1.17")}, f)
    from pinball_decryptor.plugins.stern import battle_build as BB, split_battle as SB
    SB.set_on(project, True)
    game, port = BB.game_and_port(project)
    d = SB.load(project, game, port)
    if arg("--set"):
        with open(arg("--set"), encoding="utf-8") as f:
            for path, value in json.load(f):
                at, keys = d, path.split(".")
                for k in keys[:-1]:
                    at = at[int(k)] if isinstance(at, list) else at[k]
                at[int(keys[-1]) if isinstance(at, list) else keys[-1]] = value
    SB.save(project, d)
    say("battle built:", BB.refresh(project, log=say), game)
    with open(os.path.expandvars(r"%APPDATA%\pinball_decryptor\settings.json"), encoding="utf-8") as f:
        codes = json.load(f).get("preview_codes", [])
    launcher, settings = os.path.join(scratch, "launch.py"), os.path.join(scratch, "settings.json")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(P.LAUNCHER % P.REPO)
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern", "preview_codes": codes, "emulate_card": card,
                   "manufacturers": {"stern": {"extract_output": project, "write_assets": project}}}, f)
    cfg = os.path.join(scratch, "cfg", "pinball_decryptor")
    os.makedirs(cfg, exist_ok=True)
    with open(os.path.join(cfg, "audio_ctl.json"), "w", encoding="utf-8") as f:
        json.dump({"gain": 0.0, "muted": True}, f)
    tmp = os.path.join(out, "tmp")
    os.makedirs(tmp, exist_ok=True)
    env = {"PYTHONPATH": site.getusersitepackages(), "TEMP": tmp, "TMP": tmp, "PAD_UI_NO_RIG": "", "PAD_SLOT": slot,
           "PAD_TICKET": "", "PAD_LABEL": WHO[0], "PAD_HIDDEN": "1", "PAD_AUDIO": "0", "PAD_UI_NO_PREREQS": "1"}
    if arg("--games"):
        env["PAD_BOT_GAMES"] = arg("--games")
    proc, url = webui_shot.start_server(settings, scratch, app_cmd=[sys.executable, launcher], extra_env=env)

    def tryit():
        return (webui_shot.state(url).get("modes") or {}).get("tryit") or {}

    try:
        webui_shot.api(url, "ui.pick_manufacturer", "stern")
        webui_shot.api(url, "ui.select_tab", "modes")
        time.sleep(3)
        if "--no-try" not in sys.argv:
            webui_shot.api(url, "modes.tryit")
            t0, last = time.time(), None
            while time.time() - t0 < 1800:
                t = tryit()
                now = (t.get("state"), (t.get("reason") or "")[:300])
                if now != last:
                    say("%ds tryit %s" % (time.time() - t0, now))
                    last = now
                if t.get("state") in ("live", "failed") or t.get("state") in ("idle", "ended") and time.time() - t0 > 60:
                    break
                time.sleep(2)
            if last[0] != "live":
                return 2
            while "padglhost" not in rig("ps") and tryit().get("state") == "live":
                time.sleep(3)
        with open(live, "w", encoding="utf-8") as f:
            json.dump({"url": url, "slot": slot, "project": project, "helper": rig.sh, "scratch": scratch}, f)
        say("LIVE", url.split("?")[0])
        while not os.path.exists(stop) and proc.poll() is None:
            time.sleep(1)
        return 0
    finally:
        try:
            with open(os.path.join(out, "mode.log"), "w", encoding="utf-8") as f:
                f.write(rig("modelog"))
            if (webui_shot.state(url).get("emulate") or {}).get("up"):
                webui_shot.api(url, "ui.select_tab", "emulate")
                webui_shot.api(url, "emulate.toggle")
                time.sleep(15)
        except Exception as e:                               # noqa: BLE001
            say("stop:", e)
        done.set()
        proc.terminate()
        R.riglock("release", slot, *WHO)
        os.remove(claim)
        say("over")


if __name__ == "__main__":
    sys.exit(main())
