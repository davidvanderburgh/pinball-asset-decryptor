"""PAD-2573: Machine health on another maker's machine: the Machine care page and My machines' slide-out.

    python scripts/shot_pad2573.py <out-dir> <prefix> <maker> care|slideout|page|slidepage|film

They write <prefix>_machine-health-<which>-<maker>.png, the film <prefix>_machine-health-<maker>-motion.gif.  page, slidepage
and film show the open page, fed by the app's own feed (core/maker_health.py) from a made-up trace, health log and mode log.  Every machine in them is
made up (192.0.2.x) and nothing is asked over the network.  The same script shoots older code.
"""
import os
import shutil
import sys
import tempfile
import time

sys.path[:0] = [os.path.dirname(os.path.abspath(__file__)), os.path.dirname(os.path.dirname(os.path.abspath(__file__)))]
import random  # noqa: E402

import shot_pad2294 as S  # noqa: E402
import shot_pad2294_motion as M  # noqa: E402
import shot_pad2475_motion as N  # noqa: E402
import webui_shot  # noqa: E402

S.HOST = os.path.join(S.REPO, "scripts", "shot_pad2559_host.py")
AT = "192.0.2.34"
MACHINES = {"jjp": ("Jersey Jack", "Willy Wonka", "3.01"), "pb": ("Pinball Brothers", "Queen", "1.0.9"),
            "spooky": ("Spooky", "Scooby-Doo", "1.30"), "cgc": ("Chicago Gaming", "Medieval Madness", "2.0"),
            "bof": ("Barrels of Fun", "Labyrinth", "1.0"), "ap": ("American Pinball", "Houdini", "20.4"),
            "dp": ("Dutch Pinball", "The Big Lebowski", "1.50")}


def care(page, url, maker, path):
    webui_shot.api(url, "ui.select_tab", "network")
    time.sleep(1)
    webui_shot.api(url, "network.open_sub", "care")
    page.wait_for_selector(".net-cards")
    time.sleep(1.5)
    page.screenshot(path=path)


def slideout(page, url, maker, path):
    who, title, build = MACHINES[maker]
    rows = [N.row(1, maker, who, title.split()[-1], title, build, AT)]
    N.opened(page, url, N.page_state(rows=rows, online={AT: True}, remote=AT, remote_view="details"))
    page.wait_for_selector(".md-slide.open")
    time.sleep(1.5)
    page.evaluate("() => { const e = [...document.querySelectorAll('.md-slide .mach-h')].find((x) => /Machine (health|check)/.test(x.textContent)); if (e) e.scrollIntoView({block: 'center'}); }")
    time.sleep(0.5)
    page.screenshot(path=path)


class Fed:
    """A machine of *maker* in the third ball of a game, as the app's feed reads it: ``step(seconds)`` plays on."""

    def __init__(self, maker, played=95):
        from pinball_decryptor.core import machine_health, maker_health, trace_record
        self.rnd, self.maker, self.t = random.Random(7), maker, time.time() - played
        self.state = machine_health.HealthState(clock=lambda: self.t)
        key, version = {"jjp": ("Wonka", "3.01"), "pb": ("queen", "2.1G"), "cgc": ("mm_remake", ""), "spooky": ("scooby_doo", "2025.12.01.09"),
                        "bof": ("labyrinth", "2026.01.30"), "ap": ("houdini", "21.10.25"), "dp": ("big_lebowski", "1.15")}[maker]
        self.state.follow_maker(maker, key)
        feed = self.state.feed
        jjp = ["START_BUTTON", "TROUGH_1", "LEFT_SPINNER", "RIGHT_ORBIT", "UPPER_PF_ENTER", "GUM_MACHINE_ENTER", "LEFT_SLING", "RIGHT_SLING", "CAMERA_TARGET", "SHOOTER_LANE"]
        named = dict(enumerate(jjp)) if maker == "jjp" else feed.sw_names
        shots = [n for n in sorted(named) if not any(w in str(named[n]).lower() for w in ("coin", "button", "door", "volume", "tilt", "enter", "exit", "interlock", "flipper", "always", "service"))]
        self.shots, self.ms, self.h0, self.cpu, self.n = shots[:26], 100000, self.t - 1500, [0, 0, 0, 0, 0], 0
        self.say("@now %d %s\n@files trace=%s health=1 log=1\n@up %.1f" % (self.t, time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(self.t)), "" if maker == "cgc" else 1, self.ms / 1000))
        if maker != "cgc":
            tail = "" if maker == "jjp" else ", %s arm" % maker
            first = "[trace] %d ms game 4 start at %d - %s %s, switches 0..90%s\n" % (self.ms, self.t, key, version, tail)
            if maker == "jjp":
                first += "[swmap] %d ms %s\n" % (self.ms, ",".join("%d=1.%d.%s" % (i, 1 << i % 8, n) for i, n in named.items()))
            self.say("@new tr %d\n@tr\n%s[swstate] %d ms closed %d\n\n@end" % (self.t, first, self.ms, self.shots[0]))
        self.say("@new lg %d\n@lg\n%s\n\n@end" % (self.t, "%s2 custom modes loaded" % ("[jjpmodes 0.100] " if maker == "jjp" else "")))
        for _ in range(played // 2):
            self.step(2)

    def say(self, text):
        self.state.lines(text + "\n", arrived=self.t)

    def step(self, secs, hits=None):
        self.n += 1
        rnd, lines = self.rnd, []
        for _ in range(rnd.choice((0, 1, 1, 2)) if hits is None else hits):
            sw, at = rnd.choice(self.shots[1:]), self.ms + rnd.randrange(100, 1200)
            lines += ["[sw] %d ms +%d" % (at, sw), "[sw] %d ms -%d" % (at + rnd.randrange(30, 400), sw)]
        lines.sort(key=lambda x: int(x.split()[1]))
        if self.n in (12, 40):
            lines.append("[mode] %d ms Midnight Madness %s (their score 0)" % (self.ms + 1300, "started" if self.n == 12 else "ended"))
        if self.n == 27:
            lines.append("[trace] %d ms ball_end 1 player 1 scores 1200000" % (self.ms + 1300))
        self.t += secs
        self.ms += int(secs * 1000)
        busy = rnd.randrange(28, 42)
        self.cpu = [self.cpu[0] + busy, 0, 0, self.cpu[3] + 100 - busy, 0]
        self.say("@t m\n@up %.2f\n@cpu %s\n@mem MemTotal: 8000000\n@mem MemAvailable: %d\n@temp %d\n@load %.2f" % (
            self.ms / 1000, " ".join(map(str, self.cpu)), 5200000 - 1500 * self.n, 58000 + rnd.randrange(0, 2500), 0.9 + rnd.random() / 3))
        if self.n % 30 == 1:
            coil = sorted(self.state.feed.coil_names)[:14] or list(range(9))
            named = self.maker == "jjp"
            self.say("@hl\n[health] %s %s pid 812, up %d s, x\n%s\n%s\n\n@end" % (
                time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(self.t)), "Wonka 3.01" if named else "game", self.t - self.h0,
                "\n".join("[sw] %d on %d off %d last %d ms" % (n, 3 + n % 11, 3 + n % 11, (self.t - self.h0 - 9 * (i + 1)) * 1000)
                          for i, n in enumerate(self.shots) if not named),
                "\n".join(("[coil] %d %s byte 1 bit 0x01 pulses %d holds 0 last %d ms" % (c, ("LEFT_SLING", "RIGHT_SLING", "TROUGH_KICKER", "AUTO_PLUNGER", "GOBSTOPPER_KICKOUT", "KNOCKER", "LEFT_FLIPPER", "RIGHT_FLIPPER", "GUM_MAGNET")[c], 4 + 7 * c % 23, (self.t - self.h0 - 6 * (i + 1)) * 1000)) if named else
                          "[coil] %X pulses %d holds 0 rule fires 0 (switch -1) last %d ms" % (c, 4 + 7 * c % 23, (self.t - self.h0 - 6 * (i + 1)) * 1000)
                          for i, c in enumerate(coil))))
        if lines and self.maker != "cgc":
            self.say("@tr\n%s\n\n@end" % "\n".join(lines))
        self.say("@e")
        return self.state.snapshot(events=250)


def put(page, url, h, maker, inline=False, **more):
    label = "%s at %s" % (MACHINES[maker][1], AT)
    webui_shot.api(url, "ui.shot_state", "network", dict(health=h, health_open=True, health_inline=inline, health_pf=None, health_note="",
                                                         health_choices=[{"id": "machine", "label": label}], health_target="machine", **more))


def whole(page, url, maker, path):
    webui_shot.api(url, "ui.select_tab", "network")
    time.sleep(1)
    put(page, url, Fed(maker).step(2, 2), maker)
    page.wait_for_selector(".mh-sheet .mh-gauge")
    time.sleep(2.2)
    page.screenshot(path=path)


def slidepage(page, url, maker, path):
    who, title, build = MACHINES[maker]
    N.opened(page, url, N.page_state(rows=[N.row(1, maker, who, title.split()[-1], title, build, AT)], online={AT: True}, remote=AT, remote_view="health"))
    page.wait_for_selector(".md-slide.open .mh-inline")
    put(page, url, Fed(maker).step(2, 2), maker, True)
    page.wait_for_selector(".mh-gauge")
    time.sleep(2.2)
    page.screenshot(path=path)


def film(page, url, maker, path):
    webui_shot.api(url, "ui.select_tab", "network")
    time.sleep(1)
    fed = Fed(maker)
    put(page, url, None, maker)
    page.wait_for_selector(".mh-wrap .mh-grid")
    time.sleep(1)
    f = M.Film(page, {"x": 0, "y": 0, "width": 1280, "height": 760}, 0.7)
    f.start()
    f.still(300)
    for hits in (1, 2, 1, 3):
        put(page, url, fed.step(2, hits), maker)
        time.sleep(0.4)
        f.run(1900)
    f.still(500)
    f.save(path.replace("film-" + maker + ".png", maker + "-motion.gif"), False)


def main():
    out_dir, prefix, maker, what = os.path.abspath(sys.argv[1]), sys.argv[2], sys.argv[3], sys.argv[4]
    os.makedirs(out_dir, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="PAD-2573-")
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        proc, url = S.serve(tempfile.mkdtemp(dir=scratch))
        try:
            webui_shot.api(url, "ui.pick_manufacturer", maker)
            page = S.open_page(p, url, "1")
            page.set_default_timeout(8000)
            {"care": care, "slideout": slideout, "page": whole, "slidepage": slidepage, "film": film}[what](
                page, url, maker, os.path.join(out_dir, "%s_machine-health-%s-%s.png" % (prefix, what, maker)))
            page.context.browser.close()
        finally:
            proc.terminate()
            time.sleep(1)
            shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    main()
