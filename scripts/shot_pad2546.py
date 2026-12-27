"""PAD-2546 screenshots: Find anything (Ctrl+K), in the real app on a made-up 8,400-file Stern project.

    python scripts/shot_pad2546.py <repo> <out dir> [--prefix before|after]

Every file of the project is made here (tones, flat pictures, one test clip); nothing of a maker's is used, and nothing is
written to a card. tests/test_pad2546_find.py uses make_project too. Needs Playwright (PAD_PWLIB) and a browser.
"""
import json
import os
import site
import struct
import sys
import tempfile
import wave

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402

WORDS = ("jackpot dragon ramp shooter bonus castle lightning wizard tower river engine rocket storm knight shadow tiger "
         "canyon harbor signal comet").split()
SAY = ["The dragon is awake", "Super jackpot", "Shoot the left ramp", "Ball saved", "The castle gates are open", "Extra ball"]
LINES = ["DRAGON MULTIBALL", "SHOOT THE LEFT RAMP", "BALL SAVED", "JACKPOT LIT", "ENTER YOUR INITIALS", "CASTLE BONUS"]


def _name(i, salt=0):
    n = len(WORDS)
    return "%s_%s_%s" % (WORDS[(i + salt) % n], WORDS[(i // n + 3 * salt) % n], WORDS[(i // (n * n) + i * 7 + salt) % n])


def make_project(root, audio=1700, video=500, images=5200, text=1000):
    """The project; 8,400 rows as it stands."""
    import io
    b = io.BytesIO()
    with wave.open(b, "wb") as f:
        f.setnchannels(1); f.setsampwidth(2); f.setframerate(22050)
        f.writeframes(struct.pack("<h", 0) * 2205)
    tone = b.getvalue()
    from PIL import Image
    pics = []
    for c in ((190, 80, 40), (40, 110, 180), (60, 150, 90), (170, 140, 40)):
        b = io.BytesIO()
        Image.new("RGB", (64, 36), c).save(b, "PNG")
        pics.append(b.getvalue())

    def put(rel, data):
        p = os.path.join(root, *rel.split("/"))
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "wb") as f:
            f.write(data)
    says = []
    for i in range(audio):
        name = "idx%04d - %s" % (i, SAY[i % 6] if i < 6 else _name(i, 1))
        put("audio/%s.wav" % name, tone)
        if i < 6:
            says.append("audio,%s.wav,0.1,callout,%s" % (name, SAY[i]))
    put("callouts.csv", ("folder,file,seconds,classification,text\n" + "\n".join(says) + "\n").encode())
    for i in range(video):
        put("video/%s_%03d.mp4" % ("dragon_awakes" if i == 0 else _name(i, 2), i), b"\0" * 64)
    for i in range(images):
        put("images/scene_textures/%s_%04d.png" % ("dragon_head" if i == 0 else _name(i, 3), i), pics[i % 4])
    rows = ["game\t%s\t" % s for s in LINES]
    rows += ["game\t%s %d\t" % (_name(i, 4).replace("_", " ").upper(), i) for i in range(text - len(rows))]
    put("text/strings.tsv", ("\n".join(rows) + "\n").encode())
    return root


def serve(repo, scratch, project, mfr="stern"):
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": mfr, "manufacturers": {
            mfr: {"extract_output": project, "write_assets": project}}}, f)
    env = {"PAD_UI_NO_RIG": "1", "PAD_UI_NO_PREREQS": "1", "PAD_SPACE_KEEPER": "0", "PAD_DISK_GIVEBACK": "0"}
    if sys.platform == "win32":                          # the scratch APPDATA hides the user's site-packages
        env["PYTHONPATH"] = site.getusersitepackages()
        env["PYTHONUSERBASE"] = os.path.join(os.environ.get("APPDATA", ""), "Python")
    proc, url = webui_shot.start_server(settings, scratch, extra_env=env,
                                        app_cmd=[sys.executable, os.path.join(repo, "Pinball Asset Decryptor.pyw")])
    webui_shot.api(url, "ui.pick_manufacturer", mfr)
    return proc, url


def ready(page, url, q=""):
    page.goto(url + ("&" if "?" in url else "/?" if not url.endswith("/") else "?") + q)
    page.wait_for_function("window.__padReady === true", timeout=60000)
    page.wait_for_selector("[aria-label='Getting started'], .sx-find", timeout=60000)      # the last project is open


def ask(page, words, settle=700):
    page.keyboard.press("Control+k")
    page.wait_for_selector(".find-in", timeout=5000)
    page.wait_for_timeout(300)                          # the first opening starts the reading
    page.wait_for_function("!document.querySelector('.find-reading')", timeout=60000)
    page.fill(".find-in", words)
    page.wait_for_timeout(settle)


def motion(page, url, out):
    """after_find-motion.gif: Ctrl+K on the Play options tab, a few words typed, Enter, and the row on the Images tab."""
    import base64
    import io
    from PIL import Image
    webui_shot.api(url, "ui.select_tab", "playopts")
    page.wait_for_timeout(1200)
    cdp, got = page.context.new_cdp_session(page), []

    def frame(f):
        got.append((f["metadata"]["timestamp"], f["data"]))
        cdp.send("Page.screencastFrameAck", {"sessionId": f["sessionId"]})
    cdp.on("Page.screencastFrame", frame)
    cdp.send("Page.startScreencast", {"format": "png", "maxWidth": 960, "maxHeight": 600})
    page.wait_for_timeout(700)
    page.keyboard.press("Control+k")
    page.wait_for_timeout(500)
    page.keyboard.type("dragon head", delay=90)
    page.wait_for_timeout(900)
    page.keyboard.press("Enter")
    page.wait_for_timeout(2500)
    cdp.send("Page.stopScreencast")
    pics = [Image.open(io.BytesIO(base64.b64decode(d))).convert("RGB").quantize(128, dither=0) for _t, d in got]
    lasts = [max(20, round(1000 * (b[0] - a[0]))) for a, b in zip(got, got[1:])] + [1800]
    pics[0].save(os.path.join(out, "after_find-motion.gif"), save_all=True, append_images=pics[1:], duration=lasts, loop=0)


def main():
    repo, out = (os.path.abspath(a) for a in sys.argv[1:3])
    prefix = sys.argv[sys.argv.index("--prefix") + 1] if "--prefix" in sys.argv else "after"
    if os.environ.get("PAD_PWLIB"):
        sys.path.insert(0, os.environ["PAD_PWLIB"])
    from playwright.sync_api import sync_playwright
    scratch = tempfile.mkdtemp(prefix="PAD-2546-")
    project = make_project(os.path.join(scratch, "Dragon Castle"))
    with open(os.path.join(project, ".extract_source.json"), "w", encoding="utf-8") as f:      # a known game: every settings tab
        json.dump({"input_path": "C:/cards/godzilla_le-1_17_0.raw", "input_name": "godzilla_le-1_17_0.raw", "manufacturer": "stern"}, f)
    proc, url = serve(repo, scratch, project)
    pic = lambda n: os.path.join(out, "%s_%s.png" % (prefix, n))        # noqa: E731
    try:
        with sync_playwright() as pw:
            b = pw.chromium.launch(channel="msedge")
            page = b.new_context(viewport={"width": 1360, "height": 850}).new_page()
            webui_shot.api(url, "ui.select_tab", "images")
            ready(page, url, "motion=1" if prefix == "after" else "")
            page.wait_for_selector(".tbl .tr", timeout=60000)
            page.wait_for_timeout(2500)
            if prefix == "after":                        # the first-run hint would cover the list on the left
                page.evaluate("localStorage.setItem('pad.hint.mymachines', '1')")
                ready(page, url, "motion=1")
                page.wait_for_selector(".tbl .tr", timeout=60000)
                page.wait_for_timeout(1500)
            page.screenshot(path=pic("topbar"), clip={"x": 0, "y": 0, "width": 1360, "height": 60})
            if prefix == "before":
                page.keyboard.press("Control+k")
                page.wait_for_timeout(600)
                page.screenshot(path=pic("find"))
                return
            ask(page, "dragon")
            page.screenshot(path=pic("find"))
            page.keyboard.press("Escape")
            for name, words, kind in (("find-audio", "dragon is awake", "audio"), ("find-video", "dragon awakes", "video"),
                                      ("find-image", "dragon head", "image"), ("find-text", "dragon multiball", "text"),
                                      ("find-setting", "score feed", "setting")):
                webui_shot.api(url, "ui.select_tab", "extract")
                page.wait_for_timeout(500)
                ask(page, words)
                page.locator('.find-row[data-kind="%s"]' % kind).first.click()
                page.mouse.move(1350, 640)              # off the buttons, so no tooltip is drawn
                page.wait_for_timeout(2500)
                page.screenshot(path=pic(name))
            motion(page, url, out)
            b.close()
    finally:
        proc.kill()
        proc.wait(10)
        import shutil
        shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    main()
