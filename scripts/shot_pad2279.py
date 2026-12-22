"""PAD-2279 proof shots: the Video tab's "Use graphics card" tick box.

    python scripts/shot_pad2279.py <out_dir> [--after]

Serves this checkout on a scratch copy of a few clips of a real retheme
(PAD2279_SRC, read only): <before_|after_>video_tab.png, the after one with
the box ticked and its tooltip showing.  Needs Playwright and Edge.
"""
import json
import os
import shutil
import site
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402

SRC = os.environ.get("PAD2279_SRC") or r"D:\Pinball\TMNT 1987\tmnt-1987-le-1_59"
LAUNCHER = """
import sys
sys.path.insert(0, %r)
from pinball_decryptor.webui import host
sys.argv = ["host"] + sys.argv[1:]
sys.exit(host.main())
"""


def main():
    out_dir = sys.argv[1]
    after = "--after" in sys.argv
    scratch = tempfile.mkdtemp(prefix="pad2279-")
    project = os.path.join(scratch, "tmnt")
    staged = json.load(open(os.path.join(SRC, ".staged_changes.json"),
                            encoding="utf-8"))["video"]
    rels = sorted(staged)[::12][:24]
    for rel in rels:
        dst = os.path.join(project, rel)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copy2(os.path.join(SRC, rel), dst)
    with open(os.path.join(project, ".staged_changes.json"), "w",
              encoding="utf-8") as f:
        json.dump({"video": {r: staged[r] for r in rels}}, f)
    launcher = os.path.join(scratch, "launch2279.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % os.path.dirname(HERE))
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern",
                   "manufacturers": {"stern": {
                       "extract_output": project, "write_assets": project}}}, f)
    proc, url = webui_shot.start_server(
        settings, scratch, app_cmd=[sys.executable, launcher],
        extra_env={"PYTHONPATH": site.getusersitepackages()})
    api = lambda m, *a: webui_shot.api(url, m, *a)           # noqa: E731
    state = lambda: webui_shot.state(url).get("video") or {}  # noqa: E731
    from playwright.sync_api import sync_playwright
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1500, "height": 900})
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            api("ui.pick_manufacturer", "stern")
            time.sleep(1)
            api("ui.select_tab", "video")
            deadline = time.time() + 180
            while time.time() < deadline:
                v = state()
                if v.get("rows") and not v.get("scanning"):
                    break
                time.sleep(1)
            time.sleep(3)
            print("rows:", len(state().get("rows") or []), flush=True)
            if after:
                box = page.locator('label.chk:visible',
                                   has_text="Use graphics card").first
                page.wait_for_timeout(3000)              # the card's test
                box.click()
                page.wait_for_timeout(500)
                page.mouse.move(5, 5)
                page.wait_for_timeout(300)
                box.hover()
                page.wait_for_timeout(1500)
                v = state()
                print("gpu:", {k: v.get(k) for k in v if k.startswith("gpu")})
                print("saved:", json.load(open(settings, encoding="utf-8"))
                      .get("video_gpu_encode"))
            page.screenshot(path=os.path.join(
                out_dir, ("after_" if after else "before_") + "video_tab.png"))
            print("page errors:", errors, flush=True)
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
