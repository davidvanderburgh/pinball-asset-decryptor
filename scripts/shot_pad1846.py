"""PAD-1846 proof shot: the Emulate tab's Replay a machine game card showing a finished replay's check.

    python scripts/shot_pad1846.py <repo> <out dir> --report <replay base folder> [--prefix before|after]

Serves <repo> headless on a scratch settings.json (Stern, Godzilla LE 1.16 picked), shows the divergence check of
the finished replay in <replay base folder> (rec/ and out/ as the card leaves them; the PAD-1824 proof's run2) and
shoots the card as ``<prefix>_replay_report.png``. Needs Playwright (the user site-packages one) and the installed Edge.
"""
import json
import os
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402
from shot_pad1674 import LAUNCHER, _arg  # noqa: E402

CARD = r"D:\Pinball\images\Stern\spike2\godzilla_le-1_16_0_spike2.Release.8G.sdcard.raw"


def main():
    repo = os.path.abspath(sys.argv[1])
    out = os.path.abspath(sys.argv[2])
    prefix = _arg("--prefix", "after")
    rep = os.path.abspath(_arg("--report", ""))
    os.makedirs(out, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad1846shot-")
    launcher = os.path.join(scratch, "launch1846.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % repo)
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern", "theme": "dark",
                   "manufacturers": {"stern": {"extract_input": CARD, "write_original": CARD}}}, f)
    import site
    tmp = os.path.join(scratch, "tmp")
    os.makedirs(tmp, exist_ok=True)
    env = {"PYTHONPATH": site.getusersitepackages(), "TEMP": tmp, "TMP": tmp,
           "PAD_UI_NO_PREREQS": "1", "PAD_HIDDEN": "1", "PAD_AUDIO": "0"}
    proc, url = webui_shot.start_server(settings, scratch, app_cmd=[sys.executable, launcher], extra_env=env)
    try:
        webui_shot.api(url, "ui.pick_manufacturer", "stern")
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            b = p.chromium.launch(channel="msedge", args=["--mute-audio"])
            pg = b.new_page(viewport={"width": 1500, "height": 1200})
            errors = []
            pg.on("pageerror", lambda e: errors.append(str(e)))
            pg.goto(url)
            pg.wait_for_function("window.__padReady === true", timeout=90000)
            webui_shot.api(url, "ui.select_tab", "emulate")
            print("report:", str(webui_shot.api(url, "emulate.mreplay_show_report", rep))[:300], flush=True)
            time.sleep(4)
            card = pg.locator(".emu-mreplay")
            card.scroll_into_view_if_needed()
            # each side's log to its marked line (where the two part), a few lines above it showing
            pg.evaluate("""() => document.querySelectorAll('.emu-mreplay .mr-part').forEach((el) => {
                const box = el.closest('.mr-lines'); box.scrollTop = el.offsetTop - box.offsetTop - 60; })""")
            time.sleep(1)
            card.screenshot(path=os.path.join(out, "%s_replay_report.png" % prefix))
            print("shot", prefix, "errors:", errors, flush=True)
            b.close()
    finally:
        proc.terminate()


if __name__ == "__main__":
    main()
