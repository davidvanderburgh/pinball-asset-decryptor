"""PAD-2738 screenshots: the Split Flipper Battle page on a Godzilla Pro 1.17 project.

    python scripts/shot_pad2738.py <repo> <out dir> [--prefix before|after] [--card <Spike 2 card image>]

Serves the app from <repo> on scratch settings with a scratch project that names the card, and shoots:

* <prefix>_battle.png - the page with The fight card;
* <prefix>_fighters.png - its Fighters dialog (after: the first fighter with a power bar number of its own).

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
CARD = r"D:\Pinball\images\Stern\spike2\godzilla_pro-1_17_0_spike2.Release.8G.sdcard.raw"


def arg(name, dflt):
    return sys.argv[sys.argv.index(name) + 1] if name in sys.argv else dflt


def serve(repo, scratch, card, staged):
    """(process, url) of the app on scratch settings, its project naming *card* with *staged* changes."""
    project = os.path.join(scratch, "project")
    os.makedirs(project, exist_ok=True)
    with open(os.path.join(project, ".extract_source.json"), "w", encoding="utf-8") as f:
        json.dump({"input": card, "input_path": card, "source": card}, f)
    with open(os.path.join(project, ".staged_changes.json"), "w", encoding="utf-8") as f:
        json.dump(staged, f)
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern",
                   "manufacturers": {"stern": {"extract_output": project, "write_assets": project,
                                               "extract_input": card}}}, f)
    return webui_shot.start_server(
        settings, scratch, app_cmd=[sys.executable, os.path.join(repo, "Pinball Asset Decryptor.pyw")],
        extra_env={"PYTHONPATH": site.getusersitepackages(),
                   "PYTHONUSERBASE": os.path.join(os.environ.get("APPDATA", ""), "Python")})


def open_battle(page, api, url):
    page.add_init_script("try { localStorage.setItem('pad.log.open', '0');"
                         " localStorage.setItem('pad.colorbar.open', '0'); } catch (e) {}")
    page.goto(url)
    page.wait_for_function("window.__padReady === true", timeout=60000)
    api("ui.pick_manufacturer", "stern")
    time.sleep(1)
    api("ui.set_era", "spike2")
    time.sleep(2)
    api("ui.select_tab", "playopts")
    for _ in range(60):
        api("playopts.open_sub", "battle")
        if page.locator(".po-opt:has-text('Lit shot damage')").count():
            break
        time.sleep(0.5)
    hint = page.locator("button:has-text('Got it')")
    if hint.count():
        hint.first.click()
    time.sleep(1)


def main():
    sys.stdout.reconfigure(errors="replace")
    repo, out = (os.path.abspath(a) for a in sys.argv[1:3])
    prefix = arg("--prefix", "after")
    os.makedirs(out, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="PAD-2738-")
    proc, url = serve(repo, scratch, arg("--card", CARD), {"battle": {"on": True}})
    api = lambda m, *a: webui_shot.api(url, m, *a)                  # noqa: E731
    from playwright.sync_api import sync_playwright
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": W, "height": H})
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            open_battle(page, api, url)
            page.locator(".po-opt:has-text('Lit shot damage')").first.scroll_into_view_if_needed()
            time.sleep(0.5)
            page.screenshot(path=os.path.join(out, "%s_battle.png" % prefix))
            page.locator("button", has_text="Fighters").first.click()
            time.sleep(3)
            if prefix == "after":
                own = page.locator("label.chk:has-text('Own power bar')").first
                own.click()
                time.sleep(1)
                box = page.locator(".bt-ownpower input[type=number]").first
                box.fill("40")
                box.press("Tab")
                time.sleep(1)
            page.screenshot(path=os.path.join(out, "%s_fighters.png" % prefix))
            print("page errors:", errors, flush=True)
            browser.close()
    finally:
        proc.terminate()


if __name__ == "__main__":
    main()
