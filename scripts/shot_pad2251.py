"""PAD-2251 screenshots: Play options on a title other than Godzilla, before and after the battle reaches it.

    python scripts/shot_pad2251.py <repo> <out dir> --prefix before|after --card <card image> --name <screen>
        [--era spike2|spike3]

Serves the app from <repo> on scratch settings with a scratch project that names the card, and shoots
<prefix>_<screen>.png (the Play options overview) and, when the battle is offered, <prefix>_<screen>_page.png
(Play options > Split Flipper Battle). Nothing is written to a card.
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


def arg(name, default=""):
    return sys.argv[sys.argv.index(name) + 1] if name in sys.argv else default


def main():
    sys.stdout.reconfigure(errors="replace")
    repo, out = (os.path.abspath(a) for a in sys.argv[1:3])
    prefix, card, name, era = arg("--prefix", "after"), arg("--card"), arg("--name"), arg("--era", "spike2")
    os.makedirs(out, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad2251-")
    project = os.path.join(scratch, "project")
    os.makedirs(project)
    with open(os.path.join(project, ".extract_source.json"), "w", encoding="utf-8") as f:
        json.dump({"input_path": card, "input_name": os.path.basename(card)}, f)
    with open(os.path.join(project, ".staged_changes.json"), "w", encoding="utf-8") as f:
        json.dump({"battle": {"on": True}}, f)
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
            api("ui.set_era", era)
            time.sleep(2)
            api("ui.select_tab", "playopts")
            time.sleep(12)                                  # the title probe reads the card's index off the UI thread
            page.screenshot(path=os.path.join(out, "%s_%s.png" % (prefix, name)))
            try:
                api("playopts.open_sub", "battle")
                time.sleep(3)
                page.screenshot(path=os.path.join(out, "%s_%s_page.png" % (prefix, name)))
            except Exception as e:                          # noqa: BLE001 - before: there is no battle page
                print("no battle page:", e, flush=True)
            print("page errors:", errors, flush=True)
            browser.close()
    finally:
        proc.terminate()
    print("shots in", out, "server log", os.path.join(scratch, "server.log"), flush=True)


if __name__ == "__main__":
    main()
