"""PAD-1998 screenshots: the Stern tabs on a Spike 3 card, before and after.

    python scripts/shot_pad1998.py <repo> <out dir> [--prefix before|after] [--project DIR]

Serves the app from <repo> on scratch settings (Stern, the Spike 3 era), shoots the whole
window (its tab rail), then each tab that rides the mode runtime if the rail has it. With
--project, that Spike 3 extract is the Stern project (use a scratch copy: a capture server
rewrites a real project's caches).
"""
import json
import os
import site
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import webui_shot  # noqa: E402

W, H = 1500, 950
TABS = (("modes", "modes"), ("attract", "attract"), ("vmodes", "video_modes"),
        ("playopts", "play_options"), ("svcmenu", "service_menu"), ("lights", "expression_lights"))


def main():
    repo, out = (os.path.abspath(a) for a in sys.argv[1:3])
    prefix = sys.argv[sys.argv.index("--prefix") + 1] if "--prefix" in sys.argv else "after"
    project = sys.argv[sys.argv.index("--project") + 1] if "--project" in sys.argv else ""
    os.makedirs(out, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad1998-")
    settings = os.path.join(scratch, "settings.json")
    stern = {"extract_output": project, "write_assets": project} if project else {}
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern",
                   "manufacturers": {"stern": stern}}, f)
    userbase = os.path.join(os.environ.get("APPDATA", ""), "Python")
    proc, url = webui_shot.start_server(
        settings, scratch, app_cmd=[sys.executable, os.path.join(repo, "Pinball Asset Decryptor.pyw")],
        extra_env={"PYTHONPATH": site.getusersitepackages(), "PYTHONUSERBASE": userbase})
    api = lambda m, *a: webui_shot.api(url, m, *a)                  # noqa: E731
    from playwright.sync_api import sync_playwright
    shot = lambda page, name: page.screenshot(path=os.path.join(out, "%s_%s.png" % (prefix, name)))  # noqa: E731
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
            api("ui.set_era", "spike3")
            time.sleep(2)
            shot(page, "spike3_tabs")
            rail = webui_shot.state(url)["shell"]["tabs"]
            shown = {t["ns"] for t in rail if t["visible"]}
            print("visible tabs:", ", ".join(t["label"] for t in rail if t["visible"]), flush=True)
            for ns, name in TABS:
                if ns not in shown:
                    print("not on the rail:", ns, flush=True)
                    continue
                try:
                    api("ui.select_tab", ns)
                except Exception as e:                              # noqa: BLE001
                    print("no tab", ns, e, flush=True)
                    continue
                time.sleep(4)
                shot(page, name)
            print("page errors:", errors, flush=True)
            browser.close()
    finally:
        proc.terminate()
    print("shots in", out, "server log", os.path.join(scratch, "server.log"), flush=True)


if __name__ == "__main__":
    main()
