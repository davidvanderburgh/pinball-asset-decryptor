"""PAD-2701 proof shots: the Co-op characters dialog on a Godzilla project, as <prefix>_characters_empty.png (no
characters yet) and <prefix>_character_powers.png (one character of the author's own, its Powers open).

    python scripts/shot_pad2701.py <out-dir> <before|after> <Godzilla card image>

The card is only read. The server runs from this tree against a scratch settings folder."""
import json
import os
import shutil
import site
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import webui_shot  # noqa: E402


def main():
    out, prefix, card = os.path.abspath(sys.argv[1]), sys.argv[2], sys.argv[3]
    scratch = tempfile.mkdtemp(prefix="PAD-2701-")
    project = os.path.join(scratch, "project")
    os.makedirs(project)
    with open(os.path.join(project, ".extract_source.json"), "w", encoding="utf-8") as f:
        json.dump({"input_path": card, "input_name": os.path.basename(card)}, f)
    with open(os.path.join(project, ".staged_changes.json"), "w", encoding="utf-8") as f:
        json.dump({"coop_play": {"on": True}}, f)
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern",
                   "manufacturers": {"stern": {"extract_output": project, "write_assets": project,
                                               "extract_input": card}}}, f)
    proc, url = webui_shot.start_server(
        settings, scratch, app_cmd=[sys.executable, os.path.join(webui_shot.REPO, "Pinball Asset Decryptor.pyw")],
        extra_env={"PYTHONPATH": site.getusersitepackages(),
                   "PYTHONUSERBASE": os.path.join(os.environ.get("APPDATA", ""), "Python")})
    api = lambda m, *a: webui_shot.api(url, m, *a)                  # noqa: E731
    from playwright.sync_api import sync_playwright
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1400, "height": 1400})
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0'); } catch (e) {}")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            api("ui.pick_manufacturer", "stern")
            time.sleep(1)
            api("ui.set_era", "spike2")
            time.sleep(2)
            api("ui.select_tab", "playopts")
            time.sleep(4)
            api("playopts.open_sub", "coop")
            time.sleep(2)
            page.get_by_role("button", name="Characters…").click()
            box = page.locator(".modal").first
            box.wait_for(timeout=20000)
            time.sleep(5)                                       # the powers are read off the card's game program
            page.mouse.move(2, 2)
            page.screenshot(path=os.path.join(out, prefix + "_characters_empty.png"))
            print("empty:", box.inner_text()[-260:].replace("\n", " | ").encode("ascii", "replace").decode())
            api("modes.coop_char_add")
            api("modes.coop_char_set", 0, "MY CHARACTER")
            for key in ("ball_save_x2", "action_save"):
                api("modes.coop_char_power", 0, key, True)
            time.sleep(3)
            box.get_by_role("button", name="Powers (2)").click()
            time.sleep(2)
            page.mouse.move(2, 2)
            box.locator(".modes-coop-ch-powers > .row").last.scroll_into_view_if_needed()
            time.sleep(1)
            page.screenshot(path=os.path.join(out, prefix + "_character_powers.png"))
            print("options:", [t for t in box.locator("select").all_inner_texts() if "Start from" in t])
            clear = box.get_by_role("button", name="No powers")
            if clear.count():
                clear.click()
                time.sleep(2)
                print("after No powers:", box.get_by_role("button", name="Powers…").count(), "row with none")
            print("page errors:", errors)
            browser.close()
    finally:
        proc.terminate()
        try:
            proc.wait(15)
        except Exception:                                       # noqa: BLE001 - it goes with this process
            pass
        shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    main()
