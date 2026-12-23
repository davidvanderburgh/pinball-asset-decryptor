"""PAD-2398 proof shots: the "some replacements were skipped" dialog on a Mac
whose Homebrew ffmpeg has no Ogg Vorbis encoder.

    python scripts/shot_pad2398.py <out.png> "<per-file error>"

The app's own dialog code draws it, with the error the stager gave.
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
SONGS = ["BG_Roadtrip Music V1", "jjplogov12UwastE", "BG_RoadTripMultiball_Ready", "BG_CarnivalMultiball"]
init = A.App.__init__
def __init__(self, *a, **k):
    init(self, *a, **k)
    fails = [("audio: sound/music/%s.ogg" % s, os.environ["PAD2398_ERR"]) for s in SONGS]
    text = ("Final output: ToyStory-v02.04-modified.iso\n\n"
            "\u26a0 %d assigned replacement(s) could NOT be applied and were left unchanged (those slots "
            "will play/show their original asset):\n\n%s\n\n%s"
            % (len(fails), self._failure_lines(fails), self._noop_stage_hint()))
    threading.Timer(4, lambda: A.messagebox.showwarning(
        "Update built \u2014 some replacements were skipped", text)).start()
A.App.__init__ = __init__
sys.argv = ["pinball_decryptor.webui.host"] + sys.argv[1:]
runpy.run_module("pinball_decryptor.webui.host", run_name="__main__", alter_sys=True)
'''


def main():
    out, err = sys.argv[1:3]
    scratch = tempfile.mkdtemp(prefix="pad2398-")
    host = os.path.join(scratch, "host.py")
    with open(host, "w", encoding="utf-8") as f:
        f.write(WRAPPER)
    _proc, url = webui_shot.start_server(
        "", scratch, {"PAD2398_ERR": err, "PYTHONPATH": os.pathsep.join(
            [os.path.dirname(HERE)] + [p for p in sys.path if p.endswith("site-packages")])},
        app_cmd=[sys.executable, host])
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            page = p.chromium.launch(channel="msedge").new_page(viewport={"width": 1000, "height": 760})
            page.goto(url)
            page.wait_for_selector("text=some replacements were skipped", timeout=40000)
            page.wait_for_timeout(600)
            page.screenshot(path=out)
    finally:
        webui_shot.stop_all()


if __name__ == "__main__":
    main()
