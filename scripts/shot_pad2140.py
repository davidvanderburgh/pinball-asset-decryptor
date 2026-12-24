"""PAD-2140 proof shots: the Default Settings tab on an American Pinball game.

    python scripts/shot_pad2140.py <repo> <out_png> <pkg> [before|after] [ap|spooky|spooky-names|spooky-h78|spooky-looney|dp|bof|jjp|cgc|cgc-cactus|pedretti|pedretti-funhouse|stern-sam] [project]

[project] is an extracted project folder to use as the Write tab's project
(Halloween's settings are read from it); a fresh empty one otherwise.

<repo> is the source tree to serve (the ticket branch, or a ``git archive`` of
main for the "before" shot).  The app opens with American Pinball picked and
<pkg> set as the Extract tab's game file.

- before: the Extract tab, with the tab strip (no Default Settings tab).
- before-tab: the Default Settings tab as the old code shows <pkg>.
- after:  the Default Settings tab, read from <pkg>, with Free Play turned on,
          five balls and new Grand Champion initials staged.
"""

import json
import os
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402

LAUNCHER = r'''
import sys
sys.path.insert(0, %r)
from pinball_decryptor.webui import host
sys.argv = ["host"] + sys.argv[1:]
sys.exit(host.main())
'''


#: the rows each maker's shot stages: Free Play changed, five balls
ROWS = {
    "spooky-names": (),                  # Halloween / Ultraman package alone
    # Halloween read from its project folder: free play off to start with
    "spooky-h78": (("_machine_pricing.json:free_play", "0"),
                   ("_machine_standard.json:balls_per_game", "5")),
    "ap": (("Pricing/Free Play", "0"), ("Standard/Balls Per Game", "5")),
    # Alice Cooper ships with free play on: the shot turns it off
    "spooky": (("Machine (Pricing)/Free Play", "1"),
               ("Machine (Standard)/Balls Per Game", "5")),
    # The Big Lebowski ships with free play on: the shot turns it off
    "dp": (("Free play", "1"), ("Balls per game", "5")),
    # Winchester ships with free play on: the shot turns it off
    "bof": (("pricing.free_play", "0"), ("standard.balls_per_game", "5")),
    # Looney Tunes (Spooky, Godot) ships with free play on: the shot turns it off
    "spooky-looney": (("pricing.free_play", "0"),
                      ("standard.balls_per_game", "5")),
    # The Godfather (JJP) ships with free play on: the shot turns it off
    "jjp": (("freeplay", "0"), ("ballspergame", "5")),
    # PAD-2424: Monster Bash ships with free play off, Cactus Canyon with it on
    "cgc": (("free_play", "1"), ("balls_per_game", "5")),
    "cgc-cactus": (("free_play", "0"), ("balls_per_game", "5")),
    "pedretti": (("free_play", "0"), ("balls_per_game", "5")),
    "pedretti-funhouse": (("enable_free_play", "0"), ("ball_per_play", "5")),
    "stern-sam": (("SAM_FREE_PLAY", "1"), ("SAM_BALLS_PER_GAME", "5")),
}


def main():
    repo = os.path.abspath(sys.argv[1])
    out = os.path.abspath(sys.argv[2])
    pkg = os.path.abspath(sys.argv[3])
    mode = sys.argv[4] if len(sys.argv) > 4 else "after"
    mfr = sys.argv[5] if len(sys.argv) > 5 else "ap"
    rows = ROWS.get(mfr, ())
    # SAM has the full list alone, edited a row at a time
    listed = mfr == "stern-sam"
    mfr = mfr.split("-")[0]              # spooky-names / -h78: Spooky
    scratch = tempfile.mkdtemp(prefix="pad2140-")
    project = os.path.join(scratch, "Game Extract")
    os.makedirs(project)
    if len(sys.argv) > 6:
        project = os.path.abspath(sys.argv[6])
    launcher = os.path.join(scratch, "launch2140.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % repo)
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": mfr,
                   "manufacturers": {mfr: {"extract_input": pkg,
                                            "extract_output": project,
                                            "write_assets": project}}}, f)
    import site
    proc, url = webui_shot.start_server(
        settings, scratch, app_cmd=[sys.executable, launcher],
        extra_env=dict({"PYTHONPATH": site.getusersitepackages()},
                       **{k: os.environ[k] for k in ("PAD_JJP_FACTORY_DIR",)
                          if k in os.environ}))
    try:
        if os.environ.get("PAD_PWLIB"):
            sys.path.insert(0, os.environ["PAD_PWLIB"])
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1500, "height": 1100})
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.goto(url)
            page.wait_for_function("window.__padReady === true",
                                   timeout=60000)
            try:
                page.get_by_role("button", name="Got it").click(timeout=3000)
            except Exception:                           # noqa: BLE001
                pass
            if mode == "before":
                webui_shot.api(url, "ui.select_tab", "extract")
                time.sleep(3)
            elif mode == "before-tab":           # the tab as it was, nothing staged
                webui_shot.api(url, "ui.select_tab", "defaults")
                time.sleep(8)
            else:
                webui_shot.api(url, "ui.select_tab", "defaults")
                for _ in range(60):
                    st = (webui_shot.state(url) or {}).get("defaults") or {}
                    if isinstance(st, dict) and (st.get("loaded") if listed
                                                 else st.get("values")):
                        break
                    time.sleep(1)
                for name, value in rows:
                    if listed:
                        webui_shot.api(url, "defaults.edit_apply", name, value)
                        continue
                    webui_shot.api(url, "ui.set", "defaults",
                                   "val:" + name, value)
                if not listed:
                    webui_shot.api(url, "ui.set", "defaults",
                                   "hs:0:initials", "PAD")
                webui_shot.api(url, "defaults.commit")
                time.sleep(3)
                if listed:
                    page.mouse.move(800, 700)    # the list draws only what shows
                    row = page.locator("text=/Balls Per Game.*0x/").first
                    for _ in range(60):
                        if row.count():
                            row.evaluate(
                                "e => e.scrollIntoView({block: 'center'})")
                            break
                        page.mouse.wheel(0, 100)
                        time.sleep(0.2)
                    time.sleep(1)
            page.screenshot(path=out, full_page=False)
            print("shot", out, flush=True)
            # no high-score card on the remakes and Pedretti's kits
            if (mode not in ("before", "before-tab")
                    and page.locator(".dflt-card-hs").count()):
                page.locator(".dflt-card-hs").scroll_into_view_if_needed()
                time.sleep(1)
                hs = out[:-4] + "_hs.png"
                page.screenshot(path=hs, full_page=False)
                print("shot", hs, flush=True)
            browser.close()
            if errors:
                print("PAGE ERRORS:", errors, flush=True)
    finally:
        proc.terminate()


if __name__ == "__main__":
    main()
