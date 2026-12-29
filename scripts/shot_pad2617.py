"""PAD-2617: the drawn controller, and the drawn cabinet for remote buttons: stills, GIFs and checks in the page.

    python scripts/shot_pad2617.py <out dir> [--prefix before|after] [--only <name>] [--theme light] [--width 900]
    python scripts/shot_pad2617.py <out dir> --film        the two GIFs, on their own so nothing slows the page

The real app on scratch settings with a stand-in controller and machine (shot_pad2617_host.py).  No real machine is
asked: the address is a documentation one.  "after" also checks what lights and records the motion.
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
import time

import webui_shot

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
AT = "192.0.2.77"
KEY = ["ssh-ed25519", "AAAAC3NzaC1lZDI1NTE5AAAAIPADshotPADshotPADshotPADshotPADshotPADshotPADs"]
MID = ("import sys; from pinball_decryptor.core import pad_ssh_key as K;"
       "K._save_machines(sys.argv[1], [K._entry({'address': sys.argv[1], 'host_key': sys.argv[2:4], 'game': sys.argv[4]})])")
CONTROLS = "lt rt lb rb a b x y start back up down left right ls rs".split()
#: name -> (maker, the controller's name or "")
SHOTS = {"controller-card": ("stern", "Xbox controller"), "controller-playstation": ("jjp", "PlayStation controller"),
         "remote-buttons-jjp": ("jjp", ""), "remote-buttons-stern": ("stern", ""),
         "remote-buttons-cgc": ("cgc", ""), "my-machines-remote": ("stern", ""), "my-machines-remote-jjp": ("jjp", "")}


class Film:
    """The page's own frames, with their own times."""
    def __init__(self, page):
        self.done, self.frames, self.cdp = False, [], page.context.new_cdp_session(page)
        self.cdp.on("Page.screencastFrame", self._frame)
        self.cdp.send("Page.startScreencast", {"format": "jpeg", "quality": 95, "everyNthFrame": 1})

    def _frame(self, e):
        self.frames.append((e["metadata"]["timestamp"], e["data"]))
        if not self.done:
            self.cdp.send("Page.screencastFrameAck", {"sessionId": e["sessionId"]})

    def save(self, box, path):
        """The part of the page in *box*, at the speed it ran, at most 20 pictures a second."""
        from PIL import Image
        self.done = True
        self.cdp.send("Page.stopScreencast")
        pics, times = [], []
        for when, data in self.frames:
            if times and when - times[-1] < 0.045:
                continue
            im = Image.open(io.BytesIO(base64.b64decode(data))).convert("RGB")
            pics.append(im.crop([int(v) for v in (box["x"] - 8, box["y"] - 8, box["x"] + box["width"] + 8,
                                                  box["y"] + box["height"] + 8)]))
            times.append(when)
        # one palette for all of them, from a strip that holds the lit colours too
        some = pics[::max(1, len(pics) // 12)][:14]
        high = some[0].height * len(some)
        strip = Image.new("RGB", (some[0].width, high + 120))
        for x in range(strip.width):                    # the lit colours' own shades: a few lit dots win no place by size
            for i, c in enumerate(((232, 163, 61), (240, 112, 95), (139, 145, 150))):
                strip.paste(tuple(int(36 + (v - 36) * (x // 24 + 1) / (strip.width // 24 + 1)) for v in c),
                            (x, high + 40 * i, x + 1, high + 40 * i + 40))
        for i, im in enumerate(some):
            strip.paste(im, (0, i * im.height))
        pal = strip.quantize(128)
        pics = [im.quantize(palette=pal, dither=Image.Dither.NONE) for im in pics]
        ms = [max(20, round((q - p) * 100) * 10) for p, q in zip(times, times[1:])] + [1200]
        pics[0].save(path, save_all=True, append_images=pics[1:], duration=ms, loop=0)
        print("gif", os.path.basename(path), len(pics), "pictures", sum(ms) / 1000.0, "s",
              os.path.getsize(path) // 1024, "KB", flush=True)


def lit(page):
    return page.evaluate("[...document.querySelectorAll('.pa-part.lit')].map(e => e.dataset.part)")


def shoot(a, name, pw):
    maker, pad = SHOTS[name]
    scratch = tempfile.mkdtemp(prefix="PAD-2617_")
    cfg = os.path.join(scratch, "cfg")
    os.makedirs(os.path.join(cfg, "pinball_decryptor"))
    game = "godzilla" if maker == "stern" else "wonka"
    env = {"PYTHONPATH": site.getusersitepackages(), "PAD_SHOT_ONLINE": AT, "PAD_TITLE_CACHE": os.path.join(scratch, "t"),
           "PAD_SPACE_KEEPER": "0", "PAD_DISK_GIVEBACK": "0",
           "PAD2617": json.dumps({"repo": REPO, "dir": scratch, "maker": maker, "pad": pad})}
    subprocess.run([sys.executable, "-c", MID, AT, *KEY, game], cwd=REPO, check=True,
                   env=dict(os.environ, APPDATA=cfg, XDG_CONFIG_HOME=cfg))
    settings = os.path.join(scratch, "in.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "getting_started_at_launch": False, "last_manufacturer": maker,
                   "theme": a.theme, "machines": [{
                       "id": "pad2617row01", "name": game.title(), "manufacturer": maker, "added": "", "card": "",
                       "size": 0, "print": "", "sidx": "", "label": "", "official": False, "address": AT}]}, f)

    def say(which, text):
        tmp = os.path.join(scratch, which + ".new")
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(text)
        for _ in range(50):
            try:
                return os.replace(tmp, os.path.join(scratch, which + ".txt"))
            except PermissionError:                     # the app is reading it
                time.sleep(0.002)
    say("pad", "")
    say("machine", "open")
    proc, url = webui_shot.start_server(settings, scratch, extra_env=env,
                                        app_cmd=[sys.executable, os.path.join(HERE, "shot_pad2617_host.py")])
    ask = lambda m, *args: webui_shot.api(url, m, *args)                                                # noqa: E731
    errors, bad = [], []
    after = a.prefix.startswith("after")
    out = lambda n, ext="png": os.path.join(a.out, "%s_%s.%s" % (a.prefix, n, ext))                      # noqa: E731

    def check(ok, *what):
        print("ok  " if ok else "BAD ", name, *what, flush=True)
        if not ok:
            bad.append(what)
    try:
        ask("ui.pick_manufacturer", maker)
        browser = pw.chromium.launch(channel="msedge")
        page = browser.new_page(viewport={"width": a.width, "height": 1000})
        page.set_default_timeout(12000)
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.add_init_script("localStorage.setItem('pad.hint.mymachines', '1');localStorage.setItem('pad.log.open', '0');"
                             "localStorage.setItem('pad.colorbar.open', '0')")
        page.goto(url + ("&" if "?" in url else "?") + "motion=1")      # a driven page stands still otherwise
        page.wait_for_function("window.__padReady === true", timeout=60000)

        rest = lambda s: page.wait_for_timeout(s * 1000)      # not time.sleep: the film needs its frames taken in     # noqa: E731

        def still(box, n=name):
            box.scroll_into_view_if_needed()
            rest(0.3)
            snap(box, n)

        def snap(box, n):
            b = box.bounding_box()
            page.screenshot(path=out(n), clip={"x": max(0, b["x"] - 12), "y": max(0, b["y"] - 12),
                                               "width": b["width"] + 24, "height": min(b["height"] + 24, 960)})
            print("shot", n, flush=True)

        def until(want, s=3.0):
            end = time.time() + s
            while time.time() < end:
                if lit(page) == want:
                    return True
                rest(0.01)
            return False

        if pad:
            ask("ui.select_tab", "emulate" if maker == "stern" else "emulate_" + maker)
            card = page.locator(".gpad").first
            card.wait_for()
            page.get_by_text(pad).first.wait_for()
            say("pad", "rt")
            time.sleep(0.5)
            if not a.film:
                still(card)
            say("pad", "")
            if after:
                card.scroll_into_view_if_needed()
                time.sleep(0.5)
                box = card.bounding_box()
                film = Film(page) if a.film else None
                check(until([]), "nothing lit at rest")
                for c in CONTROLS:
                    say("pad", c)
                    check(until([c]), "only", c, "lights", lit(page))
                    rest(0.25)
                    say("pad", "")
                    check(until([]), c, "goes out")
                say("pad", "lt rt")
                check(until(["lt", "rt"]), "two at once")
                say("pad", "")
                until([])
                rest(0.4)
                for k, c in enumerate(("a", "lb", "x", "start")):
                    page.evaluate("""() => { window.__saw = {}; const t = performance.now(); (function look() {
                        for (const e of document.querySelectorAll('.pa-part.lit')) (window.__saw[e.dataset.part] ||= []).push(performance.now());
                        if (performance.now() - t < 900) requestAnimationFrame(look) })() }""")
                    say("pad", "tap " + c)
                    rest(1.0)
                    saw = page.evaluate("Object.entries(window.__saw).map(([k, v]) => [k, Math.round(v[v.length-1] - v[0])])")
                    check([s[0] for s in saw] == [c] and saw[0][1] >= 100, "a 4 ms tap shows", saw)
                say("pad", "")
                if film:
                    film.save(box, out("controller-card-motion", "gif"))
                    browser.close()
                    return 1 if bad else 0
                page.locator(".pa-part[data-part=x]").click()
                page.locator(".gpad-row.picked").wait_for()
                check(page.locator(".gpad-row.picked .gpad-name").inner_text().startswith("X"), "a click picks its row")
                still(card, name + "-buttons")
                say("pad", "gone")
                page.get_by_text("Not found").first.wait_for()
                check(page.locator(".pa-pad.away").count() == 1, "drawn faint with no controller")
        else:
            if name.startswith("my-machines"):
                page.locator(".sx-mach-open").first.click()
                page.wait_for_selector("[aria-label='My machines']", timeout=20000)
                ask("shellx.machines_remote", AT, True, "details")
                box = page.locator(".mach-remote").first
            else:
                ask("ui.select_tab", "network")
                ask("network.set_address", AT)
                ask("network.open_sub", "screen")
                box = page.locator(".goto-net-service" if maker == "cgc" else ".goto-net-screen").first
            box.wait_for()
            time.sleep(3)
            if not after:
                still(box)
            else:
                cab = box.locator(".pa-cab")
                cab.scroll_into_view_if_needed()
                rest(0.5)
                b = box.locator(".pa-remote").bounding_box()
                film = Film(page) if a.film else None
                keys = "back minus plus enter".split() + ([] if maker in ("stern", "cgc") else ["start", "left", "right"])
                check(sorted(page.evaluate("[...document.querySelectorAll('.pa-cab .pa-part')].map(e => e.dataset.part)")) == sorted(keys),
                      "draws the buttons this maker takes, and no other")
                cls = lambda k: page.locator(".pa-cab .pa-part[data-part=%s]" % k).get_attribute("class")   # noqa: E731
                for how, end in (("open", "ok"), ("closed", "no"), ("full", "no")):
                    say("machine", how)
                    for k in keys if how == "open" else keys[-1:]:
                        page.evaluate("""k => { window.__saw = []; const mine = window.__saw; (function look() {
                            for (const e of document.querySelectorAll('.pa-cab .pa-part')) for (const c of ['sent', 'lit', 'no'])
                              if (e.classList.contains(c)) { const s = e.dataset.part + ' ' + c;
                                if (window.__saw[window.__saw.length-1] !== s) window.__saw.push(s) }
                            if (mine === window.__saw) requestAnimationFrame(look) })() }""", k)
                        page.locator(".pa-cab .pa-part[data-part=%s]" % k).click()
                        if how == "open" and k == keys[-1] and not film:
                            until([k])
                            still(box)
                        if end == "no":
                            page.wait_for_function("document.querySelector('.pa-cab .pa-part.no')")
                            rest(0.4)                   # past the colour's own change, with the pointer still on it
                            red = page.evaluate("""() => { const p = document.querySelector('.pa-cab .pa-part.no .pa-key');
                                if (!p) return 'gone'; const d = document.createElement('i'); d.style.color = 'var(--err)';
                                document.body.append(d); const c = getComputedStyle(d).color; d.remove();
                                return getComputedStyle(p).stroke === c ? 'red' : getComputedStyle(p).stroke }""")
                            if how == "closed" and not film:
                                snap(box, name + "-door-shut")
                            check(red == "red", "a refusal is red under the pointer", red)
                        page.wait_for_function("window.__saw.length >= 2 && !document.querySelector('.pa-cab .pa-part:is(.sent, .lit, .no)')")
                        rest(0.3)
                        saw = page.evaluate("window.__saw")
                        check(saw == [k + " sent", k + (" lit" if end == "ok" else " no")], how, k, saw)
                        check(not lit(page), "goes out")
                if film:
                    film.save(b, out("remote-buttons-motion", "gif"))
                    browser.close()
                    return 1 if bad else 0
                say("machine", "open")
                # pressed from the keyboard, and with the plain button
                page.locator(".pa-cab .pa-part[data-part=plus]").focus()
                page.keyboard.press("Enter")
                check(until(["plus"]), "Enter on a drawn button presses it")
                until([])
                box.get_by_role("button", name="Enter", exact=True).first.click()
                check(until(["enter"]), "the plain button lights the drawing too")
        wide = page.evaluate("document.documentElement.scrollWidth - innerWidth")
        check(wide <= 0, "nothing runs off the page", wide)
        check(not errors, "no page errors", errors)
        browser.close()
    finally:
        proc.kill()
        proc.wait()
        shutil.rmtree(scratch, ignore_errors=True)
    return 1 if bad else 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("--prefix", default="after")
    ap.add_argument("--only", default="")
    ap.add_argument("--theme", default="dark")
    ap.add_argument("--film", action="store_true")
    ap.add_argument("--width", type=int, default=1440)
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    if a.only:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw:
            sys.exit(shoot(a, a.only, pw))
    # each has an app and scratch settings of its own, so they run side by side
    runs = [subprocess.Popen([sys.executable, os.path.abspath(__file__), a.out, "--prefix", a.prefix, "--only", name,
                              "--theme", a.theme, "--width", str(a.width)] + ["--film"] * a.film)
            for name in (("controller-card", "remote-buttons-jjp") if a.film else SHOTS)]
    sys.exit(max(r.wait() for r in runs))


if __name__ == "__main__":
    main()
