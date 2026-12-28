"""PAD-2632 proof shots: the agent panel.
    python scripts/shot_pad2632.py <repo> <out_dir> before
    python scripts/shot_pad2632.py <repo> <out_dir> after        (a real, signed-in Claude Code answers)
Serves <repo> on a scratch project of a few sounds borrowed from PAD2632_SOURCE (copied, never written).
Needs Playwright (the user site-packages one), the installed Edge, and ffmpeg for the GIF.
"""
import json
import os
import shutil
import site
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402

SOURCE = os.environ.get("PAD2632_SOURCE") or r"C:\Users\david\OneDrive\Desktop\HEISEI v1.99D + daveyvandy modes"
WORK = r"C:\tmp\PAD-2632"
LAUNCHER = """
import sys
sys.path.insert(0, %r)
from pinball_decryptor.webui import host
sys.argv = ["host"] + sys.argv[1:]
sys.exit(host.main())
"""


def make_project(scratch, count=40):
    dst = os.path.join(scratch, "Godzilla")
    os.makedirs(os.path.join(dst, "audio"))
    n = 0
    for name in sorted(os.listdir(os.path.join(SOURCE, "audio"))):
        src = os.path.join(SOURCE, "audio", name)
        if " - " in name and os.path.getsize(src) < 400000 and n < count:
            shutil.copy2(src, os.path.join(dst, "audio", name))
            n += 1
    names = set(os.listdir(os.path.join(dst, "audio")))
    with open(os.path.join(SOURCE, ".checksums.md5"), encoding="utf-8") as f, \
            open(os.path.join(dst, ".checksums.md5"), "w", encoding="utf-8", newline="\n") as out:
        out.writelines(ln for ln in f if any(ln.rstrip().endswith(x) for x in names))
    return dst


def serve(repo, scratch, project, **more):
    launcher = os.path.join(scratch, "launch.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % repo)
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump(dict({"disclaimer_accepted": True, "last_manufacturer": "stern", "theme": "dark", "manufacturers": {
            "stern": {"extract_output": project, "write_assets": project}}}, **more), f)
    return webui_shot.start_server(settings, scratch, app_cmd=[sys.executable, launcher],
                                   extra_env={"PYTHONPATH": site.getusersitepackages()})


def open_page(p, url, size=(1500, 900)):
    browser = p.chromium.launch(channel="msedge", args=["--mute-audio"])
    page = browser.new_context(viewport={"width": size[0], "height": size[1]}).new_page()
    page.errors = []
    page.on("pageerror", lambda e: page.errors.append(str(e)))
    page.add_init_script("try { localStorage.setItem('pad.log.open', '0'); localStorage.setItem('pad.hint.mymachines', '1'); }"
                         " catch (e) {}")
    page.goto(url)
    page.wait_for_function("window.__padReady === true", timeout=60000)
    webui_shot.api(url, "ui.pick_manufacturer", "stern")
    time.sleep(2)
    webui_shot.api(url, "ui.select_tab", "audio")
    time.sleep(4)
    got = page.get_by_role("button", name="Got it")
    if got.count():
        got.first.click()
    return browser, page


def open_menu(page):
    page.get_by_role("button", name="Settings", exact=True).click()
    time.sleep(.5)
    page.get_by_text("AI agents", exact=True).first.hover()
    time.sleep(.7)


def main():
    repo, out, what = sys.argv[1:4]
    scratch = tempfile.mkdtemp(prefix="shot-", dir=WORK)
    project = make_project(scratch)
    proc, url = serve(repo, scratch, project)
    from playwright.sync_api import sync_playwright
    try:
        with sync_playwright() as p:
            browser, page = open_page(p, url)
            page.screenshot(path=os.path.join(out, what + "_agent-panel.png"))
            open_menu(page)
            page.screenshot(path=os.path.join(out, what + "_agent-menu.png"))
            print("page errors:", page.errors, flush=True)
            browser.close()
    finally:
        proc.terminate()
        try:
            proc.wait(10)
        except subprocess.TimeoutExpired:
            proc.kill()
        shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    main()
