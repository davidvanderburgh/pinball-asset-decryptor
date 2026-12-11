"""PAD-2038 proof shot: a Pinball Brothers mode that starts in the place of one of the game's own modes, on the Modes tab.

    python scripts/shot_pad2038.py <out-dir> <name> <PB update> <form|blocks> [--place]

form: a form mode open at its Starts rows (after PAD-2038 they hold "Starts in place of the game's mode"; with
--place it is set to the skill shot).
blocks: a blocks mode open in the editor, in a window tall enough for its whole palette; with --place its program is a
"When the game starts its skill shot (in its place)" script that lets the game's skill shot run the first time and
starts the mode after that.
The server runs from THIS tree against a scratch settings folder (shot_pad2035.py's rig).
"""

import json
import os
import sys
import tempfile
import time

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "scripts"))
import webui_shot  # noqa: E402

PROGRAM = {"format": 1, "vars": [{"name": "starts", "reset": "kept"}], "scripts": [
    {"hat": {"kind": "game_mode", "mode": 7, "name": "skill_shot"}, "do": [
        {"op": "change", "var": "starts", "by": {"k": "num", "v": 1}},
        {"op": "if", "cond": {"k": "cmp", "op": "<=", "a": {"k": "var", "name": "starts"}, "b": {"k": "num", "v": 1}},
         "then": [{"op": "place_pass"}], "else": [{"op": "start_mode"}]}]}]}


def shoot(out_dir, name, upd, step, place, wait):
    scratch = tempfile.mkdtemp(prefix="pad2038-")
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "pb"}, f)
    import site
    home = os.path.join(scratch, "pb_modes")
    proc, url = webui_shot.start_server(
        settings, scratch,
        extra_env={"PYTHONPATH": site.getusersitepackages(),
                   "PAD_UI_NO_RIG": "1",
                   "PAD_PB_MODES_DIR": home,
                   "PYTHONUSERBASE": os.path.join(os.environ.get("APPDATA", ""), "Python")})
    print("repo", REPO, "url", url, flush=True)
    try:
        webui_shot.api(url, "ui.pick_manufacturer", "pb")
        webui_shot.api(url, "ui.set", "extract", "input", upd)
        webui_shot.api(url, "ui.select_tab", "modes")
        time.sleep(4)
        fn = webui_shot.api(url, "modes.pb_new", "Encore Skill" if step == "blocks" else "Stage Dive", step)
        print("made", fn, flush=True)
        time.sleep(2)
        if place:
            if step == "form":
                print(webui_shot.api(url, "modes.pb_set", "in_place_of", "skill_shot"), flush=True)
            else:
                print(webui_shot.api(url, "modes.pb_blocks_save", fn, PROGRAM), flush=True)
            time.sleep(2)
        if os.environ.get("PAD_PWLIB"):
            sys.path.insert(0, os.environ["PAD_PWLIB"])
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1440, "height": 1000 if step == "form" else 1700})
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            time.sleep(wait)
            if step == "form":
                page.get_by_text("Starts on a game event", exact=False).first.scroll_into_view_if_needed()
                page.evaluate("""() => { const e = [...document.querySelectorAll('*')].find(x => x.children.length === 0
                    && x.textContent.trim().startsWith('Starts on a game event')); if (e) e.scrollIntoView({block: 'start'}); }""")
            time.sleep(1)
            out = os.path.join(out_dir, "%s.png" % name)
            page.screenshot(path=out)
            print("shot", out, flush=True)
            browser.close()
    finally:
        proc.terminate()


def main():
    out_dir, name, upd, step = os.path.abspath(sys.argv[1]), sys.argv[2], os.path.abspath(sys.argv[3]), sys.argv[4]
    os.makedirs(out_dir, exist_ok=True)
    shoot(out_dir, name, upd, step, "--place" in sys.argv, float(os.environ.get("PAD2038_WAIT", "4")))


if __name__ == "__main__":
    main()
