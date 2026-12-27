"""PAD-2578 proof shots: My machines with newer code out for a Spooky and a Jersey Jack row, overnight updates on.

    python scripts/shot_pad2578.py <repo to run> <out dir> <prefix> [ready]

*ready* gives the Spooky row what a night leaves behind.  The newer builds are made up in the served app, and nothing
asks a maker's site."""
import json
import os
import shutil
import site
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import webui_shot  # noqa: E402
from shot_pad2443 import clear_toasts  # noqa: E402

LAUNCHER = r'''
import sys
sys.path.insert(0, %r)
from pinball_decryptor.webui import host, shellx_machines as S
from pinball_decryptor.core import code_watch
real = S.MachinesMixin._machine_row
NEW = {"spooky": "2026.03.01", "jjp": "3.10"}
S.MachinesMixin._machine_row = lambda self, m, f: dict(real(self, m, f), newer=NEW.get(m["manufacturer"], ""),
                                                       can_get=True, transfer=True)
S.MachinesMixin._machines_check = lambda self, force=False: False
sys.argv = ["host"] + sys.argv[1:]
sys.exit(host.main())
'''


def main():
    repo, out, prefix = os.path.abspath(sys.argv[1]), sys.argv[2], sys.argv[3]
    os.makedirs(out, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="PAD-2578-shot-")
    proc = None
    try:
        rows = []
        for i, (name, maker, stem, label, proj) in enumerate((
                ("Rick and Morty", "spooky", "code_rm-2025.10.08.pkg", "Rick and Morty 2025.10.08", "Rick and Morty mods"),
                ("Wonka", "jjp", "Wonka-v03.03.iso", "Wonka 3.03", "Wonka retheme"))):
            card, folder = os.path.join(scratch, stem), os.path.join(scratch, proj)
            os.makedirs(folder)
            with open(card, "wb") as f:
                f.write(b"\0" * 4096)
            rows.append({"id": "pad2578row%d" % i, "name": name, "manufacturer": maker, "added": "", "card": card,
                         "size": 7861174272, "print": "p%d" % i, "label": label, "official": True, "address": "",
                         "project": folder})
        if "ready" in sys.argv[4:]:
            built = os.path.join(scratch, "Rick and Morty mods (2026.03.01).pkg")
            new = os.path.join(scratch, "Rick and Morty mods (2026.03.01)")
            os.makedirs(new)
            shutil.copy(rows[0]["card"], built)
            rows[0]["ready"] = {"build": built, "workspaces": [new], "raw": built, "words": "2026.03.01",
                                "when": time.time() - 5 * 3600, "left": [], "multi": False}
        settings, launcher = os.path.join(scratch, "settings.json"), os.path.join(scratch, "launch.py")
        with open(settings, "w", encoding="utf-8") as f:
            json.dump({"disclaimer_accepted": True, "last_manufacturer": "spooky", "machines": rows,
                       "machine_code_watch": True, "overnight_updates": True}, f)
        with open(launcher, "w", encoding="utf-8") as f:
            f.write(LAUNCHER % repo)
        proc, url = webui_shot.start_server(settings, scratch, app_cmd=[sys.executable, launcher], extra_env={
            "PYTHONPATH": site.getusersitepackages(), "PAD_NO_NOTICES": "1", "PAD_UI_NO_RIG": "1",
            "PAD_UI_NO_PREREQS": "1", "PAD_CODE_WATCH_URL": "http://127.0.0.1:9/"})
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1500, "height": 900})
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0'); } catch (e) {}")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            page.wait_for_timeout(1500)
            page.locator(".sx-mach-open").first.click()
            page.wait_for_selector("[aria-label='My machines']", timeout=20000)
            page.wait_for_timeout(3000)
            clear_toasts(page)
            page.mouse.move(5, 890)
            page.wait_for_timeout(500)
            page.screenshot(path=os.path.join(out, prefix + "_my-machines.png"))
            print([(r["name"], r["newer"], bool(r.get("ready"))) for r in
                   webui_shot.state(url)["shellx"]["machines"]["rows"]])
            browser.close()
    finally:
        if proc is not None:
            proc.terminate()
            time.sleep(1)
        shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    main()
