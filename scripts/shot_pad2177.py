"""PAD-2177 screenshots: the Play options tab on a Pokemon LE 0.88 card, and its Encounters page once it exists.

    python scripts/shot_pad2177.py <repo> <out dir> [--prefix before|after] [--card <card>] [--pools <csv>]

Serves the app from <repo> on scratch settings (Stern, the Spike 3 era) with a scratch project naming the card and
shoots the Play options tab as <prefix>_playopts.png, then (when the tab has it) the Encounters page as
<prefix>_encounters.png. --pools stages that pools file in the scratch project first. Nothing is written to a card.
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
CARD = r"D:\Pinball\images\Stern\spike3\pokemon_le-0_88_0_spike3.Release.64G.sdcard-secure.raw"


def main():
    sys.stdout.reconfigure(errors="replace")
    repo, out = (os.path.abspath(a) for a in sys.argv[1:3])
    prefix = sys.argv[sys.argv.index("--prefix") + 1] if "--prefix" in sys.argv else "after"
    card = sys.argv[sys.argv.index("--card") + 1] if "--card" in sys.argv else CARD
    os.makedirs(out, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad2177-")
    project = os.path.join(scratch, "project")
    os.makedirs(project)
    if "--pools" in sys.argv:
        sys.path.insert(0, repo)
        from pinball_decryptor.plugins.stern import pokemon_dex as P
        from pinball_decryptor.plugins.stern.title_reader import spike3_game_program
        d = P.card_dex(card, project)        # the app's own: the game's species plus those the card can add
        P.import_file(project, d, sys.argv[sys.argv.index("--pools") + 1])
    with open(os.path.join(project, ".extract_source.json"), "w", encoding="utf-8") as f:
        json.dump({"input_path": card, "input_name": os.path.basename(card)}, f)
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
            api("ui.set_era", "spike3")
            time.sleep(2)
            got_it = page.get_by_text("Got it", exact=True)
            if got_it.count():
                got_it.first.click()
            api("ui.select_tab", "playopts")
            time.sleep(12)                                  # the title probe reads the card's index off the UI thread
            page.screenshot(path=os.path.join(out, "%s_playopts.png" % prefix))
            body = page.locator("body").inner_text()
            print("left column has Encounters:", "Encounters" in body, flush=True)
            if "Encounters" in body:
                api("playopts.open_sub", "encounters")
                page.wait_for_function("document.body.innerText.includes('Lake')", timeout=90000)
                time.sleep(1.5)
                page.screenshot(path=os.path.join(out, "%s_encounters.png" % prefix))
                body = page.locator("body").inner_text()
                i = body.find("Encounters")
                print("page:", body[i:i + 1500], flush=True)
            print("page errors:", errors, flush=True)
            browser.close()
    finally:
        proc.terminate()
    print("shots in", out, "server log", os.path.join(scratch, "server.log"), flush=True)


if __name__ == "__main__":
    main()
