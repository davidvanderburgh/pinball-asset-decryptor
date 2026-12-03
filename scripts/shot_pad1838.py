r"""PAD-1838 proof shots: the Video modes page lists the recorded games a video mode was played in.

    python scripts/shot_pad1838.py <repo> <out.png> <view> --store <PC history store> [--mid id-pad1792rig]

<view> is one of:
  vmode     the Video modes tab on Scoop Raid (PAD-1668's proof project), scrolled to the foot of its page
  timeline  the game opened from that page's Open button: the Network tab's timeline on SCOOP RAID's start

The PC's copy of the history is a COPY of <store>/<mid>: the games PAD-1792's rig proof recorded on the emulator
(scripts/proof_pad1792_rig.py), in which the blocks mode VIDEO SCOOP started the video mode Scoop Raid, recorded
by the machine as SCOOP RAID.  The project is made fresh by scripts/pad1668_project.py.  <repo> may be an export
of main without this script or pad1668_project.py: both are run from this script's own folder.

Needs Playwright (the user site-packages one), the installed Edge and the card in D:\Pinball\images\Stern\spike2.
"""
import json
import os
import shutil
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402
import pad1668_project  # noqa: E402

LAUNCHER = r'''
import sys
sys.path.insert(0, %(repo)r)
from pinball_decryptor.core import machine_history
machine_history.root = lambda: %(store)r
from pinball_decryptor.webui import host
sys.argv = ["host"] + sys.argv[1:]
sys.exit(host.main())
'''


def _arg(name, default):
    return sys.argv[sys.argv.index(name) + 1] if name in sys.argv else default


def main():
    repo = os.path.abspath(sys.argv[1])
    out = os.path.abspath(sys.argv[2])
    view = sys.argv[3]
    mid = _arg("--mid", "id-pad1792rig")
    card = r"D:\Pinball\images\Stern\spike2\godzilla_le-1_16_0_spike2.Release.8G.sdcard.raw"
    scratch = tempfile.mkdtemp(prefix="pad1838-")
    store = os.path.join(scratch, "machine_history")
    shutil.copytree(os.path.join(_arg("--store", ""), mid), os.path.join(store, mid))
    project = os.path.join(scratch, "Godzilla LE")
    os.makedirs(project)
    with open(os.path.join(project, ".extract_source.json"), "w", encoding="utf-8") as f:
        json.dump({"input_path": card, "input_name": os.path.basename(card), "card_version": "1.16.0"}, f)
    sys.path.insert(0, repo)                            # the proof project is made with the repo's own makers
    pad1668_project.make(project)
    launcher = os.path.join(scratch, "launch1838.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % {"repo": repo, "store": store})
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern",
                   "manufacturers": {"stern": {
                       "extract_input": card, "write_original": card,
                       "extract_output": project, "write_assets": project,
                       "write_output": scratch}}}, f)
    import site
    env = {"PYTHONPATH": site.getusersitepackages()}
    print("repo", repo, "view", view, flush=True)
    proc, url = webui_shot.start_server(settings, scratch, app_cmd=[sys.executable, launcher], extra_env=env)
    try:
        webui_shot.api(url, "ui.pick_manufacturer", "stern")
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge", args=["--mute-audio"])
            page = browser.new_page(viewport={"width": 1500, "height": 1000})
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0'); } catch (e) {}")
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            time.sleep(3)
            webui_shot.api(url, "ui.select_tab", "vmodes")
            time.sleep(3)
            print("select:", webui_shot.api(url, "vmodes.select", pad1668_project.VIDEO), flush=True)
            time.sleep(4)
            vs = webui_shot.state(url).get("vmodes") or {}
            print("vmodes:", vs.get("slug"), vs.get("title"), [m.get("title") for m in vs.get("modes") or []],
                  flush=True)
            sec = page.get_by_text("Recorded games", exact=True)
            if view == "timeline":
                page.get_by_role("button", name="Open").first.click()
                time.sleep(5)
                tl = (webui_shot.state(url).get("network") or {}).get("tl") or {}
                print("tl:", {k: v for k, v in tl.items() if k not in ("page", "games")}, flush=True)
                for lane in ("tl-k-mode",):
                    head = page.locator(".tl-head.%s button" % lane)
                    if head.count():
                        head.first.click()
                        time.sleep(0.5)
            elif sec.count():
                sec.first.scroll_into_view_if_needed()
                print("section:", page.locator(".vm-recorded").first.inner_text(), flush=True)
            else:
                page.mouse.move(900, 600)
                page.mouse.wheel(0, 20000)
            page.mouse.move(2, 2)                       # no tooltip in the shot
            time.sleep(2)
            page.screenshot(path=out)
            print("saved", out, "page errors:", errors, flush=True)
            browser.close()
    finally:
        proc.terminate()
        try:
            proc.wait(20)
        except Exception:                               # noqa: BLE001
            proc.kill()
        shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    main()
