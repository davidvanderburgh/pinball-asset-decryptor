"""PAD-2286 proof shots: Split vocals and music, in the Audio tab's right-click menu.

    python scripts/shot_pad2286.py <repo to run> <out dir> <a sung song.wav> --prefix before|after

Serves <repo> on scratch settings with a scratch project whose first sound has the song as its
replacement.  Before: the right-click menu.  After: the menu, then a real first use with an empty
download folder (it downloads the splitter), the finished parts, the instrumental in use, and
<out>/after_split-motion.gif: a second split from the click to the result, at real speed.
"""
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
from shot_pad1916 import SONGS, tone  # noqa: E402

W, H = 1400, 900
LAUNCHER = "import sys\nsys.path.insert(0, %r)\nfrom pinball_decryptor.webui import host\n" \
           "sys.argv = ['host'] + sys.argv[1:]\nsys.exit(host.main())\n"


def main():
    repo, out, song = (os.path.abspath(a) for a in sys.argv[1:4])
    prefix = sys.argv[sys.argv.index("--prefix") + 1] if "--prefix" in sys.argv else "after"
    os.makedirs(out, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad2286-")
    sys.path.insert(0, repo)
    from pinball_decryptor.core import checksums
    project = os.path.join(scratch, "proj")
    for k, rel in enumerate(SONGS):
        tone(os.path.join(project, rel), 6, -10, 196 + 30 * k)
    checksums.generate_checksums(project)
    mine = [os.path.join(scratch, "mine", n) for n in ("My song.wav", "My other song.wav")]
    os.makedirs(os.path.dirname(mine[0]))
    for f in mine:
        shutil.copyfile(song, f)
    with open(os.path.join(project, ".staged_changes.json"), "w", encoding="utf-8") as f:
        json.dump({"audio": dict(zip(SONGS, mine))}, f)
    launcher = os.path.join(scratch, "launch.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % repo)
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern",
                   "manufacturers": {"stern": {"extract_output": project, "write_assets": project}}}, f)
    proc, url = webui_shot.start_server(
        settings, scratch, app_cmd=[sys.executable, launcher],
        extra_env={"PYTHONPATH": site.getusersitepackages(), "PAD_UI_NO_RIG": "1",
                   "PAD_PAYLOAD_DIR": os.path.join(scratch, "cache"), "PAD_NO_TOOL_DOWNLOAD": ""})
    api = lambda m, *a: webui_shot.api(url, m, *a)                  # noqa: E731
    from playwright.sync_api import sync_playwright
    try:
        with sync_playwright() as p:
            page = p.chromium.launch(channel="msedge").new_page(viewport={"width": W, "height": H})
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0');"
                                 " localStorage.setItem('pad.colorbar.open', '0'); } catch (e) {}"
                                 " window.__players = []; const A = window.Audio;"
                                 " window.Audio = function (...a) { const x = new A(...a); window.__players.push(x); return x; };")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            api("ui.pick_manufacturer", "stern")
            time.sleep(1)
            api("ui.set_era", "spike2")
            time.sleep(1)
            api("ui.select_tab", "audio")
            page.wait_for_selector("text=idx0003.wav", timeout=30000)
            time.sleep(2)

            def shot(name):
                page.screenshot(path=os.path.join(out, "%s_%s.png" % (prefix, name)))

            def menu(rel):
                page.locator(".aud-tbl").get_by_text(os.path.basename(rel)).first.click(button="right")
                page.wait_for_selector("text=Play replacement")
                time.sleep(0.6)
            menu(SONGS[0])
            shot("audio-menu")
            if prefix == "after":
                page.get_by_text("Split vocals and music…").click()
                go = page.get_by_role("button", name="and split")
                go.wait_for()
                time.sleep(0.5)
                shot("split-first-use")
                t = time.time()
                go.click()
                page.wait_for_selector("text=/Downloading the song splitter: [1-9]/", timeout=60000)
                shot("split-downloading")
                page.wait_for_function("/^[3-9][0-9]%$/.test((document.querySelector('.aud-split-pct')||{}).textContent)"
                                       " && /Splitting/.test(document.body.innerText)", timeout=600000)
                shot("split-working")
                use = page.get_by_role("button", name="Use as replacement")
                use.first.wait_for(timeout=600000)
                print("first use, download and split: %.1f s" % (time.time() - t))
                use.nth(1).click()
                page.wait_for_selector("text=In use")
                time.sleep(0.8)
                shot("split-done")
                part = page.locator(".aud-split-part button").first
                part.click()
                time.sleep(1.5)
                t1 = page.evaluate("window.__players.map(a => a.paused ? -1 : a.currentTime)")
                time.sleep(1)
                t2 = page.evaluate("window.__players.map(a => a.paused ? -1 : a.currentTime)")
                print("Play is playing:", any(b > a >= 0 for a, b in zip(t1, t2)), t1, t2)
                part.click()
                page.keyboard.press("Escape")
                time.sleep(0.5)
                shot("split-in-list")
                # the motion: a second song, from the menu to the result
                page.goto(url + ("&" if "?" in url else "?") + "motion=1")    # a driven page stands still otherwise
                page.wait_for_function("window.__padReady === true", timeout=60000)
                page.wait_for_selector("text=idx0003.wav", timeout=30000)
                time.sleep(2)
                menu(SONGS[1])
                frames, t0 = [], time.time()

                def grab():
                    frames.append((time.time() - t0, page.screenshot(
                        clip={"x": 300, "y": 180, "width": 800, "height": 540})))
                grab()
                page.get_by_text("Split vocals and music…").click()
                go = page.get_by_role("button", name="Split the song")
                go.wait_for()
                for _ in range(8):
                    grab()
                go.click()
                while not use.count() and time.time() - t0 < 120:
                    grab()
                end = time.time() + 1
                while time.time() < end:
                    grab()
                use.nth(1).click()
                end = time.time() + 2
                while time.time() < end:
                    grab()
                from PIL import Image
                ims = [Image.open(io.BytesIO(b)).convert("RGB").quantize(200, dither=0) for _t, b in frames]
                times = [f[0] for f in frames] + [frames[-1][0] + 1.5]
                ims[0].save(os.path.join(out, "after_split-motion.gif"), save_all=True, append_images=ims[1:],
                            duration=[max(20, int(1000 * (b - a))) for a, b in zip(times, times[1:])], loop=0)
                print("gif: %d frames, %.1f s" % (len(ims), times[-1]))
                with open(os.path.join(project, ".staged_changes.json"), encoding="utf-8") as f:
                    print(json.dumps(json.load(f)["audio"], indent=1))
            print("page errors:", errors)
            print("project:", project)
    finally:
        proc.terminate()


if __name__ == "__main__":
    main()
