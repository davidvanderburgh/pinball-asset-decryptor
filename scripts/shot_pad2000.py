"""PAD-2000 proof shot: the Video tab says which mode plays each clip of a Spike 3 card.

    python scripts/shot_pad2000.py <repo> <out_dir> [--after]

Serves <repo> on a scratch copy of an AC/DC Remastered 0.87 extract (PAD2000_PROJECT, its
video/ hard-linked, never written) whose card is the library's (PAD2000_CARD). Lists the clips
of one mode (PAD2000_MODE) and selects one (PAD2000_ROW), then snaps the Video tab. Before
(main) a Spike 3 card reads no modes; after (--after) the Played in column and the mode filter
are filled. Writes <before_|after_>video.png.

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

PROJECT = os.environ.get("PAD2000_PROJECT") or os.path.expanduser(r"~\OneDrive\Desktop\acdc")
CARD = os.environ.get("PAD2000_CARD") or (
    r"D:\Pinball\images\Stern\spike3\ac_dc_remastered-0_87_0_spike3.Release.64G.sdcard-secure.raw")
MODE = os.environ.get("PAD2000_MODE") or "THUNDERSTRUCK_MODE"
ROW = os.environ.get("PAD2000_ROW") or "video/Thunderstruck_Start.mp4"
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
    os.makedirs(os.path.join(dst, "video"))
    src = os.path.join(PROJECT, "video")
    for name in os.listdir(src):
        try:
            os.link(os.path.join(src, name), os.path.join(dst, "video", name))
        except OSError:
            shutil.copy2(os.path.join(src, name), os.path.join(dst, "video", name))
    for name in (".checksums.md5", ".probecache.json"):
        if os.path.isfile(os.path.join(PROJECT, name)):
            shutil.copy2(os.path.join(PROJECT, name), os.path.join(dst, name))
    sys.path.insert(0, repo)
    from pinball_decryptor.core.extract_source import write_extract_source
    write_extract_source(dst, CARD)
    return dst


def _serve(repo, scratch, project):
    launcher = os.path.join(scratch, "launch2000.py")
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
    scratch = tempfile.mkdtemp(prefix="pad2000-")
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
                if v.get("rows") and not v.get("scanning") and not (v.get("modes") or {}).get("busy"):
                    break
                time.sleep(1)
            time.sleep(3)
            v = state().get("video") or {}
            modes = v.get("modes") or {}
            print("modes:", json.dumps({k: modes.get(k) for k in ("ready", "note")}),
                  [m.get("label") for m in modes.get("list") or []], flush=True)
            if any(m.get("id") == MODE for m in modes.get("list") or []):
                api("video.set_mode_filter", MODE)
                time.sleep(2)
            api("video.select", ROW, False)
            time.sleep(3)
            v = state().get("video") or {}
            for r in (v.get("rows") or [])[:12]:
                print("row:", json.dumps({k: r.get(k) for k in ("rel", "modes", "rep")})[:300])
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
