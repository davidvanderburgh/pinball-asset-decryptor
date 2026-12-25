"""PAD-2485 screenshots: save, load, copy and Cut from a video on the makers' Modes pages.

    python scripts/shot_pad2485.py <repo> <out dir> <before|after> [--only jjp,spooky,pb,bof,ap,dp]

Serves the app from <repo> on scratch settings and scratch mode folders, one maker at a time, with the maker's stock
file as the input and one form mode made. Nothing is written to a card.
"""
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
MAKERS = {"jjp": ("jjp", r"JJP\Wonka-v03.03.iso"), "spooky": ("spk", r"Spooky\2025.10.08.looney"),
          "pb": ("pb", r"Pinball Brothers\pbq0210G.upd"), "bof": ("bof", r"BoF\lab.fun"),
          "ap": ("apm", r"AP\houdini-gamecode_21.10.25.pkg"), "dp": ("dpm", r"Dutch Pinball\TBL-v1.15.zip")}


def shoot(repo, out, prefix, maker):
    ns, card = MAKERS[maker]
    scratch = tempfile.mkdtemp(prefix="pad2485-%s-" % maker)
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": maker,
                   "manufacturers": {maker: {"extract_input": os.path.join(IMAGES, card)}}}, f)
    env = {"PYTHONPATH": site.getusersitepackages(), "PAD_UI_NO_RIG": "1", "PAD_UI_NO_PREREQS": "1",
           "PAD_TITLE_CACHE": os.path.join(scratch, "titles"),
           "PYTHONUSERBASE": os.path.join(os.environ.get("APPDATA", ""), "Python")}
    for k in MAKERS:
        env["PAD_%s_MODES_DIR" % k.upper()] = os.path.join(scratch, k + "_modes")
    proc, url = webui_shot.start_server(
        settings, scratch, app_cmd=[sys.executable, os.path.join(repo, "Pinball Asset Decryptor.pyw")], extra_env=env)
    try:
        webui_shot.api(url, "ui.select_tab", "modes")
        time.sleep(4)
        print(maker, "made", webui_shot.api(url, "modes.%s_new" % ns, "Jungle Hunt", "form"), flush=True)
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
            time.sleep(1)
            page.screenshot(path=os.path.join(out, "%s_modes-%s.png" % (prefix, maker)))
            if prefix == "after":
                extra(page, url, ns, maker, out)
            browser.close()
    finally:
        proc.terminate()


def extra(page, url, ns, maker, out):
    """The new parts, opened: the menu, the film's buttons, its dialog with a preview, and what a copy left out."""
    def shot(name):
        page.wait_for_timeout(700)
        page.screenshot(path=os.path.join(out, "after_%s-%s.png" % (name, maker)))
    page.get_by_role("button", name="Save, load and copy").click()
    shot("save-menu")
    page.keyboard.press("Escape")
    group = page.locator("[data-film]").first
    group.scroll_into_view_if_needed()
    shot("film-buttons")
    film = os.environ.get("PAD_SHOT_FILM")
    if film:
        webui_shot.api(url, "modes.%s_film_open" % ns, "sound" if maker == "dp" else "clip")
        webui_shot.api(url, "modes.film_probe", dict(webui_shot.state(url)["modes"]["film"], film=film, start="0:01", length="4"))
        page.wait_for_timeout(1500)
        page.get_by_role("button", name="Preview the start").click()
        page.wait_for_timeout(2500)
        shot("film-dialog")
        page.get_by_role("button", name="Cancel").click()
        page.wait_for_timeout(500)
    webui_shot.api(url, "modes.%s_copy_open" % ns)
    shot("copy-pick")
    games = webui_shot.state(url)["modes"]["share"]["copy"]["games"]
    to = next((g["value"] for g in games if g["value"].startswith("spooky_modes/" if maker != "spooky" else "jjp_modes/")), "")
    webui_shot.api(url, "modes.%s_copy_to" % ns, to)
    page.wait_for_selector("[data-share-result]", timeout=60000)
    shot("copy-result")


if __name__ == "__main__":
    a = sys.argv[1:]
    who = a[a.index("--only") + 1].split(",") if "--only" in a else list(MAKERS)
    os.makedirs(a[1], exist_ok=True)
    with ThreadPoolExecutor(3) as ex:
        for f in [ex.submit(shoot, os.path.abspath(a[0]), os.path.abspath(a[1]), a[2], m) for m in who]:
            try:
                f.result()
            except Exception as e:                                                   # noqa: BLE001
                print("FAILED", str(e)[:600], flush=True)
