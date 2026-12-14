"""PAD-2078 screenshots: Play options on a Godzilla LE 1.16 project, before and after the Split Flipper Battle.

    python scripts/shot_pad2078.py <repo> <out dir> [--prefix before|after] [--card <Spike 2 card image>]

Serves the app from <repo> on scratch settings (Stern, Spike 2) with a scratch project that names the card, and
shoots:

* <prefix>_playopts.png - the Play options tab's overview (its pages in the left column);
* after only: after_battle.png - Play options > Split Flipper Battle;
* after only: after_battle_bonus.png - its Bonus shots table, round 3 with 2x and 3x shots;
* after only: after_battle_music.png - its Music card, the music mode list open;
* after only: after_battle_fighters.png - its Fighters dialog.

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
    scratch = tempfile.mkdtemp(prefix="pad2078-")
    project = os.path.join(scratch, "project")
    os.makedirs(project)
    with open(os.path.join(project, ".extract_source.json"), "w", encoding="utf-8") as f:
        json.dump({"input_path": card, "input_name": os.path.basename(card)}, f)
    staged = {"battle": {"on": True}} if prefix == "after" else {}
    with open(os.path.join(project, ".staged_changes.json"), "w", encoding="utf-8") as f:
        json.dump(staged, f)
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
            page.screenshot(path=os.path.join(out, "%s_playopts.png" % prefix))
            if prefix == "after":
                api("playopts.open_sub", "battle")
                time.sleep(3)
                page.screenshot(path=os.path.join(out, "after_battle.png"))
                # round 7: Bonus shots - round 3 set to two 2x shots and one 3x shot, lit at the same time
                tbl = page.locator("h4.bt-h:has-text('Bonus shots') ~ table").first
                tbl.scroll_into_view_if_needed()
                rows = tbl.locator("tbody tr")
                for row, n in ((4, "2"), (5, "1")):            # round 3's 2x row, its 3x row
                    box_ = rows.nth(row).locator("input").first
                    box_.fill(n)
                    box_.press("Tab")
                    time.sleep(1.5)
                page.locator("h4.bt-h:has-text('Bonus shots')").first.scroll_into_view_if_needed()
                time.sleep(1)
                page.screenshot(path=os.path.join(out, "after_battle_bonus.png"))
                card = page.locator(".po-opt:has(h3:has-text('Music')), .po-opt:has-text('Your own music')").first
                card.scroll_into_view_if_needed()
                time.sleep(1)
                card.locator("button, select, [role=combobox]").first.click()    # the music mode list, open
                time.sleep(1)
                page.screenshot(path=os.path.join(out, "after_battle_music.png"))
                page.keyboard.press("Escape")
                btn = page.locator("button", has_text="Fighters").first
                btn.click()
                time.sleep(4)
                page.screenshot(path=os.path.join(out, "after_battle_fighters.png"))
            print("page errors:", errors, flush=True)
            browser.close()
    finally:
        proc.terminate()
    print("shots in", out, "server log", os.path.join(scratch, "server.log"), flush=True)


if __name__ == "__main__":
    main()
