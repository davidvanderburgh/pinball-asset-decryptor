"""PAD-2411 proof: a change made in the Blocks editor just before another mode (or tab) is opened is kept, so the
variables table's Also in column is right in the mode opened next.

    python scripts/shot_pad2411.py <repo to run> <out dir> --prefix before|after

Serves <repo> on scratch settings with a scratch Godzilla LE 1.16 project and two blocks modes that both have a variable
drop_banks_completed, shared in drop_targets only. In the real page: opens drop_targets_1, renames its variable, ticks
Shared and clicks drop_targets at once. Prints ok / FAIL a line per check, shoots <prefix>_variables.png.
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
from shot_pad2265 import CARD, LAUNCHER  # noqa: E402

VAR = "drop_banks_completed"


def program(name, var, shared):
    return {"name": name, "seconds": 30, "scripts": [], "vars": [
        {"name": "drop_target_level", "reset": "game"} if name == "drop_targets" else {"name": "bank_hits", "reset": "game"},
        {"name": var, "reset": "game", "shared": shared}]}


def main():
    repo, out = (os.path.abspath(a) for a in sys.argv[1:3])
    prefix = sys.argv[sys.argv.index("--prefix") + 1] if "--prefix" in sys.argv else "after"
    os.makedirs(out, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad2411-")
    project = os.path.join(scratch, "Godzilla Extract")
    os.makedirs(os.path.join(project, "modes"))
    with open(os.path.join(project, ".extract_source.json"), "w", encoding="utf-8") as f:
        json.dump({"input_path": CARD, "input_name": os.path.basename(CARD), "card_version": "1.16.0"}, f)
    launcher = os.path.join(scratch, "launch.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % repo)
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern",
                   "manufacturers": {"stern": {"extract_output": project, "write_assets": project,
                                                 "write_original": CARD, "extract_input": "", "era": "spike2"}}}, f)
    _proc, url = webui_shot.start_server(
        settings, scratch, app_cmd=[sys.executable, launcher],
        extra_env={"PYTHONPATH": site.getusersitepackages(), "PAD_UI_NO_RIG": "1", "PAD_UI_NO_PREREQS": "1",
                   "PAD_TITLE_CACHE": os.path.join(scratch, "titles")})
    api = lambda m, *a: webui_shot.api(url, m, *a)                  # noqa: E731
    bad = []

    def ok(what, good, got=""):
        print("ok  " if good else "FAIL", what, "" if good else got, flush=True)
        if not good:
            bad.append(what)

    def on_disk(slug):
        with open(os.path.join(project, "modes", slug, "blocks.json"), encoding="utf-8") as f:
            v = json.load(f)["vars"][1]
        return v["name"], bool(v.get("shared"))

    from playwright.sync_api import sync_playwright
    try:
        with sync_playwright() as p:
            page = p.chromium.launch(channel="msedge").new_page(viewport={"width": 1400, "height": 1000})
            page.set_default_timeout(5000)
            page.on("pageerror", lambda e: ok("no page error", False, str(e)))
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0');"
                                 " localStorage.setItem('pad.colorbar.open', '0'); } catch (e) {}")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            api("ui.pick_manufacturer", "stern")
            api("ui.set_era", "spike2")
            api("ui.select_tab", "modes")
            page.wait_for_selector(".modes-list", timeout=30000)

            slugs = {}
            for name in ("drop_targets", "drop_targets_1"):
                slugs[name] = api("modes.new_blocks_mode", name)
                api("modes.blocks_save", slugs[name], program(name, VAR if name == "drop_targets" else "banks_done", name == "drop_targets"))
            other = slugs["drop_targets_1"]
            page.reload()
            page.wait_for_function("window.__padReady === true", timeout=60000)
            api("ui.select_tab", "modes")
            page.wait_for_selector(".bk-vt-row", timeout=20000)
            if page.get_by_role("button", name="Got it").count():
                page.get_by_role("button", name="Got it").first.click()
            time.sleep(1)
            rows = page.locator(".modes-list [role=option]")
            print("list:", rows.all_inner_texts())
            row_of = {n: next(i for i, t in enumerate(rows.all_inner_texts()) if t.split("\n")[0].strip() == n) for n in slugs}

            def go(name):
                rows.nth(row_of[name]).click()
                page.wait_for_function("(n) => document.querySelector('#bk-name').value === n", arg=name)
                time.sleep(1)                                    # past the editor's own wait before it saves

            var = page.locator(".bk-vt-row").nth(1)
            box = var.locator("input[type=text], input:not([type])").first
            also = lambda: var.locator(".bk-vt-in").inner_text().strip()          # noqa: E731
            tick = lambda: var.locator("input[type=checkbox]").first               # noqa: E731

            go("drop_targets_1")
            box.fill(VAR)
            time.sleep(1.5)
            tick().click(force=True)
            go("drop_targets")                                  # at once, as a quick person does
            ok("Shared ticked, then straight to the other mode: kept", on_disk(other) == (VAR, True), on_disk(other))
            ok("Also in says shared", also() == "drop_targets_1: shared", also())
            page.locator(".bk-vars").first.scroll_into_view_if_needed()
            page.screenshot(path=os.path.join(out, "%s_variables.png" % prefix))

            go("drop_targets_1")
            ok("it is still ticked back there", tick().is_checked())
            if tick().is_checked():
                tick().click(force=True)
            time.sleep(1.5)                                      # the slow way: always worked
            go("drop_targets")
            ok("unticked with a wait: said", also() == "drop_targets_1: not shared there", also())

            go("drop_targets_1")
            page.get_by_role("tab", name="Script", exact=True).click()
            text = page.locator(".sc-view textarea").first
            page.wait_for_function("() => (document.querySelector('.sc-view textarea') || {}).value")
            text.fill(text.input_value().replace("bank_hits", "bank_total"))
            rows.nth(row_of["drop_targets"]).click()
            time.sleep(1.5)
            with open(os.path.join(project, "modes", other, "blocks.json"), encoding="utf-8") as f:
                got = [v["name"] for v in json.load(f)["vars"]]
            ok("typed in the Script view, then straight to the other mode: kept", "bank_total" in got, got)
            page.get_by_role("tab", name="Blocks", exact=True).first.click()
            page.wait_for_selector(".bk-vt-row")

            go("drop_targets_1")
            box.fill("other_name")
            api("ui.select_tab", "extract")                      # another tab of the app
            time.sleep(1.5)
            ok("a change just before another tab: kept", on_disk(other)[0] == "other_name", on_disk(other))
    finally:
        webui_shot.stop_all()
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
