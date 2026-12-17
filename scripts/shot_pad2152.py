"""PAD-2152 screenshots: a new mode's Screen part on the Modes tab on a Fallout 0.82 Spike 3 card, before and after.

    python scripts/shot_pad2152.py <repo> <out dir> [--prefix before|after] [--card <Spike 3 card image>] [--suffix _x]

Serves the app from <repo> on scratch settings (Stern, the Spike 3 era) with a scratch project that names the card
(default: Fallout LE 0.82 in the library), opens a new mode and shoots its "Screen" part
(<prefix>_modes_screen<suffix>.png), and its Mode part first (<prefix>_modes_start<suffix>.png). The part's text is printed. Nothing is written to a card.
"""
import json
import re
import os
import site
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import webui_shot  # noqa: E402

W, H = 1500, 950
CARD = r"D:\Pinball\images\Stern\spike3\fallout_le-0_82_0_spike3.Release.64G.sdcard-secure.raw"


def main():
    sys.stdout.reconfigure(errors="replace")
    repo, out = (os.path.abspath(a) for a in sys.argv[1:3])
    prefix = sys.argv[sys.argv.index("--prefix") + 1] if "--prefix" in sys.argv else "after"
    card = sys.argv[sys.argv.index("--card") + 1] if "--card" in sys.argv else CARD
    suffix = sys.argv[sys.argv.index("--suffix") + 1] if "--suffix" in sys.argv else ""
    os.makedirs(out, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad2152-")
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
            got = page.get_by_text("Got it", exact=True)
            if got.count():
                got.first.click()
                time.sleep(1)
            page.screenshot(path=os.path.join(out, "%s_modes_start%s.png" % (prefix, suffix)))
            page.get_by_text("Show", exact=True).first.click()
            time.sleep(2)
            for title, name in (("Screen", "modes_screen"),):
                head = page.locator(".modes-sec-hd .lbl", has_text=re.compile("^%s$" % title)).first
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
