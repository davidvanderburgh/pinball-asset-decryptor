"""PAD-2483 proof shots with real multi-boot files: My machines' rows, Select card's boot menu, and Multi-boot after a
file is picked on Extract.

    python scripts/shot_pad2483.py <repo to run> <out dir> <prefix> <folder of machines.json> [only=<pick>,<pick>|machines]

``machines.json``: ``[{"name", "manufacturer", "card", "sidx", "label"}, ...]``; ``"pick": true`` on the ones to show on
Select card and Multi-boot (``"era"`` for a Stern one).  Settings, temp folder and page state are scratch.
"""
import json
import os
import shutil
import site
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import shot_pad2443 as base  # noqa: E402
import webui_shot  # noqa: E402


def wait(page, ok, seconds):
    end = time.time() + seconds
    while time.time() < end and not ok():
        page.wait_for_timeout(400)
    return ok()


def main():
    repo, out_dir, prefix, listing = os.path.abspath(sys.argv[1]), sys.argv[2], sys.argv[3], sys.argv[4]
    only = next((o.split("=", 1)[1] for o in sys.argv[5:] if o.startswith("only=")), "")
    os.makedirs(out_dir, exist_ok=True)
    with open(os.path.join(listing, "machines.json"), encoding="utf-8") as f:
        cards = json.load(f)
    scratch = tempfile.mkdtemp(prefix="pad2483-")
    temp = os.path.join(scratch, "temp")
    os.makedirs(temp)
    rows = [{"id": "pad2483%d" % i, "name": c["name"], "manufacturer": c["manufacturer"], "added": "",
             "card": os.path.abspath(c["card"]), "size": os.path.getsize(c["card"]), "print": "p%d" % i,
             "sidx": c.get("sidx", ""), "label": c.get("label", ""), "official": False, "address": "", "project": ""}
            for i, c in enumerate(cards)]
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "jjp", "machines": rows,
                   "machine_code_watch": False}, f)
    proc = None
    try:
        proc, url = webui_shot.start_server(
            settings, scratch, extra_env={"PYTHONPATH": os.pathsep.join([repo, site.getusersitepackages()]),
                                          "TEMP": temp, "TMP": temp, "PAD_UI_NO_RIG": ""},
            app_cmd=[sys.executable, "-P", "-m", "pinball_decryptor.webui.host"])
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1500, "height": 1180})
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0'); } catch (e) {}")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)

            def shoot(name):
                page.mouse.move(5, 1170)
                page.wait_for_timeout(900)
                base.clear_toasts(page)
                page.screenshot(path=os.path.join(out_dir, prefix + name + ".png"))

            page.wait_for_timeout(1000)
            if only in ("", "machines"):
                page.locator(".sx-mach-open").first.click()
                page.wait_for_selector("[aria-label='My machines']", timeout=20000)

                def named():
                    got = webui_shot.state(url)["shellx"]["machines"]["rows"]
                    return len(got) == len(rows) and all(r["games"] for r in got)
                wait(page, named, 60 if not prefix.startswith("before") else 12)
                for r in webui_shot.state(url)["shellx"]["machines"]["rows"]:
                    print(r["name"], r["games"], len(r["art"]), flush=True)
                shoot("my_machines")
                webui_shot.api(url, "shellx.machines_close")
            for c in cards:
                if not c.get("pick") or (only and c["pick"] not in only.split(",")):
                    continue
                webui_shot.api(url, "ui.pick_manufacturer", c["manufacturer"])
                if c.get("era"):
                    webui_shot.api(url, "ui.set_era", c["era"])
                page.wait_for_timeout(1200)
                path = os.path.abspath(c["card"])
                webui_shot.api(url, "ui.select_tab", "card")
                webui_shot.api(url, "ui.set", "extract", "input", path)
                webui_shot.api(url, "card.look", path)
                wait(page, lambda: (webui_shot.state(url)["card"].get("preview") or {}).get("state") == "ready", 20)
                print(c["pick"], webui_shot.state(url)["card"].get("preview"), flush=True)
                shoot("select_card_" + c["pick"])
                webui_shot.api(url, "ui.select_tab", "multiboot")
                page.wait_for_timeout(3000)
                t = time.time()
                wait(page, lambda: not webui_shot.state(url)["multiboot"].get("busy"), 100)
                print(c["pick"], "Multi-boot busy for %.0f s" % (time.time() - t), flush=True)
                page.wait_for_timeout(4000)
                with open(os.path.join(scratch, "server.log"), encoding="utf-8") as f:
                    print("".join(f.readlines()[-12:]), flush=True)
                shoot("multiboot_" + c["pick"])
            browser.close()
    finally:
        if proc is not None:
            proc.terminate()
        time.sleep(1)
        shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    main()
