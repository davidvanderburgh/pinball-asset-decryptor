"""PAD-1813 proof shot: the Emulate tab's Replay a machine game card, given a logs zip whose only game is in the
machine's flight record (no input trace).

    python scripts/shot_pad1813.py <repo> <out dir> --zip <logs zip> [--prefix after]

Serves <repo> on a scratch settings folder and picks <logs zip> on the card. Main reads only the text trace, so it
says the logs have no games; the branch lists the game from the record. Shoots ``<prefix>_replay_flight.png``.
Needs Playwright (the user site-packages one) and the installed Edge.
"""
import json
import os
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402

LAUNCHER = r'''
import sys
sys.path.insert(0, %(repo)r)
from pinball_decryptor.webui import compat
compat.filedialog.askopenfilename = lambda **kw: %(zip)r
from pinball_decryptor.webui import host
sys.argv = ["host"] + sys.argv[1:]
sys.exit(host.main())
'''


def _arg(name, default=None):
    return sys.argv[sys.argv.index(name) + 1] if name in sys.argv else default


def main():
    repo = os.path.abspath(sys.argv[1])
    out = os.path.abspath(sys.argv[2])
    prefix = _arg("--prefix", "after")
    card = _arg("--card", r"D:\Pinball\images\Stern\spike2\godzilla_le-1_16_0_spike2.Release.8G.sdcard.raw")
    os.makedirs(out, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad1813-")
    launcher = os.path.join(scratch, "launch1813.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % {"repo": repo, "zip": os.path.abspath(_arg("--zip"))})
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern",
                   "manufacturers": {"stern": {"extract_input": card, "write_original": card}}}, f)
    import site
    env = {"PYTHONPATH": site.getusersitepackages()}
    proc, url = webui_shot.start_server(settings, scratch, app_cmd=[sys.executable, launcher], extra_env=env)
    try:
        webui_shot.api(url, "ui.pick_manufacturer", "stern")
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1500, "height": 1100})
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=180000)
            webui_shot.api(url, "ui.select_tab", "emulate")
            time.sleep(3)
            print("pick:", webui_shot.api(url, "emulate.mreplay_pick"), flush=True)
            t0 = time.time()
            mr = {}
            while time.time() - t0 < 30:
                mr = (webui_shot.state(url).get("emulate") or {}).get("mreplay") or {}
                if mr.get("games") or (mr.get("why") and not mr["why"].startswith("Reading")):
                    break
                time.sleep(0.5)
            print("games:", mr.get("games"), "why:", mr.get("why"), flush=True)
            if mr.get("games"):
                print("select:", webui_shot.api(url, "emulate.mreplay_select", 0), flush=True)
            time.sleep(2)
            card_el = page.locator(".emu-mreplay")
            card_el.scroll_into_view_if_needed()
            time.sleep(1.5)
            path = os.path.join(out, "%s_replay_flight.png" % prefix)
            card_el.screenshot(path=path)
            print("saved", path, "page errors:", errors, flush=True)
            browser.close()
    finally:
        proc.terminate()


if __name__ == "__main__":
    main()
