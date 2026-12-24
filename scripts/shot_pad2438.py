"""PAD-2438 screenshots: the Write tab of a JJP (Toy Story 4) and a Spooky (Beetlejuice) project whose only staged
change is four clips, a photo and a text card on the Attract tab.

    python scripts/shot_pad2438.py <repo to serve> <out dir> --prefix before|after [--only jjp|spooky]

Serves the app on scratch settings and scratch mode folders; the project and the game file are stand-ins (the app
tells the game from their names), so nothing of the makers' is needed and nothing real is written to.
"""
import hashlib
import json
import os
import shutil
import site
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import webui_shot  # noqa: E402

#: maker, title label, project files, the game file's name
MAKERS = [
    ("jjp", "ToyStory-v02.04", {}, "ToyStory-v02.04.iso"),
    ("spooky", "beetlejuice-2026.09.15.11",
     {".spooky_meta": json.dumps({"game": "Beetlejuice"}), "version.txt": "2026.09.15.11\n"},
     "beetlejuice-2026.09.15.11.pkg"),
]


def put(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data.encode("utf-8") if isinstance(data, str) else data)


def shoot(repo, out, prefix, mfr, label, extra, card):
    scratch = tempfile.mkdtemp(prefix="pad2438-%s-" % mfr, dir=r"C:\tmp")
    project = os.path.join(scratch, os.path.splitext(card)[0])
    for rel, text in extra.items():
        put(os.path.join(project, *rel.split("/")), text)
    os.makedirs(os.path.join(project, "graphics"), exist_ok=True)
    put(os.path.join(project, "graphics", "logo.png"), b"stand-in picture")
    sums = "".join("%s  %s\n" % (hashlib.md5(open(os.path.join(project, *r.split("/")), "rb").read()).hexdigest(), r)
                   for r in ["graphics/logo.png"] + [x for x in extra if not x.startswith(".")])
    put(os.path.join(project, ".checksums.md5"), sums)
    cardp = os.path.join(scratch, card)
    put(cardp, b"\0" * 4096)
    modes = os.path.join(scratch, "modes")
    examples = os.path.join(repo, "tools", "jjp_emu" if mfr == "jjp" else "spooky_emu", "modes", "examples", label)
    shutil.copytree(examples, os.path.join(modes, label))
    ext = "mkv" if mfr == "jjp" else "webm"
    clips = ["clip_%d.%s" % (n, ext) for n in range(1, 5)]
    for name in clips + ["arcade_night.png"]:
        put(os.path.join(modes, label, name), b"stand-in")
    with open(os.path.join(modes, label, "title.cfg"), "a", encoding="utf-8", newline="\n") as f:
        f.write("".join("attract_item = %s\n" % c for c in clips + ["arcade_night.png", "text 6 Welcome|Have fun"]))
    settings = os.path.join(scratch, "settings.json")
    put(settings, json.dumps({
        "disclaimer_accepted": True, "last_manufacturer": mfr,
        "manufacturers": {mfr: {"extract_output": project, "write_assets": project, "write_original": cardp}}}))
    proc, url = webui_shot.start_server(
        settings, scratch, app_cmd=[sys.executable, os.path.join(repo, "Pinball Asset Decryptor.pyw")],
        extra_env={"PYTHONPATH": site.getusersitepackages(), "PAD_UI_NO_RIG": "1", "PAD_UI_NO_PREREQS": "1",
                   "PAD_TITLE_CACHE": os.path.join(scratch, "titles"),
                   "PAD_JJP_MODES_DIR": modes, "PAD_SPOOKY_MODES_DIR": modes,
                   "PYTHONUSERBASE": os.path.join(os.environ.get("APPDATA", ""), "Python")})
    from playwright.sync_api import sync_playwright
    try:
        webui_shot.api(url, "ui.pick_manufacturer", mfr)
        webui_shot.api(url, "ui.set", "write", "assets", project)
        webui_shot.api(url, "ui.set", "write", "original", cardp)
        webui_shot.api(url, "ui.select_tab", "write")
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0');"
                                 " localStorage.setItem('pad.hint.mymachines', '1'); } catch (e) {}")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            time.sleep(12)                                  # the change scan runs off the loop
            path = os.path.join(out, "%s_write-list-%s.png" % (prefix, mfr))
            page.screenshot(path=path)
            print("shot", path, flush=True)
            browser.close()
    finally:
        proc.terminate()
        try:
            proc.wait(10)
        except Exception:                                   # noqa: BLE001
            proc.kill()
        shutil.rmtree(scratch, ignore_errors=True)


def main():
    repo, out = (os.path.abspath(a) for a in sys.argv[1:3])
    prefix = sys.argv[sys.argv.index("--prefix") + 1]
    only = sys.argv[sys.argv.index("--only") + 1] if "--only" in sys.argv else ""
    for m in MAKERS:
        if not only or m[0] == only:
            shoot(repo, out, prefix, *m)


if __name__ == "__main__":
    main()
