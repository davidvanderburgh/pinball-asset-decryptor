"""PAD-1685 proof shots: what the app says about USB adapters for Wi-Fi and Bluetooth on a Spike 2 machine.

    python scripts/shot_pad1685.py <repo> <out dir> --prefix before|after [--card <raw>] [--store <plugin store>]

Serves <repo> on scratch settings with a Spike 2 card and shoots, as <prefix>_<screen>.png:
  wifi_adapters  the Network tab's "Which adapter do I need for 5 GHz?" panel, opened
  bt_plugin      the Plugins tab's Bluetooth card with "Exactly what it changes on the card" opened
--store is copied to a scratch PAD_PLUGIN_DIR (an installed Bluetooth plugin), so nothing is downloaded.
"""
import json
import os
import shutil
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402

LAUNCHER = r'''
import os, sys
sys.path.insert(0, %r)
from pinball_decryptor.core import pad_ssh_key
pad_ssh_key.KEY_DIR = os.path.join(%r, "remote_access")
from pinball_decryptor.webui import host
sys.argv = ["host"] + sys.argv[1:]
sys.exit(host.main())
'''


def _arg(name, default):
    return sys.argv[sys.argv.index(name) + 1] if name in sys.argv else default


def main():
    repo = os.path.abspath(sys.argv[1])
    out = os.path.abspath(sys.argv[2])
    prefix = _arg("--prefix", "after")
    card = _arg("--card", r"D:\Pinball\images\Stern\spike2\godzilla_pro-1_16_0.Release.16G.sdcard.raw")
    store = _arg("--store", r"C:\tmp\PAD-1647\store")
    os.makedirs(out, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad1685-")
    project = os.path.join(scratch, "Godzilla Pro")
    os.makedirs(project)
    with open(os.path.join(project, ".extract_source.json"), "w", encoding="utf-8") as f:
        json.dump({"input_path": card, "input_name": os.path.basename(card), "card_version": "1.16.0"}, f)
    plugins = os.path.join(scratch, "plugins")
    shutil.copytree(store, plugins)
    launcher = os.path.join(scratch, "launch1685.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % (repo, scratch))
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern",
                   "manufacturers": {"stern": {
                       "extract_input": card, "write_original": card,
                       "extract_output": project, "write_assets": project,
                       "write_output": scratch}}}, f)
    import site
    env = {"PYTHONPATH": site.getusersitepackages(), "PAD_PLUGIN_DIR": plugins}
    proc, url = webui_shot.start_server(settings, scratch, app_cmd=[sys.executable, launcher], extra_env=env)

    def open_and_shoot(page, title, name):
        summary = page.get_by_text(title, exact=False).first
        summary.scroll_into_view_if_needed()
        summary.click()
        time.sleep(1.5)
        box = summary.locator("xpath=ancestor::details[1]")
        target = box if box.count() else summary.locator("xpath=..")
        path = os.path.join(out, "%s_%s.png" % (prefix, name))
        target.screenshot(path=path)
        print("saved", path, flush=True)

    try:
        webui_shot.api(url, "ui.pick_manufacturer", "stern")
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1500, "height": 1400})
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            webui_shot.api(url, "ui.select_tab", "extract")
            webui_shot.api(url, "extract.use_recent", "input", card)
            time.sleep(6)
            webui_shot.api(url, "ui.select_tab", "network")
            time.sleep(4)
            try:
                page.get_by_text("Hide log").first.click(timeout=3000)
            except Exception:                                            # noqa: BLE001
                pass
            open_and_shoot(page, "Which adapter do I need for 5 GHz?", "wifi_adapters")
            webui_shot.api(url, "ui.select_tab", "plugins")
            time.sleep(6)
            open_and_shoot(page, "Exactly what it changes on the card", "bt_plugin")
            print("page errors:", errors, flush=True)
            browser.close()
    finally:
        proc.terminate()


if __name__ == "__main__":
    main()
