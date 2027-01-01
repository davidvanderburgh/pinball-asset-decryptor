"""PAD-2725 screenshots and GIFs: a duel drawn as a race, on the TV page and in the Network tab's Duel card.

    python scripts/shot_pad2725.py <repo> <out-dir> <before|after> <posts> --card <stock card> [stills] [motion] [odd]

<posts> is what scripts/proof_pad2725_relay.py kept while two emulated machines played each other
(tests/data/pad2725_duel.jsonl is a whole duel); they are posted again,
each from its machine's address, and long waits are cut to 1.6 s. stills: both pages with the second machine ahead.
motion: a GIF of each from before the last change of the lead to the winner (--from, --to: seconds in <posts> instead).
live: the pages while the emulators play, keeping their posts in <posts>.
odd: other sizes of both pages. Nothing is written outside <out-dir> and a scratch folder."""
import argparse
import json
import os
import re
import shutil
import site
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import shot_pad2608 as S  # noqa: E402
import webui_shot  # noqa: E402

CUT = 1.6
#: the display's colours on its background, and mixes: a film's palette always has them
SHADES = [tuple(round(13 + (c - 13) * k / 4) if i == 0 else round((9, 5)[i - 1] + (c - (9, 5)[i - 1]) * k / 4) for i, c in enumerate(rgb))
          for rgb in ((255, 162, 43), (194, 122, 28), (107, 67, 15), (43, 26, 9)) for k in (1, 2, 3, 4)]


def start(repo, scratch, card):
    """The app with a scratch project of *card* open, Duel ticked, and its page for other screens on."""
    project = os.path.join(scratch, "Godzilla")
    os.makedirs(project)
    with open(os.path.join(project, ".extract_source.json"), "w", encoding="utf-8") as f:
        json.dump({"input_path": card, "input_name": os.path.basename(card)}, f)
    keys = ["duel"]
    with open(os.path.join(project, ".staged_changes.json"), "w", encoding="utf-8") as f:
        json.dump({"service_menu": {"on": keys, "pages": [{"id": "ex", "name": "Extras", "keys": keys, "under": "machine"}]},
                   "duel": {"name": "GARAGE"}}, f)
    settings = os.path.join(scratch, "in.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "getting_started_at_launch": False, "last_manufacturer": "stern"}, f)
    webui_shot.REPO = repo
    proc, url = webui_shot.start_server(
        settings, scratch, app_cmd=[sys.executable, os.path.join(HERE, "shot_pad2608_host.py")],
        extra_env={"PAD2608_REPO": repo, "PYTHONPATH": site.getusersitepackages(),
                   "PAD_TITLE_CACHE": os.path.join(scratch, "titles")})
    api = lambda m, *a: webui_shot.api(url, m, *a)          # noqa: E731
    api("ui.pick_manufacturer", "stern")
    api("ui.set_era", "spike2")
    api("ui.set", "extract", "input", card)
    api("ui.set", "extract", "output", project)
    api("ui.set", "write", "assets", project)
    time.sleep(3)
    api("network.live_do", "turn", True)
    end = time.time() + 30
    while not (webui_shot.state(url)["network"].get("live") or {}).get("tv"):
        if time.time() > end:
            raise SystemExit("no link")
        time.sleep(0.3)
    port = int(re.search(r":(\d+)/", webui_shot.state(url)["network"]["live"]["tv"]).group(1))
    return proc, url, api, port


class Posts:
    def __init__(self, port, path, duel=True):
        """*duel*: False as the machines posted before PAD-2725, without a word of their duel."""
        self.feed = S.Feed(port)
        with open(path, encoding="utf-8") as f:
            self.all = [json.loads(line) for line in f if line.strip()]
        self.lead_at = self.lead()
        if not duel:
            self.all = [[t, s, {k: v for k, v in d.items() if k != "duel"}] for t, s, d in self.all if d.get("event") != "duel"]
        self.i, self.round = 0, 0

    def one(self):
        _t, source, doc = self.all[self.i]
        self.i += 1
        doc = dict(doc)
        host = int(source.rsplit(".", 1)[1])
        self.feed.numbers[host] = doc.pop("game_number", 0)
        doc.pop("source", None)
        if doc.get("duel"):                                 # each pass is a duel of its own to the app
            d = doc["duel"]
            doc["duel"] = dict(d, game=d["game"] + self.round, rival=dict(d["rival"], game=d["rival"]["game"] + self.round))
        self.feed.post(host, doc.pop("game"), **doc)

    def to(self, i):
        while self.i < i:
            self.one()

    def at(self, seconds):
        return next((i for i, p in enumerate(self.all) if p[0] >= seconds), len(self.all))

    def lead(self):
        """The post that puts another machine ahead for the last time."""
        best, first, last = {}, None, 0
        for i, (_t, source, doc) in enumerate(self.all):
            if doc.get("duel"):
                best[source] = max(best.get(source, 0), doc["duel"]["score"])
                top = max(best, key=best.get)
                if top != first:
                    first, last = top, i
        return last

    def acting(self, first):
        """``act(ms)`` posts the rest at its own pace, the next post *first* ms from the start; and how long that takes."""
        times, at = [], first
        for n in range(self.i, len(self.all)):
            at += min(CUT, self.all[n][0] - self.all[n - 1][0]) * 1000 if n > self.i else 0
            times.append(at)

        def act(t):
            while times and t >= times[0]:
                times.pop(0)
                self.one()
        return act, at


def tv_page(p, port, w=1920, h=1080, **more):
    page = p.chromium.launch(channel="msedge").new_page(viewport={"width": w, "height": h}, **more)
    page.on("pageerror", lambda e: print("PAGE ERROR", e, flush=True))
    page.on("console", lambda m: print("CONSOLE", m.text, flush=True) if m.type == "error" else None)
    page.goto("http://127.0.0.1:%d/tv" % port)
    page.wait_for_timeout(1500)
    return page


def card_page(p, url, api):
    page = S.app_page(p, url, 1000)
    api("ui.select_tab", "network")
    page.wait_for_timeout(1200)
    api("network.open_sub", "feed")
    page.wait_for_selector(".goto-net-duel", timeout=30000)
    page.wait_for_timeout(1500)
    for _ in range(3):
        if not page.locator(".scrim").count():
            break
        page.keyboard.press("Escape")
        page.wait_for_timeout(600)
    got = page.get_by_text("Got it", exact=True)
    if got.count() and got.first.is_visible():
        got.first.click()
    page.locator(".goto-net-duel").first.evaluate("e => e.scrollIntoView({block: 'center'})")
    page.mouse.move(5, 5)
    page.wait_for_timeout(900)
    return page


def film(page, ms, act, path, width, clip=None, gap=66):
    """As shot_pad2608.film, for a part of the page, *width* pixels across."""
    import io
    from PIL import Image
    frames, begun = [], time.time()
    while (t := (time.time() - begun) * 1000) < ms:
        act(t)
        time.sleep(max(0, frames[-1][0] + gap / 1000 - time.time()) if frames else 0)
        at = time.time()
        frames.append((at, page.screenshot(animations="allow", type="jpeg", quality=92, **({"clip": clip} if clip else {}))))
    took = [max(20, round((b[0] - a[0]) * 100) * 10) for a, b in zip(frames, frames[1:])] + [1200]
    ims = []
    for _at, raw in frames:
        im = Image.open(io.BytesIO(raw)).convert("RGB")
        ims.append(im.resize((width, round(im.height * width / im.width)), Image.LANCZOS))
    # one palette for the whole film, with the display's own colours whole: they would be averaged away
    some = ims[::max(1, len(ims) // 8)]
    sheet = Image.new("RGB", (width, sum(i.height for i in some)))
    for n, i in enumerate(some):
        sheet.paste(i, (0, sum(x.height for x in some[:n])))
    found = sheet.quantize(200 - len(SHADES) + 40).getpalette()
    palette = Image.new("P", (1, 1))
    palette.putpalette((found + [c for shade in SHADES for c in shade])[:768])
    ims = [i.quantize(palette=palette, dither=Image.Dither.NONE) for i in ims]
    ims[0].save(path, save_all=True, append_images=ims[1:], duration=took, loop=0, optimize=True)
    print(path, len(ims), "frames", sum(took), "ms, slowest", max(took[:-1]), "ms,", os.path.getsize(path) // 1024, "KB", flush=True)


def live(p, url, api, port, out, posts, minutes=40):
    """The pages while two emulated machines play, through the relay: a picture of each every 4 s, until <out>/stop is there."""
    import subprocess
    os.makedirs(out, exist_ok=True)
    relay = subprocess.Popen([sys.executable, os.path.join(HERE, "proof_pad2725_relay.py"), str(port), os.environ.get("PAD2725_LISTEN", "172.24.0.1"),
                              "18761=127.0.0.2", "18762=127.0.0.3"], env=dict(os.environ, PAD2725_POSTS=posts))
    try:
        tv, card, end, n = tv_page(p, port), card_page(p, url, api), time.time() + minutes * 60, 0
        print("live on", port, flush=True)
        while time.time() < end and not os.path.exists(os.path.join(out, "stop")):
            tv.screenshot(path=os.path.join(out, "tv_%03d.png" % n))
            card.screenshot(path=os.path.join(out, "card_%03d.png" % n))
            says = tv.evaluate("(document.querySelector('.race') || document.body).getAttribute('aria-label')")
            print(time.strftime("%H:%M:%S"), n, says, "| moment" if tv.locator(".crown-moment").count() else "", flush=True)
            n += 1
            tv.wait_for_timeout(4000)
    finally:
        relay.terminate()


def main():
    sys.stdout.reconfigure(errors="replace")
    a = argparse.ArgumentParser()
    a.add_argument("repo")
    a.add_argument("out")
    a.add_argument("prefix")
    a.add_argument("posts")
    a.add_argument("what", nargs="*")
    a.add_argument("--card", required=True)
    a.add_argument("--from", type=float, dest="first")
    a.add_argument("--still", type=float)
    a = a.parse_args()
    what = a.what or ["stills", "motion"]
    to = lambda name: os.path.join(os.path.abspath(a.out), "%s_%s" % (a.prefix, name))      # noqa: E731
    scratch = tempfile.mkdtemp(prefix="PAD-2725-shot-")
    from playwright.sync_api import sync_playwright
    proc, url, api, port = start(os.path.abspath(a.repo), scratch, a.card)
    try:
        with sync_playwright() as p:
            if "live" in what:
                return live(p, url, api, port, os.path.abspath(a.out), os.path.abspath(a.posts))
            posts = Posts(port, a.posts, a.prefix != "before")
            S.earlier(S.Feed(port))
            lead = posts.lead_at
            if "stills" in what or "odd" in what:
                posts.to(posts.at(a.still) if a.still else min(lead + 4, len(posts.all)))
                tv, card = tv_page(p, port), card_page(p, url, api)
                if "stills" in what:
                    tv.screenshot(path=to("tv.png"))
                    card.screenshot(path=to("duel-card.png"))
                if "odd" in what:
                    for w, h in ((1280, 720), (1024, 1366), (390, 844), (3840, 2160)):
                        tv.set_viewport_size({"width": w, "height": h})
                        tv.wait_for_timeout(700)
                        tv.screenshot(path=to("odd_%dx%d.png" % (w, h)))
                        print(w, h, tv.evaluate("""() => { const r = document.querySelector('.race'), c = r.querySelector('canvas');
                            return [r.clientWidth, r.clientHeight, c && c.width, c && c.height, document.documentElement.scrollWidth,
                            r.className, r.getAttribute('aria-label')]; }"""), flush=True)
                    card.set_viewport_size({"width": 620, "height": 900})
                    card.wait_for_timeout(800)
                    card.screenshot(path=to("odd_card-narrow.png"))
                tv.context.browser.close()
                card.context.browser.close()
            if "motion" in what:
                first = posts.at(a.first) if a.first else max(0, lead - 4)
                for name in ("tv", "duel-card"):
                    posts.i, posts.round = 0, posts.round + 100
                    posts.to(first)
                    page = tv_page(p, port, 1280, 720) if name == "tv" else card_page(p, url, api)
                    act, ends = posts.acting(1200)
                    clip = None
                    if name == "duel-card":
                        clip = page.locator(".goto-net-duel").first.bounding_box()
                    film(page, ends + 9500, act, to(name + "-motion.gif"), 860 if name == "tv" else 760, clip)
                    page.screenshot(path=to("odd_end_%s.png" % name))
                    page.context.browser.close()
    finally:
        proc.terminate()
        time.sleep(1)
        shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    main()
