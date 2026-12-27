"""PAD-2497 shots: themes on Barrels of Fun, American Pinball and Spooky.

    python scripts/shot_pad2497.py <repo to run> <out dir> --prefix before|after [--only <name>] [--projects <dir>]

<dir> holds an extracted project per game (bof_labyrinth, ap_houdini, spooky_h78). Each gets three themes in its sidecar
(pictures and clips made here, flat colours); <prefix>_<name>.png is the Themes, Images or Video tab. The games are shot
side by side, a server each. Nothing is written to a card."""
import json
import os
import site
import sys
import tempfile
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402

#: name -> (project folder, maker, tab, theme shown by the picker)
SHOTS = {"themes-bof": ("bof_labyrinth", "bof", "themes", 0), "themes-ap": ("ap_houdini", "ap", "themes", 0),
         "themes-spooky": ("spooky_h78", "spooky", "themes", 0),
         "images-bof": ("bof_labyrinth", "bof", "images", 2), "video-spooky": ("spooky_h78", "spooky", "video", 2)}


def staged(project):
    """Three themes; the pictures and clips the first files found, given files of their own."""
    from PIL import Image
    pics, clips, art = [], [], os.path.join(project, "..", "art")
    os.makedirs(art, exist_ok=True)
    for d, dirs, files in os.walk(project):
        dirs[:] = sorted(x for x in dirs if not x.startswith("."))
        for f in sorted(files):
            rel = os.path.relpath(os.path.join(d, f), project).replace(os.sep, "/")
            if f.lower().endswith((".png", ".jpg")) and len(pics) < 400 and "test" not in rel.lower():
                pics.append(rel)
            if f.lower().endswith((".webm", ".ogv", ".mp4")):
                clips.append(rel)
    files = []
    for i, c in enumerate(((190, 40, 40), (40, 90, 190), (230, 190, 40))):
        p = os.path.abspath(os.path.join(art, "winter_%d.png" % (i + 1)))
        Image.new("RGB", (640, 360), c).save(p)
        files.append(p)
    pics = [r for r in pics if "_EDITABLE" in r] or pics
    out = {"names": ["Standard", "Winter", "Black and white"], "on": True,
           "images": {"2": {r: files[i % 3] for i, r in enumerate(pics[:5])}}, "video_on": [3]}
    if clips:
        out["clips"] = {"2": {clips[0]: os.path.join(project, *clips[-1].split("/"))}}
    return {"scene_variants": out, "video_color_profiles": {"@3:theme video": {"name": "Black and white",
                                                                               "gamma": [1, 1, 1], "gain": [1, 1, 1], "lift": [0, 0, 0], "saturation": 0.0}}}


def shoot(repo, out, name, prefix, projects, results):
    folder, maker, tab, theme = SHOTS[name]
    project = os.path.join(projects, folder)
    scratch = tempfile.mkdtemp(prefix="pad2497-")
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": maker, "projects": [
            {"folder": project, "manufacturer": maker, "last_opened": "2099-01-01 00:00"}]}, f)
    env = {"PYTHONPATH": repo + os.pathsep + site.getusersitepackages()}
    for m in ("jjp", "spooky", "pb", "bof", "ap", "dp"):
        env["PAD_%s_MODES_DIR" % m.upper()] = os.path.join(scratch, m + "_modes")
    proc, url = webui_shot.start_server(settings, scratch, extra_env=env)
    api = lambda m, *a: webui_shot.api(url, m, *a)                  # noqa: E731
    from playwright.sync_api import sync_playwright
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0');"
                                 " localStorage.setItem('pad.colorbar.open', '0');"
                                 " localStorage.setItem('pad.colorbar.open.themes', '0');"
                                 " localStorage.setItem('pad.hint.mymachines', '1'); } catch (e) {}")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            opener = threading.Thread(target=lambda: api("ui.call_back", "on_open_recent_project", project), daemon=True)
            opener.start()
            for _ in range(40):
                page.wait_for_timeout(500)
                if not opener.is_alive():
                    break
            try:
                api("ui.select_tab", tab)
            except RuntimeError:                        # before: this maker has no such tab
                api("ui.select_tab", "images")
            page.wait_for_timeout(2500)
            if theme:
                try:
                    api("imgsets.pick", theme)
                except RuntimeError as e:
                    print(name, "no theme picker:", str(e)[:90], flush=True)
            page.wait_for_timeout(6000)
            for word in ("Got it", "Not now"):
                got = page.get_by_text(word, exact=True)
                if got.count() and got.first.is_visible():
                    got.first.click()
            page.mouse.move(5, 5)
            page.wait_for_timeout(700)
            page.screenshot(path=os.path.join(out, "%s_%s.png" % (prefix, name)))
            results[name] = errors
            browser.close()
    finally:
        proc.terminate()


def main():
    sys.stdout.reconfigure(errors="replace")
    arg = lambda k, d: sys.argv[sys.argv.index(k) + 1] if k in sys.argv else d      # noqa: E731
    repo, out = (os.path.abspath(a) for a in sys.argv[1:3])
    projects = arg("--projects", r"C:\tmp\PAD-2497\proj")
    names = [n for n in SHOTS if arg("--only", n) == n]
    webui_shot.REPO = repo
    sys.path.insert(0, repo)
    from pinball_decryptor.core import project_file
    os.makedirs(out, exist_ok=True)
    for folder in sorted({SHOTS[n][0] for n in names}):
        with open(os.path.join(projects, folder, ".staged_changes.json"), "w", encoding="utf-8") as f:
            json.dump(staged(os.path.join(projects, folder)), f)
        if not project_file.has_anchor(os.path.join(projects, folder)):
            project_file.save(project_file.anchor_path(os.path.join(projects, folder)),
                              manufacturer_key=next(SHOTS[n][1] for n in names if SHOTS[n][0] == folder),
                              paths={"write_assets": os.path.join(projects, folder)}, extract_options={})
    results = {}
    jobs = [threading.Thread(target=shoot, args=(repo, out, n, arg("--prefix", "after"), projects, results)) for n in names]
    for j in jobs:
        j.start()
    for j in jobs:
        j.join()
    print("page errors:", results)


if __name__ == "__main__":
    main()
