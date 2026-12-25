"""PAD-2521 proof shots and checks: a light of one color has On / Off in the Blocks editor, not a color.

    python scripts/shot_pad2521.py <repo to run> <out dir> --prefix before|after

Serves <repo> on scratch settings (shot_pad2268.serve, the Godzilla LE 1.16 card) with one blocks mode that lights
one-color lights and color lights, and shoots <prefix>_light-blocks.png. With --prefix after it also works the
switches in the real page and prints ok / FAIL a line per check. Nothing is built.
"""
import os
import re
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import shot_pad2268 as S  # noqa: E402

LIT = {"op": "light_shot", "color": "#ffd000", "pattern": "blink", "rate": None}
PROGRAM = {"name": "MONSTER RUSH", "seconds": 30, "hud": {"on": True, "line": "GO"}, "scripts": [
    {"hat": {"kind": "mode_start"}, "do": [
        {**LIT, "shot": "Powerline center"}, {**LIT, "shot": "Maser target", "color": "#000000"},
        {**LIT, "shot": "Left ramp"}]},
    {"hat": {"kind": "shot", "shot": "Left ramp", "when": "idle"}, "do": [
        {"op": "light_mode", "shot": "Powerline left", "insert": "", "color": "#ffd000", "pattern": "blink"},
        {"op": "start_mode"}]}]}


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

    api, url, _project, _settings = S.serve(repo)
    try:
        with sync_playwright() as p:
            page = p.chromium.launch(channel="msedge").new_page(viewport={"width": 1500, "height": 900})
            page.on("pageerror", lambda e: ok("no page error", False, str(e)))
            slug = S.open_blocks(page, api, url, PROGRAM)
            time.sleep(2)
            page.locator(".bk-script").first.scroll_into_view_if_needed()
            S.shot(page, out, prefix, "light-blocks")
            if prefix == "after":
                checks(page, api, slug, ok)
    finally:
        S.webui_shot.stop_all()
    sys.exit(1 if bad else 0)


def checks(page, api, slug, ok):
    # a row that starts with Light: its dropdowns' picks, its color pickers
    look = """() => [...document.querySelectorAll('.bk-ws .bk-w')].filter((w) => /^Light( the mode at)?$/.test(w.textContent.trim()))
        .map((w) => { const r = w.parentElement; return {colors: r.querySelectorAll('input[type=color]').length,
            picks: [...r.querySelectorAll('select')].map((x) => x.selectedOptions[0].textContent)}; })"""
    rows = lambda: page.evaluate(look)              # noqa: E731

    def pick(row, n, value):
        r = page.locator(".bk-ws .bk-w").filter(has_text=re.compile(r"^Light( the mode at)?$")).nth(row).locator("xpath=..")
        r.locator("select").nth(n).select_option(value)
        time.sleep(0.4)
        return rows()[row]
    got = rows()
    ok("a one-color shot is on, blinking", got[0] == {"colors": 0, "picks": ["Powerline center", "on", "blinking"]}, got[0])
    ok("one lit in black is off, no pattern", got[1] == {"colors": 0, "picks": ["Maser target", "off"]}, got[1])
    ok("a color shot keeps its color", got[2] == {"colors": 1, "picks": ["Left ramp", "blinking"]}, got[2])
    ok("Light the mode at has on / off too", got[3]["colors"] == 0 and got[3]["picks"][2] == "on", got[3])
    ok("no warning", "single white light" not in page.inner_text("body"))
    r = pick(0, 1, "off")
    ok("off hides the pattern", r["picks"] == ["Powerline center", "off"], r)
    r = pick(0, 1, "on")
    ok("on brings it back", r["picks"] == ["Powerline center", "on", "blinking"], r)
    r = pick(2, 0, "lamp:LOWER PLAYFIELD GI-WHT(X9)")
    ok("a white GI string has on / off", r["colors"] == 0 and r["picks"][1] == "on", r)
    r = pick(2, 0, "lamp:LEFT RAMP")
    ok("a color insert by name has its color", r["colors"] == 1, r)
    r = pick(2, 1, "off")
    ok("off by pattern still works on it", r["picks"] == ["LEFT RAMP", "off (dark)"], r)
    r = pick(2, 0, "lamp:MASER")
    ok("held off, moved to a one-color light: off", r["picks"] == ["MASER", "off"], r)
    r = pick(2, 1, "on")
    ok("then on: solid", r["picks"] == ["MASER", "on", "solid"], r)
    r = pick(3, 1, "RODAN")
    print("mode + RODAN", r, flush=True)
    r = pick(3, 1, "LEFT RAMP")
    ok("Light the mode with a color insert has a color", r["colors"] == 1, r)


if __name__ == "__main__":
    main()
