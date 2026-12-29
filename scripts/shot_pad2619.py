"""PAD-2619: a Twitch vote on the Twitch chat page, at real speed: stand-in viewers (shot_pad2555_host.py) vote by a script.

    python scripts/shot_pad2619.py <out-dir> <prefix> <win|tie> [--film] [--check] [--width 1280] [--light] [--reduce] [--seed 4]

win: the lead changes hands twice, then a clear winner.  tie: two choices end level.  --film also records the vote as a looping
GIF, from the frames the browser really drew.  --check tries what the moment must not do: take the focus or the clicks, or come back.
"""
import argparse
import base64
import io
import json
import os
import shutil
import site
import subprocess
import sys
import tempfile

from PIL import Image

import webui_shot

HERE = os.path.dirname(os.path.abspath(__file__))
VOTES = {"win": [[1, 1], [2, 1], [3.4, 2], [4, 2], [4.8, 2], [6, 3], [6.5, 3], [7.4, 3], [8.6, 3], [10, 3], [11, 1], [12.4, 3]],
         "tie": [[1, 1], [2, 2], [3, 2], [4.4, 3], [5.6, 1], [7, 1], [9, 2], [11, 3]]}


class Cast:
    """The page's own frames with their times, from Chromium's screencast."""

    def __init__(self, page):
        self.frames, self.cdp = [], page.context.new_cdp_session(page)
        self.cdp.on("Page.screencastFrame", self.got)
        self.cdp.send("Page.startScreencast", {"format": "png", "everyNthFrame": 1})

    def got(self, e):
        self.frames.append((e["metadata"]["timestamp"], e["data"]))
        self.cdp.send("Page.screencastFrameAck", {"sessionId": e["sessionId"]})

    def save(self, path, clip, fps=16, width=760):
        """At real speed: at each tick of *fps* the frame that was on the screen."""
        self.cdp.send("Page.stopScreencast")
        work = tempfile.mkdtemp(prefix="pad2619_film_")
        try:
            t, end, at, n = self.frames[0][0], self.frames[-1][0], 0, 0
            while t <= end:
                while at + 1 < len(self.frames) and self.frames[at + 1][0] <= t:
                    at += 1
                im = Image.open(io.BytesIO(base64.b64decode(self.frames[at][1]))).convert("RGB")
                im.crop(clip).save(os.path.join(work, "%05d.png" % n))
                t, n = t + 1 / fps, n + 1
            print("film: %d drawn frames, %.1f s, %d in the GIF" % (len(self.frames), end - self.frames[0][0], n))
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-framerate", str(fps), "-i", os.path.join(work, "%05d.png"), "-vf",
                            "scale=%d:-1:flags=lanczos,split[a][b];[a]palettegen=stats_mode=diff[p];[b][p]paletteuse=dither=none"
                            % width, "-loop", "0", path], check=True)
            print(path, os.path.getsize(path) // 1024, "KB")
        finally:
            shutil.rmtree(work, ignore_errors=True)


def check(page, ask, which):
    page.locator(".goto-net-twitch input[type=text]").first.focus()
    page.wait_for_selector(".tw-ring.soon", timeout=20000)
    print("last seconds:", page.evaluate("""() => { const a = document.querySelector('.tw-ring .arc');
        return [getComputedStyle(a).stroke, Math.round(parseFloat(getComputedStyle(a).strokeDashoffset))]; }"""))
    heads = set()                                           # "Counting the votes" only shows until the machine's next word
    while not page.locator(".tw-moment").count():
        heads.add(page.locator(".tw-head b").inner_text())
        page.wait_for_timeout(20)
    print("said on the way:", sorted(heads))
    page.wait_for_timeout(500)
    print("focus stays in the channel field:", page.evaluate("document.activeElement.matches('.goto-net-twitch input')"))
    print("a click reaches the page:", page.evaluate("""() => { const r = document.querySelector('.goto-net-twitch label input,"""
          """ .goto-net-twitch .chk, .goto-net-twitch label').getBoundingClientRect();
        const e = document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2); return !e.closest('.tw-moment'); }"""))
    if which == "win":
        page.keyboard.press("Escape")
    else:
        page.locator(".tw-moment button").click()
    page.wait_for_selector(".tw-moment", state="detached", timeout=1500)
    print("closed; the winner's row is marked:", page.locator(".tw-opts li.win .tw-say").inner_text())
    ask("network.open_sub", "")
    page.wait_for_selector(".goto-net-twitch", state="detached")
    ask("network.open_sub", "twitch")
    page.wait_for_selector(".goto-net-twitch-vote")
    page.wait_for_timeout(1200)
    print("comes back with the page:", page.locator(".tw-moment").count(), "still won:", page.locator(".tw-opts li.win").count())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("prefix")
    ap.add_argument("which", choices=sorted(VOTES))
    ap.add_argument("--film", action="store_true")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--width", type=int, default=1280)
    ap.add_argument("--light", action="store_true")
    ap.add_argument("--reduce", action="store_true")
    ap.add_argument("--seed", type=int, default=4)
    ap.add_argument("--repo", default=os.path.dirname(HERE))
    a = ap.parse_args()
    from playwright.sync_api import sync_playwright
    webui_shot.REPO = a.repo
    scratch = tempfile.mkdtemp(prefix="pad2619_")
    settings = os.path.join(scratch, "in.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "getting_started_at_launch": False, "theme": "light" if a.light else "dark"}, f)
    spec = {"repo": a.repo, "speed": 1, "seed": a.seed, "votes": [VOTES[a.which]]}
    proc, url = webui_shot.start_server(settings, scratch, app_cmd=[sys.executable, os.path.join(HERE, "shot_pad2555_host.py")],
                                        extra_env={"PAD2555": json.dumps(spec), "PAD_NO_NOTICES": "",
                                                   "PYTHONPATH": site.getusersitepackages(),
                                                   "PAD_TITLE_CACHE": os.path.join(scratch, "titles")})
    shot = lambda what: page.screenshot(path=os.path.join(a.out, "%s_%s.png" % (a.prefix, what)), animations="allow")  # noqa: E731
    try:
        ask = lambda m, *args: webui_shot.api(url, m, *args)                                            # noqa: E731
        with sync_playwright() as p:
            edge = p.chromium.launch(channel="msedge")
            page = edge.new_context(viewport={"width": a.width, "height": 860},
                                    reduced_motion="reduce" if a.reduce else "no-preference").new_page()
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.add_init_script("localStorage.setItem('pad.hint.mymachines', '1')")
            page.goto(url + ("&" if "?" in url else "?") + "motion=1")
            page.wait_for_function("window.__padReady === true", timeout=60000)
            ask("ui.pick_manufacturer", "stern")
            ask("ui.select_tab", "network")
            ask("network.open_sub", "twitch")
            page.wait_for_selector(".goto-net-twitch")
            box = page.locator(".goto-net-twitch input[type=text]").first
            box.fill("https://www.twitch.tv/yourchannel")
            box.press("Enter")
            page.locator(".goto-net-twitch label", has_text="Let chat vote").first.click()
            ask("network.twitch_do", "set", "choices", 3)
            ask("network.twitch_do", "set", "seconds", 15)
            page.wait_for_selector(".goto-net-twitch-vote button:not([disabled])", timeout=30000)
            page.wait_for_function("document.querySelector('.goto-net-twitch-picks').innerText.includes('KAIJU RUSH')", timeout=30000)
            page.wait_for_timeout(1500)
            page.evaluate("document.querySelector('.goto-net-twitch-vote').scrollIntoView({block: 'center'})")
            page.mouse.move(5, 855)
            cast = Cast(page) if a.film else None
            page.locator(".goto-net-twitch-vote button.primary").click()
            page.mouse.move(5, 855)
            page.wait_for_selector(".tw-opts li", timeout=10000)
            if a.check:
                check(page, ask, a.which)
                print("page errors:", errors)
                return
            page.wait_for_timeout(5400)
            page.evaluate("document.querySelector('.goto-net-twitch-vote').scrollIntoView({block: 'center'})")
            if not a.film:
                shot("twitch_voting")
            page.wait_for_selector(".tw-opts li.win", timeout=20000)
            if not a.film:
                page.wait_for_timeout(1800)
                shot("twitch_won" if a.which == "win" else "twitch_tie")
            page.wait_for_timeout(3600)
            if not a.film:
                shot("twitch_after_" + a.which)
            if a.film:
                page.wait_for_timeout(1600)
                b = page.evaluate("""() => { const g = document.querySelector('.goto-net-twitch').parentElement, m = g.getBoundingClientRect();
                    return [m.x, 40, m.right, g.closest(".page").getBoundingClientRect().bottom]; }""")
                cast.save(os.path.join(a.out, "%s_twitch_%s-motion.gif" % (a.prefix, {"win": "vote"}.get(a.which, a.which))),
                          [round(max(0, x)) for x in b])
            print("page errors:", errors)
            edge.close()
    finally:
        proc.terminate()
        shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    main()
