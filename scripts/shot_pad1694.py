"""PAD-1694 proof shots: the Scenes tab's right column with Layers set to "Less".

    python scripts/shot_pad1694.py <repo to run> <project> <out dir> --prefix before|after

Serves <repo> on scratch settings (Stern picked) with a scratch copy of <project>'s images and text (an extract
with scenes; never the project itself, whose caches a server rewrites), opens Scenes on a scene with the Layers
panel shut ("Less") and shoots

* <prefix>_inspector.png          - the right column, nothing picked (the reporter's view);
* <prefix>_inspector_selected.png - the right column, a layer picked (its settings above the list);
* <prefix>_scenes.png             - the whole tab, nothing picked.

Nothing is built and nothing talks to a machine.
"""
import json
import os
import shutil
import site
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402

W, H = 1600, 1000
KEEP = ("images", "text")
LAUNCHER = r'''
import sys
sys.path.insert(0, %r)
from pinball_decryptor.webui import host
sys.argv = ["host"] + sys.argv[1:]
sys.exit(host.main())
'''


def main():
    repo, src, out = (os.path.abspath(a) for a in sys.argv[1:4])
    prefix = sys.argv[sys.argv.index("--prefix") + 1] if "--prefix" in sys.argv else "after"
    os.makedirs(out, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad1694-")
    project = os.path.join(scratch, os.path.basename(src))
    os.makedirs(project)
    for k in KEEP:
        shutil.copytree(os.path.join(src, k), os.path.join(project, k))
    with open(os.path.join(project, "images", "scene_textures", "scene_tree.json"), encoding="utf-8") as f:
        dirs = sorted(os.path.dirname(k) for k in json.load(f))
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
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": W, "height": H})
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0');"
                                 " localStorage.setItem('pad.colorbar.open', '0');"
                                 " localStorage.setItem('pad.scenes.layers_open', '0'); } catch (e) {}")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            api("ui.pick_manufacturer", "stern")
            time.sleep(1)
            api("ui.select_tab", "scenes")
            time.sleep(4)
            pick = next((d for d in dirs if "score" in d.lower()), dirs[0])
            api("text_scenes.select", pick)
            page.wait_for_selector(".tree-layers .ly-item", timeout=60000)
            time.sleep(4)
            page.mouse.move(5, 5)
            insp = page.locator(".scenes-inspector")

            def report(tag):
                print(tag, page.evaluate("""() => {
                  const r = (s) => { const e = document.querySelector(s); if (!e) return null;
                    const b = e.getBoundingClientRect(); return [Math.round(b.top), Math.round(b.height)]; };
                  return {insp: r('.scenes-inspector'), top: r('.insp-top'), layers: r('.tree-layers-panel'),
                          list: r('.tree-layers')}; }"""), flush=True)

            report("nothing picked")
            page.screenshot(path=os.path.join(out, "%s_scenes.png" % prefix))
            insp.screenshot(path=os.path.join(out, "%s_inspector.png" % prefix))
            page.locator(".tree-layers .ly-item .sc-t").first.click()
            time.sleep(3)
            page.mouse.move(5, 5)
            report("one picked")
            insp.screenshot(path=os.path.join(out, "%s_inspector_selected.png" % prefix))
            print("scene", pick, "page errors:", errors, flush=True)
            browser.close()
    finally:
        proc.terminate()
        shutil.rmtree(scratch, ignore_errors=True)
    print("shots in", out, flush=True)


if __name__ == "__main__":
    main()
