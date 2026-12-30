"""PAD-2608 screenshots: the Network tab with "TV and stream", and the two pages it serves, fed by real posts.

    python scripts/shot_pad2608.py <repo> <out-dir> <before|after> [app] [tv] [room] [overlay] [tv-motion] [overlay-motion]

The app runs on scratch settings and a throwaway project; nothing is written outside <out-dir>."""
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
import webui_shot  # noqa: E402

CARD = "godzilla_le-1_17_0.Release.8G.sdcard.raw"
GODZILLA, DEADPOOL, JP = "Godzilla LE 1.17", "Deadpool LE 1.14", "The Godfather 02.03"


class Feed:
    """The machines: each posts from an address of its own (127.0.0.2, .3 ...), as machines do."""

    def __init__(self, port):
        self.port, self.numbers = port, {}

    def post(self, host, game, scores=None, **more):
        import http.client
        n = self.numbers.setdefault(host, 41)
        doc = dict({"source": "PAD score feed", "game": game, "game_number": n}, **more)
        if scores is not None:
            doc.update(scores=scores, players=len(scores))
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10, source_address=("127.0.0.%d" % host, 0))
        c.request("POST", "/scores", json.dumps(doc), {"Content-Type": "application/json", "Host": "127.0.0.1:%d" % self.port})
        assert c.getresponse().status in (200, 204)
        c.close()

    def live(self, host, game, event, scores, player, ball, names=(), **more):
        self.post(host, game, scores, event=event, player=player, ball=ball, names=list(names), **more)

    def over(self, host, game, scores, names=(), initials=None):
        self.live(host, game, "game_end", scores, 0, 0, names)
        self.post(host, game, scores, game_type="standard", names=list(names))
        if initials:
            best = scores.index(max(scores))
            self.post(host, game, event="high_score", player=best + 1, initials=initials, score=scores[best])
        self.numbers[host] += 1


def serve(repo, scratch):
    proj = os.path.join(scratch, "Godzilla")
    os.makedirs(proj)
    card = os.path.join(scratch, CARD)
    open(card, "wb").close()
    with open(os.path.join(proj, ".extract_source.json"), "w", encoding="utf-8") as f:
        json.dump({"input_path": card, "input_name": CARD}, f)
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
    api("ui.set", "extract", "output", proj)
    api("ui.set", "write", "assets", proj)
    time.sleep(3)
    return proc, url, api


def earlier(feed):
    """What the evening brought before the pictures: today's best, champions, a machine whose game is over."""
    feed.over(2, GODZILLA, [612400180, 288150020], initials="KAT")
    feed.over(2, GODZILLA, [1204877310, 540031200, 97250440], initials="DAV")
    feed.over(3, DEADPOOL, [402118650, 388764100], initials="MIK")
    feed.over(4, JP, [1893400, 2771050], initials="ZOE")


def playing(feed, one=False):
    feed.live(2, GODZILLA, "game_start", [0, 0, 0], 1, 1, ["Alex", "Billie", "Casey"])
    feed.live(2, GODZILLA, "ball_start", [182406770, 96300700, 41250300], 2, 2, ["Alex", "Billie", "Casey"])
    feed.live(2, GODZILLA, "mode_start", [182406770, 96300700, 41250300], 2, 2, ["Alex", "Billie", "Casey"], mode="KAIJU RUSH",
              kind="mode")
    if not one:
        feed.live(3, DEADPOOL, "ball_start", [88400210, 131250780], 1, 3)


def room(feed):
    """Eight machines, six being played by four each, and more games in the lists than fit."""
    titles = [GODZILLA, DEADPOOL, JP, "Jurassic Park LE 1.15", "Queen 2.1G", "Beetlejuice 2026.09.15.11",
              "Medieval Madness Remake", "Labyrinth 2026.01.30", "Foo Fighters LE 1.09", "Iron Maiden LE 1.16",
              "The Mandalorian Premium 1.36", "Venom Pro 1.09"]
    for i, title in enumerate(titles):
        feed.over(2 + i % 8, title, [51200340 * (i + 1), 1204877310 - 7 * i, 88400210, 9250000], initials="DAV")
    for i, title in enumerate(titles[:6]):
        feed.live(2 + i, title, "ball_start", [1182406770, 96300700 + i, 41250300, 9250000 * i], 1 + i % 4, 1 + i % 3,
                  ["Alexandra", "Billie", "Casey", "Drew"])
        feed.live(2 + i, title, "mode_start", [1182406770, 96300700 + i, 41250300, 9250000 * i], 1 + i % 4, 1 + i % 3,
                  ["Alexandra", "Billie", "Casey", "Drew"], mode="KAIJU RUSH", kind="mode")


def app_page(p, url, height=1000):
    page = p.chromium.launch(channel="msedge").new_page(viewport={"width": 1360, "height": height})
    page.on("pageerror", lambda e: print("PAGE ERROR", e, flush=True))
    page.add_init_script("try { localStorage.setItem('pad.log.open', '0'); localStorage.setItem('pad.colorbar.open', '0');"
                         " localStorage.setItem('pad.hint.mymachines', '1'); } catch (e) {}")
    page.goto(url)
    page.wait_for_function("window.__padReady === true", timeout=60000)
    page.wait_for_timeout(1500)
    return page


def screen(p, url, w, h):
    page = p.chromium.launch(channel="msedge").new_page(viewport={"width": w, "height": h})
    page.on("pageerror", lambda e: print("PAGE ERROR", e, flush=True))
    page.on("console", lambda m: print("CONSOLE", m.text, flush=True) if m.type == "error" else None)
    page.goto(url)
    return page


#: what a stream shows under the overlay: a picture of a playfield would be somebody's, so a drawn one
BEHIND = """document.documentElement.style.background =
 'radial-gradient(circle at 20% 30%, #ff5a3c 0 60px, transparent 62px), radial-gradient(circle at 70% 60%, #ffe28a 0 90px, transparent 92px),'
 + 'repeating-linear-gradient(115deg, #2b6f8f 0 90px, #d9ecf2 90px 150px, #7a2f86 150px 230px)'"""


def film(page, ms, act, path, scale, gap=0, colours=192):
    """*ms* of the page at real speed as a GIF, *act(t)* called through it; *gap*: at least so many ms between two frames."""
    import io
    from PIL import Image
    frames, start = [], time.time()
    while (t := (time.time() - start) * 1000) < ms:
        act(t)
        time.sleep(max(0, frames[-1][0] + gap / 1000 - time.time()) if frames else 0)
        at = time.time()
        im = Image.open(io.BytesIO(page.screenshot(animations="allow", type="jpeg", quality=88))).convert("RGB")
        frames.append((at, im.resize((round(im.width * scale), round(im.height * scale)), Image.LANCZOS)))
    took = [max(20, round((b[0] - a[0]) * 100) * 10) for a, b in zip(frames, frames[1:])] + [900]
    ims = [f[1].quantize(colours, dither=Image.Dither.NONE) for f in frames]
    ims[0].save(path, save_all=True, append_images=ims[1:], duration=took, loop=0, optimize=True)
    print(path, len(ims), "frames", sum(took), "ms", os.path.getsize(path) // 1024, "KB", flush=True)


def script(feed):
    """A minute of a game in eight seconds: ``act(t)``."""
    who = ["Alex", "Billie", "Casey"]
    s = [182406770, 96300700, 41250300]
    todo = [(900, lambda: feed.live(2, GODZILLA, "score", [s[0], 121850900, s[2]], 2, 2, who)),
            (2000, lambda: feed.live(2, GODZILLA, "score", [s[0], 154020350, s[2]], 2, 2, who)),
            (3100, lambda: feed.live(2, GODZILLA, "score", [s[0], 201377420, s[2]], 2, 2, who)),
            (4100, lambda: feed.live(2, GODZILLA, "mode_end", [s[0], 209377420, s[2]], 2, 2, who, mode="KAIJU RUSH", kind="mode")),
            (5200, lambda: feed.live(2, GODZILLA, "player_change", [s[0], 209377420, s[2]], 3, 2, who)),
            (6300, lambda: feed.live(2, GODZILLA, "mode_start", [s[0], 209377420, 58900120], 3, 2, who, mode="STORM SURGE", kind="mode")),
            (7200, lambda: feed.live(2, GODZILLA, "score", [s[0], 209377420, 77412880], 3, 2, who))]

    def act(t):
        while todo and t >= todo[0][0]:
            todo.pop(0)[1]()
    return act


def main():
    sys.stdout.reconfigure(errors="replace")
    repo, out, prefix = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2]), sys.argv[3]
    what = sys.argv[4:] or ["app", "tv", "room", "overlay", "tv-motion", "overlay-motion"]
    scratch = tempfile.mkdtemp(prefix="PAD-2608-shot-")
    from playwright.sync_api import sync_playwright
    proc, url, api = serve(repo, scratch)
    to = lambda name: os.path.join(out, "%s_%s.png" % (prefix, name))       # noqa: E731
    try:
        with sync_playwright() as p:
            if prefix == "before":
                page = app_page(p, url)
                api("ui.select_tab", "network")
                page.wait_for_selector(".sub-tile")
                page.wait_for_timeout(800)
                page.screenshot(path=to("network"))
                return
            api("network.live_do", "turn", True)
            end = time.time() + 30
            while not (webui_shot.state(url)["network"].get("live") or {}).get("tv"):
                if time.time() > end:
                    raise SystemExit("no link")
                time.sleep(0.3)
            live = webui_shot.state(url)["network"]["live"]
            port = int(re.search(r":(\d+)/", live["tv"]).group(1))
            at, feed = "http://127.0.0.1:%d" % port, Feed(port)
            if "tv" in what:
                page = screen(p, at + "/tv", 1920, 1080)
                page.wait_for_timeout(1500)
                page.screenshot(path=to("tv-empty"))
                page.context.browser.close()
            if "room" in what:
                room(feed)
                page = screen(p, at + "/tv", 1920, 1080)
                page.wait_for_timeout(1200)
                page.screenshot(path=to("tv-full-room"))
                print("cut off:", page.evaluate("[...document.querySelectorAll('.line, header, #games, #side')]"
                                                ".filter((e) => e.scrollHeight > e.clientHeight + 1 || e.scrollWidth > e.clientWidth + 1).length"))
                page.context.browser.close()
                return
            earlier(feed)
            playing(feed, one=True)
            if "tv" in what:
                page = screen(p, at + "/tv", 1920, 1080)
                page.wait_for_timeout(1500)
                page.screenshot(path=to("tv-one-game"))
            playing(feed)
            if "tv" in what:
                page.wait_for_timeout(1500)
                page.screenshot(path=to("tv"))
                page.set_viewport_size({"width": 390, "height": 844})
                page.wait_for_timeout(500)
                page.screenshot(path=to("tv-phone"), full_page=True)
                page.context.browser.close()
            if "overlay" in what:
                page = screen(p, at + "/overlay", 1280, 300)
                page.wait_for_timeout(1500)
                page.screenshot(path=os.path.join(scratch, "bare.png"), omit_background=True)
                from PIL import Image
                corner = Image.open(os.path.join(scratch, "bare.png")).convert("RGBA").getpixel((2, 2))
                print("overlay corner alpha:", corner[3], flush=True)
                page.evaluate(BEHIND)
                page.wait_for_timeout(200)
                page.screenshot(path=to("overlay"))
                page.context.browser.close()
            if "app" in what:
                page = app_page(p, url)
                api("ui.select_tab", "network")
                page.wait_for_selector(".sub-tile")
                page.wait_for_timeout(800)
                page.screenshot(path=to("network"))
                api("network.open_sub", "live")
                page.wait_for_selector(".goto-net-live")
                page.wait_for_timeout(800)
                page.screenshot(path=to("tv-and-stream"))
                page.set_viewport_size({"width": 760, "height": 1300})
                page.wait_for_timeout(500)
                page.screenshot(path=os.path.join(tempfile.gettempdir(), "PAD-2608_narrow.png"))
                page.context.browser.close()
            for name, path, w, h, scale in (("tv", "/tv", 1280, 720, 0.6), ("overlay", "/overlay", 1280, 300, 0.7)):
                if name + "-motion" in what:
                    playing(feed)
                    page = screen(p, at + path, w, h)
                    page.wait_for_timeout(1200)
                    if name == "overlay":
                        page.evaluate(BEHIND)
                    film(page, 8600, script(feed), os.path.join(out, "after_%s-motion.gif" % name), scale)
                    page.context.browser.close()
    finally:
        proc.terminate()
        time.sleep(1)
        shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    main()
