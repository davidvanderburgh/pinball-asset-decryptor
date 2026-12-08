r"""PAD-1988 proof shots: the Emulate tab with a Godzilla card picked (its Start a mode card).

    python scripts/shot_pad1988.py <app tree> <out dir> <prefix> <card> [mode]

Serves <app tree> on scratch settings with <card> in the Emulate tab's card field and the rig
switched off (PAD_UI_NO_RIG: nothing runs, nothing in WSL is touched), and shoots the tab:
<prefix>_emulate.png.  With [mode] (a picker label, e.g. "Planet X Multiball") it is picked first.
"""
import sys as _sys
_sys.stdout.reconfigure(encoding="utf-8", errors="replace")
import json
import os
import shutil
import site
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402

LAUNCHER = r'''
import sys
sys.path.insert(0, %r)
from pinball_decryptor.webui import host
sys.argv = ["host"] + sys.argv[1:]
sys.exit(host.main())
'''


def main():
    tree, out, prefix, card = (os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2]), sys.argv[3],
                               os.path.abspath(sys.argv[4]))
    mode = sys.argv[5] if len(sys.argv) > 5 else ""
    os.makedirs(out, exist_ok=True)
    scratch = os.path.join(out, "_scratch_" + prefix)
    shutil.rmtree(scratch, ignore_errors=True)
    os.makedirs(scratch)
    launcher = os.path.join(scratch, "launch.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % tree)
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern", "emulate_card": card}, f)
    env = {"PYTHONPATH": site.getusersitepackages(), "PAD_UI_NO_RIG": "1", "PAD_UI_NO_PREREQS": "1",
           "PAD_SPACE_KEEPER": "0", "PAD_DISK_GIVEBACK": "0"}
    proc, url = webui_shot.start_server(settings, scratch, extra_env=env, app_cmd=[sys.executable, launcher])
    api = lambda m, *a: webui_shot.api(url, m, *a)                  # noqa: E731
    from playwright.sync_api import sync_playwright
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1400, "height": 1150})
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0');"
                                 " localStorage.setItem('pad.colorbar.open', '0'); } catch (e) {}")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            api("ui.pick_manufacturer", "stern")
            api("ui.select_tab", "emulate")
            api("ui.set", "emulate", "card", card)
            time.sleep(8)
            if mode:
                api("emulate.gms_pick", mode)
                time.sleep(1.5)
            path = os.path.join(out, "%s_emulate.png" % prefix)
            page.screenshot(path=path)
            print("shot", path)
            try:
                print("CARD:", page.locator(".emu-gms").first.inner_text(timeout=3000).replace("\n", " | "))
            except Exception as exc:                                # noqa: BLE001
                print("no Start a mode card:", str(exc).splitlines()[0])
            browser.close()
    finally:
        webui_shot.stop_all()


if __name__ == "__main__":
    main()
