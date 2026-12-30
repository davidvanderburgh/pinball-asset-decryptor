"""PAD-2268 proof shots: folding the groups of the Blocks editor.

    python scripts/shot_pad2268.py <repo to run> <out dir> --prefix before|after [--jjp <JJP image>]

Serves <repo> on scratch settings with a scratch project recorded as made from the Godzilla LE 1.16 card, makes one
blocks mode with four scripts, two variables, two timers, a menu and the HUD, and shoots:
  <prefix>_palette.png    the palette at its Mechanisms group (after: Mechanisms folded)
  <prefix>_workspace.png  the whole editor as it opens
  <prefix>_collapsed.png  the same (after: Collapse all pressed on both sides)
With --jjp, <prefix>_jjp.png: a JJP blocks mode (after: its Mechanics group and its Timers folded, a script too).
Nothing is built.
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
from shot_pad2195 import CARD, LAUNCHER  # noqa: E402

W, H = 1400, 1000


def _num(v):
    return {"k": "num", "v": v}


SCRIPTS = [
    {"hat": {"kind": "mode_start"}, "do": [{"op": "score", "points": _num(1000000)},
                                           {"op": "set", "var": "hits", "value": _num(0)},
                                           {"op": "timer_start", "timer": "hurry", "ms": _num(20000)}]},
    {"hat": {"kind": "any_shot", "when": "running"}, "do": [
        {"op": "change", "var": "hits", "by": _num(1)},
        {"op": "if", "cond": {"k": "cmp", "op": ">=", "a": {"k": "var", "name": "hits"}, "b": _num(3)},
         "then": [{"op": "score", "points": _num(5000000)}], "else": [{"op": "log", "text": "not yet"}]}]},
    {"hat": {"kind": "timer_done", "timer": "hurry"}, "do": [{"op": "log", "text": "too slow"}]},
    {"hat": {"kind": "ball_end"}, "do": [{"op": "log", "text": "the ball ended"}, {"op": "end_mode"}]}]
PROGRAM = {"name": "MONSTER RUSH", "seconds": 30, "hud": {"on": True, "line": "SHOOT THE RAMPS"},
           "vars": [{"name": "hits", "reset": "ball"}, {"name": "level", "reset": "game"}],
           "timers": [{"name": "hurry"}, {"name": "rest"}],
           "menus": [{"name": "episode", "title": "CHOOSE YOUR EPISODE", "items": ["FIRST", "SECOND"], "default": 1,
                      "seconds": 10, "hold": "lane", "color": "#ffb000"}],
           "scripts": SCRIPTS}
JJP_PROGRAM = {"vars": [{"name": "hits", "reset": "mode"}], "timers": [{"name": "hurry"}, {"name": "rest"}],
               "scripts": SCRIPTS}


def serve(repo, card=CARD, version="1.16.0"):
    """(api, url, project, settings file) of a server on scratch settings."""
    scratch = tempfile.mkdtemp(prefix="pad2268-")
    project = os.path.join(scratch, "Godzilla Extract")
    os.makedirs(os.path.join(project, "modes"))
    with open(os.path.join(project, ".extract_source.json"), "w", encoding="utf-8") as f:
        json.dump({"input_path": card, "input_name": os.path.basename(card), "card_version": version}, f)
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern",
                   "manufacturers": {"stern": {"extract_output": project, "write_assets": project,
                                               "write_original": card, "extract_input": "", "era": "spike2"}}}, f)
    api, url = start(repo, settings, scratch)
    return api, url, project, settings


def start(repo, settings, scratch):
    launcher = os.path.join(scratch, "launch.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % repo)
    _proc, url = webui_shot.start_server(
        settings, scratch, app_cmd=[sys.executable, launcher],
        extra_env={"PYTHONPATH": site.getusersitepackages(), "PAD_UI_NO_RIG": "1", "PAD_UI_NO_PREREQS": "1",
                   "PAD_JJP_MODES_DIR": os.path.join(scratch, "jjp_modes"),
                   "PAD_TITLE_CACHE": os.path.join(scratch, "titles")})
    return (lambda m, *a: webui_shot.api(url, m, *a)), url


def ready(page):
    page.wait_for_function("window.__padReady === true", timeout=60000)


def open_blocks(page, api, url, program=PROGRAM):
    """The page on the Modes tab with a new Stern blocks mode of the program open; its slug."""
    page.add_init_script("try { localStorage.setItem('pad.log.open', '0');"
                         " localStorage.setItem('pad.colorbar.open', '0'); } catch (e) {}")
    page.goto(url)
    ready(page)
    api("ui.pick_manufacturer", "stern")
    time.sleep(1)
    api("ui.set_era", "spike2")
    time.sleep(1)
    api("ui.select_tab", "modes")
    time.sleep(4)
    slug = api("modes.new_blocks_mode", "MONSTER RUSH")
    time.sleep(2)
    api("modes.blocks_save", slug, program)
    page.reload()
    ready(page)
    api("ui.select_tab", "modes")
    page.wait_for_selector(".bk-pal", timeout=180000)
    got_it = page.get_by_role("button", name="Got it")
    if got_it.count():
        got_it.first.click()
    time.sleep(2)
    return slug


def heading(page, name):
    return page.locator(".bk-pal-h", has_text=name).first


def fold(page, name):
    """Fold the palette's group, where this tree can."""
    if page.locator("button.bk-pal-h").count():
        heading(page, name).click()
        time.sleep(0.4)


def shot(page, out, prefix, name):
    page.mouse.move(5, 5)
    time.sleep(1)
    path = os.path.join(out, "%s_%s.png" % (prefix, name))
    page.screenshot(path=path)
    print("shot", path, flush=True)


def stern(page, api, url, out, prefix):
    open_blocks(page, api, url)
    shot(page, out, prefix, "workspace")
    fold(page, "Mechanisms")
    page.evaluate("""() => { const p = document.querySelector('.bk-palette');
        const h = [...p.querySelectorAll('.bk-pal-h')].find((x) => x.textContent.trim() === 'Mechanisms');
        p.scrollTop += h.getBoundingClientRect().top - p.getBoundingClientRect().top - 260; }""")
    shot(page, out, prefix, "palette")
    page.evaluate("document.querySelector('.bk-palette').scrollTop = 0")
    for b in page.get_by_role("button", name="Collapse all").all():
        b.click()
        time.sleep(0.4)
    shot(page, out, prefix, "collapsed")


def jjp(page, api, url, image, out, prefix):
    api("ui.pick_manufacturer", "jjp")
    time.sleep(1)
    api("ui.set", "extract", "input", image)
    api("ui.select_tab", "modes")
    time.sleep(6)
    fn = api("modes.jjp_new", "Monster Rush", "blocks")
    fn = fn.get("fn") if isinstance(fn, dict) else fn
    time.sleep(2)
    api("modes.jjp_blocks_save", fn, JJP_PROGRAM)
    time.sleep(2)
    page.goto(url)
    ready(page)
    page.wait_for_selector(".bk-pal", timeout=180000)
    time.sleep(2)
    print("jjp groups:", page.locator(".bk-pal-h").all_inner_texts(), flush=True)
    if page.locator("button.bk-pal-h").count():
        page.get_by_role("button", name="Expand all").first.click()
        page.get_by_role("button", name="Expand all").last.click()
        heading(page, "When").click()
        page.locator(".bk-ws .bk-sec-h[aria-label=\"Timers\"]").click()
        page.locator(".bk-foldx").nth(1).click()
    shot(page, out, prefix, "jjp")


def main():
    a = sys.argv[1:]
    prefix = a[a.index("--prefix") + 1] if "--prefix" in a else "after"
    image = a[a.index("--jjp") + 1] if "--jjp" in a else ""
    repo, out = (os.path.abspath(x) for x in a[:2])
    os.makedirs(out, exist_ok=True)
    from playwright.sync_api import sync_playwright
    api, url, _project, _settings = serve(repo)
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": W, "height": H})
            page.on("pageerror", lambda e: print("PAGE ERROR", e, flush=True))
            stern(page, api, url, out, prefix)
            if image:
                jjp(page, api, url, image, out, prefix)
            browser.close()
    finally:
        webui_shot.stop_all()


if __name__ == "__main__":
    main()
