"""PAD-2370 screenshots: Play options and Service menu on the makers whose modes sit in a title's mode folder.

    python scripts/shot_pad2370.py <repo> <out dir> [--prefix before|after] [--only play-options|service-menu]

Serves <repo> on scratch settings and scratch mode folders. Before: the Make group of a Spooky and a Pinball Brothers
game's left menu, with neither tab. After: the two tabs, with options set through their own calls. Nothing is written to a card.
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

IMAGES = os.environ.get("PAD_SHOT_IMAGES", r"E:\D-drive backup 2026-12-23\Pinball\images")
CARDS = {
    "spooky": ("spooky", os.path.join(IMAGES, "Spooky", "code_H78.pkg")),
    "pb": ("pb", os.path.join(IMAGES, "Pinball Brothers", "pbq0210G.upd")),
}
#: the ticket's pictures: name -> (maker, the tab after, the tab the before picture shows)
SHOTS = {"play-options": ("spooky", "titleopts"), "service-menu": ("pb", "pagemenu")}
SET = (("handicap", "1 0 -1 0"), ("difficulty", "hard"), ("coop", "teams"), ("practice", "on"),
       ("idle_pause", "on"), ("colour_blind", "red_green"))


def shoot(repo, out, name, prefix, maker, card, tab, pw, opts=SET, size=(1440, 1000), steps=0, bottom=False,
          project="", click=""):
    scratch = tempfile.mkdtemp(prefix="pad2370-")
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": maker}, f)
    env = {"PYTHONPATH": site.getusersitepackages(), "PAD_UI_NO_RIG": "1", "PAD_UI_NO_PREREQS": "1",
           "PYTHONUSERBASE": os.path.join(os.environ.get("APPDATA", ""), "Python")}
    for m in ("jjp", "spooky", "pb", "bof", "ap", "dp"):
        env["PAD_%s_MODES_DIR" % m.upper()] = os.path.join(scratch, m + "_modes")
    proc, url = webui_shot.start_server(
        settings, scratch, app_cmd=[sys.executable, os.path.join(repo, "Pinball Asset Decryptor.pyw")], extra_env=env)
    api = lambda m, *a: webui_shot.api(url, m, *a)                  # noqa: E731
    try:
        api("ui.pick_manufacturer", maker)
        api("ui.set", "extract", "input", card)
        if project:
            api("ui.set", "extract", "output", project)
        api("ui.select_tab", "modes")
        time.sleep(5)
        if prefix == "after":
            api("modes." + {"spooky": "spk_new", "pb": "pb_new", "jjp": "jjp_new"}[maker], "Life")    # a mode of the person's own
            api("ui.select_tab", tab)
            for k, v in opts:
                api("%s.set_option" % tab, k, v)
            time.sleep(1)
        browser = pw.chromium.launch(channel="msedge")
        page = browser.new_page(viewport={"width": size[0], "height": size[1]})
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.add_init_script("try { localStorage.setItem('pad.log.open', '0');"
                             " localStorage.setItem('pad.colorbar.open', '0');"
                             " localStorage.setItem('pad.hint.mymachines', '1'); } catch (e) {}")
        page.goto(url)
        page.wait_for_function("window.__padReady === true", timeout=60000)
        time.sleep(4)
        for _ in range(steps):
            page.get_by_text("Left flipper", exact=False).first.click()
            time.sleep(.2)
        if bottom:      # the page's last cards
            page.evaluate("""document.querySelectorAll('*').forEach(e => { if (e.scrollHeight > e.clientHeight + 40
                && e.clientWidth > 600) e.scrollTop = e.scrollHeight; })""")
            time.sleep(.5)
        if click:
            page.get_by_text(click, exact=True).first.click()
            time.sleep(1.5)
        page.screenshot(path=os.path.join(out, "%s_%s.png" % (prefix, name)))
        print(name, "page errors:", errors, flush=True)
        browser.close()
    finally:
        proc.terminate()


def main():
    sys.stdout.reconfigure(errors="replace")
    repo, out = (os.path.abspath(a) for a in sys.argv[1:3])
    prefix = sys.argv[sys.argv.index("--prefix") + 1] if "--prefix" in sys.argv else "after"
    only = sys.argv[sys.argv.index("--only") + 1] if "--only" in sys.argv else ""
    os.makedirs(out, exist_ok=True)
    if os.environ.get("PAD_PWLIB"):
        sys.path.insert(0, os.environ["PAD_PWLIB"])
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        for name, (maker, tab) in SHOTS.items():
            if only in ("", name):
                shoot(repo, out, name, prefix, maker, CARDS[maker][1], tab, pw)


if __name__ == "__main__":
    main()
