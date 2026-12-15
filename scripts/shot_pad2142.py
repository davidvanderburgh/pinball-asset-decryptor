"""PAD-2142 screenshots: the Service menu tab on a Pokemon LE 0.88 (Spike 3) project with online co-op set up
and its ONLINE CO-OP row ticked.

    python scripts/shot_pad2142.py <repo> <out dir> [--prefix before|after] [--card <Spike 3 card image>]

Serves the app from <repo> on scratch settings (Stern, Spike 3) with a scratch project that names the card, and
shoots <prefix>_svcmenu.png. Nothing is written to a card.
"""
import json
import os
import site
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import webui_shot  # noqa: E402

W, H = 1500, 1100
CARD = r"D:\Pinball\images\Stern\spike3\pokemon_le-0_88_0_spike3.Release.64G.sdcard-secure.raw"


def main():
    sys.stdout.reconfigure(errors="replace")
    repo, out = (os.path.abspath(a) for a in sys.argv[1:3])
    prefix = sys.argv[sys.argv.index("--prefix") + 1] if "--prefix" in sys.argv else "after"
    card = sys.argv[sys.argv.index("--card") + 1] if "--card" in sys.argv else CARD
    os.makedirs(out, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad2142-")
    project = os.path.join(scratch, "project")
    os.makedirs(project)
    with open(os.path.join(project, ".extract_source.json"), "w", encoding="utf-8") as f:
        json.dump({"input_path": card, "input_name": os.path.basename(card)}, f)
    online = {"on": True, "url": "http://203.0.113.10:8090/", "campaign": "Spring", "team": "Everyone",
              "machine": "Arcade1", "key": ""}
    with open(os.path.join(project, ".staged_changes.json"), "w", encoding="utf-8") as f:
        json.dump({"online_coop": online, "service_menu": {"on": ["online_coop"]}}, f)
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
            api("ui.select_tab", "svcmenu")
            for _ in range(60):                             # the game program is read off the card
                time.sleep(3)
                if "ONLINE" in page.locator("body").inner_text().upper() and "reading" not in \
                        page.locator("body").inner_text().lower():
                    break
            time.sleep(3)
            page.screenshot(path=os.path.join(out, "%s_svcmenu.png" % prefix), full_page=True)
            for line in page.locator("body").inner_text().splitlines():
                if "online" in line.lower():
                    print("svc:", line[:200], flush=True)
            print("page errors:", errors, flush=True)
            browser.close()
    finally:
        proc.terminate()
    print("shots in", out, "server log", os.path.join(scratch, "server.log"), flush=True)


if __name__ == "__main__":
    main()
