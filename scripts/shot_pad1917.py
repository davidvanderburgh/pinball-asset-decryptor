r"""PAD-1917 proof shot: Mod Pack > Import on a JJP project, a pack made on the game's previous version.

    python scripts/shot_pad1917.py <app tree> <out_dir> <prefix>

Builds two tiny stand-in JJP projects in a scratch folder (nothing real is touched): Harry Potter 1.26, with
three replaced files exported as a mod pack, and Harry Potter 1.27, which no longer has one of those files.
The app opens on JJP with the 1.27 project, Import Mod Pack is pressed (the file picker answers with the
pack) and the confirmation is photographed to <prefix>modpack_import.png.  Its text is printed too.
"""

import hashlib
import json
import os
import shutil
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402

LAUNCHER = r'''
import sys
sys.path.insert(0, %(tree)r)
from pinball_decryptor.webui import compat
compat.filedialog.askopenfilename = lambda *a, **k: %(pack)r
from pinball_decryptor.webui import host
sys.argv = ["host"] + sys.argv[1:]
sys.exit(host.main())
'''

FILES = {
    "video/attract/hp_intro.mp4": b"stock intro",
    "video/modes/hp_dragon.mp4": b"stock dragon",
    "audio/callouts/hp_great_hall.ogg": b"stock great hall",
    "audio/music/hp_theme.ogg": b"stock theme",
}
MINE = ["video/attract/hp_intro.mp4", "video/modes/hp_dragon.mp4", "audio/music/hp_theme.ogg"]
GONE_IN_127 = "video/modes/hp_dragon.mp4"


def _project(folder, version, files):
    os.makedirs(folder)
    lines = []
    for rel, data in files.items():
        p = os.path.join(folder, *rel.split("/"))
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "wb") as f:
            f.write(data)
        lines.append("%s *./%s" % (hashlib.md5(data).hexdigest(), rel))
    with open(os.path.join(folder, ".checksums.md5"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    pr = hashlib.sha1(("hp " + version).encode()).hexdigest()
    label = "Harry Potter %s" % version
    lin = {"format": 1, "id": pr[:32], "stock": {"sidx": "hp", "label": label, "print": pr},
           "source": {"print": pr, "name": "hp-%s.iso" % version, "status": "official", "label": label,
                      "rev": 0, "at": "2026-12-05 10:00"}, "revs": []}
    with open(os.path.join(folder, ".pad-lineage.json"), "w", encoding="utf-8") as f:
        json.dump(lin, f)
    with open(os.path.join(folder, ".extract_source.json"), "w", encoding="utf-8") as f:
        json.dump({"input_name": "hp-%s.iso" % version}, f)


def main():
    tree, out_dir, prefix = sys.argv[1], sys.argv[2], sys.argv[3]
    os.makedirs(out_dir, exist_ok=True)
    scratch = os.path.join(out_dir, "_scratch_" + prefix.strip("_") or "run")
    shutil.rmtree(scratch, ignore_errors=True)
    os.makedirs(scratch)
    old, new = os.path.join(scratch, "hp_126"), os.path.join(scratch, "hp_127")
    _project(old, "1.26", FILES)
    _project(new, "1.27", {k: v for k, v in FILES.items() if k != GONE_IN_127})
    sys.path.insert(0, tree)
    from pinball_decryptor.core import lineage, modpack
    assert lineage.LINEAGE_FORMAT == 1
    for rel in MINE:
        with open(os.path.join(old, *rel.split("/")), "wb") as f:
            f.write(b"my own " + rel.encode())
    pack = os.path.join(scratch, "hp 1.26 mods.zip")
    modpack.export_mod_pack(old, pack)

    launcher = os.path.join(scratch, "launch.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % {"tree": tree, "pack": pack})
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "jjp",
                   "manufacturers": {"jjp": {"write_assets": new, "extract_output": new}}}, f)
    import site
    env = {"PYTHONPATH": site.getusersitepackages(), "PAD_UI_NO_RIG": "", "PAD_UI_NO_PREREQS": "",
           "PAD_SPACE_KEEPER": "0", "PAD_DISK_GIVEBACK": "0"}
    proc, url = webui_shot.start_server(settings, scratch, extra_env=env, app_cmd=[sys.executable, launcher])
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1300, "height": 820})
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            time.sleep(1)
            webui_shot.api(url, "ui.select_tab", "modpack")
            time.sleep(1)
            webui_shot.api(url, "modpack.import_pack")
            page.wait_for_selector(".modal", timeout=30000)
            time.sleep(1)
            print(page.locator(".modal").last.inner_text())
            path = os.path.join(out_dir, prefix + "modpack_import.png")
            page.screenshot(path=path)
            print("shot", path)
            browser.close()
    finally:
        webui_shot.stop_all()


if __name__ == "__main__":
    main()
