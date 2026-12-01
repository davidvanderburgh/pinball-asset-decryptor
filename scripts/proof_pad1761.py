"""PAD-1761 proof: on a blank mode, the empty stage's buttons open what they say.

    python scripts/proof_pad1761.py <repo> <out dir> [--prefix after|before]

Serves <repo> on a scratch project with a blank mode (no pictures, no assets), opens it in the editor and clicks,
with the mouse, "Pick a game kind" and then "Add a thing". Writes <out>/<prefix>_pad1761.json ({"picker": bool,
"palette": bool, "added": bool}) and shots <prefix>_empty.png, <prefix>_picker.png, <prefix>_added.png.
"""
import json
import os
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402
import shot_pad1671 as S  # noqa: E402


def main():
    repo = os.path.abspath(sys.argv[1])
    out = os.path.abspath(sys.argv[2])
    prefix = S._arg("--prefix", "after")
    os.makedirs(out, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad1761-")
    project = S.make_project(repo, scratch)
    launcher = os.path.join(scratch, "launch.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(S.LAUNCHER % repo)
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern", "theme": "dark",
                   "manufacturers": {"stern": {"extract_output": project, "write_assets": project,
                                               "write_output": scratch}}}, f)
    import site
    proc, url = webui_shot.start_server(settings, scratch, app_cmd=[sys.executable, launcher],
                                        extra_env={"PYTHONPATH": site.getusersitepackages()})
    res, errors = {}, []
    try:
        webui_shot.api(url, "ui.pick_manufacturer", "stern")
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            b = p.chromium.launch(channel="msedge", args=["--mute-audio"])
            pg = b.new_page(viewport={"width": 1600, "height": 1000})
            pg.on("pageerror", lambda e: errors.append(str(e)))
            pg.add_init_script("try { localStorage.setItem('pad.vmode.tour_seen', '1'); } catch (e) {}")
            pg.goto(url)
            pg.wait_for_function("window.__padReady === true", timeout=90000)
            webui_shot.api(url, "ui.select_tab", "vmodes")
            S._wait(url, "vmodes", lambda s: s.get("modes"), "the modes")
            webui_shot.api(url, "vmodes.select", "blank")
            S._wait(url, "vmodes", lambda s: s.get("slug") == "blank", "the blank mode")
            time.sleep(1.0)
            pg.click(".vm-page .pagehead button:has-text('Edit')")
            pg.wait_for_function("window.__vmEditor && window.__vmEditor.ready", timeout=30000)
            time.sleep(0.8)
            for _ in range(2):
                if pg.locator(".vmt-tour").count():
                    pg.keyboard.press("Escape")
                    time.sleep(0.4)
            pg.wait_for_selector(".vme-empty button:has-text('Pick a game kind'):not([disabled])", timeout=15000)
            pg.screenshot(path=os.path.join(out, prefix + "_empty.png"))
            pg.click(".vme-empty button:has-text('Pick a game kind')")       # a real mouse click
            time.sleep(0.8)
            res["picker"] = pg.locator(".vme-kinds").count() > 0
            pg.screenshot(path=os.path.join(out, prefix + "_picker.png"))      # what the click did, or did not do
            if res["picker"]:
                pg.locator(".vme-kind-card:not([disabled])").first.click()
                time.sleep(2.0)
                res["added"] = pg.locator(".vme-kinds").count() == 0
                pg.screenshot(path=os.path.join(out, prefix + "_added.png"))
            # Add a thing, on a fresh blank editor
            pg.keyboard.press("Escape")
            pg.click(".vme-top button:has-text('Done')")
            time.sleep(0.8)
            webui_shot.api(url, "vmodes.select", "blank")
            time.sleep(1.0)
            pg.click(".vm-page .pagehead button:has-text('Edit')")
            pg.wait_for_function("window.__vmEditor && window.__vmEditor.ready", timeout=30000)
            time.sleep(0.8)
            btn = pg.locator(".vme-empty button:has-text('Add a thing')")
            if btn.count():
                btn.click()
                time.sleep(0.6)
                res["palette"] = pg.locator(".vme-palette").count() > 0
            else:
                res["palette"] = None       # the first phase added above is not blank any more
            b.close()
    finally:
        proc.terminate()
    res["errors"] = errors
    with open(os.path.join(out, prefix + "_pad1761.json"), "w", encoding="utf-8") as f:
        json.dump(res, f, indent=1)
    print(json.dumps(res))


if __name__ == "__main__":
    main()
