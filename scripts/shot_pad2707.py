"""PAD-2707 screenshot: the question Find voices asks before it starts, on a PC that has a graphics card and neither the
voice model nor the card's part yet.

    python scripts/shot_pad2707.py <repo to serve> <out dir> --prefix before|after

Scratch settings and a stand-in project.  Only the question is shown: nothing is downloaded and no model or card is used
(what is missing is a stand-in too, so that it looks the same on every PC).
"""
import json
import os
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.dirname(os.path.abspath(__file__))]
os.environ["PAD_SPLIT_CARD"] = "0"
import webui_shot  # noqa: E402
import shot_pad2221  # noqa: E402

shot_pad2221.LAUNCHER = r'''
import sys
sys.path.insert(0, %r)
from pinball_decryptor.core import payloads, voice_groups, voice_tts
voice_groups.why_not = lambda: ""
voice_groups.missing = lambda: [payloads.HOST_PAYLOADS["VoicePrints"]]
try:
    from pinball_decryptor.core import voice_card
    voice_card.JOB.download_size = lambda: payloads.HOST_PAYLOADS["onnxruntime-directml"].size
except ImportError:
    pass
from pinball_decryptor.webui import host
sys.argv = ["host"] + sys.argv[1:]
sys.exit(host.main())
'''


def main():
    from pathlib import Path
    from tests.test_webui_audio import _project
    tree, out = (os.path.abspath(a) for a in sys.argv[1:3])
    prefix = sys.argv[sys.argv.index("--prefix") + 1]
    with tempfile.TemporaryDirectory(prefix="PAD-2707-shot-", ignore_cleanup_errors=True) as scratch:
        folder = str(_project(Path(scratch), ["audio/idx%04d - Line %d.wav" % (i, i) for i in range(1, 11)]))
        settings = {"disclaimer_accepted": True, "last_manufacturer": "stern",
                    "manufacturers": {"stern": {"extract_output": folder, "write_assets": folder}}}
        env = dict(shot_pad2221._env(scratch), PAD_SPLIT_CARD="0", PAD_TITLE_CACHE=os.path.join(scratch, "titles"))
        proc, url = shot_pad2221._serve(tree, scratch, settings, env)

        def shoot(page):
            webui_shot.api(url, "ui.pick_manufacturer", "stern")
            webui_shot.api(url, "ui.set", "write", "assets", folder)
            webui_shot.api(url, "ui.select_tab", "audio")
            button = page.get_by_role("button", name="Find voices")
            button.wait_for(timeout=60000)
            time.sleep(1)
            button.click()
            page.get_by_text("Listen to the").first.wait_for(timeout=20000)
            time.sleep(1)
            page.screenshot(path=os.path.join(out, prefix + "_find-voices.png"))
        try:
            shot_pad2221._browser(url, shoot, height=900)
        finally:
            proc.terminate()
            proc.wait(10)


if __name__ == "__main__":
    main()
