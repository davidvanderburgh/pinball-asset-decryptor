"""PAD-2234 proof shots: a "When a variable changes" hat on the Blocks tab.

    python scripts/shot_pad2234.py <repo to run> <out dir> --prefix before|after

Serves <repo> on scratch settings (Godzilla LE 1.16 project) and makes Ben's case: three drop scripts that each
light their insert and add 1 to a counter. Before, each drop script has to repeat the "all three done?" check; after,
one "When fab becomes 3" script does it. Shoots <prefix>_blocks_palette.png: the WHEN palette and the scripts.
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

CARD = os.environ.get("PAD2223_CARD", r"D:\Pinball\images\Stern\spike2\godzilla_le-1_16_0_spike2.Release.8G.sdcard.raw")
W, H = 1400, 1000
LAUNCHER = r'''
import sys
sys.path.insert(0, %r)
from pinball_decryptor.webui import host
sys.argv = ["host"] + sys.argv[1:]
sys.exit(host.main())
'''


def lit(shot, color, pattern="solid"):
    return {"op": "light_shot", "shot": shot, "color": color, "pattern": pattern}


num = lambda v: {"k": "num", "v": v}                                # noqa: E731
DROPS = ("Left ramp", "Right ramp", "Maser target")
AWARD = [{"op": "score", "points": num(5000000)}, {"op": "log", "text": "FAB complete"},
         {"op": "set", "var": "fab", "value": num(0)}]


def program(new):
    scripts = [{"hat": {"kind": "mode_start"}, "do": [{"op": "set", "var": "fab", "value": num(0)}]}]
    for d in DROPS:
        do = [lit(d, "#ffffff"), {"op": "change", "var": "fab", "by": num(1)}]
        if not new:
            do.append({"op": "if", "cond": {"k": "cmp", "op": "=", "a": {"k": "var", "name": "fab"}, "b": num(3)},
                       "then": list(AWARD), "else": []})
        scripts.append({"hat": {"kind": "shot", "shot": d, "when": "running"}, "do": do})
    if new:
        scripts.append({"hat": {"kind": "var_changed", "var": "fab", "test": "is", "value": 3, "when": "running"},
                        "do": list(AWARD)})
    return {"name": "FAB DROPS", "seconds": 30, "game_modes": "stack",
            "vars": [{"name": "fab", "reset": "mode"}], "scripts": scripts}


def main():
    repo, out = (os.path.abspath(a) for a in sys.argv[1:3])
    prefix = sys.argv[sys.argv.index("--prefix") + 1] if "--prefix" in sys.argv else "after"
    os.makedirs(out, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad2234-")
    project = os.path.join(scratch, "Godzilla Extract")
    os.makedirs(os.path.join(project, "modes"))
    with open(os.path.join(project, ".extract_source.json"), "w", encoding="utf-8") as f:
        json.dump({"input_path": CARD, "input_name": os.path.basename(CARD), "card_version": "1.16.0"}, f)
    launcher = os.path.join(scratch, "launch.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % repo)
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern",
                   "manufacturers": {"stern": {"extract_output": project, "write_assets": project,
                                                 "write_original": CARD, "extract_input": "", "era": "spike2"}}}, f)
    proc, url = webui_shot.start_server(
        settings, scratch, app_cmd=[sys.executable, launcher],
        extra_env={"PYTHONPATH": site.getusersitepackages(), "PAD_UI_NO_RIG": "1", "PAD_UI_NO_PREREQS": "1",
                   "PAD_TITLE_CACHE": os.path.join(scratch, "titles")})
    api = lambda m, *a: webui_shot.api(url, m, *a)                  # noqa: E731
    from playwright.sync_api import sync_playwright
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": W, "height": H})
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0');"
                                 " localStorage.setItem('pad.colorbar.open', '0'); } catch (e) {}")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            api("ui.pick_manufacturer", "stern")
            time.sleep(1)
            api("ui.set_era", "spike2")
            time.sleep(1)
            api("ui.select_tab", "modes")
            time.sleep(4)
            slug = api("modes.new_blocks_mode", "FAB DROPS")
            print("new mode:", slug)
            time.sleep(2)
            print("saved:", api("modes.blocks_save", slug, program(prefix == "after")))
            page.reload()
            page.wait_for_function("window.__padReady === true", timeout=60000)
            api("ui.select_tab", "modes")
            page.wait_for_selector(".bk-pal", timeout=180000)
            got_it = page.get_by_role("button", name="Got it")
            if got_it.count():
                got_it.first.click()
            time.sleep(2)
            page.mouse.move(5, 5)
            print("notes:", page.locator(".note").all_inner_texts()[:6])
            page.evaluate("""() => { const p = document.querySelector('.bk-pal'); if (!p) return;
                const h = [...p.querySelectorAll('*')].find(e => /variable changes/i.test(e.textContent || '')
                          && e.children.length === 0);
                const t = h || [...p.querySelectorAll('*')].find(e => /timer runs out/i.test(e.textContent || '')
                          && e.children.length === 0);
                if (t) t.scrollIntoView({block: 'center'}); }""")
            page.evaluate("() => { const s = [...document.querySelectorAll('.bk-script')].pop();"
                          " if (s) s.scrollIntoView({block: 'end'}); }")
            time.sleep(0.8)
            page.screenshot(path=os.path.join(out, "%s_blocks_palette.png" % prefix))
            browser.close()
    finally:
        webui_shot.stop_all()


if __name__ == "__main__":
    main()
