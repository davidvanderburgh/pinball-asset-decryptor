"""PAD-2761 emulator proof (after rig_pad2338.py): a Blocks mode started with the app's own Try it on a rig slot, and kept running.

    python scripts/rig_pad2761.py <out dir> --slot N [--card <raw image>] [--ver 1.17]

Serves the app from this tree on scratch settings with a scratch project holding RAMP RUSH (program() below), presses Try it, starts a game, and writes <out>/live.json ({url, slug, helper}). It then waits for
<out>/stop (<out>/again: stop it and Try it once more), so scripts/look_pad2761.py can be run against the live page as often as needed. Hidden and muted.
"""
import json
import os
import re
import shutil
import sys
import subprocess
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import proof_pad1668_rig as P  # noqa: E402
import rig_scratch  # noqa: E402
import webui_shot  # noqa: E402

P.RIG_HELPER = P.RIG_HELPER.replace("PAD-1668", "PAD-2761").replace(
    "    modelog) cat", "    blk)     ls -la \"$ROOT/dump/\" | grep blk ;;\n    modelog) cat")
say = P.say


def arg(name, default=""):
    return sys.argv[sys.argv.index(name) + 1] if name in sys.argv else default


def riglock(*args):
    """The board, as root (taking a slot mounts it)."""
    d = "/mnt/" + P.REPO[0].lower() + P.REPO[2:].replace("\\", "/") + "/tools/spike2_emu/riglock.sh"
    return subprocess.run(["wsl", "-d", "PAD-Runtime", "-u", "root", "--", "bash", d] + list(args),
                          capture_output=True, text=True, stdin=subprocess.DEVNULL).stdout


def take_slot(wait=5400):
    """A rig slot of this ticket's own, waiting for one to come free."""
    end = time.time() + wait
    while time.time() < end:
        m = re.search(r"slot=([1-5])", riglock("take", "--any", "PAD-2761", "a mode's views run with it"))
        if m:
            return m.group(1)
        time.sleep(5)
    return None


def keep_slot(slot):
    """Say the slot is in use while Try it compiles: an idle hold lapses after five minutes."""
    while True:
        time.sleep(60)
        riglock("use", slot, "PAD-2761", "a mode's views run with it")


def program(prog):
    """The "ramps" example with more on its clock: a rule every 5 s, one of its blocks under an If, and a timer."""
    num = lambda v: {"k": "num", "v": v}                     # noqa: E731
    prog["timers"] = [{"name": "bonus"}]
    prog["vars"].append({"name": "beats", "reset": "mode"})
    prog["scripts"][1]["do"].append({"op": "timer_start", "timer": "bonus", "ms": num(20000)})
    prog["scripts"].insert(4, {"hat": {"kind": "every", "seconds": 5}, "do": [
        {"op": "change", "var": "beats", "by": num(1)},
        {"op": "if", "cond": {"k": "cmp", "op": ">=", "a": {"k": "var", "name": "combo"}, "b": num(3)},
         "then": [{"op": "score", "points": num(250000)}], "else": None}]})
    prog["scripts"][5]["do"].append({"op": "timer_start", "timer": "bonus", "ms": num(10000)})
    prog["scripts"][6]["do"].append({"op": "set", "var": "combo", "value": num(0)})


def main():
    out, slot = os.path.abspath(sys.argv[1]), arg("--slot")
    card = arg("--card", r"D:\Pinball\images\Stern\spike2\godzilla_pro-1_17_0_spike2.Release.8G.sdcard.raw")
    os.makedirs(out, exist_ok=True)
    slot = slot or take_slot()
    if slot not in ("1", "2", "3", "4", "5"):
        print("refused: no rig slot for PAD-2761")
        return 2
    say("slot", slot)
    threading.Thread(target=keep_slot, args=(slot,), daemon=True).start()
    stop, live, again = (os.path.join(out, n) for n in ("stop", "live.json", "again"))
    for f in (stop, live, again):
        if os.path.exists(f):
            os.remove(f)
    rig = P.Rig(slot, out)
    scratch = rig_scratch.make("pad2761rig-")
    project = os.path.join(scratch, "Watch Extract")
    os.makedirs(project)
    from pinball_decryptor.plugins.stern import block_modes as BM
    slug = BM.new_blocks_mode(project, "RAMP RUSH", example="ramps")[0]
    prog = BM.load(project, slug)
    program(prog)
    BM.save(project, slug, prog)
    with open(os.path.join(project, ".extract_source.json"), "w", encoding="utf-8") as f:
        json.dump({"input_path": card, "input_name": os.path.basename(card), "card_version": arg("--ver", "1.17")}, f)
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
    import site
    tmp = os.path.join(out, "tmp")                           # kept between runs: the compiled runtime is in it
    os.makedirs(tmp, exist_ok=True)
    env = {"PYTHONPATH": site.getusersitepackages(), "TEMP": tmp, "TMP": tmp, "PAD_UI_NO_RIG": "", "PAD_SLOT": slot,
           "PAD_TICKET": "", "PAD_LABEL": "PAD-2761", "PAD_HIDDEN": "1", "PAD_AUDIO": "0"}
    if arg("--cache"):                                       # a folder of copied cards, instead of the shared one
        env.update(PAD_CARD_CACHE_DIR=arg("--cache"), WSLENV=os.environ.get("WSLENV", "") + ":PAD_CARD_CACHE_DIR")
    proc, url = webui_shot.start_server(settings, scratch, app_cmd=[sys.executable, launcher], extra_env=env)

    def tab(name):
        return webui_shot.state(url).get(name, {}) or {}

    def play():
        webui_shot.api(url, "modes.tryit")
        t0, last = time.time(), None
        while time.time() - t0 < 1500:
            t = tab("modes").get("tryit") or {}
            now = (t.get("state"), (t.get("reason") or "")[:400])
            if now != last:
                say("%ds tryit %s" % (time.time() - t0, now))
                last = now
            early = time.time() - t0 < 60 and t.get("state") in ("idle", "ended")
            if t.get("state") in ("live", "ended", "failed") and not early:
                break
            if early:                     # refused: the slot's last run is still being noticed
                e = tab("emulate")
                say("refused; emulate up=%s busy=%s" % (e.get("up"), e.get("busy")))
                time.sleep(8)
                webui_shot.api(url, "modes.tryit")
            time.sleep(2)
        if last[0] != "live":
            return False
        for _ in range(400):                                 # the app says live before the game is up
            if "padglhost" in rig("ps") and rig("modelog").strip():
                break
            if (tab("modes").get("tryit") or {}).get("state") != "live":
                say("the run ended:", tab("modes").get("tryit"))
                return False
            time.sleep(3)
        for _ in range(12):                                  # a game in play: a coin, Start, and the ball plunged
            time.sleep(10)
            say("coin", rig("coin").strip()[-80:], "| game", rig("game").strip()[-120:])
            time.sleep(8)
            if re.search(r"in_game 0 -> 1", rig("modelog")):
                break
        return True

    try:
        webui_shot.api(url, "ui.pick_manufacturer", "stern")
        webui_shot.api(url, "ui.select_tab", "modes")
        time.sleep(3)
        webui_shot.api(url, "modes.select", slug, "code")
        if not play():
            return 2
        with open(live, "w", encoding="utf-8") as f:
            json.dump({"url": url, "slug": slug, "helper": rig.sh, "log": os.path.join(scratch, "server.log")}, f)
        say("LIVE watch:", tab("modes").get("watch"))
        while not os.path.exists(stop) and proc.poll() is None:
            if os.path.exists(again):                        # stopped and tried again: from the boot this one saved
                webui_shot.api(url, "ui.select_tab", "emulate")
                webui_shot.api(url, "emulate.toggle")
                while tab("emulate").get("up"):
                    time.sleep(1)
                say("stopped; again")
                webui_shot.api(url, "ui.select_tab", "modes")
                if not play():
                    return 2
                os.remove(again)
                say("AGAIN watch:", tab("modes").get("watch"))
            time.sleep(1)
        return 0
    finally:
        try:
            if (webui_shot.state(url).get("emulate") or {}).get("up"):
                webui_shot.api(url, "ui.select_tab", "emulate")
                webui_shot.api(url, "emulate.toggle")
                time.sleep(15)
        except Exception as e:                               # noqa: BLE001
            say("stop:", e)
        try:
            shutil.copy(os.path.join(cfg, "logs", "session.log"), os.path.join(out, "session.log"))
        except OSError as e:
            say("log:", e)
        say("rig after:", rig("ps").strip() or "(nothing running)")
        say(riglock("release", slot, "PAD-2761").strip()[-120:])
        proc.terminate()
        say("DONE")


if __name__ == "__main__":
    sys.exit(main() or 0)
