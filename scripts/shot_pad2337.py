"""PAD-2337: the Captions option on Play options, its list of words, and its row on the Service menu tab.

    python scripts/shot_pad2337.py <repo> <out dir> <project with callouts.csv> [--prefix before|after]
                                    [--card NAME] [--era spike2|spike3] [--find WORD]
                                    [--program ELF --program-name pokemon_le-0_87_0]

Serves the app from <repo> on scratch settings with a copy of the project (its wavs are not needed) and shoots
<prefix>_playopts.png, <prefix>_svcmenu.png and, where the app has it, <prefix>_words.png with a word search typed in.
A Spike 3 project (PAD-2399): --card pokemon_le-0_88_0_spike3.Release.64G.sdcard-secure.raw --era spike3.
With no such card on this PC, --program hands the Service menu tab the game's program, as an earlier read would."""
import json
import os
import shutil
import site
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import webui_shot  # noqa: E402

CARD = r"D:\Pinball\images\Stern\spike2\godzilla_le-1_17_0_spike2.Release.8G.sdcard.raw"


def option(name, default):
    return sys.argv[sys.argv.index(name) + 1] if name in sys.argv else default


def main():
    sys.stdout.reconfigure(errors="replace")
    repo, out, src = (os.path.abspath(a) for a in sys.argv[1:4])
    prefix, card, era = option("--prefix", "after"), option("--card", CARD), option("--era", "spike2")
    scratch = tempfile.mkdtemp(prefix="pad2337-")
    project = os.path.join(scratch, os.path.basename(src))
    shutil.copytree(src, project)
    note = os.path.join(project, ".extract_source.json")
    if not os.path.isfile(note):                                    # a hand-made project: name its card
        with open(note, "w", encoding="utf-8") as f:
            json.dump({"input_path": card, "input_name": os.path.basename(card)}, f)
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern",
                   "manufacturers": {"stern": {"extract_output": project, "write_assets": project, "extract_input": card}}}, f)
    titles = os.path.join(scratch, "titles")
    if option("--program", ""):
        os.makedirs(os.path.join(titles, "menu_programs"))
        shutil.copyfile(option("--program", ""), os.path.join(titles, "menu_programs", option("--program-name", "") + ".elf"))
    env = {"PYTHONPATH": site.getusersitepackages(), "PAD_TITLE_CACHE": titles,
           "PYTHONUSERBASE": os.path.join(os.environ.get("APPDATA", ""), "Python")}
    proc, url = webui_shot.start_server(
        settings, scratch, app_cmd=[sys.executable, os.path.join(repo, "Pinball Asset Decryptor.pyw")], extra_env=env)
    api = lambda m, *a: webui_shot.api(url, m, *a)                  # noqa: E731
    from playwright.sync_api import sync_playwright
    try:
        with sync_playwright() as p:
            page = p.chromium.launch(channel="msedge").new_page(viewport={"width": 1500, "height": 950})
            page.set_default_timeout(15000)
            page.on("pageerror", lambda e: print("PAGE ERROR", e))
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0');"
                                 " localStorage.setItem('pad.colorbar.open', '0'); } catch (e) {}")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            api("ui.pick_manufacturer", "stern")
            time.sleep(1)
            api("ui.set_era", era)
            time.sleep(2)

            def tab(label):
                page.locator(".rail > .item").filter(has=page.get_by_text(label, exact=True)).first.click()
                time.sleep(1.5)
                hint = page.locator(".sx-hint-x")
                if hint.count():
                    hint.first.click()

            tab("Play options")
            page.locator(".goto-spoken_scores").wait_for(timeout=60000)
            opt = page.locator(".goto-captions")
            (opt if opt.count() else page.locator(".goto-spoken_scores")).scroll_into_view_if_needed()
            if opt.count() and not opt.locator("input[type=checkbox]").is_checked():
                opt.locator("input[type=checkbox]").click()
            page.mouse.move(900, 940)
            time.sleep(1.5)
            page.screenshot(path=os.path.join(out, prefix + "_playopts.png"))
            if opt.count():
                opt.get_by_role("button").click()
                page.locator(".cap-row").first.wait_for()
                page.locator(".modal input[type=text], .modal input[type=search]").first.fill(option("--find", "godzilla"))
                time.sleep(1)
                page.screenshot(path=os.path.join(out, prefix + "_words.png"))
                page.keyboard.press("Escape")
                time.sleep(0.5)
            tab("Service menu")
            row = page.get_by_text("Captions" if opt.count() or prefix == "after" else "Spoken Scores", exact=True).first
            try:
                row.wait_for(timeout=15000)
            except Exception:                                       # noqa: BLE001 - shoot what the tab does show
                page.screenshot(path=os.path.join(out, prefix + "_svcmenu-miss.png"))
                raise
            row.scroll_into_view_if_needed()
            row.click()
            time.sleep(2)
            page.screenshot(path=os.path.join(out, prefix + "_svcmenu.png"))
    finally:
        proc.terminate()
        shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    main()
