"""PAD-2501 proof: five makers' Emulate tabs as a Mac shows them.

    python scripts/shot_pad2501.py <out_dir> <before|after> <images folder> [tree]

The real page from *tree* (default: this one), with the emulator tabs told they are on a Mac.  Nothing is started:
the game files are only named, and no Docker or WSL is asked.
"""
import json
import os
import shutil
import site
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
TABS = (("ap", "AP/lov-gamecode_26.08.22.pkg"), ("bof", "BoF/winchester.fun"),
        ("cgc", "CGC/PulpFiction102Installer.img"), ("dp", "Dutch Pinball/AAIW_1.05_full_image.img"),
        ("pb", "Pinball Brothers/pbap145.upd"))


def serve(tree, argv):
    """The app's server, its emulator tabs answered as on macOS."""
    import importlib
    sys.path.insert(0, tree)
    cores = [importlib.import_module("pinball_decryptor.webui.emulate_%s_core" % m) for m, _f in TABS]
    try:
        from pinball_decryptor.webui import macbox
        macbox.in_box = macbox.platform_ok = lambda: True
    except ImportError:                              # the tree before PAD-2501: Windows only
        for core in cores:
            core.platform_ok = lambda: False
    from pinball_decryptor.webui import host
    return host.main(argv)


def main():
    out, when, images = sys.argv[1:4]
    tree = os.path.abspath(sys.argv[4]) if len(sys.argv) > 4 else os.path.dirname(HERE)
    sys.path.insert(0, HERE)
    import webui_shot
    webui_shot.REPO = tree
    scratch = tempfile.mkdtemp(prefix="pad2501-")
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "getting_started_at_launch": False}, f)
    env = {"PYTHONPATH": os.pathsep.join([tree, site.getusersitepackages()]), "PAD_SPACE_KEEPER": "0",
           "PAD_DISK_GIVEBACK": "0", "PAD_LIBRARY_URL": "http://127.0.0.1:9/index.json"}
    try:
        url = webui_shot.start_server(settings, scratch, extra_env=env,
                                      app_cmd=[sys.executable, os.path.abspath(__file__), "--host", tree])[1]
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            b = p.chromium.launch(channel="msedge")
            page = b.new_page(viewport={"width": 1200, "height": 760})
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0');"
                                 " localStorage.setItem('pad.hint.mymachines', '1'); } catch (e) {}")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            for mfr, image in TABS:
                webui_shot.api(url, "ui.pick_manufacturer", mfr)
                webui_shot.api(url, "ui.select_tab", "emulate_" + mfr)
                time.sleep(2)
                box = page.locator("input[type=text]:visible, input:not([type]):visible").first
                if box.is_enabled():
                    box.fill(os.path.normpath(os.path.join(images, image)))
                    box.press("Tab")
                page.mouse.move(2, 600)
                time.sleep(1)
                page.screenshot(path=os.path.join(out, "%s_emulate_%s.png" % (when, mfr)))
                st = webui_shot.state(url)["emulate_" + mfr]
                print(mfr, "| start:", st.get("go_enabled"), "| state:", st.get("state_label"), "|", st.get("note"))
            b.close()
    finally:
        webui_shot.stop_all()
        shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    if sys.argv[1:2] == ["--host"]:
        sys.exit(serve(sys.argv[2], sys.argv[3:]))
    main()
