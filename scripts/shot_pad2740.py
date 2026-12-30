"""PAD-2740 proof shots and checks: a light of one color has a brightness in the Blocks editor.

    python scripts/shot_pad2740.py <repo to run> <out dir> --prefix before|after
        [--mono-card <James Bond 60th 1.11 .raw>]

Without --mono-card the Godzilla half, with it the other one: run the two side by side.

Serves <repo> on scratch settings. On the Godzilla LE 1.16 card, a mode that lights one-color lights and color lights:
<prefix>_light-blocks.png. On a card whose every light has one color, a Run the light show block with its own steps:
<prefix>_show-steps.png, and the Light shows view: <prefix>_light-shows.png. With --prefix after it also works the
controls in the real page and prints ok / FAIL a line per check. Nothing is built.
"""
import json
import os
import re
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import shot_pad2268 as S  # noqa: E402

LIT = {"op": "light_shot", "color": "#ffd000", "pattern": "blink", "rate": None}
PROGRAM = {"name": "MONSTER RUSH", "seconds": 30, "hud": {"on": True, "line": "GO"}, "scripts": [
    {"hat": {"kind": "mode_start"}, "do": [
        {**LIT, "shot": "Powerline center", "color": "#404040"}, {**LIT, "shot": "Maser target", "color": "#ffffff", "pattern": "pulse"},
        {**LIT, "shot": "", "insert": "LOWER PLAYFIELD GI-WHT(X9)", "color": "#000000"},
        {**LIT, "shot": "Left ramp"}]},
    {"hat": {"kind": "shot", "shot": "Left ramp", "when": "idle"}, "do": [
        {"op": "light_mode", "shot": "Powerline left", "insert": "", "color": "#808080", "pattern": "blink",
         "solid": "MASER", "solid_color": "#ffffff"},
        {"op": "start_mode"}]}]}
STEPS = [{"fx": "burst", "ms": 800, "a": "#ffffff", "b": "#404040", "at": "center", "rate": 0, "gi": "keep"},
         {"fx": "pulse", "ms": 900, "a": "#808080", "b": "#000000", "at": "center", "rate": 0, "gi": "keep"}]
MONO = {"name": "MONSTER RUSH", "seconds": 30, "hud": {"on": True, "line": "GO"},
        "shows": [{"name": "GLOW", "steps": STEPS, "repeat": 1}],
        "scripts": [{"hat": {"kind": "mode_start"}, "do": [{"op": "show", "show": "own", "steps": STEPS}]}]}


def main():
    from playwright.sync_api import sync_playwright
    a = sys.argv[1:]
    prefix = a[a.index("--prefix") + 1]
    repo, out = (os.path.abspath(x) for x in a[:2])
    bad = []

    def ok(what, good, got=""):
        print("ok  " if good else "FAIL", what, "" if good else got, flush=True)
        if not good:
            bad.append(what)

    def row(page, word, n=0):
        return page.locator(".bk-ws .bk-w").filter(has_text=re.compile("^%s$" % word)).nth(n).locator("xpath=..")

    def saved(project, slug, get, want):
        """``get`` of the mode's scripts as saved, once it is ``want`` (3 s at most)"""
        path, end = os.path.join(project, "modes", slug, "blocks.json"), time.time() + 3
        while True:
            try:
                with open(path, encoding="utf-8") as f:
                    got = get(json.load(f)["scripts"])
            except ValueError:                          # read half written
                got = None
            if got == want or time.time() > end:
                return got
            time.sleep(0.1)

    def fill(box, text):
        box.fill(text)
        box.press("Enter")
        time.sleep(0.5)

    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1500, "height": 1100})
            page.on("pageerror", lambda e: ok("no page error", False, str(e)))
            if "--mono-card" not in a:
                api, url, project, _settings = S.serve(repo)
                slug = S.open_blocks(page, api, url, PROGRAM)
                page.locator(".bk-ws .bk-w").filter(has_text=re.compile("^(Light|Run the light show)$")).first.evaluate(
                    "(e) => e.closest('.bk-script, .bk-hat').scrollIntoView({block: 'center'})")
                S.shot(page, out, prefix, "light-blocks")
                if prefix == "after":
                    box = lambda r: r.locator("input.bk-level, .bk-level input")            # noqa: E731
                    r = row(page, "Light", 0)
                    ok("a dim light shows its percent", box(r).input_value() == "25", box(r).input_value())
                    ok("it has no color to pick", r.locator("input[type=color]").count() == 0)
                    fill(box(r), "60")
                    first = lambda t: t[0]["do"][0]                                         # noqa: E731
                    got = saved(project, slug, lambda t: first(t)["color"], "#999999")
                    ok("60 % is kept", got == "#999999", got)
                    fill(box(r), "250")
                    ok("over 100 is 100", box(r).input_value() == "100", box(r).input_value())
                    fill(box(r), "0")
                    ok("0 is off", box(r).count() == 0 and saved(project, slug, lambda t: first(t)["color"], "#000000") == "#000000")
                    r.locator("select").nth(1).select_option("on")
                    time.sleep(0.5)
                    want = {**LIT, "shot": "Powerline center", "color": "#ffffff"}
                    got = saved(project, slug, first, want)
                    ok("on again is 100 %, still blinking", box(r).input_value() == "100" and got == want, got)
                    ok("an off light has no box", box(row(page, "Light", 2)).count() == 0)
                    r = row(page, "Light", 3)
                    ok("a color light keeps its color", r.locator("input[type=color]").count() == 1 and box(r).count() == 0)
                    r = row(page, "Light the mode at")
                    ok("Light the mode at has two", box(r).count() == 2 and box(r).nth(0).input_value() == "50", box(r).count())
                    fill(box(r).nth(1), "30")
                    want = ("#808080", "#4d4d4d")
                    got = saved(project, slug, lambda t: (t[1]["do"][0]["color"], t[1]["do"][0]["solid_color"]), want)
                    ok("the held one is kept", got == want, got)
            else:
                card = a[a.index("--mono-card") + 1]
                api, url, project, _settings = S.serve(repo, card, "1.11.0")
                slug = S.open_blocks(page, api, url, MONO)
                page.locator(".bk-ws .bk-w").filter(has_text=re.compile("^(Light|Run the light show)$")).first.evaluate(
                    "(e) => e.closest('.bk-script, .bk-hat').scrollIntoView({block: 'center'})")
                S.shot(page, out, prefix, "show-steps")
                if prefix == "after":
                    st = page.locator(".bk-step")
                    ok("a step has two brightnesses, no color", st.nth(0).locator(".bk-level input, input.bk-level").count() == 2
                       and st.nth(0).locator("input[type=color]").count() == 0)
                    fill(st.nth(0).locator(".bk-level input, input.bk-level").nth(1), "10")
                    want = ("#ffffff", "#1a1a1a")
                    got = saved(project, slug, lambda t: tuple(t[0]["do"][0]["steps"][0][k] for k in "ab"), want)
                    ok("the step keeps it", got == want, got)
                page.get_by_text("Light shows", exact=True).first.click()
                time.sleep(4)
                S.shot(page, out, prefix, "light-shows")
    finally:
        S.webui_shot.stop_all()
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
