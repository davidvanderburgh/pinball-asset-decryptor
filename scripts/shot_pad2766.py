"""PAD-2766 proof shots: "Sharpen with AI" arriving on the Replace Images and Replace Video tabs.

    python scripts/shot_pad2766.py <repo to run> <out dir> <a film> [--prefix before|after] [--at 600] [--only images|video]
                                   [--reduced] [--light] [--narrow] [--play]
                                   [--start: only the page before the tick]

Serves <repo> on scratch settings with a scratch project: one picture and one clip cut from <film> as the game's own, and
small ones cut from it as the picks.  Ticks Sharpen with AI, so it runs the real tool on this PC's graphics card (a 320x180
picture and about 70 frames of 480x270).  Out: <prefix>_<screen>_working.png, <prefix>_<screen>.png and, after,
after_<screen>-motion.gif at real speed.  Nothing cut from a film belongs in the repo.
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
from shot_pad2286 import LAUNCHER  # noqa: E402
from shot_pad2721 import Film  # noqa: E402



class Reel(Film):
    """A Film saved with colors worked out from every frame: a film's shades come out in bands otherwise."""

    def save(self, path, width, skip=(0, 0)):
        """skip: a stretch (from, to) in seconds to leave out, for a long wait."""
        self.cdp.send("Page.stopScreencast")
        import base64
        folder = tempfile.mkdtemp(prefix="PAD-2766-gif-")
        t0, kept = self.frames[0][0], []
        for t, data in self.frames:
            if skip[0] <= t - t0 < skip[1]:
                continue
            t -= t0 + (skip[1] - skip[0] if t - t0 >= skip[1] else 0)
            if kept and t - kept[-1][0] < 0.045:
                kept[-1] = (kept[-1][0], data)
            else:
                kept.append((t, data))
        with open(os.path.join(folder, "list.txt"), "w", encoding="utf-8") as f:
            for i, (t, data) in enumerate(kept):
                with open(os.path.join(folder, "%05d.jpg" % i), "wb") as g:
                    g.write(base64.b64decode(data))
                f.write("file %05d.jpg\nduration %.3f\n" % (i, (kept[i + 1][0] - t) if i + 1 < len(kept) else 1.5))
            f.write("file %05d.jpg\n" % (len(kept) - 1))
        c = self.clip
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "concat", "-i", "list.txt", "-vf",
                        "fps=20,crop=%d:%d:%d:%d,scale=%d:-2:flags=lanczos,split[a][b];[a]palettegen=stats_mode=diff[p];"
                        "[b][p]paletteuse=dither=bayer:bayer_scale=4:diff_mode=rectangle" % (
                            c["width"], c["height"], c["x"], c["y"], width), os.path.abspath(path)], cwd=folder, check=True)
        shutil.rmtree(folder, ignore_errors=True)
        print("%s: %d frames, %.1f MB" % (os.path.basename(path), len(kept), os.path.getsize(path) / 1e6))


PIC, CLIP = "images/Backdrop_Final.jpg", "video/Attract_Loop.mp4"


def arg(name, other=""):
    return sys.argv[sys.argv.index(name) + 1] if name in sys.argv else other


def cut(film, at, out, size, seconds=None):
    w, h = size
    fit = "crop='min(iw,ih*16/9)':'min(ih,iw*9/16)',scale=%d:%d" % (w, h)
    tail = ["-t", str(seconds), "-c:v", "libx264", "-crf", "14", "-pix_fmt", "yuv420p", "-an"] if seconds else ["-frames:v", "1", "-q:v", "2"]
    os.makedirs(os.path.dirname(out), exist_ok=True)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", str(at), "-i", film, "-vf", fit] + tail + [out], check=True)


def main():
    repo, out, film = (os.path.abspath(a) for a in sys.argv[1:4])
    prefix, only, at = arg("--prefix", "after"), arg("--only"), float(arg("--at", "600"))
    flag = lambda n: "--" + n in sys.argv                                                       # noqa: E731
    os.makedirs(out, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="PAD-2766-")
    project, mine = os.path.join(scratch, "proj"), os.path.join(scratch, "mine")
    cut(film, at + 300, os.path.join(project, PIC), (1280, 720))
    cut(film, at + 300, os.path.join(project, CLIP), (1280, 720), 3)
    my_pic, my_clip = os.path.join(mine, "My still.jpg"), os.path.join(mine, "My scene.mp4")
    cut(film, at, my_pic, (320, 180))
    cut(film, at, my_clip, (480, 270), 3)
    sys.path.insert(0, repo)
    from pinball_decryptor.core import checksums
    checksums.generate_checksums(project)
    with open(os.path.join(project, ".staged_changes.json"), "w", encoding="utf-8") as f:
        json.dump({"image": {PIC: my_pic}, "video": {CLIP: my_clip}}, f)
    launcher, settings = os.path.join(scratch, "launch.py"), os.path.join(scratch, "settings.json")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % repo)
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern", "theme": "light" if flag("light") else "dark",
                   "manufacturers": {"stern": {"extract_output": project, "write_assets": project}}}, f)
    _proc, url = webui_shot.start_server(settings, scratch, app_cmd=[sys.executable, launcher], extra_env={
        "PYTHONPATH": site.getusersitepackages(), "PAD_UI_NO_RIG": "1", "PAD_TITLE_CACHE": os.path.join(scratch, "titles")})
    api = lambda m, *a: webui_shot.api(url, m, *a)                  # noqa: E731
    from playwright.sync_api import sync_playwright
    errors = []
    try:
        with sync_playwright() as p:
            size = {"width": 940 if flag("narrow") else 1500, "height": 1000}
            browser = p.chromium.launch(channel="msedge", args=["--mute-audio"])
            page = browser.new_page(viewport=size, reduced_motion="reduce" if flag("reduced") else "no-preference")
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0'); localStorage.setItem('pad.hint.mymachines', '1');"
                                 " localStorage.setItem('pad.colorbar.open', '0'); } catch (e) {}")
            page.goto(url + ("" if flag("reduced") else ("&" if "?" in url else "?") + "motion=1"))
            page.wait_for_function("window.__padReady === true", timeout=60000)
            api("ui.pick_manufacturer", "stern")
            time.sleep(1)
            api("ui.set_era", "spike2")
            time.sleep(1)
            for tab, rel, screen, box in (("images", PIC, "images-sweep", ".img-prev"), ("video", CLIP, "video-sweep", ".vid-preview")):
                if only and only != tab:
                    continue
                api("ui.select_tab", tab)
                time.sleep(1)
                api(tab + ".scan")
                row = page.locator(".tbl:visible, .vid-tbl:visible").get_by_text(os.path.basename(rel)).first
                row.wait_for(timeout=60000)
                row.click()
                if page.get_by_role("button", name="Got it").count():
                    page.get_by_role("button", name="Got it").first.click()
                page.wait_for_timeout(5000)
                sharp = page.locator(".sharp-row:visible")
                print(tab, "row:", sharp.inner_text().replace("\n", " | "))
                page.screenshot(path=os.path.join(out, "%s_%s_start.png" % (prefix, screen)))
                if flag("start"):
                    print(page.evaluate("JSON.stringify([...document.querySelectorAll('.vid-screen video')].map((v) => [v.readyState, v.poster.length, v.videoWidth, v.src.slice(-60)]))"))
                    continue
                clip = page.locator(box).bounding_box()
                # the page's own window on the preview: its foot is where the row of frames opens
                clip = {"x": clip["x"], "y": 400, "width": clip["width"], "height": size["height"] - 400 - 92}
                rec = Reel(page, clip) if prefix == "after" else None
                page.wait_for_timeout(700)
                t0 = time.time()
                sharp.locator("input").first.click()
                shot = False
                while time.time() - t0 < 300:
                    page.wait_for_timeout(40)
                    if not shot and sharp.locator(".sharp-prog").count() and (tab == "images" or page.locator(".sharp-got").count() > 4 or prefix == "before"):
                        shot = True
                        page.screenshot(path=os.path.join(out, "%s_%s_working.png" % (prefix, screen)))
                    if sharp.locator(".sharp-prog").count() == 0 and time.time() - t0 > 1:
                        break
                print(tab, "done in %.1f s:" % (time.time() - t0), sharp.inner_text().replace("\n", " | "))
                page.wait_for_timeout(4200)
                if flag("play") and tab == "video":
                    page.locator(".vid-pane").last.get_by_role("button", name="Play").click()
                    page.wait_for_timeout(1500)
                    print("places:", page.evaluate("[...document.querySelectorAll('.vid-pane:last-child video')].map((v) => [v.currentTime, v.paused, v.muted])"))
                    page.screenshot(path=os.path.join(out, "%s_%s_playing.png" % (prefix, screen)))
                    page.wait_for_timeout(2500)
                if rec:
                    rec.save(os.path.join(out, "after_%s-motion.gif" % screen), 900)
                page.mouse.move(5, 5)
                page.wait_for_timeout(400)
                page.screenshot(path=os.path.join(out, "%s_%s.png" % (prefix, screen)))
            browser.close()
    finally:
        webui_shot.stop_all()
        shutil.rmtree(scratch, ignore_errors=True)
    print("page errors:", errors or "none")


if __name__ == "__main__":
    main()
