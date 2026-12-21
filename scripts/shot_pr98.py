"""PR #98 proof shots: the Write tab's "Put on the card for PAD" section at Standard, with the new
Split Flipper Battle tick.

    python scripts/shot_pr98.py <repo to run> <out dir> --prefix before|after

Serves <repo> on scratch settings (Stern, Spike 2) with a scratch project whose Split Flipper Battle is on and
which has a file in its battle/ folder, picks Standard and shoots the section:

* <prefix>_write_project_card.png - Standard picked (after: the battle tick shown, off by default);
* after only: after_write_project_card_battle_ticked.png - the battle tick ticked;
* after only: after_write_project_card_no_battle.png - a project with no battle: the tick greyed.

Nothing is built and nothing talks to a machine.
"""
import json
import os
import site
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402

W, H = 1400, 900
LAUNCHER = r'''
import sys
sys.path.insert(0, %r)
from pinball_decryptor.webui import host
sys.argv = ["host"] + sys.argv[1:]
sys.exit(host.main())
'''


def _side(project, data):
    with open(os.path.join(project, ".staged_changes.json"), "w", encoding="utf-8") as f:
        json.dump(data, f)


def main():
    repo, out = (os.path.abspath(a) for a in sys.argv[1:3])
    prefix = sys.argv[sys.argv.index("--prefix") + 1] if "--prefix" in sys.argv else "after"
    os.makedirs(out, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pr98-")
    project = os.path.join(scratch, "proj")
    os.makedirs(os.path.join(project, "images"))
    os.makedirs(os.path.join(project, "battle"))
    with open(os.path.join(project, "battle", "music.ogg"), "wb") as f:
        f.write(b"OggS" + b"\0" * 60)
    _side(project, {"battle": {"on": True}, "project_on_card": "standard"})
    launcher = os.path.join(scratch, "launch.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % repo)
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern",
                   "manufacturers": {"stern": {"extract_output": project, "write_assets": project}}}, f)
    proc, url = webui_shot.start_server(
        settings, scratch, app_cmd=[sys.executable, launcher],
        extra_env={"PYTHONPATH": site.getusersitepackages(), "PAD_UI_NO_RIG": "1"})
    api = lambda m, *a: webui_shot.api(url, m, *a)                  # noqa: E731
    from playwright.sync_api import sync_playwright

    def shot(page, name):
        el = page.locator(".goto-project-card").first
        el.scroll_into_view_if_needed()
        time.sleep(0.5)
        box = el.bounding_box()
        pad = 24
        page.screenshot(path=os.path.join(out, "%s_%s.png" % (prefix, name)),
                        clip={"x": max(0, box["x"] - pad), "y": max(0, box["y"] - pad),
                              "width": min(W, box["width"] + 2 * pad), "height": box["height"] + 2 * pad})

    def card_state():
        return {k: v for k, v in (webui_shot.state(url).get("write") or {}).items()
                if k.startswith("project_card") and k != "project_card_levels"}
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": W, "height": H})
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0');"
                                 " localStorage.setItem('pad.colorbar.open', '0'); } catch (e) {}")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            api("ui.pick_manufacturer", "stern")
            time.sleep(1)
            api("ui.set_era", "spike2")
            time.sleep(1)
            api("ui.select_tab", "write")
            time.sleep(3)
            api("write.set_project_level", "standard")
            time.sleep(1.5)
            shot(page, "write_project_card")
            print("state:", card_state(), flush=True)
            if prefix == "after":
                api("write.set_project_battle", True)
                time.sleep(1.5)
                shot(page, "write_project_card_battle_ticked")
                print("ticked:", card_state(), flush=True)
                with open(os.path.join(project, ".staged_changes.json"), encoding="utf-8") as f:
                    print("sidecar:", f.read(), flush=True)
                _side(project, {"project_on_card": "standard"})
                api("write.set_project_level", "standard")
                time.sleep(1.5)
                shot(page, "write_project_card_no_battle")
                print("no battle:", card_state(), flush=True)
            print("page errors:", errors, flush=True)
            browser.close()
    finally:
        proc.terminate()
    print("shots in", out, flush=True)


if __name__ == "__main__":
    main()
