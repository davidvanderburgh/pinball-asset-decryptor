r"""PAD-2022 proof shot: Project > Export replacement files opened again on a project exported before.

    python scripts/shot_pad2022.py <app tree> <out dir> <prefix>

Serves <app tree> on scratch settings with a scratch project: three clips and two sounds, exported
once into "GZ retheme export" (the project pointed at the copies), then a new clip added and one
sound swapped for another file.  Opens the export window again and shoots it:
<prefix>_export_again.png.  Nothing real is touched.
"""
import json
import os
import shutil
import site
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402

LAUNCHER = r'''
import sys
sys.path.insert(0, %r)
from pinball_decryptor.webui import host
sys.argv = ["host"] + sys.argv[1:]
sys.exit(host.main())
'''


def _file(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data)
    return path


def main():
    tree, out, prefix = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2]), sys.argv[3]
    sys.path.insert(0, tree)
    from pinball_decryptor.core import replacement_export as rx, staged_changes
    os.makedirs(out, exist_ok=True)
    scratch = os.path.join(out, "_scratch_" + prefix)
    shutil.rmtree(scratch, ignore_errors=True)
    os.makedirs(scratch)
    launcher = os.path.join(scratch, "launch.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % tree)
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern"}, f)
    lib = os.path.join(scratch, "Retheme work")
    env = {"PYTHONPATH": site.getusersitepackages(), "PAD_UI_NO_RIG": "1", "PAD_UI_NO_PREREQS": "1",
           "PAD_SPACE_KEEPER": "0", "PAD_DISK_GIVEBACK": "0",
           "PAD_SOURCE_ALIASES": os.path.join(scratch, "source_aliases.json")}
    os.environ.update(env)
    proc, url = webui_shot.start_server(settings, scratch, extra_env=env, app_cmd=[sys.executable, launcher])
    api = lambda m, *a: webui_shot.api(url, m, *a)                  # noqa: E731
    from playwright.sync_api import sync_playwright
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1400, "height": 1000})
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0');"
                                 " localStorage.setItem('pad.colorbar.open', '0'); } catch (e) {}")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            r = api("shellx.project_new_create", scratch, "Godzilla retheme", "stern", "")
            project = os.path.join(scratch, "Godzilla retheme")
            print("project", r)
            staged = {
                "video": {"video/attract/GZ_Intro.mp4": _file(os.path.join(lib, "clips", "intro v3.mp4"), b"i" * 9000),
                          "video/modes/GZ_Mecha.mp4": _file(os.path.join(lib, "clips", "mecha.mp4"), b"m" * 7000),
                          "video/modes/GZ_Bridge.mp4": _file(os.path.join(lib, "clips", "bridge.mp4"), b"b" * 8000)},
                "audio": {"audio/GZ_Roar.wav": _file(os.path.join(lib, "sfx", "roar.wav"), b"RIFF" + b"r" * 3000),
                          "audio/GZ_Music1.wav": _file(os.path.join(lib, "music", "doom.wav"), b"RIFF" + b"d" * 5000)},
            }
            staged_changes.save(project, staged)
            # the export made before: into its own folder, the project pointed at the copies
            dest = os.path.join(scratch, "GZ retheme export")
            pl = rx.plan(staged, dest, project)
            done = rx.export(staged, pl)
            rx.write_record(dest, rx.make_record(staged, done["mapping"], dest, game="Godzilla"))
            staged, _n = rx.repoint(staged, done["mapping"])
            # since then: a new clip, and the music swapped for another file
            staged["video"]["video/modes/GZ_Tokyo.mp4"] = _file(os.path.join(lib, "clips", "tokyo.mp4"), b"t" * 6000)
            staged["audio"]["audio/GZ_Music1.wav"] = _file(os.path.join(lib, "music", "doom v2.wav"), b"RIFF" + b"e" * 5200)
            staged_changes.save(project, staged)
            time.sleep(1)
            page.get_by_text("Godzilla retheme", exact=True).first.click()
            page.get_by_text("Export replacement files", exact=False).first.click()
            page.locator(".sx-export").first.wait_for(timeout=30000)
            time.sleep(2.5)
            page.mouse.move(1390, 600)
            time.sleep(1.0)
            st = webui_shot.state(url).get("shellx", {}).get("export") or {}
            print("dest", st.get("dest"))
            print("status", st.get("status"))
            print("rows", [(r_["to"], r_["state"]) for r_ in st.get("rows") or []])
            path = os.path.join(out, "%s_export_again.png" % prefix)
            page.screenshot(path=path)
            print("shot", path)
            browser.close()
    finally:
        webui_shot.stop_all()


if __name__ == "__main__":
    main()
