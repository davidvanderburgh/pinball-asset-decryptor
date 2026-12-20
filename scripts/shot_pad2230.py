r"""PAD-2230 proof shots: the left menu with the pointer resting on one of its
items, once with the menu open and once folded to its icons.

    python scripts/shot_pad2230.py <out dir> <prefix>

Writes <prefix>_menu_open.png and <prefix>_menu_folded.png, and prints the
tooltip text each one shows. The app's server gets a scratch home, so the
user's own settings are untouched.
"""

import json
import os
import shutil
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402


def shoot(page, outdir, prefix, name, folded):
    page.evaluate("(m) => { localStorage.setItem('pad.rail', JSON.stringify({min: m, w: 208})); }", folded)
    page.reload()
    page.wait_for_function("window.__padReady === true", timeout=60000)
    time.sleep(2)
    is_folded = lambda: page.evaluate("document.documentElement.classList.contains('w-rail')")
    if is_folded() != folded:
        page.locator(".railsplit").dblclick()
        time.sleep(1)
    assert is_folded() == folded, "menu would not " + ("fold" if folded else "open")
    page.mouse.move(700, 450)
    time.sleep(0.3)
    item = page.locator("nav.rail button.item", has_text="Defaults").first
    box = item.bounding_box()
    page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
    page.mouse.move(box["x"] + box["width"] / 2 + 2, box["y"] + box["height"] / 2 + 1)
    time.sleep(0.8)
    tip = page.evaluate("(() => { const t = document.querySelector('.tip');"
                        " return t && t.style.display !== 'none' ? t.innerText : ''; })()")
    out = os.path.join(outdir, prefix + "_" + name + ".png")
    page.screenshot(path=out, clip={"x": 0, "y": 0, "width": 560, "height": 700})
    print(name, "tooltip:", repr(tip), "->", out)


def main():
    outdir, prefix = os.path.abspath(sys.argv[1]), sys.argv[2]
    scratch = os.path.join(r"C:\tmp\PAD-2230", "shot_" + prefix)
    shutil.rmtree(scratch, ignore_errors=True)
    home = os.path.join(scratch, "home")
    os.makedirs(home)
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern",
                   "getting_started_at_launch": False}, f)
    import site
    env = {"PYTHONPATH": site.getusersitepackages(), "USERPROFILE": home, "HOME": home,
           "APPDATA": os.environ.get("APPDATA", ""), "PAD_UI_NO_RIG": "", "PAD_UI_NO_PREREQS": ""}
    proc, url = webui_shot.start_server(settings, scratch, extra_env=env)
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1400, "height": 900})
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            webui_shot.api(url, "ui.pick_manufacturer", "stern")
            time.sleep(2)
            shoot(page, outdir, prefix, "menu_open", False)
            shoot(page, outdir, prefix, "menu_folded", True)
    finally:
        webui_shot.stop_all()


if __name__ == "__main__":
    main()
