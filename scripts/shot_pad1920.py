"""PAD-1920 proof shots: what a Write puts on the card for PAD (Minimum / Standard / Full) on the Write tab.

    python scripts/shot_pad1920.py <repo to run> <out dir> --prefix before|after

Serves <repo> on scratch settings (Stern, Spike 2) with an empty scratch project and shoots the Write tab:

* <prefix>_write_project_card.png - the "Carry the project on the card" tick (before) or the
  Minimum / Standard / Full choice (after), cropped round it;
* <prefix>_write_tab.png - the whole tab scrolled to it;
* after only: after_write_project_card_full.png - Full picked (no co-op tick), and the Standard tip.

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


def main():
    repo, out = (os.path.abspath(a) for a in sys.argv[1:3])
    prefix = sys.argv[sys.argv.index("--prefix") + 1] if "--prefix" in sys.argv else "after"
    os.makedirs(out, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad1920-")
    project = os.path.join(scratch, "proj")
    os.makedirs(os.path.join(project, "images"))
    with open(os.path.join(project, ".staged_changes.json"), "w", encoding="utf-8") as f:
        json.dump({"handicap": {"on": True}}, f)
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

    def shot(page, name, el=None):
        path = os.path.join(out, "%s_%s.png" % (prefix, name))
        if el is None:
            page.screenshot(path=path)
            return
        box = el.bounding_box()
        pad = 24
        page.screenshot(path=path, clip={"x": max(0, box["x"] - pad), "y": max(0, box["y"] - pad),
                                         "width": min(W, box["width"] + 2 * pad), "height": box["height"] + 2 * pad})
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
            time.sleep(4)
            el = page.locator(".goto-project-card").first
            el.scroll_into_view_if_needed()
            time.sleep(0.5)
            shot(page, "write_project_card", el)
            shot(page, "write_tab")
            if prefix == "after":
                api("write.set_project_level", "full")
                time.sleep(1.5)
                el = page.locator(".goto-project-card").first
                el.scroll_into_view_if_needed()
                shot(page, "write_project_card_full", el)
                api("write.set_project_level", "standard")
            print("state:", {k: v for k, v in (webui_shot.state(url).get("write") or {}).items()
                             if k.startswith("project_card")}, flush=True)
            print("page errors:", errors, flush=True)
            browser.close()
    finally:
        proc.terminate()
    print("shots in", out, "server log", os.path.join(scratch, "server.log"), flush=True)


if __name__ == "__main__":
    main()
