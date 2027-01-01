"""PAD-2809 proof shots: Stern Whitestar's tab row and its Emulate tab.

    python scripts/shot_pad2809.py <repo> <out_dir> <before|after> <project> [<rom>]

Serves <repo> with Stern Whitestar picked and *project* open, and photographs the window: the
Emulate tab where Whitestar has one.  With *rom* the real game is started from the tab, played
(coin, Start, launch, flippers) and photographed, and the live display is saved as a GIF.

The game runs muted: the scratch folder has its own sound setting, with Mute on.
Needs Playwright (the user site-packages one) and the installed Edge.
"""
import base64
import io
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

LAUNCHER = """
import sys
sys.path.insert(0, %r)
from pinball_decryptor.webui import host
sys.argv = ["host"] + sys.argv[1:]
sys.exit(host.main())
"""


def main():
    repo, out, when, project = sys.argv[1:5]
    rom = sys.argv[5] if len(sys.argv) > 5 else ""
    os.makedirs(out, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad2809-")
    launcher = os.path.join(scratch, "launch.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % repo)
    ctl = os.path.join(scratch, "audio_ctl.json")
    with open(ctl, "w", encoding="utf-8") as f:
        json.dump({"gain": 1.0, "muted": True}, f)
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern",
                   "manufacturers": {"stern": {"extract_output": project, "write_assets": project}}}, f)
    env = {"PYTHONPATH": site.getusersitepackages(), "PAD_SAM_AUDIO_CTL": ctl,
           "PAD_SAM_PLAY_DIR": os.path.join(scratch, "play")}
    if rom:
        env["PAD_UI_NO_RIG"] = "0"
    proc, url = webui_shot.start_server(settings, scratch, app_cmd=[sys.executable, launcher], extra_env=env)[:2]
    from playwright.sync_api import sync_playwright

    def api(m, *a):
        return webui_shot.api(url, m, *a)

    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1500, "height": 950})
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0'); } catch (e) {}")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            api("ui.pick_manufacturer", "stern")
            time.sleep(2)
            api("ui.set_era", "whitestar")
            time.sleep(3)
            tip = page.locator("button.sx-hint-x")
            if tip.count():
                tip.first.click()
            print("the sidebar:", page.locator("nav, .sidebar, aside").first.inner_text()
                  .replace("\n", " | ")[:500])

            def shot(name):
                path = os.path.join(out, "%s_%s.png" % (when, name))
                page.mouse.move(2, 2)
                page.screenshot(path=path)
                print("shot", path)
            if "Emulate" in page.locator("nav, .sidebar, aside").first.inner_text():
                api("ui.select_tab", "emulate_sam")       # before: Whitestar has no such tab
            time.sleep(2)
            shot("emulate_whitestar")
            if rom:
                play(page, api, shot, rom, out)
            print("page errors:", errors)
            browser.close()
    finally:
        proc.terminate()
        try:
            proc.wait(10)
        except Exception:                                   # noqa: BLE001
            proc.kill()
        shutil.rmtree(scratch, ignore_errors=True)


def play(page, api, shot, rom, out):
    from PIL import Image
    box = page.locator("input[placeholder*='code file'], input[placeholder*='ROM zip']").first
    box.fill(rom)
    box.press("Tab")
    time.sleep(1)
    page.get_by_role("button", name="Start game").click()
    page.wait_for_selector(".sam-screen img", timeout=30000)
    time.sleep(10)
    screen = page.locator(".sam-play").first
    screen.focus()

    def key(k, hold=200):
        page.keyboard.down(k)
        time.sleep(hold / 1000.0)
        page.keyboard.up(k)
        time.sleep(0.5)
    frames, t0 = [], time.monotonic()

    def record(seconds):
        end, last = time.monotonic() + seconds, None
        while time.monotonic() < end:
            src = page.evaluate("(document.querySelector('.sam-screen img') || {}).src || ''")
            if src and src != last:
                frames.append((time.monotonic() - t0, src))
                last = src
            time.sleep(0.03)
    for _ in range(4):                      # some games want four coins for a credit
        key("5")
    key("1")
    record(9)                               # a few games kick the ball after 5 s
    key("f")
    record(3)
    for row in page.locator("button.sam-sw").all()[14:26:2]:        # what the ball would hit
        row.dispatch_event("pointerdown", {"button": 0, "pointerId": 1})
        record(0.15)
        row.dispatch_event("pointerup", {"button": 0, "pointerId": 1})
        record(1.2)
    record(3)
    screen.focus()
    page.keyboard.down("ArrowLeft")
    time.sleep(0.5)
    shot("emulate_whitestar-running")
    page.keyboard.up("ArrowLeft")
    ims = [(t, Image.open(io.BytesIO(base64.b64decode(s.split(",", 1)[1]))).convert("RGB")) for t, s in frames]
    durations = [max(20, int((b[0] - a[0]) * 1000)) for a, b in zip(ims, ims[1:])] + [100]
    big = [im.resize((im.width * 5, im.height * 5), 0) for _t, im in ims]
    gif = os.path.join(out, "after_emulate_whitestar-motion.gif")
    big[0].save(gif, save_all=True, append_images=big[1:], duration=durations, loop=0)
    print("gif", len(big), "frames", os.path.getsize(gif), "bytes", round(sum(durations) / 1000, 1), "s")
    page.get_by_role("button", name="Stop game").click()
    time.sleep(3)
    print("stopped:", page.locator(".sam-screen img").count() == 0)


if __name__ == "__main__":
    main()
