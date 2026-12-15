r"""PAD-2115 proof shots: the Emulate tab with a Spike 3 card picked and a project folder set, so
the "apply my edits without rebuilding" box (or, before, the note in its place) shows.

    python scripts/shot_pad2115.py <app tree> <out dir> <prefix> <card> <project> [tick]

Serves <app tree> on scratch settings (PAD_UI_NO_RIG: nothing runs, nothing in WSL is touched) and
shoots the tab: <prefix>_emulate.png.  With [tick] the box is ticked first.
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
    tree, out, prefix, card, project = (os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2]),
                                        sys.argv[3], os.path.abspath(sys.argv[4]),
                                        os.path.abspath(sys.argv[5]))
    tick = len(sys.argv) > 6
    print("REPO:", tree)
    os.makedirs(out, exist_ok=True)
    scratch = os.path.join(out, "_scratch_" + prefix)
    shutil.rmtree(scratch, ignore_errors=True)
    os.makedirs(scratch)
    launcher = os.path.join(scratch, "launch.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % tree)
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern", "emulate_card": card,
                   "manufacturers": {"stern": {"write_assets": project, "extract_output": project,
                                               "extract_input": card}}}, f)
    env = {"PYTHONPATH": site.getusersitepackages(), "PAD_UI_NO_RIG": "1", "PAD_UI_NO_PREREQS": "1",
           "PAD_SPACE_KEEPER": "0", "PAD_DISK_GIVEBACK": "0"}
    proc, url = webui_shot.start_server(settings, scratch, extra_env=env, app_cmd=[sys.executable, launcher])
    api = lambda m, *a: webui_shot.api(url, m, *a)                  # noqa: E731
    from playwright.sync_api import sync_playwright
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1400, "height": 1250})
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0');"
                                 " localStorage.setItem('pad.colorbar.open', '0'); } catch (e) {}")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            api("ui.pick_manufacturer", "stern")
            api("ui.select_tab", "emulate")
            api("ui.set", "emulate", "card", card)
            time.sleep(8)
            if tick:
                api("ui.set", "emulate", "overrides", True)
                time.sleep(2)
            path = os.path.join(out, "%s_emulate.png" % prefix)
            page.screenshot(path=path)
            print("shot", path)
            try:
                print("OVR:", page.locator(".emu-ovr").first.inner_text(timeout=3000).replace("\n", " | "))
            except Exception as exc:                                # noqa: BLE001
                print("no .emu-ovr:", str(exc).splitlines()[0])
            browser.close()
    finally:
        webui_shot.stop_all()


if __name__ == "__main__":
    main()
