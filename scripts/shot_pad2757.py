"""PAD-2757: Balance draws its search. Pictures, a film and checks of a recorded run, in a real browser.

    python scripts/shot_pad2757.py <repo> <out dir> <h-states.jsonl> [shots] [film] [check] [--prefix before|after]
                                   [--width 1440] [--theme light]

<h-states.jsonl> is what scripts/rig_pad2554.py --balance h:50 wrote: every state the page got while the emulator played.
Serves <repo> on scratch settings with the scratch Godzilla project of shot_pad2665.py and sends the page those states.
The film cuts the waits between plays short; what moves, moves at real speed. Nothing real is touched.
"""
import re
import json
import os
import shutil
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import shot_pad232 as S  # noqa: E402
import shot_pad2665 as P  # noqa: E402
import webui_shot  # noqa: E402
from shot_pad2294_motion import Film  # noqa: E402

LIVE = '''
@B.rpc
def shot_live(self, bot):
    self._bot_show = lambda: None                # the app would put the open mode's own last run back
    self.set(bot=dict(bot, open=page_of(self).open()[0], slug=page_of(self).open()[0]))


def put(self, saved, was=shot_put):
    self.__dict__.pop("_bot_show", None)
    return was(self, saved)


B.BotMixin.shot_live = shot_live
B.BotMixin.shot_put = B.rpc(put)
'''


def opt(name, default=""):
    return sys.argv[sys.argv.index(name) + 1] if name in sys.argv else default


def load(path):
    """The states of the balance (not of the plays after it), one per play that ended or stage that began."""
    with open(path, encoding="utf-8") as f:
        every = [json.loads(x)["bot"] for x in f]
    out, last = [], None
    for b in every:
        n = b.get("balance") or {}
        if not n:
            continue
        key = (n.get("stage"), n.get("round"), n.get("counted"), n.get("kind"), len(n.get("rows") or []))
        if key != last:
            out.append(b)
            last = key
        if n.get("kind") == "offer" and not b.get("busy"):
            break
    return out


def main():
    repo, out, states = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2]), load(sys.argv[3])
    todo = [x for x in ("shots", "film", "check") if x in sys.argv] or ["shots", "film", "check"]
    prefix = opt("--prefix", "after")
    sys.path.insert(0, repo)
    from pinball_decryptor.plugins.stern import block_modes as BM
    import rig_pad2554
    os.makedirs(out, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="PAD-2757-")
    project = S._project(scratch, "GZ 1.15 Pro Extract")
    program = rig_pad2554.programs("Maser cannon")["h"]
    slug = BM.new_blocks_mode(project, program["name"], example="ramps")[0]
    BM.save(project, slug, program)
    S.LAUNCHER = P.PUT.replace("from pinball_decryptor.webui import host", LIVE + "from pinball_decryptor.webui import host")
    proc, url = S._serve(repo, scratch, project)
    offer, bad, errors = states[-1], [], []
    assert offer["balance"]["kind"] == "offer", "the run ended without an offer"

    def api(name, *a):
        return webui_shot.api(url, name, *a)

    def check(what, ok):
        print("ok  " if ok else "BAD ", what, flush=True)
        if not ok:
            bad.append(what)

    def open_page(p, motion, reduced=False):
        browser = p.chromium.launch(channel="msedge")
        ctx = browser.new_context(viewport={"width": int(opt("--width", "1440")), "height": 1000},
                                  reduced_motion="reduce" if reduced else "no-preference")
        page = ctx.new_page()
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.add_init_script("try { localStorage.setItem('pad.log.open', '0'); } catch (e) {}")
        if motion == "film":
            page.clock.install()
        page.goto(url + ("&" if "?" in url else "?") + ("motion=1" if motion else ""))
        page.wait_for_function("window.__padReady === true", timeout=60000)
        page.wait_for_selector(".bk-vars", timeout=60000)
        if opt("--theme"):
            page.evaluate("(t) => { document.documentElement.classList.toggle('light', t === 'light'); }", opt("--theme"))
        tip = page.get_by_role("button", name="Got it")
        if tip.count():
            tip.first.click()
        time.sleep(1)
        return page

    def dialog(page):
        page.evaluate("async () => { (await import('/static/js/tabs/modes_bot.js')).openBot(); }")

    def numbers(page):
        return page.evaluate("""async () => { const p = (await import('/static/js/tabs/modes_blocks.js')).openProgram.pg.prog;
            return [p.seconds, JSON.stringify(p).match(/"op":">=".*?"b":.*?"v":(\\d+)/)[1] * 1]; }""")

    # the box the checks follow: the seconds when the offer changes them, else the count the mode asks for
    SECONDS = ".bk-at-seconds input" if any(r["key"] == "seconds" for r in offer["balance"]["rows"]) else \
        '[data-bk-slot$="/cond/b"] input'
    playing = [b for b in states if b["balance"]["stage"] == "play" and b["balance"].get("counted")]
    last = playing[-1]["balance"]["round"]
    mid = [b for b in playing if b["balance"]["round"] == last]
    mid = mid[len(mid) * 2 // 3]
    try:
        from playwright.sync_api import sync_playwright
        api("ui.select_tab", "modes")
        time.sleep(2)
        api("modes.select", slug, "code")
        time.sleep(1)
        with sync_playwright() as p:
            if "shots" in todo:
                page = open_page(p, False)
                for name, b in (("balance-running", mid), ("balance-offer", offer)):
                    api(*(("modes.shot_live", b) if b is mid else ("modes.shot_put", b)))
                    if b is mid:
                        dialog(page)
                    time.sleep(1.2)
                    page.screenshot(path=os.path.join(out, "%s_%s.png" % (prefix, name)))
                page.context.browser.close()
            if "film" in todo:
                film(open_page(p, "film"), api, dialog, states, os.path.join(out, prefix + "_balance-run-motion.gif"))
            if "check" in todo:
                checks(p, api, open_page, dialog, numbers, check, states, mid, offer, SECONDS)
        print("page errors:", errors, flush=True)
        return len(errors) + len(bad)
    finally:
        proc.terminate()
        webui_shot.stop_all()
        shutil.rmtree(scratch, ignore_errors=True)


def film(page, api, dialog, states, path):
    f = Film(page, {"x": 230, "y": 0, "width": 1210, "height": 1000}, 0.66)
    api("modes.shot_live", states[0])
    dialog(page)
    time.sleep(1)
    f.start()
    last, n = None, 0
    for b in states[:-1]:
        bal = b["balance"]
        new = (bal["stage"], bal["round"], bool(bal.get("counted"))) != last
        last = (bal["stage"], bal["round"], bool(bal.get("counted")))
        n = 0 if new else n + 1
        if bal["stage"] not in ("first", "search", "play") or not new and n % 3 and bal.get("counted") != bal.get("plays"):
            continue
        api("modes.shot_live", b)
        time.sleep(0.15)
        page.clock.run_for(20)
        f.run(1000 if new and bal["stage"] == "play" and not bal.get("counted") else 600 if new else 240, 40)
    f.run(900, 40)
    api("modes.shot_put", states[-1])
    f.until("!!document.querySelector('.bot-offer')")
    f.run(900, 20)
    f.still(1800)
    at = f.over(page.get_by_role("button", name="Accept", exact=True))
    f.move(*at)
    f.still(500)
    f.click(*at)
    f.until("!document.querySelector('.bot-offer')")
    f.run(1500, 40)
    f.still(2000)
    f.save(path, False)
    for i in range(0, len(f.frames), max(1, len(f.frames) // 24)):
        f.frames[i][0].save(path.replace(".gif", "-%03d.png" % i).replace(os.path.basename(path)[:5], "strip", 1))
    page.context.browser.close()


def checks(p, api, open_page, dialog, numbers, check, states, mid, offer, SECONDS):
    def turn(page):
        return page.evaluate("""() => { const m = new DOMMatrix(getComputedStyle(document.querySelector('.bal-needle')).transform);
            return Math.atan2(m.b, m.a) * 180 / Math.PI; }""")

    def want(b):
        n = b["balance"]
        a, c = n["rate"] if n["kind"] == "offer" else (n["finished"], n["counted"])
        return 180.0 * a / c - 90

    def knobs(page):
        return page.evaluate("() => [...document.querySelectorAll('.bal-knob')].map((e) => Math.round(parseFloat(e.style.left)))")
    values = {r["key"]: r["now"] for r in offer["balance"]["rows"]}
    page = open_page(p, True)
    was = numbers(page)
    now = [values.get("seconds", was[0]), next((v for k, v in values.items() if k.startswith("var:")), was[1])]
    i = 0 if "seconds" in SECONDS else 1
    api("modes.shot_live", mid)
    dialog(page)
    time.sleep(1.5)
    check("the needle stands at the plays so far: %.1f, %.1f" % (turn(page), want(mid)), abs(turn(page) - want(mid)) < 0.5)
    marks, at = page.locator(".bal-miss").count(), knobs(page)
    page.keyboard.press("Escape")
    time.sleep(0.5)
    dialog(page)
    time.sleep(1.5)
    check("hidden and opened again, the marks and knobs are there: %d %s" % (marks, at),
          page.locator(".bal-miss").count() == marks and knobs(page) == at)
    page.evaluate("""() => { window.__flew = []; const was = Element.prototype.animate;
        Element.prototype.animate = function (k, o) { if (this.dataset && this.dataset.fly) window.__flew.push([this.dataset.fly, k[0].transform || 'fade']); return was.call(this, k, o); }; }""")
    top = "(s) => { const r = document.querySelector(s).getBoundingClientRect(); return [r.left, r.top]; }"
    old = page.evaluate(top, ".bal-track")
    api("modes.shot_put", offer)
    page.wait_for_selector(".bot-offer")
    first = turn(page)
    time.sleep(1.2)
    flew = page.evaluate("() => window.__flew")
    print("    flew:", flew)
    new = page.evaluate(top, ".bot-offer .bal-track")
    went = [float(v) for v in re.findall(r"-?[\d.]+(?=px)", next(t for k, t in flew if k.startswith("track")))]
    check("a slider takes off from where it stood (%s, went %s)" % ([round(o - n) for o, n in zip(old, new)], went),
          all(abs(o - n - w) < 3 for o, n, w in zip(old, new, went)))
    check("the offer's rows come from the sliders", any("translate" in k for _n, k in flew) and len(flew) >= 1 + 3 * len(values))
    check("the needle starts from where it stood (%.1f) and ends on the offer's %.1f" % (first, turn(page)),
          abs(first - want(mid)) < 25 and abs(turn(page) - want(offer)) < 0.5)

    def roll_of(act):
        page.evaluate("""(sel) => { const el = document.querySelector(sel); window.__seen = [el.value];
            const t = () => { if (window.__seen.at(-1) !== el.value) window.__seen.push(el.value); window.__raf = requestAnimationFrame(t); }; t(); }""", SECONDS)
        act()
        time.sleep(2.4)
        return page.evaluate("() => { cancelAnimationFrame(window.__raf); return window.__seen; }")

    def accept():
        page.get_by_role("button", name="Accept", exact=True).click()
    seen = roll_of(accept)
    print("    the box showed:", seen)
    check("the number rolled and landed", len(seen) > 3 and seen[-1] == str(now[i]) and numbers(page) == now)
    check("the window is back", page.evaluate("() => getComputedStyle(document.querySelector('.bot-dlg')).opacity") == "1")
    check("nothing is left rolling", page.locator("[data-rolling]").count() == 0)
    page.keyboard.press("Escape")
    time.sleep(0.4)
    page.locator(".bk-vars").first.click()
    page.keyboard.press("Control+z")
    time.sleep(1)
    check("one Undo takes it back: %s" % numbers(page), numbers(page) == was and page.input_value(SECONDS) == str(was[i]))

    def again(after):
        api("modes.shot_put", offer)
        dialog(page)
        page.wait_for_selector(".bot-offer")
        accept()
        time.sleep(0.25)
        after()
        time.sleep(2)
    # a box clicked half way through, then left: the whole new value is in it and in the mode
    again(lambda: page.evaluate("(s) => { const e = document.querySelector(s); e.focus(); window.__mid = e.value; e.blur(); }", SECONDS))
    check("a box entered and left on the way saves the new value (%s)" % page.evaluate("window.__mid"),
          numbers(page) == now and page.input_value(SECONDS) == str(now[i]))
    page.keyboard.press("Escape")
    time.sleep(0.4)
    page.locator(".bk-vars").first.click()
    page.keyboard.press("Control+z")
    time.sleep(1)
    api("modes.shot_put", offer)
    page.context.browser.close()

    page = open_page(p, True, reduced=True)
    api("modes.shot_live", mid)
    dialog(page)
    time.sleep(0.6)
    nxt = next(b for b in states[states.index(mid) + 1:] if b["balance"].get("counted"))
    api("modes.shot_live", nxt)
    page.wait_for_function("(w) => document.querySelector('.bal-val').textContent === w",
                           arg="%d of %d" % ((nxt["balance"]["finished"], nxt["balance"]["counted"])))
    page.wait_for_timeout(40)
    check("reduced motion: the needle is there at once", abs(turn(page) - want(nxt)) < 0.5)
    api("modes.shot_put", offer)
    page.wait_for_selector(".bot-offer")
    seen = roll_of(accept)
    print("    the box showed:", seen)
    check("reduced motion: the number changes at once", seen == [str(was[i]), str(now[i])])
    page.context.browser.close()


if __name__ == "__main__":
    sys.exit(main())
