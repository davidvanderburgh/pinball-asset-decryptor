"""PAD-2466: a photo for a high score on the phone page, and the photos in the app, on scratch settings.

    python scripts/shot_pad2466.py <out-dir> <prefix> [--repo DIR]

The machine's part is played by the same requests a card's modes send. The "person" is a drawing.
"""
import argparse
import json
import os
import re
import shutil
import site
import sys
import tempfile
import time
import urllib.error
import urllib.request

import webui_shot

HERE = os.path.dirname(os.path.abspath(__file__))
GAME = "Godzilla LE"


def drawing(path, size=(1500, 2000), shirt=(196, 72, 52)):
    """A smiling cartoon head, as a phone's photo would come: no real person's picture."""
    from PIL import Image, ImageDraw
    w, h = size
    im = Image.new("RGB", size, (74, 104, 122))
    d = ImageDraw.Draw(im)
    for i in range(0, w, w // 10):
        d.rectangle([i, 0, i + w // 22, h], fill=(82, 114, 132))
    s, cx, cy = min(w, h), w // 2, int(h * 0.45)
    d.ellipse([cx - s * .46, cy + s * .34, cx + s * .46, cy + s * 1.3], fill=shirt)
    d.rectangle([cx - s * .1, cy + s * .2, cx + s * .1, cy + s * .42], fill=(214, 168, 134))
    d.ellipse([cx - s * .29, cy - s * .36, cx + s * .29, cy + s * .33], fill=(236, 190, 154))
    d.pieslice([cx - s * .31, cy - s * .42, cx + s * .31, cy + s * .2], 180, 360, fill=(72, 48, 34))
    for x in (-.12, .12):
        d.ellipse([cx + s * (x - .035), cy - s * .05, cx + s * (x + .035), cy + s * .02], fill=(40, 34, 30))
    d.arc([cx - s * .14, cy, cx + s * .14, cy + s * .2], 20, 160, fill=(130, 50, 44), width=s // 50)
    im.save(path, quality=90)


def post(port, path, doc, key=""):
    req = urllib.request.Request("http://127.0.0.1:%d%s" % (port, path), json.dumps(doc).encode(),
                                 {"Content-Type": "application/json", "X-PAD-Key": key})
    return urllib.request.urlopen(req, timeout=10).read()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("prefix")
    ap.add_argument("--repo", default=os.path.dirname(HERE))
    ap.add_argument("--film", action="store_true", help="only the phone, as a video: the card comes, the photo is taken and sent")
    a = ap.parse_args()
    from playwright.sync_api import sync_playwright
    webui_shot.REPO = a.repo
    scratch = tempfile.mkdtemp(prefix="pad2466_")
    settings = os.path.join(scratch, "in.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "getting_started_at_launch": False}, f)
    photos = []
    for i, (size, shirt) in enumerate((((1500, 2000), (196, 72, 52)), ((2000, 1500), (60, 120, 84)))):
        photos.append(os.path.join(scratch, "face%d.jpg" % i))
        drawing(photos[-1], size, shirt)
    proc, url = webui_shot.start_server(settings, scratch, app_cmd=[sys.executable, os.path.join(HERE, "shot_pad2466_host.py")],
                                        extra_env={"PAD2466": json.dumps({"repo": a.repo}),
                                                   "PYTHONPATH": site.getusersitepackages(),
                                                   "PAD_TITLE_CACHE": os.path.join(scratch, "titles")})
    shot = lambda page, what, **k: page.screenshot(path=os.path.join(a.out, "%s_%s.png" % (a.prefix, what)), **k)  # noqa: E731
    try:
        ask = lambda m, *args: webui_shot.api(url, m, *args)                                            # noqa: E731
        with sync_playwright() as p:
            edge = p.chromium.launch(channel="msedge")
            app = edge.new_page(viewport={"width": 1280, "height": 1000})
            app.add_init_script("localStorage.setItem('pad.hint.mymachines', '1')")
            app.goto(url)
            app.wait_for_function("window.__padReady === true", timeout=60000)
            ask("ui.pick_manufacturer", "stern")
            ask("ui.select_tab", "network")
            ask("network.open_sub", "phone")
            ask("network.phone_set", True)
            for _ in range(100):
                link = webui_shot.state(url)["network"]["phone"]["link"]
                if link:
                    break
                time.sleep(0.1)
            port, key = int(re.search(r":(\d+)/", link).group(1)), link.split("#k=")[1]
            at = "http://127.0.0.1:%d" % port
            base = dict(source="PAD score feed", v=1, game=GAME, game_number=7, players=2)
            post(port, "/scores", dict(base, event="game_start", player=1, ball=1, scores=[0, 0]))
            post(port, "/scores", dict(base, scores=[1_284_350_770, 402_118_900]))
            try:
                urllib.request.urlopen(at + "/champions?game=Godzilla%20LE&scores=table", timeout=5).read()
                new = True
            except urllib.error.HTTPError as e:
                print("no champion photos on this one:", e.code)
                new = False
            if a.film:
                size = {"width": 390, "height": 700}
                seen = edge.new_context(viewport=size, record_video_dir=a.out, record_video_size=size)
                phone = seen.new_page()
                phone.goto("%s/p#k=%s" % (at, key))
                phone.wait_for_selector(".player")
                time.sleep(1.5)
                post(port, "/scores", dict(base, event="high_score", player=1, initials="ANN", score=1_284_350_770))
                phone.wait_for_selector(".champ input[type=file]", state="attached")
                time.sleep(2)
                phone.set_input_files(".champ input[type=file] >> nth=0", photos[0])
                phone.wait_for_selector(".champ.ready:not(.sent) img", timeout=8000)
                time.sleep(2)
                phone.click(".champ.ready .send", timeout=8000)
                phone.wait_for_selector(".champ.sent", timeout=8000)
                time.sleep(2)
                seen.close()
                print(phone.video.path())
                return
            phone = edge.new_page(viewport={"width": 390, "height": 844}, device_scale_factor=2)
            phone.on("pageerror", lambda e: print("PAGE ERROR", e, flush=True))
            if new:
                post(port, "/scores", dict(base, event="high_score", player=2, initials="BOB", score=402_118_900))
                post(port, "/scores", dict(base, event="high_score", player=1, initials="ANN", score=1_284_350_770))
            phone.goto("%s/p#k=%s" % (at, key))
            phone.wait_for_selector(".player")
            time.sleep(1.2)
            shot(phone, "phone")
            if new:
                for i in (0, 1):
                    phone.wait_for_selector(".champ input[type=file]", state="attached")
                    phone.set_input_files(".champ input[type=file] >> nth=0", photos[i])
                    phone.wait_for_selector(".champ.ready:not(.sent) img", timeout=8000)
                    time.sleep(0.6)
                    if not i:
                        shot(phone, "phone-photo")
                    phone.click(".champ.ready .send", timeout=8000)
                    phone.wait_for_function("n => document.querySelectorAll('.champ.sent').length > n", arg=i, timeout=8000)
                    time.sleep(1.5)
                shot(phone, "phone-sent")
            time.sleep(1.5)
            app.evaluate("() => { const c = document.querySelector('.champ-list'); if (c) c.scrollIntoView({block: 'center'}); }")
            time.sleep(0.5)
            shot(app, "app")
    finally:
        proc.kill()
        shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    main()
