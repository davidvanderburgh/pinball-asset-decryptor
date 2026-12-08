"""PAD-1989 proof shot: the Video tab offers a row for Godzilla's Planet X hurry-up jackpot.

    python scripts/shot_pad1989.py <repo> <out_dir> [--after]

Serves <repo> on a scratch Godzilla LE 1.16 project (PAD1989_CARD, the stock card) holding the
stock planetx_award1 clip, selects that row and snaps the Video tab. Before (main) the row only
lists the Planet X jackpots. After (--after) it also names the hurry-up jackpot at the scoop, and
the row's notes say how to give it its own clip. Writes <before_|after_>video.png.

Needs Playwright (the user site-packages one) and the installed Edge.
"""
import json
import os
import shutil
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import shot_pad494 as S  # noqa: E402,F401
import webui_shot  # noqa: E402

CARD = os.environ.get("PAD1989_CARD") or r"D:\Pinball\images\Stern\spike2\godzilla_le-1_16_0_spike2.Release.8G.sdcard.raw"
CLIP = os.environ.get("PAD1989_CLIP") or os.path.join(
    HERE, "..", "..", "..", "artifacts", "PAD-1989", "build", "project", "video", "planetx_award1.mp4")
ROW = "planetx_award1.mp4"
LAUNCHER = """
import sys
sys.path.insert(0, %r)
from pinball_decryptor.webui import host
sys.argv = ["host"] + sys.argv[1:]
sys.exit(host.main())
"""
CARD_PATH = ("/godzilla_le/assets/lcd/auto_loaded/60ed7e5036b8ce09d35a3e101ea6fc1380b37d97/"
             "scene.assets/2.asset/502.asset")


def _project(repo, scratch):
    dst = os.path.join(scratch, "godzilla_le_116")
    os.makedirs(os.path.join(dst, "video"))
    shutil.copy2(CLIP, os.path.join(dst, "video", ROW))
    with open(os.path.join(dst, "video", "manifest.txt"), "w", encoding="utf-8") as f:
        f.write("# output\tcard path\tbytes\n%s\t%s\t%d\n" % (ROW, CARD_PATH, os.path.getsize(CLIP)))
    import hashlib
    with open(CLIP, "rb") as f:
        md5 = hashlib.md5(f.read()).hexdigest()
    with open(os.path.join(dst, ".checksums.md5"), "w", encoding="utf-8") as f:
        f.write("video/%s\t%s\n" % (ROW, md5))
    sys.path.insert(0, repo)
    from pinball_decryptor.core.extract_source import write_extract_source
    write_extract_source(dst, CARD)
    return dst


def _serve(repo, scratch, project):
    launcher = os.path.join(scratch, "launch1989.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % repo)
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern",
                   "manufacturers": {"stern": {"extract_output": project, "write_assets": project}}}, f)
    import site
    return webui_shot.start_server(settings, scratch, app_cmd=[sys.executable, launcher], extra_env={"PYTHONPATH": site.getusersitepackages()})


def main():
    repo, out_dir = sys.argv[1:3]
    after = "--after" in sys.argv
    os.makedirs(out_dir, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad1989-")
    project = _project(repo, scratch)
    proc, url = _serve(repo, scratch, project)
    api = lambda m, *a: webui_shot.api(url, m, *a)          # noqa: E731
    state = lambda: webui_shot.state(url)                    # noqa: E731
    out = os.path.join(out_dir, ("after_" if after else "before_") + "video.png")
    from playwright.sync_api import sync_playwright
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1800, "height": 950})
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0'); } catch (e) {}")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            api("ui.pick_manufacturer", "stern")
            time.sleep(1)
            api("ui.select_tab", "video")
            deadline = time.time() + 300
            while time.time() < deadline:
                v = state().get("video") or {}
                if v.get("rows") and not v.get("scanning") and not v.get("reading"):
                    break
                time.sleep(1)
            time.sleep(int(os.environ.get("PAD1989_READ_WAIT", "8")))   # the card reading fills the mode column
            api("video.select", "video/" + ("planetx_hurryup_jackpot.mp4" if after else ROW), False)
            time.sleep(3)
            v = state().get("video") or {}
            for r in v.get("rows") or []:
                print("row:", json.dumps({k: r.get(k) for k in ("rel", "mode", "rep", "what")})[:400])
            page.screenshot(path=out)
            print("shot", out, "| page errors:", errors, flush=True)
            browser.close()
    finally:
        proc.terminate()
        try:
            proc.wait(10)
        except Exception:                                   # noqa: BLE001
            proc.kill()
        shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    main()
