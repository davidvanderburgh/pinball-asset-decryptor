"""PAD-2625 proof shots: Write with AI on the Expression lights tab.
    python scripts/shot_pad2625.py <repo> <out_dir> [--after <answer.txt>]
Serves <repo> on a scratch project of a Led Zeppelin LE 1.22 extract (PAD2625_PROJECT, its audio/ hard-linked, never
written) whose card is read in place (PAD2625_CARD), with one show for Ramble On. Before: the page. After: the page,
the dialog with a request, and the show an AI's <answer.txt> made, also moving (frames for the GIF).
Needs Playwright (the user site-packages one), the installed Edge, and ffmpeg for the GIF.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402

PROJECT = os.environ.get("PAD2625_PROJECT") or r"C:\tmp\PAD-2625\lz"
CARD = os.environ.get("PAD2625_CARD") or (r"E:\D-drive backup 2026-12-23\Pinball\images\Stern\spike2"
                                          r"\led_zeppelin_le-1_22_0.Release.8G.sdcard.raw")
WISH = ("At the chorus please use red and pink lights and rotate the speaker lights in a circular pattern. "
        "The choruses are at 1:12 to 1:26, 2:06 to 2:35 and 3:25 to 3:56.")
LAUNCHER = """
import sys
sys.path.insert(0, %r)
from pinball_decryptor.webui import host
sys.argv = ["host"] + sys.argv[1:]
sys.exit(host.main())
"""


def _project(repo, scratch):
    dst = os.path.join(scratch, "Led Zeppelin")
    os.makedirs(os.path.join(dst, "audio"))
    for name in os.listdir(os.path.join(PROJECT, "audio")):
        os.link(os.path.join(PROJECT, "audio", name), os.path.join(dst, "audio", name))
    for name in os.listdir(PROJECT):
        if os.path.isfile(os.path.join(PROJECT, name)):
            shutil.copy2(os.path.join(PROJECT, name), os.path.join(dst, name))
    sys.path.insert(0, repo)
    from pinball_decryptor.core.extract_source import write_extract_source
    from pinball_decryptor.core import staged_changes
    from pinball_decryptor.plugins.stern import cab_shows as CS
    write_extract_source(dst, CARD)
    show = dict(CS.preset("rock"), name="Ramble On", slot=415)
    staged_changes.save(dst, {CS.STAGED_KEY: {"shows": [CS.norm_show(show)]}})
    return dst


def main():
    repo, out_dir = sys.argv[1:3]
    answer = open(sys.argv[sys.argv.index("--after") + 1], encoding="utf-8").read() if "--after" in sys.argv else ""
    scratch = tempfile.mkdtemp(prefix="pad2625-", dir=os.path.dirname(PROJECT))
    project = _project(repo, scratch)
    launcher = os.path.join(scratch, "launch.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % repo)
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern", "manufacturers": {"stern": {
            "extract_input": CARD, "extract_output": project, "write_assets": project}}}, f)
    import site
    proc, url = webui_shot.start_server(settings, scratch, app_cmd=[sys.executable, launcher],
                                        extra_env={"PYTHONPATH": site.getusersitepackages()})
    api = lambda m, *a: webui_shot.api(url, m, *a)          # noqa: E731
    lights = lambda: webui_shot.state(url).get("lights") or {}  # noqa: E731
    shot = lambda n: os.path.join(out_dir, n)               # noqa: E731
    from playwright.sync_api import sync_playwright
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge", args=["--mute-audio", "--autoplay-policy=no-user-gesture-required"])
            ctx = browser.new_context(viewport={"width": 1600, "height": 950},
                                      permissions=["clipboard-read", "clipboard-write"])
            page = ctx.new_page()
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0'); } catch (e) {}")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            api("ui.pick_manufacturer", "stern")
            time.sleep(1)
            api("ui.select_tab", "lights")
            deadline = time.time() + 180
            while time.time() < deadline:
                x = lights()
                if not x.get("reading") and x.get("lights") and x.get("songs") and x.get("peaks"):
                    break
                time.sleep(1)
            time.sleep(2)
            got_it = page.get_by_role("button", name="Got it")
            if got_it.count():
                got_it.first.click()
            print("lights", len(x.get("lights") or []), "songs", len(x.get("songs") or []), "why", x.get("why"), flush=True)
            page.screenshot(path=shot("after_lights.png" if answer else "before_lights.png"))
            if answer:
                page.get_by_role("button", name="Write with AI").click()
                page.wait_for_selector(".xl-ai-ready", timeout=60000)
                page.locator("#xl-ai-wish").fill(WISH)
                page.get_by_role("button", name="Copy for the AI").click()
                page.wait_for_selector("text=Copied", timeout=20000)
                text = page.evaluate("navigator.clipboard.readText()")
                with open(shot("lights-ai-copied.txt"), "w", encoding="utf-8") as f:
                    f.write(text)
                page.locator("#xl-ai-answer").fill('```json\n{"speakers": [{"at": "0:00", "pattern": "spin", "color": "pink"}]}\n```')
                page.get_by_role("button", name="Replace this show").click()
                page.wait_for_selector(".xl-ai-probs", timeout=20000)
                page.screenshot(path=shot("after_lights-ai-refused.png"))
                page.locator("#xl-ai-answer").fill(answer)
                time.sleep(.5)
                page.screenshot(path=shot("after_lights-ai.png"))
                page.get_by_role("button", name="Replace this show").click()
                page.wait_for_selector(".xl-ai", state="detached", timeout=20000)
                time.sleep(1)
                scrub = page.locator(".xl-scrub")
                scrub.evaluate("(e) => { e.value = 73500; e.dispatchEvent(new Event('input', { bubbles: true })); }")
                time.sleep(.5)
                page.screenshot(path=shot("after_lights-made.png"))
                scrub.evaluate("(e) => { e.value = 69000; e.dispatchEvent(new Event('input', { bubbles: true })); }")
                page.get_by_role("button", name="Play", exact=True).first.click()
                box = page.locator(".xl-stage").bounding_box()
                frames = os.path.join(scratch, "frames")
                os.makedirs(frames)
                t0, n, times = time.time(), 0, []
                while time.time() - t0 < 9:
                    times.append(time.time() - t0)
                    page.screenshot(path=os.path.join(frames, "%04d.png" % n), clip=box)
                    n += 1
                times.append(time.time() - t0)
                with open(os.path.join(frames, "list.txt"), "w") as f:
                    for i in range(n):
                        f.write("file '%04d.png'\nduration %.4f\n" % (i, times[i + 1] - times[i]))
                subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-i", os.path.join(frames, "list.txt"), "-vf",
                                "fps=15,scale=420:-2,split[a][b];[a]palettegen=max_colors=128[p];[b][p]paletteuse",
                                "-loop", "0", shot("after_lights-made-motion.gif")], check=True)
                print("gif from", n, "frames", flush=True)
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
