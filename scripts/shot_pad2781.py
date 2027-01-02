"""PAD-2781 shots: the Images tab on one picture of a dot-matrix animation, and its "Use a clip" window.

    python scripts/shot_pad2781.py <repo to run> <out dir> --project <extract> --rel <picture> [--clip <video>]
        [--era spike1] [--name kiss] [--prefix before|after] [--speed-up] [--gif <file>] [--use]

Serves <repo> on scratch settings.  With --clip it opens the window on that clip and shoots it too; --gif records the
dots as they play; --use keeps the pictures, undoes them and redoes them, shooting the tab each time.
"""
import io
import json
import os
import site
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402

LAUNCHER = r'''
import sys
sys.path.insert(0, %r)
from pinball_decryptor.webui import compat, host
compat.filedialog.askopenfilename = lambda *a, **k: %r
sys.argv = ["host"] + sys.argv[1:]
sys.exit(host.main())
'''


def main():
    repo, out = (os.path.abspath(a) for a in sys.argv[1:3])
    arg = lambda k, d="": sys.argv[sys.argv.index(k) + 1] if k in sys.argv else d       # noqa: E731
    project, rel, era = os.path.abspath(arg("--project")), arg("--rel"), arg("--era", "spike1")
    clip, name, prefix = arg("--clip"), arg("--name", "kiss"), arg("--prefix", "after")
    scratch = tempfile.mkdtemp(prefix="PAD-2781-")
    launcher, settings = os.path.join(scratch, "launch.py"), os.path.join(scratch, "settings.json")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % (repo, os.path.abspath(clip) if clip else ""))
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern",
                   "manufacturers": {"stern": {"extract_output": project, "write_assets": project,
                                               "extract_input": "", "era": era}}}, f)
    proc, url = webui_shot.start_server(
        settings, scratch, app_cmd=[sys.executable, launcher],
        extra_env={"PYTHONPATH": site.getusersitepackages(), "PAD_UI_NO_RIG": "1", "PAD_UI_NO_PREREQS": "1",
                   "PAD_TITLE_CACHE": os.path.join(scratch, "titles")})
    api = lambda m, *a: webui_shot.api(url, m, *a)                  # noqa: E731
    images = lambda: webui_shot.state(url)["images"]                # noqa: E731
    from playwright.sync_api import sync_playwright
    try:
        with sync_playwright() as p:
            page = p.chromium.launch(channel="msedge").new_page(viewport={"width": 1440, "height": 960})
            page.set_default_timeout(20000)
            page.on("pageerror", lambda e: print("FAIL page error", e, flush=True))
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0');"
                                 " localStorage.setItem('pad.colorbar.open', '0');"
                                 " localStorage.setItem('pad.hint.mymachines', '1'); } catch (e) {}")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            api("ui.pick_manufacturer", "stern")
            api("ui.set_era", era)
            api("ui.select_tab", "images")

            def until(ok, what, limit=90):
                t = time.time()
                while not ok():
                    if time.time() - t > limit:
                        raise SystemExit("FAIL waiting for " + what)
                    time.sleep(0.2)

            def shoot(what):
                for _ in range(4):
                    got = page.get_by_role("button", name="Got it")
                    if got.count() and got.first.is_visible():
                        got.first.click()
                        time.sleep(0.3)
                page.mouse.move(2, 2)
                time.sleep(0.8)
                page.screenshot(path=os.path.join(out, "%s_%s.png" % (prefix, what)))
                print("shot", what, flush=True)

            def picked():
                api("images.select", rel)
                return (images().get("preview") or {}).get("rel") == rel
            until(picked, "the list")
            page.get_by_placeholder("Search").first.fill(os.path.splitext(os.path.basename(rel))[0][:-1])
            time.sleep(2)
            api("images.select", rel)
            row = page.get_by_text(os.path.basename(rel), exact=False).first
            if row.count():
                row.click()
            time.sleep(1.5)
            shoot("replace-images-" + name)
            if not clip:
                return
            page.get_by_role("button", name="Use a clip").click()

            def made():
                d = images().get("dot_clip") or {}
                if d.get("error"):
                    raise SystemExit("FAIL " + d["error"])
                return d.get("made") and not d.get("working")
            until(made, "the dots")
            time.sleep(2.5)
            until(made, "the dots")
            print(images()["dot_clip"]["made"], flush=True)
            shoot("use-a-clip-" + name)
            if "--speed-up" in sys.argv:
                page.get_by_role("radio", name="Speed it up").click()
                time.sleep(1)
                until(made, "the dots sped up")
                shoot("use-a-clip-speed-up-" + name)
            if "--stock" in sys.argv:
                page.get_by_role("radio", name="The game's own").click()
                time.sleep(2)
                shoot("use-a-clip-stock-" + name)
                page.get_by_role("radio", name="Your clip").click()
            if arg("--gif"):
                from PIL import Image
                time.sleep(1)
                # every picture once, at its own time: stepped with the slider so none is missed
                d = images()["dot_clip"]["made"]
                slider, shots = page.locator(".dc-step input[type=range]"), []
                for i in range(d["count"]):
                    slider.evaluate("(e, i) => { const s = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,"
                                    " 'value').set; s.call(e, i); e.dispatchEvent(new Event('input', {bubbles: true})); }", i)
                    page.wait_for_function("(t) => document.querySelector('.dc-num').textContent === t",
                                           arg=str(d["first"] + i))
                    page.wait_for_timeout(40)
                    shots.append(Image.open(io.BytesIO(page.locator(".dc-canvas").screenshot())).convert("P"))
                shots[0].save(arg("--gif"), save_all=True, append_images=shots[1:], loop=0,
                              duration=int(round(1000 / d["pace"] / 10)) * 10)
                print("gif", len(shots), flush=True)
            if "--use" in sys.argv:
                n = lambda: sum(1 for v in (json.load(open(os.path.join(project, ".staged_changes.json"),        # noqa: E731
                                                           encoding="utf-8")).get("image") or {}).values() if v)
                page.get_by_role("button", name="Use these pictures").click()
                until(lambda: not images().get("dot_clip"), "the window to close")
                time.sleep(2)
                print("replaced", n(), flush=True)
                shoot("replace-images-used-" + name)
                page.keyboard.press("Control+z")
                time.sleep(2)
                print("after one undo", n(), flush=True)
                page.keyboard.press("Control+y")
                time.sleep(2)
                print("after redo", n(), flush=True)
    finally:
        proc.terminate()


if __name__ == "__main__":
    main()
