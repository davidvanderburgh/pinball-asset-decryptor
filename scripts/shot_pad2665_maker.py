"""PAD-2665: Accept and Undo on a maker's page, whose clock is in the mode's form, pressed in a real browser.

    python scripts/shot_pad2665_maker.py <out dir> <balance.json> [--game beetlejuice]

<balance.json> is what scripts/rig_pad2579.py <game> --balance 50 wrote. Scratch settings and a scratch modes folder; the
emulator is not started. One picture: after_balance-<game>.png.
"""
import importlib
import json
import os
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.dirname(HERE)] + ([os.environ["PAD_PWLIB"]] if os.environ.get("PAD_PWLIB") else [])
import rig_pad2579 as Q  # noqa: E402
import shot_pad2665 as P  # noqa: E402

R, api = Q.R, Q.webui_shot.api


def main():
    out, game = os.path.abspath(sys.argv[1]), Q.arg("--game", "beetlejuice")
    with open(sys.argv[2], encoding="utf-8") as f:
        offer = json.load(f)
    maker, label, stock = R.GAMES[game]
    ns, plugin, _core, env_name = R.MAKER[maker]
    scratch = tempfile.mkdtemp(prefix="pad2665-")
    own = {env_name: os.path.join(scratch, "modes"), "PAD_AUDIO": "0"}
    os.environ.update(own)
    M = importlib.import_module("pinball_decryptor.plugins." + plugin)
    folder = M.title_dir(label, seed=False)
    os.makedirs(folder, exist_ok=True)
    a, b, c = Q.pick(Q.switches(label))
    sys.argv += ["--balance", "50"]                          # the mode the run balanced
    Q.write_modes(M, maker, label, folder, a, b, c)
    launcher, settings = os.path.join(scratch, "launch.py"), os.path.join(scratch, "settings.json")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(P.PUT % R.REPO)
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": maker}, f)
    import site
    proc, url = Q.webui_shot.start_server(settings, scratch, app_cmd=[sys.executable, launcher], extra_env=dict(
        own, PYTHONPATH=site.getusersitepackages()))
    bad = []

    def seconds():
        return M.read_mode(label, "bot_h.mode")["seconds"]

    def check(what, want):
        for _ in range(20):
            if seconds() == want:
                break
            time.sleep(0.25)
        ok = seconds() == want
        print("ok  " if ok else "BAD ", what, "- the form says", seconds(), flush=True)
        bad.extend([] if ok else [what])
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            page = p.chromium.launch(channel="msedge").new_page(viewport={"width": 1440, "height": 1000})
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            api(url, "ui.pick_manufacturer", maker)
            api(url, "ui.set", "extract", "input", Q.safe(os.path.join(R.IMAGES, stock)))
            api(url, "ui.select_tab", "modes")
            time.sleep(3)
            api(url, "modes.%s_open" % ns, "bot_h.mode")
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0');"
                                 " localStorage.setItem('pad.hint.mymachines', '1'); } catch (e) {}")
            page.goto(url + ("&" if "?" in url else "?") + "motion=1")      # PAD-2757: the clock rolls in the form
            page.wait_for_function("window.__padReady === true", timeout=60000)
            page.wait_for_selector(".jjpm-blocks", timeout=20000)
            time.sleep(1)
            if "--settings" in sys.argv:                 # PAD-2757: with the view open that has the clock
                page.get_by_text("Settings", exact=True).first.click()
                time.sleep(1)
            api(url, "modes.shot_put", offer)
            page.evaluate("async () => { (await import('/static/js/tabs/modes_bot.js')).openBot(); }")
            page.wait_for_selector(".bot-offer", timeout=10000)
            time.sleep(0.6)
            page.screenshot(path=os.path.join(out, "after_balance-%s.png" % game))
            now = str(next(r["now"] for r in offer["balance"]["rows"] if r["key"] == "seconds"))
            check("nothing is changed by the offer", "40")
            page.evaluate("""() => { const s = '[data-bk-slot$="/cond/b"] input'; window.__seen = [];
                const t = () => { const v = (document.querySelector(s) || {}).value; if (window.__seen.at(-1) !== v) window.__seen.push(v);
                    requestAnimationFrame(t); }; t(); }""")
            page.get_by_role("button", name="Accept").first.click()
            check("Accept", now)
            time.sleep(2.5)
            seen = [x for x in page.evaluate("() => window.__seen") if x]
            last = str(next((r["now"] for r in offer["balance"]["rows"] if r["key"] != "seconds"), 0))
            print("ok  " if len(seen) > 3 and seen[-1] == last else "BAD ", "the count in the blocks rolled:", seen, flush=True)
            bad.extend([] if len(seen) > 3 and seen[-1] == last else ["roll"])
            page.keyboard.press("Escape")
            if "--settings" in sys.argv:
                return len(bad) + len(errors)
            page.locator(".jjpm-blocks").first.click(position={"x": 2, "y": 2})
            page.keyboard.press("Control+z")
            check("Undo", "40")
            page.keyboard.press("Control+y")
            check("Redo", now)
            api(url, "modes.%s_set" % ns, "seconds", "90")
            page.evaluate("""async () => { (await import('/static/js/tabs/modes_blocks.js')).openProgram.pg.edit(
                (d) => { d.vars.push({name: "later", reset: "mode"}); }); }""")
            time.sleep(1.5)
            check("a clock typed in later stays after an edit of the blocks", "90")
            if "later" not in json.dumps(M.read_blocks(label, "bot_h.mode")):
                bad.append("edit")
                print("BAD  the edit was not saved")
            print("page errors:", errors)
            return len(bad) + len(errors)
    finally:
        proc.terminate()


if __name__ == "__main__":
    sys.exit(main())
