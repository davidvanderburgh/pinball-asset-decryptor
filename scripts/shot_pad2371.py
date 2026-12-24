"""PAD-2371 pictures: the Start Menu and Write tabs of a Spike 3 project whose start menu was laid out, the Attract tab's
Play on Spike 3, and the Attract tab's Play on a JJP, a Spooky and a Pinball Brothers game.

    python scripts/shot_pad2371.py <repo> <out dir> [--prefix before|after] [--only spike3|play3|jjp|spooky|pb]
                                 [--card <Spike 3 card>]

Serves <repo> on scratch settings with scratch projects and mode folders. Nothing is built and no machine is used."""
import json
import os
import site
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(1, os.path.dirname(HERE))
import webui_shot                                              # noqa: E402
from shot_pad2136 import CARDS, fill                           # noqa: E402
from shot_pad2420 import Film                                  # noqa: E402

CARD3 = r"D:\Pinball\images\Stern\spike3\pokemon_le-0_88_0_spike3.Release.64G.sdcard-secure.raw"
KEYS3 = os.path.expanduser(r"~\.pad\spike3_padkeys.json")


def opt(name, default=""):
    return sys.argv[sys.argv.index(name) + 1] if name in sys.argv else default


def serve(repo, scratch, settings, **env):
    path = os.path.join(scratch, "settings.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(dict({"disclaimer_accepted": True}, **settings), f)
    return webui_shot.start_server(
        path, scratch, app_cmd=[sys.executable, os.path.join(repo, "Pinball Asset Decryptor.pyw")],
        extra_env=dict({"PYTHONPATH": site.getusersitepackages(), "PAD_UI_NO_RIG": "1", "PAD_UI_NO_PREREQS": "1",
                        "PYTHONUSERBASE": os.path.join(os.environ.get("APPDATA", ""), "Python"),
                        "PAD_START_MENU_SCHEMES": os.path.join(scratch, "schemes.json")}, **env))


def open_page(pw, url, height=1100):
    browser = pw.chromium.launch(channel="msedge", args=["--mute-audio"])
    page = browser.new_page(viewport={"width": 1500, "height": height})
    page.errors = []
    page.on("pageerror", lambda e: page.errors.append(str(e)))
    page.add_init_script("try { localStorage.setItem('pad.log.open', '0');"
                         " localStorage.setItem('pad.colorbar.open', '0');"
                         " localStorage.setItem('pad.hint.mymachines', '1'); } catch (e) {}")
    page.goto(url + ("&" if "?" in url else "?") + "motion=1")
    page.wait_for_function("window.__padReady === true", timeout=60000)
    return browser, page


def got_it(page):
    for _ in range(8):
        t = page.get_by_text("Got it", exact=True)
        if not t.count() or not t.first.is_visible():
            return
        t.first.click()
        time.sleep(0.4)


def shot(page, out, name):
    page.mouse.move(2, 2)
    time.sleep(0.8)
    page.screenshot(path=os.path.join(out, name + ".png"))
    print("shot", name, flush=True)


def spike3(repo, out, prefix, pw, play=False):
    scratch = tempfile.mkdtemp(prefix="pad2371-")
    card = opt("--card", CARD3)
    project = os.path.join(scratch, os.path.basename(card).split("-")[0])
    os.makedirs(os.path.join(project, "images"))
    with open(os.path.join(project, ".extract_source.json"), "w", encoding="utf-8") as f:
        json.dump({"input_path": card, "input_name": os.path.basename(card)}, f)
    os.environ["PAD_SPIKE3_KEYFILE"] = KEYS3
    from pinball_decryptor.plugins.stern import practice_menu as PM, service_menu as SM, start_menu as ST
    SM.save(project, {"on": ["mode_select", ST.COUNT_KEY, ST.MENUS_KEY], "values": {}})
    ST.save(project, 30)
    tree = PM.load(project)
    modes = [n for _p, n in PM._walk(tree) if n["kind"] == "mode"]
    print("modes in the menu:", [m["name"] for m in modes], flush=True)
    tree = [n for n in tree if n["name"] != PM.MODES_HOME]
    tree.append({"name": "GYM TRAINING", "kind": "folder", "items": modes[:4]})
    PM.save(project, tree, [], from_map=True)
    proc, url = serve(repo, scratch, {"last_manufacturer": "stern", "manufacturers": {
        "stern": {"extract_output": project, "write_assets": project, "extract_input": card}}}, PAD_SPIKE3_KEYFILE=KEYS3)
    api = lambda m, *a: webui_shot.api(url, m, *a)                  # noqa: E731
    try:
        browser, page = open_page(pw, url)
        api("ui.pick_manufacturer", "stern")
        time.sleep(1)
        api("ui.set_era", "spike3")
        time.sleep(1)
        if play:
            api("ui.select_tab", "attract")
            for _ in range(240):
                s = (webui_shot.state(url).get("tabs") or webui_shot.state(url)).get("attract") or {}
                if s.get("reading") is False:
                    break
                time.sleep(0.5)
            time.sleep(8)
            got_it(page)
            print("attract:", s.get("available"), s.get("why"), "screens", s.get("pages"), flush=True)
            shot(page, out, prefix + "_attract_spike3")
            stage(page, out, prefix + "_attract_spike3", 12)
        else:
            api("ui.select_tab", "attractmenu")
            time.sleep(12)
            got_it(page)
            shot(page, out, prefix + "_start_menu_spike3")
            api("ui.select_tab", "write")
            time.sleep(8)
            got_it(page)
            page.evaluate("""() => { const el = [...document.querySelectorAll('*')].find(e => e.childElementCount === 0
                && /start menu: PAD|before you build/i.test(e.textContent)); if (el) el.scrollIntoView({block: 'center'}); }""")
            shot(page, out, prefix + "_write_spike3")
            for line in page.locator("body").inner_text().splitlines():
                if "menu" in line.lower():
                    print("write:", line[:240], flush=True)
        print("page errors:", page.errors, flush=True)
        browser.close()
    finally:
        proc.terminate()


def stage(page, out, name, secs):
    """The page's own Play, filmed at real speed."""
    if not page.locator(".at-stage").count():
        print(name, "no preview on the page", flush=True)
        return
    page.locator(".at-both").first.evaluate("e => e.scrollIntoView({block: 'start'})")
    time.sleep(3)
    b = page.locator(".at-both").first.bounding_box()
    page.locator(".at-play-row button").nth(1).click()
    page.mouse.move(2, 2)
    film = Film(page, {"x": max(0, b["x"] - 8), "y": max(0, b["y"] - 8), "width": b["width"] + 16,
                       "height": b["height"] + 16})
    film.roll(secs)
    film.save(os.path.join(out, name + "-motion.gif"))


def maker(repo, out, prefix, pw, who, tag, card):
    scratch = tempfile.mkdtemp(prefix="pad2371-")
    proc, url = serve(repo, scratch, {"last_manufacturer": who},
                      PAD_JJP_MODES_DIR=os.path.join(scratch, "jjp_modes"),
                      PAD_SPOOKY_MODES_DIR=os.path.join(scratch, "spooky_modes"),
                      PAD_PB_MODES_DIR=os.path.join(scratch, "pb_modes"))
    api = lambda m, *a: webui_shot.api(url, m, *a)                  # noqa: E731
    try:
        api("ui.pick_manufacturer", who)
        api("ui.set", "extract", "input", card)
        api("ui.select_tab", "modes")
        time.sleep(6)
        api("ui.select_tab", "attract")
        time.sleep(3)
        fill(api, who)
        time.sleep(2)
        browser, page = open_page(pw, url, 1250)
        time.sleep(5)
        got_it(page)
        shot(page, out, "%s_attract_%s" % (prefix, tag))
        stage(page, out, "%s_attract_%s" % (prefix, tag), 26)
        print(tag, "page errors:", page.errors, flush=True)
        browser.close()
    finally:
        proc.terminate()


def main():
    sys.stdout.reconfigure(errors="replace")
    repo, out = (os.path.abspath(a) for a in sys.argv[1:3])
    prefix, only = opt("--prefix", "after"), opt("--only")
    os.makedirs(out, exist_ok=True)
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        if only in ("", "spike3"):
            spike3(repo, out, prefix, pw)
        if only in ("", "play3"):
            spike3(repo, out, prefix, pw, play=True)
        for who, tag, card in CARDS:
            if only in ("", tag):
                maker(repo, out, prefix, pw, who, tag, card)


if __name__ == "__main__":
    main()
