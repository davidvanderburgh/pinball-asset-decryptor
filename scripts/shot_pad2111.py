"""PAD-2111 proof shots: the Plugins tab's Bluetooth headphones card after "Check it on the machine".

    python scripts/shot_pad2111.py <repo> <out_png> [--details]

<repo> is the source tree to serve (the ticket branch, or a checkout of the commit before it for the "before"
shot).  The machine is a stand-in answering the way DoomWalrus666's Godzilla would: the plugin on it, switched
off by its launcher after the game was restarted (exit 137 in the launcher's own log), and its start-up script
from before PAD-2111.  --details also opens "Exactly what it changes on the card".  Nothing real is touched:
scratch settings, a scratch project, a copy of the installed plugin.
"""

import os
import shutil
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402
import shot_pad232 as S  # noqa: E402

LAUNCHER = r'''
import sys
sys.path.insert(0, %r)
from pinball_decryptor.core import remote_send
from pinball_decryptor.webui.tabs import plugins


class StandIn:
    """A machine that answers the plugin's status question: on, switched off after a restart, older script."""
    files = {'switched-off'}

    def sh(self, script, timeout=20, check=True):
        if script.startswith('rm -f '):
            StandIn.files.discard('switched-off')
            return 0, ''
        lines = ['on-card'] + sorted(StandIn.files) + ['release v0.4.4', 'last-exit 137']
        return 0, '\n'.join(lines) + '\n'

    def close(self):
        pass


remote_send.connect = lambda address, *a, **k: StandIn()
plugins.PluginsTab._address = lambda self: '192.168.1.60'
from pinball_decryptor.webui import host
sys.argv = ["host"] + sys.argv[1:]
sys.exit(host.main())
'''


def main():
    repo = os.path.abspath(sys.argv[1])
    out = os.path.abspath(sys.argv[2])
    os.makedirs(os.path.dirname(out), exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad2111-")
    project = S._project(scratch, "GZ 1.15 Pro Extract")
    store = os.path.join(scratch, "plugins")
    real = os.path.expandvars(r"%APPDATA%\pinball_decryptor\plugins")
    shutil.copytree(real, store)
    S.LAUNCHER = LAUNCHER
    os.environ["PAD_PLUGIN_DIR"] = store
    proc, url = S._serve(repo, scratch, project)
    try:
        if os.environ.get("PAD_PWLIB"):
            sys.path.insert(0, os.environ["PAD_PWLIB"])
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1280, "height": 1000})
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0'); } catch (e) {}")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            webui_shot.api(url, "ui.select_tab", "plugins")
            time.sleep(3)
            tip = page.locator("button", has_text="Got it")
            if tip.count():
                tip.first.click()
                time.sleep(0.5)
            page.locator("button", has_text="Check it on the machine").first.click()
            time.sleep(4)
            if "--details" in sys.argv:
                page.locator("button", has_text="Exactly what it changes on the card").first.click()
                time.sleep(1)
            box = page.locator(".plg-machine").first
            box.scroll_into_view_if_needed()
            if "--details" in sys.argv:                      # the row this ticket changed
                page.get_by_text("If something fails", exact=True).first.scroll_into_view_if_needed()
            time.sleep(0.5)
            page.screenshot(path=out)
            print("shot", out, flush=True)
            print("machine note:", box.inner_text()[:600].replace("\n", " | "), flush=True)
            browser.close()
            if errors:
                print("PAGE ERRORS:", errors, flush=True)
    finally:
        proc.terminate()
        webui_shot.stop_all()
        shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    main()
