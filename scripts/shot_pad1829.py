"""PAD-1829 proof shot: the Emulate JJP tab's Replay a machine game card, given the logs of a game played on a PAD
mode stick from before v1.700.0 with no modes (its runtime logged nothing about the game).

    python scripts/shot_pad1829.py <repo> <out dir> --zip <logs zip> [--rec <recording> --out-dir <replay out>]
                                   [--prefix after]

Serves <repo> on a scratch settings folder, picks <logs zip> on the card (the latest game is picked with it) and,
given a finished replay's recording and out folder, shows <repo>'s own report of them as the card does once a
replay ends. Shoots ``<prefix>_emulate_jjp_replay.png``. Needs Playwright (the user site-packages one) and Edge.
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
from pinball_decryptor.webui import emulate_jjp_replay as EJR
_read = EJR.JJPReplayMixin._mr_read
def _mr_read(self, *a):
    _read(self, *a)
    if %(rec)r:
        self._mr_push(report=EJR.jjp_report(%(rec)r, %(out)r))
EJR.JJPReplayMixin._mr_read = _mr_read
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
    os.makedirs(out, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad1829-")
    launcher = os.path.join(scratch, "launch1829.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % {"repo": repo, "zip": os.path.abspath(_arg("--zip")), "rec": _arg("--rec", ""),
                            "out": _arg("--out-dir", "")})
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "jjp"}, f)
    import site
    env = {"PYTHONPATH": site.getusersitepackages()}
    proc, url = webui_shot.start_server(settings, scratch, app_cmd=[sys.executable, launcher], extra_env=env)
    try:
        webui_shot.api(url, "ui.pick_manufacturer", "jjp")
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1500, "height": 1300})
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=180000)
            webui_shot.api(url, "ui.select_tab", "emulate_jjp")
            time.sleep(3)
            print("pick:", webui_shot.api(url, "emulate_jjp.mreplay_pick"), flush=True)
            t0 = time.time()
            mr = {}
            while time.time() - t0 < 60:
                mr = (webui_shot.state(url).get("emulate_jjp") or {}).get("mreplay") or {}
                if mr.get("sel") is not None and (mr.get("report") or not _arg("--rec")):
                    break
                time.sleep(0.5)
            print("games:", [g.get("label") for g in mr.get("games") or []], "why:", mr.get("why"), flush=True)
            print("report:", (mr.get("report") or {}).get("text"), flush=True)
            time.sleep(2)
            # the Stern card is on the page too: take the one that shows this zip
            card_el = page.locator(".emu-mreplay", has_text=os.path.basename(_arg("--zip"))).first
            try:
                card_el.wait_for(timeout=30000)
            except Exception:
                page.screenshot(path=os.path.join(out, "debug_page.png"))
                print("cards:", page.locator(".emu-mreplay").all_inner_texts(), flush=True)
                raise
            card_el.scroll_into_view_if_needed()
            time.sleep(1.5)
            path = os.path.join(out, "%s_emulate_jjp_replay.png" % prefix)
            card_el.screenshot(path=path)
            print("saved", path, "page errors:", errors, flush=True)
            browser.close()
    finally:
        proc.terminate()


if __name__ == "__main__":
    main()
