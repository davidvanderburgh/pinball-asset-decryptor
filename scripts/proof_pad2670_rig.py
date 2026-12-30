"""PAD-2670: the phone page, watched and recorded while two players play one game in the emulator.

    python scripts/proof_pad2670_rig.py <out> --slot N [--card <sdcard.raw> --version 1.17]

PAD-2657's game (scripts/proof_pad2657_rig.py: Godzilla LE on rig slot N, never David's; muted, hidden), with a phone that
has the page open all the time: two names typed on it, three lower scores there already. Saved in <out>: page.json (every
change of the page: when, the rows from the top, the moments showing), after_phone-live-game-motion.gif (real speed, the
waits cut) and what each part of the ticket came to, in result.txt."""
import io
import json
import os
import re
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import proof_pad2657_rig as G  # noqa: E402
import shot_pad2608 as S  # noqa: E402

GAME, PHONE = "Godzilla Premium/LE 1.17", dict(viewport={"width": 390, "height": 844}, has_touch=True, is_mobile=True)
WATCH = """() => { window.log = []; let last = ""; const text = (q) => [...document.querySelectorAll(q)].map((e) => e.textContent.trim());
  const look = () => { const rows = [...document.querySelectorAll("#scores .player")].map((e) => [e.querySelector(".who").firstChild.textContent, e.querySelector(".score").textContent, Math.round(e.getBoundingClientRect().top)]).sort((a, b) => a[2] - b[2]);
  const now = {rows, show: [...document.querySelectorAll(".ticker, .over-panel, .crown-moment, .flight, .gone")].map((e) => e.className.split(" ")[0] + ": " + e.textContent.trim()), best: text("#best .mark")};
  const s = JSON.stringify(now); if (s !== last) { last = s; log.push([Date.now() / 1000, now]); } requestAnimationFrame(look); }; look(); }"""


class Phone(threading.Thread):
    def __init__(self, out):
        super().__init__(daemon=True)
        self.out, self.url, self.said, self.frames, self.log, self.error = out, None, [], [], [], None

    def heard(self, what):
        return any(what in s for s in self.said)

    def run(self):
        try:
            self.watch()
        except Exception as e:                       # noqa: BLE001
            self.error = e
            print("PHONE:", repr(e), flush=True)

    def watch(self):
        from PIL import Image
        from playwright.sync_api import sync_playwright
        while not self.heard("feed on the machine"):
            time.sleep(1)
        shot = G.P.webui_shot
        shot.api(self.url, "network.phone_set", True)
        while not (link := shot.state(self.url)["network"]["phone"].get("link")):
            time.sleep(0.5)
        port, key = int(re.search(r":(\d+)/", link).group(1)), link.split("#k=")[1]
        feed = S.Feed(port)
        for who, score in (("Billie", 200000), ("Casey", 300000), ("Alex", 400000)):
            feed.over(5, GAME, [score], names=[who])
        with sync_playwright() as p:
            b = p.chromium.launch(channel="msedge")
            page = b.new_context(device_scale_factor=2, **PHONE).new_page()
            page.on("pageerror", lambda e: print("PAGE ERROR", e, flush=True))
            page.goto("http://127.0.0.1:%d/p#k=%s" % (port, key))
            page.wait_for_selector("#main:not([hidden])")
            boxes = page.locator("#names-boxes input")
            boxes.nth(0).fill("Dav")
            boxes.nth(1).fill("Kat")
            page.locator("#names-row button").first.tap()
            page.evaluate("document.activeElement.blur(); scrollTo(0, 0)")
            page.evaluate(WATCH)
            while not self.heard("scores at the end"):
                at = time.time()
                im = Image.open(io.BytesIO(page.screenshot(animations="allow", type="jpeg", quality=88))).convert("RGB")
                small = io.BytesIO()
                im.resize((312, 675), Image.LANCZOS).save(small, "JPEG", quality=92)
                self.frames.append((at, small.getvalue()))
                time.sleep(max(0, 0.07 - (time.time() - at)))
            self.log = page.evaluate("log")
            b.close()


def gif(frames, log, path):
    from PIL import Image
    keep, was = [], set()
    for t, now in log:                               # around each new moment, and the first seconds of each score that climbs
        new = set(now["show"]) - was
        was = set(now["show"])
        for s in new:
            keep.append((t - 1.0, t + {"ticker": 2.6, "over-panel": 4.0, "crown-moment": 8.0}.get(s.split(":")[0], 2.0)))
    ims, took, end = [], [], None
    for (t, data), (after, _d) in zip(frames, frames[1:]):
        if any(a <= t <= b for a, b in keep):
            ims.append(Image.open(io.BytesIO(data)).quantize(96, dither=Image.Dither.NONE))
            took.append(min(400, max(20, round((after - t) * 100) * 10)))
            end = t
    print("GIF until", end, len(ims), "frames", sum(took), "ms", flush=True)
    ims[0].save(path, save_all=True, append_images=ims[1:], duration=took, loop=0, optimize=True)
    print(path, os.path.getsize(path) // 1024, "KB", flush=True)


def result(log):
    number = lambda s: int(re.sub(r"\D", "", s) or 0)                                                    # noqa: E731
    steps, swaps, shows, top, was = {}, [], [], None, set()
    for t, now in log:
        for who, score, _y in now["rows"]:
            steps.setdefault(who, []).append(number(score))
        if now["rows"] and now["rows"][0][0] != top:
            top = now["rows"][0][0]
            swaps.append("%.1f %s" % (t - log[0][0], top))
        shows += ["%.1f %s" % (t - log[0][0], s) for s in now["show"] if s not in was]
        was = set(now["show"])
    lines = ["%s: %d different scores seen on the way to %s" % (w, len(set(v)), format(max(v), ",")) for w, v in steps.items()]
    return "\n".join(lines + ["on top: " + "; ".join(swaps), "moments:"] + shows + ["best at the end: %s" % log[-1][1]["best"]])


def main():
    out = os.path.abspath(sys.argv[1])
    os.makedirs(out, exist_ok=True)
    phone, say, start, api = Phone(out), G.P.say, G.P.webui_shot.start_server, G.P.webui_shot.api

    def heard(*a):
        phone.said.append(" ".join(map(str, a)))
        say(*a)

    def started(*a, **k):
        proc, phone.url = start(*a, **k)
        phone.start()
        return proc, phone.url

    def asked(url, method, *a):
        """Without the score feed there is nothing to watch: ask until the app has read the project, or stop before the boot."""
        if method == "network.phone_scores":
            api(url, "ui.select_tab", "modes")
            time.sleep(4)
        done = api(url, method, *a)
        for _ in range(20 if method == "network.phone_scores" else 0):
            if done:
                break
            time.sleep(2)
            done = api(url, method, *a)
        if method == "network.phone_scores" and not done:
            now = G.P.webui_shot.state(url)
            raise SystemExit("the app will not send the scores here: %s %s" % (
                {k: v for k, v in (now.get("modes") or {}).items() if "feed" in k}, (now.get("network") or {}).get("phone")))
        return done
    G.P.say, G.P.webui_shot.start_server, G.P.webui_shot.api = heard, started, asked
    rc = G.main()
    phone.join(60)
    if rc or not phone.log:
        print("nothing recorded", phone.error)
        return rc or 1
    with open(os.path.join(out, "page.json"), "w", encoding="utf-8") as f:
        json.dump(phone.log, f)
    text = result(phone.log)
    with open(os.path.join(out, "result.txt"), "w", encoding="utf-8") as f:
        f.write(text)
    print(text, flush=True)
    gif(phone.frames, phone.log, os.path.join(out, "after_phone-live-game-motion.gif"))
    return rc


if __name__ == "__main__":
    sys.exit(main())
