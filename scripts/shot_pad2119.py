"""PAD-2119 proof shots: the Video Modes tab on every platform the video mode engine builds for.

    python scripts/shot_pad2119.py <out-dir> <before|after> [project folder]

For Barrels of Fun, Dutch Pinball, American Pinball, Pinball Brothers, Chicago Gaming and Stern Spike 1 it picks the
manufacturer (and era), opens the Video Modes tab when the rail has it, and shoots the window as
<out-dir>/<before|after>_vmodes_<platform>.png. The project folder (optional) is set as each one's Extract output so
the tab has video modes to list. The server runs from THIS tree against a scratch settings folder (the
shot_pad2113.py rig).
"""
import json
import os
import sys
import tempfile
import time

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "scripts"))
import webui_shot  # noqa: E402

PLATFORMS = (("bof", "bof", ""), ("dp", "dp", ""), ("ap", "ap", ""), ("pb", "pb", ""), ("cgc", "cgc", ""),
             ("spike1", "stern", "spike1"))


def shoot(out_dir, which, project, wait):
    scratch = tempfile.mkdtemp(prefix="pad2119-")
    settings = os.path.join(scratch, "settings.json")
    mf = {}
    if project:
        for _name, key, _era in PLATFORMS:
            mf[key] = {"extract_output": project, "write_assets": project}
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "bof", "manufacturers": mf}, f)
    import site
    proc, url = webui_shot.start_server(
        settings, scratch,
        extra_env={"PYTHONPATH": site.getusersitepackages(), "PAD_UI_NO_RIG": "1",
                   "PYTHONUSERBASE": os.path.join(os.environ.get("APPDATA", ""), "Python")})
    print("repo", REPO, "url", url, flush=True)
    try:
        if os.environ.get("PAD_PWLIB"):
            sys.path.insert(0, os.environ["PAD_PWLIB"])
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1440, "height": 1000})
            for name, key, era in PLATFORMS:
                webui_shot.api(url, "ui.pick_manufacturer", key)
                if era:
                    webui_shot.api(url, "ui.set_era", era)
                try:
                    webui_shot.api(url, "ui.select_tab", "vmodes")
                except Exception as e:                      # noqa: BLE001 - hidden before the fix
                    print(name, "no Video Modes tab:", e, flush=True)
                page.goto(url)
                page.wait_for_function("window.__padReady === true", timeout=60000)
                time.sleep(wait)
                got = page.get_by_text("Got it", exact=True)
                if got.count():
                    got.first.click()
                    time.sleep(1)
                shown = page.locator("nav.rail").get_by_text("Video modes", exact=True).count()
                pack = page.locator(".vm-pack")
                if pack.count():                                   # the Pack card: how the mode gets on the machine
                    pack.first.scroll_into_view_if_needed()
                    time.sleep(0.5)
                out = os.path.join(out_dir, "%s_vmodes_%s.png" % (which, name))
                page.screenshot(path=out)
                print("shot", out, "rail has Video modes:", bool(shown), flush=True)
            browser.close()
    finally:
        proc.terminate()


def main():
    out_dir, which = os.path.abspath(sys.argv[1]), sys.argv[2]
    project = os.path.abspath(sys.argv[3]) if len(sys.argv) > 3 else ""
    os.makedirs(out_dir, exist_ok=True)
    shoot(out_dir, which, project, float(os.environ.get("PAD2119_WAIT", "4")))


if __name__ == "__main__":
    main()
