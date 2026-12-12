"""PAD-2074 screenshots: a new mode on the Modes tab on a Pokemon 0.88 Spike 3 card, before and after.

    python scripts/shot_pad2074.py <repo> <out dir> [--prefix before|after] [--card <Spike 3 card image>] [--suffix _pro]

Serves the app from <repo> on scratch settings (Stern, the Spike 3 era) with a scratch project that names the card
(default: Pokemon LE 0.88 in the library), opens a new mode and shoots its "Other mechanisms" part
(<prefix>_modes_mechs<suffix>.png), its "Shaker" part (<prefix>_modes_shaker<suffix>.png) and its shot list
(<prefix>_modes_shots<suffix>.png). Each part's text is printed. Nothing is written to a card.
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
    suffix = sys.argv[sys.argv.index("--suffix") + 1] if "--suffix" in sys.argv else ""
    os.makedirs(out, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad2074-")
    project = os.path.join(scratch, "project")
    os.makedirs(project)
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
            api("ui.select_tab", "modes")
            time.sleep(12)                                  # the title probe reads the card's index off the UI thread
            api("modes.new")
            time.sleep(3)
            for title, name in (("Other mechanisms", "modes_mechs"), ("Shaker", "modes_shaker"),
                                ("Shots that score while it runs", "modes_shots")):
                head = page.locator(".modes-sec-hd .lbl", has_text=title).first
                try:
                    head.scroll_into_view_if_needed(timeout=5000)
                    page.evaluate("window.scrollBy(0, 0)")
                    sec = head.locator("xpath=ancestor::*[self::section][1]")
                    print("== %s ==" % title, flush=True)
                    print((sec.inner_text(timeout=3000) if sec.count() else head.inner_text())[:900], flush=True)
                except Exception as e:                      # noqa: BLE001 - a part left out of the page
                    print("== %s == not on the page (%s)" % (title, str(e).splitlines()[0][:120]), flush=True)
                time.sleep(1)
                page.screenshot(path=os.path.join(out, "%s_%s%s.png" % (prefix, name, suffix)))
            print("page errors:", errors, flush=True)
            browser.close()
    finally:
        proc.terminate()
    print("shots in", out, "server log", os.path.join(scratch, "server.log"), flush=True)


if __name__ == "__main__":
    main()
