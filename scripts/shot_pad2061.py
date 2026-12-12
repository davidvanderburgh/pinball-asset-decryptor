"""PAD-2061 screenshots: Play options > Handicap on a Godzilla LE 1.16 project, before and after Game difficulty.

    python scripts/shot_pad2061.py <repo> <out dir> [--prefix before|after] [--card <Spike 2 card image>]

Serves the app from <repo> on scratch settings (Stern, Spike 2) with a scratch project that names the card and has
the handicaps (and, after, the game difficulty) ticked, and shoots:

* <prefix>_playopts_handicap.png - the Play options tab's Handicap page;
* <prefix>_svcmenu.png - the Service menu tab;
* after only: after_difficulty_presets.png - the Presets dialog.

Nothing is written to a card.
"""
import json
import os
import site
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import webui_shot  # noqa: E402

W, H = 1500, 950
CARD = r"D:\Pinball\images\Stern\spike2\godzilla_le-1_16_0_spike2.Release.8G.sdcard.raw"


def main():
    sys.stdout.reconfigure(errors="replace")
    repo, out = (os.path.abspath(a) for a in sys.argv[1:3])
    prefix = sys.argv[sys.argv.index("--prefix") + 1] if "--prefix" in sys.argv else "after"
    card = sys.argv[sys.argv.index("--card") + 1] if "--card" in sys.argv else CARD
    os.makedirs(out, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad2061-")
    project = os.path.join(scratch, "project")
    os.makedirs(project)
    with open(os.path.join(project, ".extract_source.json"), "w", encoding="utf-8") as f:
        json.dump({"input_path": card, "input_name": os.path.basename(card)}, f)
    with open(os.path.join(project, ".staged_changes.json"), "w", encoding="utf-8") as f:
        json.dump({"handicap": {"on": True}, "difficulty": {"on": True}}, f)
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern",
                   "manufacturers": {"stern": {"extract_output": project, "write_assets": project,
                                               "extract_input": card}}}, f)
    userbase = os.path.join(os.environ.get("APPDATA", ""), "Python")
    proc, url = webui_shot.start_server(
        settings, scratch, app_cmd=[sys.executable, os.path.join(repo, "Pinball Asset Decryptor.pyw")],
        extra_env={"PYTHONPATH": site.getusersitepackages(), "PYTHONUSERBASE": userbase})
    api = lambda m, *a: webui_shot.api(url, m, *a)                  # noqa: E731
    from playwright.sync_api import sync_playwright
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": W, "height": H})
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0');"
                                 " localStorage.setItem('pad.colorbar.open', '0'); } catch (e) {}")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            api("ui.pick_manufacturer", "stern")
            time.sleep(1)
            api("ui.set_era", "spike2")
            time.sleep(2)
            api("ui.select_tab", "playopts")
            time.sleep(12)                                  # the title probe reads the card's index off the UI thread
            api("playopts.open_sub", "handicap")
            time.sleep(3)
            page.screenshot(path=os.path.join(out, "%s_playopts_handicap.png" % prefix))
            body = page.locator("body").inner_text()
            for line in body.splitlines():
                if any(w in line.lower() for w in ("handicap", "difficulty", "preset")):
                    print("text:", line[:300], flush=True)
            api("ui.select_tab", "svcmenu")
            time.sleep(6)
            page.screenshot(path=os.path.join(out, "%s_svcmenu.png" % prefix))
            for line in page.locator("body").inner_text().splitlines():
                if any(w in line.lower() for w in ("handicap", "difficulty")):
                    print("svc:", line[:200], flush=True)
            if prefix == "after":
                api("ui.select_tab", "playopts")
                time.sleep(2)
                btn = page.locator("button", has_text="Presets").first
                btn.click()
                time.sleep(20)                              # the presets are worked out of the card's program
                page.screenshot(path=os.path.join(out, "after_difficulty_presets.png"))
            print("page errors:", errors, flush=True)
            browser.close()
    finally:
        proc.terminate()
    print("shots in", out, "server log", os.path.join(scratch, "server.log"), flush=True)


if __name__ == "__main__":
    main()
