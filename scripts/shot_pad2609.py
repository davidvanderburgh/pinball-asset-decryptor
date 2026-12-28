"""PAD-2609 shots: the project's own lamp colors on the Play options tab.

    python scripts/shot_pad2609.py <repo to run> <out dir> --card <Godzilla LE card image> --prefix before|after

Serves <repo> on scratch settings with a scratch Stern project whose card is <card> (only read). With --prefix after it
picks colors through the page, prints ok / FAIL a line per check, and shoots them on the playfield picture.
"""
import json
import os
import site
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402
from shot_pad2265 import LAUNCHER  # noqa: E402

PICKS = {"red": "#00b4a0", "yellow": "#ff5aa0", "white": "#ffb060"}


def main():
    repo, out = (os.path.abspath(a) for a in sys.argv[1:3])
    arg = lambda k, d="": sys.argv[sys.argv.index(k) + 1] if k in sys.argv else d       # noqa: E731
    card, prefix = os.path.abspath(arg("--card")), arg("--prefix", "after")
    os.makedirs(out, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad2609-")
    project = os.path.join(scratch, "Godzilla Retheme")
    os.makedirs(os.path.join(project, "images"))
    with open(os.path.join(project, ".extract_source.json"), "w", encoding="utf-8") as f:
        json.dump({"input_path": card, "input_name": os.path.basename(card), "card_version": arg("--version", "1.17.0")}, f)
    launcher = os.path.join(scratch, "launch.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % repo)
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern",
                   "manufacturers": {"stern": {"extract_output": project, "write_assets": project,
                                               "write_original": card, "extract_input": "", "era": "spike2"}}}, f)
    _proc, url = webui_shot.start_server(
        settings, scratch, app_cmd=[sys.executable, launcher],
        extra_env={"PYTHONPATH": site.getusersitepackages(), "PAD_UI_NO_RIG": "1", "PAD_UI_NO_PREREQS": "1",
                   "PAD_TITLE_CACHE": os.path.join(scratch, "titles")})
    api = lambda m, *a: webui_shot.api(url, m, *a)                  # noqa: E731
    bad = []

    def ok(what, good, got=""):
        print("ok  " if good else "FAIL", what, "" if good else got, flush=True)
        if not good:
            bad.append(what)

    def kept():
        try:
            with open(os.path.join(project, ".staged_changes.json"), encoding="utf-8") as f:
                return json.load(f).get("lamp_colours")
        except OSError:
            return None

    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        page = p.chromium.launch(channel="msedge").new_page(viewport={"width": 1400, "height": 1250})
        page.set_default_timeout(20000)
        page.on("pageerror", lambda e: ok("no page error", False, str(e)))
        page.add_init_script("try { localStorage.setItem('pad.log.open', '0');"
                             " localStorage.setItem('pad.colorbar.open', '0'); } catch (e) {}")
        page.goto(url)
        page.wait_for_function("window.__padReady === true", timeout=60000)
        api("ui.pick_manufacturer", "stern")
        api("ui.set_era", "spike2")
        api("ui.select_tab", "playopts")
        page.wait_for_selector(".goto-colour_blind", state="attached", timeout=60000)
        time.sleep(1.5)
        for _ in range(4):
            got = page.get_by_role("button", name="Got it")
            if got.count():
                got.first.click()
                time.sleep(0.3)

        def shoot(name, at):
            page.locator(at).first.scroll_into_view_if_needed()
            page.mouse.move(2, 2)
            time.sleep(0.8)
            page.screenshot(path=os.path.join(out, "%s_%s.png" % (prefix, name)))

        if prefix == "before":
            shoot("play_options", ".goto-colour_blind")
            os._exit(0)
        page.locator(".goto-lamp_colours input[type=checkbox]").first.click()
        page.wait_for_selector(".lampc-pf .pf-art", state="attached", timeout=90000)
        for k, v in PICKS.items():
            page.locator('.lampc-row[data-colour="%s"] input[type=color]' % k).fill(v)
            time.sleep(0.6)
        until = time.time() + 20
        while (kept() or {}).get("map") != PICKS and time.time() < until:
            time.sleep(0.3)
        ok("the colors are kept", kept() == {"on": True, "map": PICKS}, kept())
        lit = page.evaluate("[...document.querySelectorAll('.lampc-pf circle.lit')].map((c) => c.style.fill)")
        ok("inserts are lit", len(lit) > 10, len(lit))
        ok("the picks show on the playfield", all("rgb(%d, %d, %d)" % tuple(bytes.fromhex(v[1:])) in lit
                                                 for v in PICKS.values()), sorted(set(lit)))
        ok("no game red is left", "rgb(255, 0, 0)" not in lit)
        shoot("play_options", ".goto-lamp_colours")
        page.locator(".lampc-pf button", has_text="Game").first.click()
        time.sleep(0.6)
        lit = page.evaluate("[...document.querySelectorAll('.lampc-pf circle.lit')].map((c) => c.style.fill)")
        ok("the game's own colors on the switch", "rgb(255, 0, 0)" in lit)
        page.locator('.lampc-row[data-colour="yellow"] button').first.click()
        time.sleep(1.5)
        ok("one color put back", "yellow" not in (kept() or {}).get("map", {}), kept())
        rows = api("write.refresh") if "--write" in sys.argv else None
        if rows is not None:
            print(rows)
        page.locator(".goto-lamp_colours input[type=checkbox]").first.click()
        time.sleep(1.5)
        ok("unticked, the colors are remembered", (kept() or {}).get("on") is False and (kept() or {}).get("map"), kept())
    os._exit(1 if bad else 0)


if __name__ == "__main__":
    main()
