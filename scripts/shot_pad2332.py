"""PAD-2332 proof shots: what Build asks when a Chicago Gaming card it built
before is already at the output.

    python scripts/shot_pad2332.py <app folder> <out.png> <original> <project> <output>

*app folder* is the checkout to run, so the same script takes the before and
the after.  The app's own code decides which question it is.
"""
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402

WRAPPER = r'''
import os, runpy, sys, threading
from pinball_decryptor import app as A
from pinball_decryptor.core import registry as R
init = A.App.__init__
def ask(self):
    from pinball_decryptor.plugins.cgc import manufacturer as M
    self._current_mfr = next(v for v in vars(M).values() if isinstance(v, type) and v.__module__ == M.__name__
                             and issubclass(v, R.Manufacturer))()
    self._confirm_build_over(*os.environ["PAD2332_ARGS"].split("|"))
def __init__(self, *a, **k):
    init(self, *a, **k)
    threading.Timer(4, ask, (self,)).start()
A.App.__init__ = __init__
sys.argv = ["pinball_decryptor.webui.host"] + sys.argv[1:]
runpy.run_module("pinball_decryptor.webui.host", run_name="__main__", alter_sys=True)
'''


def main():
    tree, out = sys.argv[1:3]
    paths = [os.path.normpath(p) for p in sys.argv[3:6]]
    scratch = tempfile.mkdtemp(prefix="pad2332-")
    host = os.path.join(scratch, "host.py")
    with open(host, "w", encoding="utf-8") as f:
        f.write(WRAPPER)
    webui_shot.REPO = tree
    _proc, url = webui_shot.start_server(
        "", scratch, {"PAD2332_ARGS": "|".join(paths), "PYTHONPATH": os.pathsep.join(
            [tree] + [p for p in sys.path if p.endswith("site-packages")])},
        app_cmd=[sys.executable, host])
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            page = p.chromium.launch(channel="msedge").new_page(viewport={"width": 1000, "height": 760})
            page.goto(url)
            page.wait_for_selector("text=/File Exists|Update the last build/", timeout=40000)
            page.wait_for_timeout(600)
            page.screenshot(path=out)
    finally:
        webui_shot.stop_all()


if __name__ == "__main__":
    main()
