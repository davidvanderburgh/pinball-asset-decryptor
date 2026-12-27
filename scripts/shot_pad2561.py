"""PAD-2561 proof shots: a picture forms while Make a picture paints it.

    python scripts/shot_pad2561.py <repo to run> <out dir> --prefix before|after --payloads DIR [--slot round] [--still]

Paints for real, on scratch settings and shot_pad2463's scratch project.  <out>/<prefix>_make-window-working.png is the window
while the second picture is painted; "after" also films it into <out>/after_make-window-working-motion.gif.  --slot round
takes the see-through slot and films only.  --still
is the page of a computer set to reduce motion.  --payloads is a download folder that already holds the models.
"""
import json
import os
import site
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import shot_pad2463 as first  # noqa: E402
import webui_shot  # noqa: E402

# What the page did, frame by frame: the least covered moment tells whether a place ever went empty between two steps
WATCH = """() => { window.__seen = []; const look = () => {
  document.querySelectorAll('.mkpic-cell').forEach((c, i) => { const im = [...c.querySelectorAll('img')];
    let open = 1; im.forEach((x) => { open *= 1 - (x.complete && x.naturalWidth ? Number(getComputedStyle(x).opacity) : 0); });
    if (im.length) window.__seen.push([i, im.length, 1 - open]); });
  requestAnimationFrame(look); }; look(); }"""


def main():
    repo, out = (os.path.abspath(a) for a in sys.argv[1:3])

    def opt(name, default=""):
        return sys.argv[sys.argv.index(name) + 1] if name in sys.argv else default
    prefix, slot = opt("--prefix", "after"), opt("--slot", "wide")
    name, words = (first.ROUND, first.ROUND_WORDS) if slot == "round" else (first.WIDE, first.WORDS)
    os.makedirs(out, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="PAD-2561-")
    sys.path.insert(0, repo)
    from pinball_decryptor.core import checksums
    project = os.path.join(scratch, "proj")
    first.draw(project)
    checksums.generate_checksums(project)
    launcher, settings = os.path.join(scratch, "launch.py"), os.path.join(scratch, "settings.json")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(first.LAUNCHER % repo)
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern",
                   "manufacturers": {"stern": {"extract_output": project, "write_assets": project}}}, f)
    proc, url = webui_shot.start_server(
        settings, scratch, app_cmd=[sys.executable, launcher],
        extra_env={"PYTHONPATH": site.getusersitepackages(), "PAD_UI_NO_RIG": "1", "PAD_UI_NO_PREREQS": "1",
                   "PAD_TITLE_CACHE": os.path.join(scratch, "titles"), "PAD_PAYLOAD_DIR": os.path.abspath(opt("--payloads"))})
    api = lambda m, *a: webui_shot.api(url, m, *a)                  # noqa: E731
    from playwright.sync_api import sync_playwright
    try:
        with sync_playwright() as p:
            page = p.chromium.launch(channel="msedge").new_page(viewport={"width": first.W, "height": first.H})
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0');"
                                 " localStorage.setItem('pad.colorbar.open', '0'); } catch (e) {}")
            page.goto(url + ("" if "--still" in sys.argv else ("&" if "?" in url else "?") + "motion=1"))
            page.wait_for_function("window.__padReady === true", timeout=60000)
            api("ui.pick_manufacturer", "stern")
            time.sleep(1)
            api("ui.set_era", "spike2")
            time.sleep(1)
            api("ui.select_tab", "images")
            page.get_by_text(name).first.wait_for(timeout=60000)
            time.sleep(2)
            if page.get_by_role("button", name="Got it").count():
                page.get_by_role("button", name="Got it").first.click()
            page.locator(".tbl, table, .img-tbl").first.get_by_text(name).first.click()
            time.sleep(1)
            film(page, out, prefix, slot, words)
            print("page errors:", errors)
    finally:
        proc.terminate()


def film(page, out, prefix, slot, words):
    page.get_by_role("button", name="Make a picture…").click()
    page.locator(".mkpic textarea").fill(words)
    time.sleep(0.5)
    clip = {"x": 250, "y": 60, "width": 1000, "height": 880}
    frames, shots, t0 = [], [], time.time()
    page.evaluate(WATCH)
    page.get_by_role("button", name="Make 4 pictures").click()
    end = None
    while time.time() - t0 < 120 and (end is None or time.time() < end):
        frames.append((time.time() - t0, page.screenshot(clip=clip)))
        working = page.get_by_text("Painting picture 2 of 4").count()
        if working:
            shots.append(page.screenshot())
        if end is None and len(frames) > 5 and not page.get_by_role("button", name="Stop").count():
            end = time.time() + 1.5
    if slot == "wide" and shots:
        # the middle of the second picture's steps
        with open(os.path.join(out, prefix + "_make-window-working.png"), "wb") as f:
            f.write(shots[len(shots) * int(os.environ.get("SHOT_AT", "70")) // 100])
    if prefix == "after":
        first.gif(frames, os.path.join(out, "after_make-window-%smotion.gif" % ("round-" if slot == "round" else "working-")))
        report(page.evaluate("window.__seen"))


def report(seen):
    for i in sorted({s[0] for s in seen}):
        mine = [s for s in seen if s[0] == i]
        full = next((n for n, s in enumerate(mine) if s[2] > 0.99), len(mine))
        print("place %d: %d frames, at most %d layers, at the end %d; once covered never under %.2f"
              % (i + 1, len(mine), max(s[1] for s in mine), mine[-1][1], min([s[2] for s in mine[full:]] or [0])))


if __name__ == "__main__":
    main()
