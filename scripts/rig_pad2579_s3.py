"""PAD-2579 emulator proof on Stern Spike 3: the app's own Let a bot play it, on a rig slot, hidden and muted.

    python scripts/rig_pad2579_s3.py <out dir> <raw card> <version> --shots A,B,C [--plays 20] [--skill average] [--modes a,b]
                                     [--balance 50 [--hits 12]]

The two modes of rig_pad2579.py in a scratch project: a can be finished, b never. Each press starts the emulator by itself.
--balance (PAD-2665): instead of the two, a mode that asks for B too often is balanced to that percent.
"""
import json
import os
import re
import shutil
import sys
import threading
import time

os.environ.setdefault("PAD_WHO", "PAD-2579")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import rig_pad2579 as Q  # noqa: E402

R, webui_shot, say, arg = Q.R, Q.webui_shot, Q.say, Q.arg


def main():
    out, card, ver = os.path.abspath(sys.argv[1]), Q.safe(sys.argv[2]), sys.argv[3]
    os.makedirs(out, exist_ok=True)
    m = re.search(r"slot=([1-5])", R.riglock("take", "--any", R.WHO, Q.WHAT))
    if not m:
        print("refused: no rig slot")
        return 2
    slot = m.group(1)
    say("slot", slot)
    done = threading.Event()

    def keep():
        while not done.wait(60):
            R.riglock("use", slot, R.WHO, Q.WHAT)
    threading.Thread(target=keep, daemon=True).start()
    scratch = Q.rig_scratch.make("PAD-2579-s3-")
    project = os.path.join(scratch, "Bot Extract")
    os.makedirs(project)
    from pinball_decryptor.plugins.stern import block_modes as BM
    a, b, c = arg("--shots").split(",")
    slugs = {}
    progs = {"a": Q.program("CAN DO", 2, a, b, a), "b": Q.program("CANNOT", 3, a, b, c)}
    if arg("--balance"):
        progs = {"h": Q.rush(b, int(arg("--hits", "12")))}
    for key, prog in progs.items():
        slugs[key] = BM.new_blocks_mode(project, prog["name"], example="ramps")[0]
        BM.save(project, slugs[key], BM.normalize(prog))
    with open(os.path.join(project, ".extract_source.json"), "w", encoding="utf-8") as f:
        json.dump({"input_path": card, "input_name": os.path.basename(card), "card_version": ver}, f)
    with open(os.path.expandvars(r"%APPDATA%\pinball_decryptor\settings.json"), encoding="utf-8") as f:
        codes = json.load(f).get("preview_codes", [])
    launcher, settings = os.path.join(scratch, "launch.py"), os.path.join(scratch, "settings.json")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(R.LAUNCHER % R.REPO)
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern", "preview_codes": codes, "emulate_card": card,
                   "manufacturers": {"stern": {"extract_output": project, "write_assets": project}}}, f)
    cfg = os.path.join(scratch, "cfg", "pinball_decryptor")
    os.makedirs(cfg, exist_ok=True)
    with open(os.path.join(cfg, "audio_ctl.json"), "w", encoding="utf-8") as f:
        json.dump({"gain": 0.0, "muted": True}, f)
    import site
    tmp = os.path.join(out, "tmp")
    os.makedirs(tmp, exist_ok=True)
    proc, url = webui_shot.start_server(settings, scratch, app_cmd=[sys.executable, launcher], extra_env={
        "PYTHONPATH": site.getusersitepackages(), "TEMP": tmp, "TMP": tmp, "PAD_UI_NO_RIG": "", "PAD_SLOT": slot,
        "PAD_TICKET": "", "PAD_LABEL": R.WHO, "PAD_HIDDEN": "1", "PAD_AUDIO": "0"})
    bad = 0
    try:
        webui_shot.api(url, "ui.pick_manufacturer", "stern")
        webui_shot.api(url, "ui.select_tab", "modes")
        time.sleep(4)
        def check(what, ok, seen=""):
            nonlocal bad
            bad += not ok
            print("%s  spike 3: %s  %s" % ("PASS" if ok else "FAIL", what, seen), flush=True)
        for key in arg("--modes", "h" if arg("--balance") else "a,b").split(","):
            webui_shot.api(url, "modes.select", slugs[key], "code")
            time.sleep(3)
            if key == "h":
                Q.balance(url, out, BM.blocks_path(project, slugs[key]),
                          lambda prog: webui_shot.api(url, "modes.blocks_save", slugs["h"], prog), int(arg("--balance")), check)
                continue
            say(key, "bot:", (webui_shot.state(url).get("modes") or {}).get("bot"))
            say(key, "press:", webui_shot.api(url, "modes.bot_start", int(arg("--plays", "20")), arg("--skill", "average")))
            t0, last, bot = time.time(), None, {}
            while time.time() - t0 < 3600:
                s = webui_shot.state(url)
                bot, e = (s.get("modes") or {}).get("bot") or {}, s.get("emulate") or {}
                now = (bot.get("state"), bot.get("n"), (bot.get("text") or "")[:260],
                       "" if bot.get("state") == "playing" else str((s.get("modes") or {}).get("tryit_line"))[:160], bool(e.get("up")))
                if now != last:
                    say(*now)
                    last = now
                if bot.get("state") in ("done", "failed", "stopped"):
                    break
                time.sleep(1)
            with open(os.path.join(out, key + ".json"), "w", encoding="utf-8") as f:
                json.dump(bot, f, indent=1)
            rep = bot.get("report") or {}
            say(key, "report:", json.dumps(rep)[:1500])
            ok = bot.get("state") == "done" and (bool(rep.get("finished")) if key == "a" else rep.get("finished") == 0)
            bad += not ok
            print("%s  spike 3: mode %s finished %s of %s" % ("PASS" if ok else "FAIL", key, rep.get("finished"),
                                                             rep.get("counted")), flush=True)
    finally:
        done.set()
        for _ in range(40):                                     # a run the bot started is stopped by the bot
            if not (webui_shot.state(url).get("emulate") or {}).get("up"):
                break
            time.sleep(1)
        proc.terminate()
        time.sleep(2)
        try:
            shutil.copy(os.path.join(cfg, "logs", "session.log"), os.path.join(out, "session.log"))
        except OSError:
            pass
        shutil.rmtree(tmp, ignore_errors=True)
        say(R.riglock("release", slot, R.WHO).strip()[-120:])
        print("spike3: %s" % ("ALL PASS" if not bad else "%d FAILED" % bad), flush=True)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
