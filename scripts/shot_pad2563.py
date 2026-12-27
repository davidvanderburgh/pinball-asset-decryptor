"""PAD-2563 proof: the Retheme map fills as it opens, and lights what was replaced since.

    python scripts/shot_pad2563.py <out-dir> <before|after> <project copy> [--light] [--gif]

Give it a COPY of a project: one of its songs is replaced on the Audio tab, the way a user does it (a number on the map,
the row's file picker, Back to the map); the pick is taken out again at the end.  The still is taken 0.35 s into the light.
"""

import argparse
import json
import os
import shutil
import site
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPO = os.environ.get("PAD_SHOT_REPO") or HERE             # other code to shoot: the code before the change
sys.path.insert(0, os.path.join(HERE, "scripts"))
import webui_shot  # noqa: E402
from shot_pad2273 import HINT  # noqa: E402
from shot_pad2288 import wait  # noqa: E402
from shot_pad2300 import Take  # noqa: E402

webui_shot.REPO = REPO


# the app itself, with the file picker answering a sound of the project's own
LAUNCHER = """
import sys
sys.path.insert(0, %r)
from pinball_decryptor.webui import compat
compat.filedialog.askopenfilename = lambda *a, **k: %r
from pinball_decryptor.webui import host
sys.argv = ["host"] + sys.argv[1:]
sys.exit(host.main())
"""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("out"), ap.add_argument("prefix"), ap.add_argument("project")
    ap.add_argument("--light", action="store_true"), ap.add_argument("--gif", action="store_true")
    ap.add_argument("--rel", help="the sound to replace (the first one listed)")
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="PAD-2563-")
    src = os.path.join(scratch, "settings.json")
    theme = "light" if a.light else "dark"
    with open(src, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "theme": theme, "last_manufacturer": "stern",
                   "manufacturers": {"stern": {"extract_output": a.project, "write_assets": a.project}}}, f)
    song = os.path.join(scratch, "My song.wav")
    shutil.copy2(os.path.join(a.project, "audio", "idx0000.wav"), song)
    run = os.path.join(scratch, "run.py")
    with open(run, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % (REPO, song))
    picks = os.path.join(a.project, ".staged_changes.json")
    with open(picks, "rb") as f:
        kept = f.read()
    proc, url = webui_shot.start_server(src, scratch, app_cmd=[sys.executable, run], extra_env={
        "PYTHONPATH": site.getusersitepackages(), "PAD_TITLE_CACHE": os.path.join(scratch, "titles"),
        "PYTHONUSERBASE": os.path.join(os.environ.get("APPDATA", ""), "Python")})
    api = webui_shot.api
    counted = lambda s: s.get("all") and not s.get("busy")  # noqa: E731
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw:
            b = pw.chromium.launch(channel="msedge")
            api(url, "ui.pick_manufacturer", "stern")
            api(url, "ui.set_theme", theme)
            page = b.new_page(viewport={"width": 1440, "height": 1000})
            page.add_init_script("localStorage.setItem('%s', '1')" % HINT)
            page.goto(url + ("&" if "?" in url else "?") + "motion=1")
            page.wait_for_function("window.__padReady === true", timeout=60000)
            api(url, "ui.select_tab", "retheme")
            was = wait(url, "retheme", counted, 60)["all"]["replaced"]
            page.wait_for_timeout(1500)
            api(url, "ui.select_tab", "color")
            page.wait_for_timeout(1000)
            take = Take(page)
            if a.gif:
                take.start()
                page.wait_for_timeout(400)
            api(url, "ui.select_tab", "retheme")
            page.wait_for_timeout(2200)
            wait(url, "retheme", counted)
            api(url, "retheme.open", "music", "left")
            # the list is narrowed to what is left a moment after it shows
            left = next(k["left"] for k in webui_shot.state(url)["retheme"]["kinds"] if k["kind"] == "music")
            st = wait(url, "audio", lambda s: s.get("pick") and len(s.get("rows") or ()) == left and not s.get("scanning"), 40)
            page.wait_for_timeout(900)
            rel = a.rel or st["rows"][0]["k"]
            print("picking", rel, api(url, "audio.choose", rel))
            page.wait_for_timeout(1300)
            with open(picks, encoding="utf-8") as f:
                assert rel in json.load(f)["audio"], "the pick was not saved"
            page.evaluate("""() => { window.__lit = []; const t0 = performance.now(); let was = "";
              const look = () => { const now = [...document.querySelectorAll(".rt-lit")].map((e) => (e.matches("tr") ? e.querySelector("th").textContent : "All")).join(", ");
                if (now !== was) { window.__lit.push([Math.round(performance.now() - t0), now]); was = now; } requestAnimationFrame(look); }; look(); }""")
            page.get_by_text("Back to the map", exact=True).first.click()
            if a.gif:
                page.wait_for_timeout(4200)
                take.save(os.path.join(a.out, "%s_retheme-map-motion.gif" % a.prefix), time.time())
            else:
                if a.prefix == "before":
                    page.wait_for_timeout(2000)
                else:
                    page.wait_for_selector(".rt-lit", timeout=15000)
                    page.wait_for_function("""() => { const i = document.querySelector('.rt-new'), m = i && i.getAnimations()[0];
                        return m && m.currentTime - m.effect.getTiming().delay > 350; }""")
                page.screenshot(path=os.path.join(a.out, "%s_retheme-map%s.png" % (a.prefix, "-light" if a.light else "")))
                page.wait_for_timeout(2500)
            print("replaced: %d, then %d" % (was, wait(url, "retheme", counted, 30)["all"]["replaced"]))
            print("lit (ms after Back to the map):", page.evaluate("window.__lit"))
    finally:
        proc.kill()
        proc.wait(10)
        with open(picks, "wb") as f:
            f.write(kept)
        shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    main()
