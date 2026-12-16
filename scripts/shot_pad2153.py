"""PAD-2153 proof shot: a Spike 3 game mode's Shots (counts as) and Advanced (rewrite in C) sections.

    python scripts/shot_pad2153.py <repo> <out_dir> [--after]

Serves <repo> on an empty scratch project whose card is the library's Fallout LE 0.82
(PAD2153_CARD), opens the Modes tab, picks one of the game's own modes (PAD2153_MODE, its id;
31 = Radio Anything Goes) and, after (--after), adds the row "Pip-boy Right Ramp 2 counts as
Radroach Target 2", then snaps the tab with the mode's Shots and Advanced sections in view.
Before (main) the Modes tab finds no port for a Spike 3 card, so neither section offers
anything. Writes <before_|after_>counts_as.png.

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

CARD = os.environ.get("PAD2153_CARD") or (
    r"D:\Pinball\images\Stern\spike3\fallout_le-0_82_0_spike3.Release.64G.sdcard-secure.raw")
MODE = os.environ.get("PAD2153_MODE") or "31"
FROM = "Pip-boy Right Ramp 2"
TO = "Radroach Target 2"
LAUNCHER = """
import sys
sys.path.insert(0, %r)
from pinball_decryptor.webui import host
sys.argv = ["host"] + sys.argv[1:]
sys.exit(host.main())
"""


def _project(repo, scratch):
    dst = os.path.join(scratch, "fallout")
    os.makedirs(dst)
    sys.path.insert(0, repo)
    from pinball_decryptor.core.extract_source import write_extract_source
    write_extract_source(dst, CARD)
    return dst


def _serve(repo, scratch, project):
    launcher = os.path.join(scratch, "launch2153.py")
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
    after = "--after" in sys.argv
    os.makedirs(out_dir, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad2153-")
    project = _project(repo, scratch)
    proc, url = _serve(repo, scratch, project)
    api = lambda m, *a: webui_shot.api(url, m, *a)          # noqa: E731
    state = lambda: webui_shot.state(url)                    # noqa: E731
    out = os.path.join(out_dir, ("after_" if after else "before_") + "counts_as.png")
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
            api("ui.select_tab", "modes")
            deadline = time.time() + 300
            m = {}
            while time.time() < deadline:
                m = state().get("modes") or {}
                if m.get("game_rows"):
                    break
                if int(time.time() - deadline) % 20 == 0:
                    print("waiting:", json.dumps({k: str(m.get(k))[:160] for k in
                                                  ("title", "note", "no_port")}), flush=True)
                time.sleep(2)
            time.sleep(3)
            m = state().get("modes") or {}
            games = m.get("game_rows") or []
            print("game modes:", len(games), [g.get("name") for g in games][:12], flush=True)
            print("stock msg:", ((m.get("stock") or {}).get("msg") or "")[:200], flush=True)
            if games:
                fold = page.get_by_text("The game's own", exact=False).first
                if fold.count():
                    fold.click()
                api("modes.select", MODE, "game")
                time.sleep(2)
                ms = state().get("modes", {})
                st = ms.get("stock") or {}
                print("stock:", st.get("on"), len(st.get("rows") or []), (st.get("msg") or "")[:300], flush=True)
                rm, rw = ms.get("remap") or {}, ms.get("rewrite") or {}
                print("remap:", rm.get("on"), (rm.get("msg") or "")[:200], len(rm.get("shots") or []), flush=True)
                print("rewrite:", rw.get("on"), (rw.get("msg") or "")[:200], len(rw.get("rows") or []), flush=True)
                if after and rm.get("on"):
                    print("add:", api("modes.remap_add", int(MODE), FROM, TO, False), flush=True)
                    time.sleep(2)
                    rm = state().get("modes", {}).get("remap") or {}
                    print("rows:", json.dumps(rm.get("rows"))[:400], flush=True)
                page.evaluate("[...document.querySelectorAll('*')].find(e => e.children.length < 3 && "
                              "e.textContent.trim() === 'Shots')?.scrollIntoView({block: 'start'})")
                time.sleep(1)
            for g in (state().get("modes") or {}).get("game_rows") or []:
                if g.get("slug") == MODE:
                    print("list row:", json.dumps({k: g.get(k) for k in ("name", "chip", "chip_tip", "bare")}))
            page.mouse.move(5, 940)
            time.sleep(1)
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
