"""PAD-2440 proof shots: Best size for every clip (Video tab).

    python scripts/shot_pad2440.py <out dir> before|after

A made-up Spike 2 project of test-picture clips: three 1360x768 slots in a player that zooms to 1.32x and one 176x128
slot in a player that zooms to 1.6x, each with a replacement; one has Imported size ticked, so it goes on oversized.
Shots: <prefix>_video-tab.png, <prefix>_as-is-tip.png, and after only, after_best-size-summary.png (the button's question).
"""
import json
import os
import shutil
import site
import subprocess
import sys
import tempfile
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.dirname(HERE)]
import webui_shot  # noqa: E402

from pinball_decryptor.core import project_file  # noqa: E402
from pinball_decryptor.core.video import find_ffmpeg  # noqa: E402
from pinball_decryptor.plugins.stern.scene_edit import RELDIR  # noqa: E402

#: slot, its size, its player's zoom, the replacement's size, Imported size
CLIPS = (("battle_intro", (1360, 768), 1.32, (1920, 1080), True),
         ("city_attack", (1360, 768), 1.32, (1920, 1080), False),
         ("monster_wins", (1360, 768), 1.32, (1280, 720), False),
         ("tv_in_the_corner", (176, 128), 1.6, (640, 480), False))

#: the shared player's crops: label, zoom, place
CROPS = (("Normal", 1.0, 0, 0), ("ScoreFrame", 1.065, -43, -98), ("SquareCrop", 1.29, -197, -126),
         ("LetterboxCrop", 1.32, -217, -123))


def clip(path, wh, hue):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    subprocess.run([find_ffmpeg(), "-v", "error", "-y", "-f", "lavfi", "-i",
                    "testsrc2=size=%dx%d:rate=30:duration=1,hue=h=%d" % (*wh, hue),
                    "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", path], check=True)


def make(root):
    project, mine = os.path.join(root, "My Spike 2 project"), os.path.join(root, "my clips")
    kids, objects, picks, shared = [], {}, {}, []
    for i, (name, slot, zoom, rep, _keep) in enumerate(CLIPS):
        clip(os.path.join(project, "video", name + ".mp4"), slot, 0)
        picks["video/%s.mp4" % name] = os.path.join(mine, "my_%s.mp4" % name)
        clip(picks["video/%s.mp4" % name], rep, 120)
        if zoom == CROPS[-1][1]:
            shared.append(name)
        else:
            kids.append({"id": i + 1, "kf": [[1, 1]], "tr": [[1, [zoom, 0, 0, zoom, 0, 0]]], "comps": [[1, 100 + i]]})
            objects[str(100 + i)] = {"kind": "Video", "name": "video.%s" % name, "w": slot[0], "h": slot[1],
                                     "clips": [name]}
    # the in-game clips share one player, with a labelled frame for each way the game shows one (as Godzilla's does)
    kids.insert(0, {"id": 600, "kf": [[1, 1]], "comps": [[1, 600]],
                    "tr": [[i + 1, [z, 0, 0, z, x, y]] for i, (_n, z, x, y) in enumerate(CROPS)]})
    objects["600"] = {"kind": "Video", "name": "video.VideoSurface", "w": 1360, "h": 768, "clips": shared}
    scenes = os.path.join(project, *RELDIR)
    os.makedirs(scenes, exist_ok=True)
    with open(os.path.join(scenes, "scene_tree.json"), "w", encoding="utf-8") as f:
        json.dump({"/card": {"root": {"kids": kids, "frames": len(CROPS),
                                      "labels": [[c[0], i + 1] for i, c in enumerate(CROPS)]}, "objects": objects}}, f)
    with open(os.path.join(project, ".staged_changes.json"), "w", encoding="utf-8") as f:
        json.dump({"video": picks, "video_keep_size_slots":
                   {"video/%s.mp4" % c[0]: True for c in CLIPS if c[4]}}, f)
    project_file.save(project_file.anchor_path(project), manufacturer_key="stern", paths={"assets": project},
                      extract_options={})
    return project


def main():
    out, prefix = os.path.abspath(sys.argv[1]), sys.argv[2]
    root = tempfile.mkdtemp(prefix="pad2440-")
    project = make(root)
    settings = os.path.join(root, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "projects": [
            {"folder": project, "manufacturer": "stern", "last_opened": "2099-01-01 00:00"}]}, f)
    proc, url = webui_shot.start_server(settings, os.path.join(root, "srv"),
                                        extra_env={"PYTHONPATH": site.getusersitepackages()})
    from playwright.sync_api import sync_playwright
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1680, "height": 900})
            page.add_init_script("try { localStorage.setItem('pad.colorbar.open', '0');"
                                 " localStorage.setItem('pad.hint.mymachines', '1'); } catch (e) {}")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            webui_shot.api(url, "ui.pick_manufacturer", "stern")
            t = threading.Thread(target=lambda: webui_shot.api(
                url, "ui.call_back", "on_open_recent_project", project), daemon=True)
            t.start()
            t.join(15)
            webui_shot.api(url, "ui.select_tab", "video")
            end = time.time() + 20
            while time.time() < end:
                rows = webui_shot.state(url).get("video", {}).get("rows") or []
                if len(rows) == len(CLIPS) and all(r.get("rw") for r in rows):
                    break
                time.sleep(0.5)
            print([(r["name"], r.get("ri"), r.get("rc"), r.get("rw"), r.get("k")) for r in rows])
            page.get_by_text("battle_intro").first.click(timeout=5000)
            time.sleep(2)
            if prefix == "after":
                tick = page.get_by_text("Full frame", exact=True).first
                tick.click()
                time.sleep(2.5)
                tick.hover()
                time.sleep(1.5)
                page.screenshot(path=os.path.join(out, "after_full-frame.png"))
                print("full frame", [(r["name"], r.get("ri"), r.get("rc"), r.get("rw")) for r in
                                     webui_shot.state(url)["video"]["rows"]])
                tick.click()
                time.sleep(2)
                page.get_by_role("button", name="Best size for every clip").click()
                time.sleep(1.5)
                page.screenshot(path=os.path.join(out, "after_best-size-summary.png"))
                page.keyboard.press("Enter")
                time.sleep(2.5)
                rows = webui_shot.state(url)["video"]["rows"]
                print([(r["name"], r.get("ri"), r.get("rc"), r.get("rw"), r.get("k")) for r in rows])
            page.screenshot(path=os.path.join(out, prefix + "_video-tab.png"))
            page.get_by_text("Use my files as-is — never").first.hover()
            time.sleep(1.5)
            page.screenshot(path=os.path.join(out, prefix + "_as-is-tip.png"))
            browser.close()
    finally:
        proc.terminate()
        time.sleep(1)
        shutil.rmtree(root, ignore_errors=True)


if __name__ == "__main__":
    main()
