"""PAD-1911 (PR #68) proof shots: the Service menu tab on a stock Godzilla 1.16 project.

    python scripts/shot_pad1911.py <repo to run> <out dir> --prefix before|after [--source <project>]

Makes scratch copies of a stock project's own files (.extract_source.json, .pinproj, .pad-lineage.json; no staged
changes, so nothing is set) under <out dir>/scratch, serves <repo> on a COPY of the saved settings with the scratch
project opened, and shoots:

* <prefix>_svcmenu_new_project.png - the map of a project with nothing set, as it first opens;
* <prefix>_svcmenu_example.png - the map after Example layout is pressed;
* <prefix>_svcmenu_flipper_folders.png - the machine screen of a layout whose only third setting is Boot Menu Via
  Flipper (Custom Code > Look & Sound, Boot Menu): one flat page before the fix, the folders after.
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

W, H = 1700, 1000
OWN_FILES = (".extract_source.json", ".pinproj", ".pad-lineage.json")
FLIPPER_LAYOUT = {"service_menu": {"on": ["boot_show", "boot_timer", "boot_flip"], "pages": [
    {"id": "cc", "name": "Custom Code", "keys": [], "under": "machine"},
    {"id": "look", "name": "Look & Sound", "keys": ["music_mode", "image_set"], "under": "machine", "in": "cc"},
    {"id": "boot", "name": "Boot Menu", "keys": ["boot_show", "boot_timer", "boot_flip"], "under": "machine",
     "in": "cc"}]}}


def scratch_project(source, where, staged=None):
    if os.path.isdir(where):
        shutil.rmtree(where)
    os.makedirs(where)
    for name in OWN_FILES:
        if os.path.isfile(os.path.join(source, name)):
            shutil.copy2(os.path.join(source, name), os.path.join(where, name))
    if staged is not None:
        with open(os.path.join(where, ".staged_changes.json"), "w", encoding="utf-8") as f:
            json.dump(staged, f)
    return where


def settings_for(project, out):
    src = os.path.expandvars(r"%APPDATA%\pinball_decryptor\settings.json")
    with open(src, encoding="utf-8") as f:
        s = json.load(f)
    s["projects"] = [{"folder": project, "manufacturer": "stern", "last_opened": "2099-01-01 00:00"}] + [
        p for p in s.get("projects", []) if p.get("folder") != project]
    s.setdefault("project_fields", {})["modpack_dst"] = project
    path = os.path.join(out, "settings_%s.json" % os.path.basename(project))
    with open(path, "w", encoding="utf-8") as f:
        json.dump(s, f)
    return path


def run(repo, project, shoot):
    scratch = tempfile.mkdtemp(prefix="pad1911-")
    import site
    proc, url = webui_shot.start_server(settings_for(project, os.path.dirname(project)), scratch,
                                        extra_env={"PYTHONPATH": repo + os.pathsep + site.getusersitepackages()})
    api = lambda m, *a: webui_shot.api(url, m, *a)                  # noqa: E731
    from playwright.sync_api import sync_playwright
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
            print("open project:", api("ui.call_back", "on_open_recent_project", project), flush=True)
            time.sleep(4)
            api("ui.select_tab", "svcmenu")
            try:
                page.wait_for_selector(".sm-board-card", timeout=120000)
            except Exception:
                page.screenshot(path=os.path.join(os.path.dirname(os.path.dirname(project)), "debug.png"))
                print("no map; page says:", page.locator("main, body").first.inner_text()[:1500].encode("ascii", "replace").decode(), flush=True)
                raise
            time.sleep(6)                                   # the read, and a layout it may lay out after it
            shoot(page, api)
            print("page errors:", errors, flush=True)
            browser.close()
    finally:
        proc.terminate()
    print("server log", os.path.join(scratch, "server.log"), flush=True)


def main():
    repo, out = (os.path.abspath(a) for a in sys.argv[1:3])
    prefix = sys.argv[sys.argv.index("--prefix") + 1] if "--prefix" in sys.argv else "after"
    source = (sys.argv[sys.argv.index("--source") + 1] if "--source" in sys.argv
              else os.path.expandvars(r"%USERPROFILE%\OneDrive\Desktop\godzilla"))
    os.makedirs(out, exist_ok=True)
    webui_shot.REPO = repo
    work = os.path.join(out, "scratch_" + prefix)
    os.makedirs(work, exist_ok=True)

    def name(n):
        return os.path.join(out, "%s_%s.png" % (prefix, n))

    def map_shot(page, n):
        page.locator(".sm-board-card").first.scroll_into_view_if_needed()
        time.sleep(0.7)
        page.screenshot(path=name(n))
        btn = page.locator("button", has_text="Example layout").first
        print(n, "tiles", page.locator(".mm-tile").count(), "folders", page.locator(".mm-node").count(),
              "example button class:", btn.get_attribute("class"), flush=True)

    def new_and_example(page, api):
        map_shot(page, "svcmenu_new_project")
        page.locator("button", has_text="Example layout").first.click()
        time.sleep(4)
        map_shot(page, "svcmenu_example")

    if os.environ.get("PAD1911_ONLY") != "flipper":
        run(repo, scratch_project(source, os.path.join(work, "godzilla_stock")), new_and_example)

    def flipper(page, api):
        dmd = page.locator(".sm-hero").first
        dmd.scroll_into_view_if_needed()
        time.sleep(1)
        page.screenshot(path=name("svcmenu_flipper_folders"))
        print("machine screen:", dmd.inner_text()[:900].replace("\n", " | "), flush=True)

    run(repo, scratch_project(source, os.path.join(work, "godzilla_flipper"), FLIPPER_LAYOUT), flipper)
    print("shots in", out, flush=True)


if __name__ == "__main__":
    main()
