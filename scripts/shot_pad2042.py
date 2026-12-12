"""PAD-2042 proof shot: a JJP or Spooky mode that starts in the place of one of the game's own modes, on the Modes tab.

    python scripts/shot_pad2042.py <out-dir> <name> <jjp|spk> <image> <form|blocks> [--place <game mode>]

form: a form mode open at its Starts rows (after PAD-2042 a Spooky Unity or Godot title has "Starts in place of the
game's mode"; with --place it is set to that mode).
blocks: a blocks mode open in the editor, in a window tall enough for its whole palette; with --place its program is a
"When the game starts its <mode> (in its place)" script that lets the game's mode run the first time and starts the
mode after that.
The server runs from THIS tree against a scratch settings folder (shot_pad2038.py's rig).
"""

import json
import os
import sys
import tempfile
import time

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "scripts"))
import webui_shot  # noqa: E402


def program(mode, name):
    return {"format": 1, "vars": [{"name": "starts", "reset": "kept"}], "scripts": [
        {"hat": {"kind": "game_mode", "mode": mode, "name": name}, "do": [
            {"op": "change", "var": "starts", "by": {"k": "num", "v": 1}},
            {"op": "if", "cond": {"k": "cmp", "op": "<=", "a": {"k": "var", "name": "starts"},
                                  "b": {"k": "num", "v": 1}},
             "then": [{"op": "place_pass"}], "else": [{"op": "start_mode"}]}]}]}


def shoot(out_dir, name, kit, image, step, place, wait):
    scratch = tempfile.mkdtemp(prefix="pad2042-")
    settings = os.path.join(scratch, "settings.json")
    man = "jjp" if kit == "jjp" else "spooky"
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": man}, f)
    import site
    proc, url = webui_shot.start_server(
        settings, scratch,
        extra_env={"PYTHONPATH": site.getusersitepackages(),
                   "PAD_UI_NO_RIG": "1", "PAD_UI_NO_PREREQS": "1",
                   "PAD_JJP_MODES_DIR": os.path.join(scratch, "jjp_modes"),
                   "PAD_SPOOKY_MODES_DIR": os.path.join(scratch, "spooky_modes"),
                   "PYTHONUSERBASE": os.path.join(os.environ.get("APPDATA", ""), "Python")})
    print("repo", REPO, "url", url, flush=True)
    api = lambda m, *a: webui_shot.api(url, m, *a)                  # noqa: E731
    try:
        api("ui.pick_manufacturer", man)
        api("ui.set", "extract", "input", image)
        api("ui.select_tab", "modes")
        time.sleep(6)
        fn = api("modes.%s_new" % kit, "Haunted Swap" if step == "blocks" else "Stand In", step)
        print("made", fn, flush=True)
        time.sleep(2)
        if place:
            if step == "form":
                print(api("modes.%s_set" % kit, "in_place_of", place), flush=True)
            else:
                fn = fn.get("fn") if isinstance(fn, dict) else fn
                print(api("modes.%s_blocks_save" % kit, fn, program(0, place)), flush=True)
            time.sleep(2)
        if os.environ.get("PAD_PWLIB"):
            sys.path.insert(0, os.environ["PAD_PWLIB"])
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1440, "height": 1000 if step == "form" else 1800})
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            time.sleep(wait)
            if step == "form":
                page.evaluate("""() => { const e = [...document.querySelectorAll('*')].find(x => x.children.length === 0
                    && /^Starts (on|after|in place)/.test(x.textContent.trim())); if (e) e.scrollIntoView({block: 'start'}); }""")
            time.sleep(1)
            out = os.path.join(out_dir, "%s.png" % name)
            page.screenshot(path=out)
            print("shot", out, flush=True)
            browser.close()
    finally:
        proc.terminate()


def main():
    a = sys.argv[1:]
    place = ""
    if "--place" in a:
        i = a.index("--place")
        place = a[i + 1]
        del a[i:i + 2]
    out_dir, name, kit, image, step = os.path.abspath(a[0]), a[1], a[2], os.path.abspath(a[3]), a[4]
    os.makedirs(out_dir, exist_ok=True)
    shoot(out_dir, name, kit, image, step, place, float(os.environ.get("PAD2042_WAIT", "5")))


if __name__ == "__main__":
    main()
