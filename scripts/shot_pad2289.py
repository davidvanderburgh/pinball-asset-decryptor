r"""PAD-2289: the right-click menus that carry "See it in the game", and the click itself on a hidden rig.

    python scripts/shot_pad2289.py <app tree> <out dir> <prefix> <project> [--rig SLOT --click KIND=ROW ...]

Serves <app tree> on scratch settings with <project> open and shoots the open menu of a row on the Audio, Video
and Images tabs (<prefix>_audio-menu.png ...). With --rig the app really starts the emulator, on that slot,
hidden and muted, and each --click (audio=<text in the row>) is clicked there; the strip's words are printed and
the tab is shot when it is done (<prefix>_emulate-<kind>.png).
"""
import argparse
import json
import os
import shutil
import site
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402

# guarded: the app's helper processes import this file again
LAUNCHER = "import sys\nsys.path.insert(0, %r)\nif __name__ == '__main__':\n" \
           "    from pinball_decryptor.webui import host\n" \
           "    sys.argv = ['host'] + sys.argv[1:]\n    sys.exit(host.main())\n"
ENTRY = "See it in the game"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("tree"), ap.add_argument("out"), ap.add_argument("prefix"), ap.add_argument("project")
    ap.add_argument("--mfr", default="stern")
    ap.add_argument("--spike3", action="store_true", help="the project is a Spike 3 card's")
    ap.add_argument("--card", default="", help="the card or disk image the Extract tab has picked")
    ap.add_argument("--rig", default="")
    ap.add_argument("--click", action="append", default=[])
    ap.add_argument("--menus", action="append", default=[], help="kind=row text, for the menu shots")
    ap.add_argument("--wait", type=float, default=1500)
    a = ap.parse_args()
    out = os.path.abspath(a.out)
    os.makedirs(out, exist_ok=True)
    scratch = os.path.join(os.environ.get("PAD_SHOT_SCRATCH", "C:/tmp/pad2289"), "_scratch_" + a.prefix)
    shutil.rmtree(scratch, ignore_errors=True)
    os.makedirs(scratch)
    launcher = os.path.join(scratch, "launch.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % os.path.abspath(a.tree))
    settings = os.path.join(scratch, "settings.json")
    project = os.path.abspath(a.project)
    a.tree_abs = os.path.abspath(a.tree).replace("\\", "/")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": a.mfr,
                   "manufacturers": {a.mfr: {"extract_output": project, "write_assets": project,
                                             "extract_input": a.card}}}, f)
    env = {"PYTHONPATH": site.getusersitepackages(), "PAD_SPACE_KEEPER": "0", "PAD_DISK_GIVEBACK": "0"}
    if a.rig:
        env.update(PAD_UI_NO_RIG="", PAD_UI_CAPTURE="", PAD_SLOT=a.rig, PAD_LABEL="PAD-2289", PAD_HIDDEN="1")
    _proc, url = webui_shot.start_server(settings, scratch, extra_env=env, app_cmd=[sys.executable, launcher])
    api = lambda m, *x: webui_shot.api(url, m, *x)                  # noqa: E731
    from playwright.sync_api import sync_playwright
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1400, "height": 950})
            page.on("pageerror", lambda e: print("PAGE ERROR", e, flush=True))
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0');"
                                 " localStorage.setItem('pad.colorbar.open', '0');"
                                 " localStorage.setItem('pad.hint.mymachines', '1'); } catch (e) {}")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            api("ui.set", "write", "assets", project)
            if a.mfr == "dp":
                api("ui.set", "emulate_dp", "img", a.card)

            def menu(kind, text):
                api("ui.select_tab", kind)
                box = page.locator(".search input:visible").first
                box.wait_for(timeout=60000)
                row = page.locator(".tr:visible", has_text=text).first
                end = time.time() + 75
                while not row.count():                               # the list draws only the rows in view
                    box.fill(text)
                    time.sleep(1.5)
                    if time.time() > end:
                        page.screenshot(path=os.path.join(scratch, "stuck.png"))
                        sys.exit("no row %r on %s, see %s/stuck.png" % (text, kind, scratch))
                time.sleep(2)
                row.click(button="right")
                page.locator(".menu [role=menuitem]").first.wait_for(timeout=20000)
                time.sleep(0.6)

            def grab(kind):
                """Six frames of the game's own screen, over the few seconds the asset plays."""
                if a.mfr == "stern":
                    return grab_spike3(kind)
                import importlib
                import subprocess
                sys.path.insert(0, a.tree)
                os.environ.update(PAD_SLOT=a.rig, PAD_LABEL="PAD-2289")
                core = importlib.import_module("pinball_decryptor.webui.emulate_%s_core" % a.mfr)
                for i in range(6):
                    path = os.path.join(out, "%s_game-%s-%d.png" % (a.prefix, kind, i))
                    wsl = "/mnt/%s%s" % (path[0].lower(), path[2:].replace("\\", "/"))
                    r = subprocess.run(core.rig_cmd_root("grab.sh" if a.mfr == "jjp" else "shot.sh", wsl,
                                                          distro=os.environ.get("SHOT_DISTRO", "PAD-Runtime")),
                                       capture_output=True, text=True)
                    if r.returncode:
                        print("no frame:", (r.stderr or r.stdout).strip()[-200:], flush=True)
                        break
                    time.sleep(0.4)
                return True

            def grab_spike3(kind):
                """The newest frames the Spike 3 run dumped of its own screen."""
                import subprocess
                from PIL import Image
                for i in range(6):
                    ppm = os.path.join(scratch, "frame.ppm")
                    wsl = "/mnt/%s%s" % (ppm[0].lower(), ppm[2:].replace("\\", "/"))
                    subprocess.run(["wsl.exe", "-d", "PAD-Runtime", "-u", "root", "--", "python3", "-c",
                                    "import sys,shutil; sys.path.insert(0, sys.argv[1]); import s3press; "
                                    "shutil.copyfile(s3press.newest_frame(int(sys.argv[2])), sys.argv[3])",
                                    "/mnt/%s%s/tools/spike3_emu" % (a.tree_abs[0].lower(), a.tree_abs[2:]), a.rig, wsl])
                    if os.path.exists(ppm):
                        Image.open(ppm).save(os.path.join(out, "%s_game-%s-%d.png" % (a.prefix, kind, i)))
                    time.sleep(0.4)
                return True

            for pair in a.menus:
                kind, text = pair.split("=", 1)
                menu(kind, text)
                items = page.locator(".menu [role=menuitem]").all_inner_texts()
                hit = page.locator(".menu [role=menuitem]", has_text=ENTRY)
                if hit.count():
                    hit.first.hover()
                    time.sleep(1.2)
                path = os.path.join(out, "%s_%s-menu.png" % (a.prefix, kind))
                page.screenshot(path=path)
                print("shot", path, [i.strip() for i in items], flush=True)
                page.keyboard.press("Escape")
            up = False
            for pair in a.click:
                kind, text = pair.split("=", 1)
                menu(kind, text)
                t0 = time.time()
                page.locator(".menu [role=menuitem]", has_text=ENTRY).first.click()
                last, grabbed = "", False
                while time.time() - t0 < a.wait:
                    box = page.locator(".emu-see")
                    now = page.locator(".emu-see-msg").first.inner_text() if box.count() else ""
                    if now != last:
                        last = now
                        print("%5.1fs %s: %s" % (time.time() - t0, kind, now), flush=True)
                    if (a.mfr != "stern" or a.spike3) and "playing now" in now and not grabbed:
                        grabbed = grab(kind)
                    if now and box.get_by_role("button", name="Close").count():
                        break
                    time.sleep(0.3)
                page.screenshot(path=os.path.join(out, "%s_emulate-%s.png" % (a.prefix, kind)))
                print("DONE", kind, flush=True)
                up = up or "playing now" in last
                flag = os.path.join(scratch, "next_%s" % kind)       # the caller looks at the game first
                end = time.time() + (40 if a.mfr == "stern" and not a.spike3 else 3)
                while not os.path.exists(flag) and time.time() < end:
                    time.sleep(0.5)
            if up:                                                  # else the button would start the game
                api("emulate.toggle" if a.mfr == "stern" else "emulate_%s.toggle" % a.mfr)
                time.sleep(12)
            browser.close()
    finally:
        webui_shot.stop_all()


if __name__ == "__main__":
    main()
