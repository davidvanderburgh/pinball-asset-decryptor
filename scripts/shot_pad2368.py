"""PAD-2368 screenshots: the Modes tab's Check on a folder holding a .stock file its game cannot use as written.

    python scripts/shot_pad2368.py <out dir> <before|after> [--only spooky,pb,bof]

Serves the app (PAD_SHOT_REPO, or this tree) on scratch settings and scratch mode folders, one maker at a time, with the
maker's stock file as the input (PAD_SHOT_IMAGES).  Makes one form mode, puts a .stock file beside it and shoots the
check.  Nothing is built and no machine is used."""
import glob
import json
import os
import site
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(HERE, "scripts"))
import webui_shot  # noqa: E402

IMAGES = os.environ.get("PAD_SHOT_IMAGES") or r"E:\D-drive backup 2026-12-23\Pinball\images"
#: maker -> (api name, stock file, the .stock file put in the folder)
MAKERS = {"spooky": ("spk", r"Spooky\code_H78.pkg", "mode = pumpkinMultiball\npoints_x = 2\nseconds = 60\n"),
          "pb": ("pb", r"Pinball Brothers\pbq0210G.upd", "mode = frenzy\npoints_x = 2\nseconds = 60\n"),
          "bof": ("bof", r"BoF\lab.fun", "mode = goblin_city\npoints_x = 2\nseconds = 60\n")}
FIND = """() => { const all = [...document.querySelectorAll('button')].filter(x => x.offsetParent);
    const e = all.find(x => x.textContent.trim() === 'Check again'); if (!e) return '';
    e.scrollIntoView({block: 'center'}); e.click(); return e.textContent; }"""


def shoot(out, prefix, maker):
    ns, card, text = MAKERS[maker]
    scratch = tempfile.mkdtemp(prefix="pad2368-%s-" % maker)
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": maker,
                   "manufacturers": {maker: {"extract_input": os.path.join(IMAGES, card)}}}, f)
    root = os.path.join(scratch, "modes")
    env = {"PYTHONPATH": site.getusersitepackages(), "PAD_UI_NO_RIG": "1", "PAD_UI_NO_PREREQS": "1",
           "PYTHONUSERBASE": os.path.join(os.environ.get("APPDATA", ""), "Python"),
           "PAD_%s_MODES_DIR" % maker.upper(): root}
    repo = os.environ.get("PAD_SHOT_REPO") or HERE
    proc, url = webui_shot.start_server(settings, scratch, extra_env=env, app_cmd=[
        sys.executable, os.path.join(repo, "Pinball Asset Decryptor.pyw")])
    try:
        webui_shot.api(url, "ui.select_tab", "modes")
        time.sleep(4)
        webui_shot.api(url, "modes.%s_new" % ns, "Jungle Hunt", "form")
        time.sleep(1)
        made = glob.glob(os.path.join(root, "**", "*.mode"), recursive=True)
        with open(os.path.join(os.path.dirname(made[0]), "double_points.stock"), "w", encoding="utf-8") as f:
            f.write(text)
        print(maker, webui_shot.api(url, "modes.%s_check" % ns), flush=True)
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1440, "height": 1000})
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            time.sleep(4)
            got = page.get_by_text("Got it", exact=True)
            if got.count():
                got.first.click()
            print(maker, "check button:", page.evaluate(FIND), flush=True)
            time.sleep(3)
            page.screenshot(path=os.path.join(out, "%s_check_%s.png" % (prefix, maker)))
            browser.close()
    finally:
        proc.terminate()


if __name__ == "__main__":
    a = sys.argv[1:]
    os.makedirs(a[0], exist_ok=True)
    who = a[a.index("--only") + 1].split(",") if "--only" in a else list(MAKERS)
    with ThreadPoolExecutor(len(who)) as ex:
        list(ex.map(lambda m: shoot(os.path.abspath(a[0]), a[1], m), who))
