"""PAD-2395 proof shots: the "Transfer mods?" dialog for a folder where two
replaced clips are twins and the new version has room for one of them.

    python scripts/shot_pad2395.py <out.png>

The app's own planner and dialog code draw it, from a small made-up project.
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
from pinball_decryptor.core import mod_transfer, staged_changes
S = "/game/assets/lcd/auto_loaded/scene/scene.assets/%s.asset/%d.asset"
root = os.environ["PAD2395_DIR"]
old, new = os.path.join(root, "old"), os.path.join(root, "new")
def mk(d, group, slots):
    os.makedirs(os.path.join(d, "video"))
    rows = ["# output\tcard path\tbytes"]
    for i, (name, data) in enumerate(slots):
        with open(os.path.join(d, "video", name), "wb") as f:
            f.write(data)
        rows.append("%s\t%s\t%d" % (name, S % (group, i), len(data)))
    with open(os.path.join(d, "video", "manifest.txt"), "w") as f:
        f.write("\n".join(rows) + "\n")
clips = [("BATTLE_%02d.mov" % i, b"clip%02d" % i) for i in range(8)]
mk(old, "780", clips + [("INTRO_A.mov", b"twin"), ("INTRO_B.mov", b"twin")])
mk(new, "794", clips + [("INTRO.mov", b"twin")])
staged_changes.save(old, {"video": {"video/" + n: "C:/mods/" + n
                                    for n, _d in clips + [("INTRO_A.mov", 0), ("INTRO_B.mov", 0)]}})
init = A.App.__init__
def ask(self):
    plan = mod_transfer.plan_transfer(old, new)
    for level, line in mod_transfer.plan_detail_lines(plan):
        self.window.append_log(line, level)
    A.messagebox.askyesno("Transfer mods?", self._format_transfer_summary(plan))
def __init__(self, *a, **k):
    init(self, *a, **k)
    threading.Timer(4, ask, (self,)).start()
A.App.__init__ = __init__
sys.argv = ["pinball_decryptor.webui.host"] + sys.argv[1:]
runpy.run_module("pinball_decryptor.webui.host", run_name="__main__", alter_sys=True)
'''


def main():
    out = sys.argv[1]
    scratch = tempfile.mkdtemp(prefix="pad2395-")
    host = os.path.join(scratch, "host.py")
    with open(host, "w", encoding="utf-8") as f:
        f.write(WRAPPER)
    _proc, url = webui_shot.start_server(
        "", scratch, {"PAD2395_DIR": scratch, "PYTHONPATH": os.pathsep.join(
            [os.path.dirname(HERE)] + [p for p in sys.path if p.endswith("site-packages")])},
        app_cmd=[sys.executable, host])
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            page = p.chromium.launch(channel="msedge").new_page(viewport={"width": 1000, "height": 760})
            page.goto(url)
            page.wait_for_selector("text=Move your mods onto the new extract", timeout=40000)
            page.wait_for_timeout(600)
            page.screenshot(path=out)
    finally:
        webui_shot.stop_all()


if __name__ == "__main__":
    main()
