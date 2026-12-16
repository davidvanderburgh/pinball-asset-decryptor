"""PAD-2150 proof shot: the Expression lights tab lists a Spike 3 game's own light shows.
    python scripts/shot_pad2150.py <repo> <out_dir> [--after]
Serves <repo> on a scratch copy of an AC/DC Remastered 0.87 extract (PAD2150_PROJECT, its
video/ hard-linked, never written) whose card is the library's (PAD2150_CARD), opens the
Expression lights tab and waits for the game's own shows to be read. Before (main) the tab
says a Spike 3 game keeps none the app can read; after (--after) it lists AC/DC's 21 song
shows and the first plays on the cabinet. Writes <before_|after_>lights.png.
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
import webui_shot  # noqa: E402

PROJECT = os.environ.get("PAD2150_PROJECT") or os.path.expanduser(r"~\OneDrive\Desktop\acdc")
CARD = os.environ.get("PAD2150_CARD") or (
    r"D:\Pinball\images\Stern\spike3\ac_dc_remastered-0_87_0_spike3.Release.64G.sdcard-secure.raw")
LAUNCHER = """
import sys
sys.path.insert(0, %r)
from pinball_decryptor.webui import host
sys.argv = ["host"] + sys.argv[1:]
sys.exit(host.main())
"""


def _project(repo, scratch):
    """The extract's video/ hard-linked into a scratch project (no copy of 3 GB, and the app
    never writes into the real one), its card the library's."""
    dst = os.path.join(scratch, "acdc")
    for sub in ("video", "audio"):                       # the songs' names come from audio/
        os.makedirs(os.path.join(dst, sub))
        src = os.path.join(PROJECT, sub)
        for name in os.listdir(src):
            if not os.path.isfile(os.path.join(src, name)):
                continue
            try:
                os.link(os.path.join(src, name), os.path.join(dst, sub, name))
            except OSError:
                shutil.copy2(os.path.join(src, name), os.path.join(dst, sub, name))
    for name in (".checksums.md5", ".probecache.json", "music_titles.csv", "sound_requests.tsv"):
        if os.path.isfile(os.path.join(PROJECT, name)):
            shutil.copy2(os.path.join(PROJECT, name), os.path.join(dst, name))
    sys.path.insert(0, repo)
    from pinball_decryptor.core.extract_source import write_extract_source
    write_extract_source(dst, CARD)
    return dst


def _serve(repo, scratch, project):
    launcher = os.path.join(scratch, "launch2150.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % repo)
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern",
                   "manufacturers": {"stern": {"extract_input": CARD, "extract_output": project,
                                                 "write_assets": project}}}, f)
    import site
    return webui_shot.start_server(settings, scratch, app_cmd=[sys.executable, launcher],
                                   extra_env={"PYTHONPATH": site.getusersitepackages()})


def main():
    repo, out_dir = sys.argv[1:3]
    after = "--after" in sys.argv
    os.makedirs(out_dir, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad2150-")
    project = _project(repo, scratch)
    proc, url = _serve(repo, scratch, project)
    api = lambda m, *a: webui_shot.api(url, m, *a)          # noqa: E731
    state = lambda: webui_shot.state(url)                    # noqa: E731
    out = os.path.join(out_dir, ("after_" if after else "before_") + "lights.png")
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
            api("ui.select_tab", "lights")
            deadline = time.time() + 300
            while time.time() < deadline:
                x = state().get("lights") or {}
                if not x.get("reading") and (x.get("stock") or x.get("stock_why") or x.get("why")):
                    break
                time.sleep(1)
            time.sleep(3)
            x = state().get("lights") or {}
            print("why:", x.get("why"), "| stock_why:", x.get("stock_why"), "| stock:", len(x.get("stock") or []),
                  "| lights:", len(x.get("lights") or []), flush=True)
            got_it = page.get_by_role("button", name="Got it")
            if got_it.count():
                got_it.first.click()
            if x.get("stock"):
                for s in (x.get("stock") or [])[:3]:
                    print("stock:", json.dumps(s)[:200], flush=True)
                page.locator(".xl-stock .xl-li-game").first.click()
                time.sleep(3)
                page.get_by_role("button", name="Play", exact=True).first.click()
                time.sleep(25)                               # into the song, the cabinet lit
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
