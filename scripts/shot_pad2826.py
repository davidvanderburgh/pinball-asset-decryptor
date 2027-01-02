"""PAD-2826 proof shots: a Spike 3 game's own modes say what starts them.

    python scripts/shot_pad2826.py <repo> <out_dir> [--after]

Serves <repo> on an empty scratch project whose card is the library's Pokemon LE 0.88
(PAD2826_CARD), opens the Modes tab and snaps the page of each mode in PAD2826_MODES
("battle=41,squirtle=21,team_rocket=47"). Writes <before_|after_><name>.png.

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

CARD = os.environ.get("PAD2826_CARD") or (
    r"D:\Pinball\images\Stern\spike3\pokemon_le-0_88_0_spike3.Release.64G.sdcard-secure.raw")
MODES = [x.split("=") for x in (os.environ.get("PAD2826_MODES") or "battle=41,squirtle=21,team_rocket=47").split(",")]
LAUNCHER = """
import sys
sys.path.insert(0, %r)
from pinball_decryptor.webui import host
sys.argv = ["host"] + sys.argv[1:]
sys.exit(host.main())
"""


def _project(repo, scratch):
    dst = os.path.join(scratch, "card")
    os.makedirs(dst)
    sys.path.insert(0, repo)
    from pinball_decryptor.core.extract_source import write_extract_source
    write_extract_source(dst, CARD)
    return dst


def _serve(repo, scratch, project):
    launcher = os.path.join(scratch, "launch2826.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % repo)
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern",
                   "manufacturers": {"stern": {"extract_input": CARD, "extract_output": project,
                                                 "write_assets": project}}}, f)
    import site
    return webui_shot.start_server(settings, scratch, app_cmd=[sys.executable, launcher],
                                   extra_env={"PYTHONPATH": site.getusersitepackages(),
                                              # a fresh read: no table this machine made before
                                              "PAD_TITLE_CACHE": os.path.join(scratch, "titles")})


def main():
    repo, out_dir = sys.argv[1:3]
    tag = "after_" if "--after" in sys.argv else "before_"
    os.makedirs(out_dir, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad2826-")
    proc, url = _serve(repo, scratch, _project(repo, scratch))
    api = lambda m, *a: webui_shot.api(url, m, *a)          # noqa: E731
    from playwright.sync_api import sync_playwright
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1700, "height": 950})
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0'); } catch (e) {}")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            api("ui.pick_manufacturer", "stern")
            time.sleep(1)
            api("ui.select_tab", "modes")
            deadline = time.time() + 420
            m = {}
            while time.time() < deadline and not m.get("game_rows"):
                time.sleep(2)
                m = webui_shot.state(url).get("modes") or {}
            print("game modes:", len(m.get("game_rows") or []), flush=True)
            fold = page.get_by_text("The game's own", exact=False).first
            if fold.count():
                fold.click()
            for name, mid in MODES:
                api("modes.select", mid, "game")
                how = {}
                end = time.time() + 240
                while time.time() < end:
                    how = ((webui_shot.state(url).get("modes") or {}).get("game_mode") or {}).get("how") or {}
                    if how.get("starts") or how.get("clips") or how.get("sounds"):
                        break
                    time.sleep(2)
                end = time.time() + 120
                while time.time() < end and "Reading" in (how.get("unread") or ""):
                    time.sleep(2)
                    how = ((webui_shot.state(url).get("modes") or {}).get("game_mode") or {}).get("how") or {}
                got_it = page.get_by_text("Got it", exact=True)
                if got_it.count():
                    got_it.first.click()
                page.mouse.move(1690, 940)                       # no tooltip over the page
                time.sleep(1.5)
                gm = (webui_shot.state(url).get("modes") or {}).get("game_mode") or {}
                print(name, json.dumps({"about": gm.get("about"), "starts": how.get("starts"),
                                        "rows": [(r.get("key"), r.get("stock")) for r in gm.get("rows") or []]}),
                      flush=True)
                page.screenshot(path=os.path.join(out_dir, tag + name + ".png"))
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
