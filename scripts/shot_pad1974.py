"""PAD-1974 (PR #76) proof: a real Stern Spike 2 Write in the web UI, the footer shot as it runs.

    python scripts/shot_pad1974.py <out-dir> <name> <card.raw> <project> [<every-s>]

Runs the app from THIS tree against scratch settings (the shot_pad980.py rig), starts a Write of *project* onto
*card* into a scratch folder, and while it runs writes <out-dir>/<name>_NNN.png every *every-s* seconds (15) and every footer
update to <out-dir>/<name>_footer.jsonl ({"t", "pct", "status", "step_no", ...}): the pictures show the bar and the
line under it, the log is the bar's whole timeline (did it go back, how long did it sit still).  It stops once the
footer has said "Completed" and gone quiet (the card checks after the run included).  The Write's output and the
scratch settings are deleted at the end.
"""

import json
import os
import shutil
import sys
import tempfile
import time

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "scripts"))
import webui_shot  # noqa: E402

HOST = r'''
import json, os, sys, threading, time
sys.path.insert(0, %(repo)r)
# spawned decode workers import this file again: only the real start runs the app
if __name__ == "__main__":
    from pinball_decryptor import app as A
    from pinball_decryptor.webui import host
    from pinball_decryptor.webui import window as W
    LOG = open(%(footer)r, "a", encoding="utf-8")
    KEYS = ("pct", "status", "busy", "step_no", "step_of", "step_label", "step_pct")
    _sf = W.WebWindow._set_footer
    def _set_footer(self, *a, **kw):
        try:
            LOG.write(json.dumps(dict({"t": round(time.time(), 2)}, **{k: kw[k] for k in KEYS if k in kw})) + "\n")
            LOG.flush()
        except Exception:
            pass
        return _sf(self, *a, **kw)
    W.WebWindow._set_footer = _set_footer
    APPS = []
    _init = A.App.__init__
    def _app_init(self, *a, **k):
        _init(self, *a, **k)
        APPS.append(self)
    A.App.__init__ = _app_init
    def _go():
        while not (APPS and os.path.exists(%(go)r)):
            time.sleep(0.5)
        app = APPS[0]
        def _start():
            app.window.write_upd_var.set(%(card)r)
            app.window.write_assets_var.set(%(proj)r)
            app.window.write_output_var.set(%(out)r)
            app._start_write()
        app.window.ctx.loop.post(_start)
    threading.Thread(target=_go, daemon=True).start()
    sys.exit(host.main(sys.argv[1:]))
'''


def _footer_lines(path):
    try:
        with open(path, encoding="utf-8") as f:
            return [json.loads(x) for x in f if x.strip()]
    except OSError:
        return []


def shoot(out_dir, name, card, proj, every):
    scratch = tempfile.mkdtemp(prefix="pad1974-", dir=r"C:\tmp")
    out = os.path.join(scratch, "build")
    footer = os.path.join(out_dir, "%s_footer.jsonl" % name)
    if os.path.exists(footer):
        os.remove(footer)
    go = os.path.join(scratch, "go")
    host = os.path.join(scratch, "host.py")
    with open(host, "w", encoding="utf-8") as f:
        f.write(HOST % {"repo": REPO, "footer": footer, "go": go, "card": card, "proj": proj, "out": out})
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern"}, f)
    import site
    proc, url = webui_shot.start_server(
        settings, scratch, app_cmd=[sys.executable, host],
        extra_env={"PYTHONPATH": site.getusersitepackages(),
                   "PAD_PROGRESS_TIMES": os.path.join(scratch, "progress_times.json"),
                   "PYTHONUSERBASE": os.path.join(os.environ.get("APPDATA", ""), "Python")})
    print("repo", REPO, "url", url, flush=True)
    try:
        webui_shot.api(url, "ui.pick_manufacturer", "stern")
        webui_shot.api(url, "ui.select_tab", "write")
        if os.environ.get("PAD_PWLIB"):
            sys.path.insert(0, os.environ["PAD_PWLIB"])
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1440, "height": 1000})
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            time.sleep(3)
            open(go, "w").close()
            t0, n, done_at, last_len = time.time(), 0, None, 0
            while time.time() - t0 < 40 * 60:
                time.sleep(every)
                n += 1
                page.screenshot(path=os.path.join(out_dir, "%s_%03d.png" % (name, n)))
                lines = _footer_lines(footer)
                last = next((x.get("status") for x in reversed(lines) if x.get("status")), "")
                print("%4ds shot %d: %s" % (time.time() - t0, n, last), flush=True)
                if any(w in (x.get("status") or "") for x in lines for w in ("Failed", "failed", "Canceled")):
                    break
                if any("Completed" in (x.get("status") or "") for x in lines):
                    if len(lines) != last_len:
                        done_at = time.time()
                    if done_at and time.time() - done_at > 45 and "Completed" in last:
                        break
                last_len = len(lines)
            browser.close()
    finally:
        proc.terminate()
        time.sleep(3)
        shutil.rmtree(scratch, ignore_errors=True)


def main():
    out_dir, name, card = os.path.abspath(sys.argv[1]), sys.argv[2], os.path.abspath(sys.argv[3])
    proj = os.path.abspath(sys.argv[4])
    every = float(sys.argv[5]) if len(sys.argv) > 5 else 15.0
    os.makedirs(out_dir, exist_ok=True)
    shoot(out_dir, name, card, proj, every)


if __name__ == "__main__":
    main()
