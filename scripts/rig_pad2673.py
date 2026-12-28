"""PAD-2673 emulator proof and shots: the bot on a project whose card was only ever picked on the Extract tab.

    python scripts/rig_pad2673.py <out dir> <prefix> [--plays 2] [--shot <name>] [--card <raw image>]

Serves this tree on scratch settings with a scratch Beatles project (its card on Extract, the Emulate tab's box empty),
opens Let a bot play it, presses Start and shoots <prefix>_bot.png and <prefix>_try-it-on.png. A run that starts goes on
to its last play and is shot again as <prefix>_bot-done.png. Hidden and muted, on a rig slot of its own.
"""
import json
import os
import re
import site
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.dirname(HERE)]
import rig_pad2338 as R  # noqa: E402

P, webui_shot, say, arg = R.P, R.webui_shot, R.say, R.arg
WHO = ("PAD-2673", "a bot plays a Blocks mode")
CARD = r"E:\D-drive backup 2026-12-23\Pinball\cabinet-cards\beatles-1_29_0.Release.8G.sdcard.raw"


def program(shot):
    def num(v):
        return {"k": "num", "v": v}
    return {"name": "TICKET TO RIDE", "seconds": 20, "scripts": [
        {"hat": {"kind": "shot", "shot": shot, "when": "idle"}, "do": [{"op": "start_mode"}]},
        {"hat": {"kind": "shot", "shot": shot, "when": "running"}, "do": [{"op": "score", "value": num(1000)}]}]}


def main():
    out, prefix, card = os.path.abspath(sys.argv[1]), sys.argv[2], arg("--card", CARD)
    os.makedirs(out, exist_ok=True)
    from pinball_decryptor.plugins.stern import block_modes as BM, mode_project as MP
    scratch = R.rig_scratch.make("PAD-2673-rig-")
    project = os.path.join(scratch, "v129_Extract")
    os.makedirs(project)
    with open(os.path.join(project, ".extract_source.json"), "w", encoding="utf-8") as f:
        json.dump({"input_path": card, "input_name": os.path.basename(card), "card_version": "1.29.0"}, f)
    shots = [n for n, _m in MP.profile_for_card("beatles", "1.29.0").shots]
    say("shots", shots)
    slug = BM.new_blocks_mode(project, "TICKET TO RIDE", example="ramps")[0]
    BM.save(project, slug, BM.normalize(program(arg("--shot", shots[0]))))
    m = re.search(r"slot=([1-5])", R.riglock("take", "--any", *WHO))
    if not m:
        sys.exit("no rig slot is free")
    slot, done = m.group(1), threading.Event()
    say("slot", slot)

    def keep():
        while not done.wait(60):
            R.riglock("use", slot, *WHO)
    threading.Thread(target=keep, daemon=True).start()
    with open(os.path.expandvars(r"%APPDATA%\pinball_decryptor\settings.json"), encoding="utf-8") as f:
        codes = json.load(f).get("preview_codes", [])
    launcher, settings = os.path.join(scratch, "launch.py"), os.path.join(scratch, "settings.json")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(P.LAUNCHER % P.REPO)
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern", "preview_codes": codes,
                   "manufacturers": {"stern": {"extract_input": card, "extract_output": project,
                                               "write_assets": project}}}, f)
    cfg = os.path.join(scratch, "cfg", "pinball_decryptor")
    os.makedirs(cfg, exist_ok=True)
    with open(os.path.join(cfg, "audio_ctl.json"), "w", encoding="utf-8") as f:
        json.dump({"gain": 0.0, "muted": True}, f)
    proc, url = webui_shot.start_server(settings, scratch, app_cmd=[sys.executable, launcher], extra_env={
        "PYTHONPATH": site.getusersitepackages(), "PAD_UI_NO_RIG": "", "PAD_SLOT": slot, "PAD_TICKET": "",
        "PAD_LABEL": "PAD-2673", "PAD_HIDDEN": "1", "PAD_AUDIO": "0"})

    def state(ns):
        return webui_shot.state(url).get(ns, {}) or {}
    try:
        webui_shot.api(url, "ui.pick_manufacturer", "stern")
        webui_shot.api(url, "ui.select_tab", "modes")
        time.sleep(3)
        webui_shot.api(url, "modes.select", slug, "code")
        time.sleep(2)
        say("extract card:", state("extract").get("input"), "| emulate card:", repr(state("emulate").get("card")))
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0'); } catch (e) {}")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            page.wait_for_selector(".modes-tryon", timeout=60000)
            time.sleep(2)

            def shot(name):
                page.screenshot(path=os.path.join(out, "%s_%s.png" % (prefix, name)))
            shot("try-it-on")
            page.evaluate("import('/static/js/tabs/modes_bot.js').then((b) => b.openBot())")
            page.wait_for_selector(".bot-dlg", timeout=20000)
            page.locator(".bot-setup input").first.fill(arg("--plays", "2"))
            page.locator(".bot-dlg button", has_text="Start").click()
            t0, last, taken = time.time(), None, False
            while time.time() - t0 < 1500:
                b = state("modes").get("bot") or {}
                now = (b.get("state"), b.get("n"), (b.get("text") or "")[:160])
                if now != last:
                    say("%4ds %s" % (time.time() - t0, now))
                    last = now
                over = b.get("state") in ("done", "failed", "stopped")
                if not taken and (over or time.time() - t0 > 4):
                    taken = True
                    time.sleep(0.5)
                    shot("bot")
                if over:
                    break
                time.sleep(0.5)
            if b.get("state") == "done":
                time.sleep(1)
                shot("bot-done")
                say("report", json.dumps({k: v for k, v in (b.get("report") or {}).items() if k != "rows"})[:900])
            browser.close()
        for _ in range(40):
            if not state("emulate").get("up"):
                break
            time.sleep(1)
        say("RESULT", b.get("state"), "| emulate card now:", repr(state("emulate").get("card")))
    finally:
        done.set()
        proc.terminate()
        webui_shot.stop_all()
        say(R.riglock("release", slot, WHO[0]).strip()[-120:])
        say("DONE")


if __name__ == "__main__":
    main()
