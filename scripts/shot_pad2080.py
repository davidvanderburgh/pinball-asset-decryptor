r"""PAD-2080 proof shots: the Mod Pack tab, and importing a pack that left its movie clips out.

    python scripts/shot_pad2080.py <app tree> <out_dir> <prefix>

Builds a tiny stand-in JJP project in a scratch folder (nothing real is touched) and photographs the Mod
Pack tab to <prefix>modpack.png.  When the tree has own-media packs (PAD-2080), it also makes a made-up
"movie" with ffmpeg, puts a clip cut from it in the project, exports a pack that leaves the clip out, and
photographs Import Mod Pack's question to <prefix>modpack_import.png (its text is printed too).
"""

import hashlib
import json
import os
import shutil
import subprocess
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
compat.filedialog.askdirectory = lambda *a, **k: %(movies)r
from pinball_decryptor.webui import host
sys.argv = ["host"] + sys.argv[1:]
sys.exit(host.main())
'''

FILES = {
    "video/attract/hp_intro.mp4": b"stock intro",
    "audio/music/hp_theme.ogg": b"stock theme",
}


def _project(folder, files):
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
    with open(os.path.join(folder, ".extract_source.json"), "w", encoding="utf-8") as f:
        json.dump({"input_name": "hp-1.27.iso"}, f)


def _ff(*args):
    from pinball_decryptor.core.audio import find_ffmpeg
    subprocess.run([find_ffmpeg(), "-v", "error", "-y"] + list(args), check=True)


def main():
    tree, out_dir, prefix = sys.argv[1], sys.argv[2], sys.argv[3]
    os.makedirs(out_dir, exist_ok=True)
    scratch = os.path.join(out_dir, "_scratch_" + (prefix.strip("_") or "run"))
    shutil.rmtree(scratch, ignore_errors=True)
    os.makedirs(scratch)
    proj = os.path.join(scratch, "hp_127")
    _project(proj, FILES)
    sys.path.insert(0, tree)
    own = os.path.isfile(os.path.join(tree, "pinball_decryptor", "core", "own_media.py"))
    pack = os.path.join(scratch, "hp mods.zip")
    movies = os.path.join(scratch, "My movies")
    if own:
        from pinball_decryptor.core import modpack, own_media
        os.makedirs(movies)
        film = os.path.join(movies, "Wizard Film.mkv")
        _ff("-f", "lavfi", "-i", "mandelbrot=s=640x272:r=24", "-f", "lavfi",
            "-i", "anoisesrc=d=40:c=pink:a=0.3", "-t", "40", "-c:v", "libx264", "-crf", "23",
            "-c:a", "libvorbis", "-shortest", film)
        _ff("-ss", "12", "-i", film, "-t", "5", "-vf", "scale=1360:578,pad=1360:768:0:95",
            "-r", "30", "-c:v", "libx264", "-an", os.path.join(proj, "video", "attract", "hp_intro.mp4"))
        with open(os.path.join(proj, "audio", "music", "hp_theme.ogg"), "wb") as f:
            f.write(b"my own theme")
        modpack.export_mod_pack(proj, pack)
        res = own_media.strip_zip(pack, [movies])
        print("left out", res.left_out, "kept", res.kept)
    else:
        with open(os.path.join(proj, "video", "attract", "hp_intro.mp4"), "wb") as f:
            f.write(b"my own intro")

    launcher = os.path.join(scratch, "launch.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % {"tree": tree, "pack": pack, "movies": movies})
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "jjp",
                   "manufacturers": {"jjp": {"write_assets": proj, "extract_output": proj}}}, f)
    import site
    env = {"PYTHONPATH": site.getusersitepackages(), "PAD_UI_NO_RIG": "", "PAD_UI_NO_PREREQS": "",
           "PAD_SPACE_KEEPER": "0", "PAD_DISK_GIVEBACK": "0",
           "PAD_OWN_MEDIA_CACHE": os.path.join(scratch, "cache")}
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
            time.sleep(1.5)
            path = os.path.join(out_dir, prefix + "modpack.png")
            page.screenshot(path=path)
            print("shot", path)
            if own:
                webui_shot.api(url, "modpack.import_pack")
                page.wait_for_selector(".modal", timeout=60000)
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
