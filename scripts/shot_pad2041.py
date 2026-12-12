r"""PAD-2041 proof shots: Spike 2's views of a blocks mode, and the rules sheet, on JJP, PB and Spooky games.

    python scripts/shot_pad2041.py <app tree> <out png> <maker jjp|pb|spk> <input> <page>

Serves <app tree> on scratch settings (a scratch modes folder, nothing real touched), opens <input> (JJP: a
stand-in card named like the title, PB / Spooky: the game's update), makes the blocks mode "Spin Frenzy" with a
few rules over the game's own switches, and opens <page>: a page tab by its label ("Blocks", "Rule cards", "Story",
"Playfield", "Shot table", "Timeline", "Node graph", "Script"), or "sheet" for the Rules sheet... dialog. Where the
tree has no such page the shot shows what it has instead (the before shot).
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

LAUNCHER = r'''
import sys
sys.path.insert(0, %r)
from pinball_decryptor.webui import host
sys.argv = ["host"] + sys.argv[1:]
sys.exit(host.main())
'''

MAKER = {"jjp": "jjp", "pb": "pb", "spk": "spooky"}
DIRS = {"jjp": "PAD_JJP_MODES_DIR", "pb": "PAD_PB_MODES_DIR", "spk": "PAD_SPOOKY_MODES_DIR"}


def _find(d, want):
    """The first dict under *d* holding the key *want* with a dict that names its kit (the blocks choices)."""
    if isinstance(d, dict):
        if isinstance(d.get(want), dict) and d[want].get("kit"):
            return d
        for v in d.values():
            r = _find(v, want)
            if r is not None:
                return r
    elif isinstance(d, list):
        for v in d:
            r = _find(v, want)
            if r is not None:
                return r
    return None


def program(shots, lamps):
    a = shots[0] if shots else "sw1"
    b = shots[1] if len(shots) > 1 else a
    lamp = lamps[0] if lamps else ""
    start = [{"op": "set", "var": "bonus", "value": {"k": "num", "v": 0}}]
    if lamp:
        start.append({"op": "jjp_lamp", "lamp": lamp, "color": "#00ff40", "blink": 0})
    return {"format": 1, "vars": [{"name": "bonus", "reset": "mode"}, {"name": "jackpots", "reset": "kept"}],
            "scripts": [
                {"hat": {"kind": "mode_start"}, "do": start},
                {"hat": {"kind": "any_shot"}, "do": [
                    {"op": "change", "var": "bonus", "by": {"k": "num", "v": 250000}},
                    {"op": "score", "points": {"k": "var", "name": "bonus"}}]},
                {"hat": {"kind": "shot", "shot": a, "when": "running"}, "do": [
                    {"op": "add_time", "seconds": {"k": "num", "v": 10}},
                    {"op": "score", "points": {"k": "num", "v": 1000000}}]},
                {"hat": {"kind": "shot", "shot": b, "when": "running"}, "do": [
                    {"op": "if", "cond": {"k": "cmp", "op": ">=", "a": {"k": "hits", "shot": b}, "b": {"k": "num", "v": 3}},
                     "then": [{"op": "change", "var": "jackpots", "by": {"k": "num", "v": 1}},
                              {"op": "score", "points": {"k": "num", "v": 5000000}},
                              {"op": "end_mode"}], "else": []}]},
                {"hat": {"kind": "seconds_left", "seconds": 5}, "do": [
                    {"op": "log", "text": "Spin Frenzy: 5 seconds left"}]},
                {"hat": {"kind": "mode_end"}, "do": [{"op": "log", "text": "Spin Frenzy over"}]},
            ]}


def main():
    tree, out_png, ns, src, page_name = (os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2]), sys.argv[3],
                                         os.path.abspath(sys.argv[4]), sys.argv[5])
    os.makedirs(os.path.dirname(out_png), exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad2041-")
    modes = os.path.join(scratch, "modes")
    os.makedirs(modes)
    if ns == "jjp":                                       # an empty stand-in card: the tab picks the title by its name
        card = os.path.join(scratch, os.path.basename(src))
        open(card, "wb").close()
        src = card
    launcher = os.path.join(scratch, "launch.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % tree)
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": MAKER[ns]}, f)
    env = {"PYTHONPATH": site.getusersitepackages(), "PAD_UI_NO_RIG": "1", "PAD_UI_NO_PREREQS": "1",
           DIRS[ns]: modes, "PAD_SPACE_KEEPER": "0", "PAD_DISK_GIVEBACK": "0",
           "PYTHONUSERBASE": os.path.join(os.environ.get("APPDATA", ""), "Python")}
    proc, url = webui_shot.start_server(settings, scratch, extra_env=env, app_cmd=[sys.executable, launcher])
    api = lambda m, *a: webui_shot.api(url, m, *a)                  # noqa: E731
    if os.environ.get("PAD_PWLIB"):
        sys.path.insert(0, os.environ["PAD_PWLIB"])
    from playwright.sync_api import sync_playwright
    try:
        api("ui.pick_manufacturer", MAKER[ns])
        api("ui.set", "extract", "input", src)
        api("ui.select_tab", "modes")
        time.sleep(4)
        fn = api("modes.%s_new" % ns, "Spin Frenzy", "blocks")
        time.sleep(3)
        ch = (_find(webui_shot.state(url), "choices") or {}).get("choices") or {}
        shots = [s for s in (ch.get("shots") or []) if s]
        api("modes.%s_blocks_save" % ns, fn, program(shots[2:4] or shots, ch.get("lamps") or []))
        if ns != "jjp" and shots:                       # a new JJP mode starts on a switch; give the others one
            api("modes.%s_set" % ns, "start", shots[0])
            api("modes.%s_set" % ns, "start_count", "2")
        time.sleep(3)
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1440, "height": 1000})
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0');"
                                 " localStorage.setItem('pad.colorbar.open', '0');"
                                 " localStorage.setItem('pad.modes.jjppage', '\"blocks\"'); } catch (e) {}")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            time.sleep(4)
            page.evaluate("""() => { const b = [...document.querySelectorAll('button')].find(x => x.textContent.trim().startsWith('Hide log'));
                if (b) b.click(); }""")
            if page_name == "sheet":
                btn = page.get_by_role("button", name="Rules sheet…")
                if btn.count():
                    btn.first.click()
                    time.sleep(12)
            else:
                tab = page.locator('.jjpm-pages [role="tab"]', has_text=page_name)
                if tab.count():
                    tab.first.click()
                    time.sleep(4)
                else:
                    print("no page", page_name, "- shooting what is there", flush=True)
            time.sleep(1)
            page.screenshot(path=out_png)
            print("shot", out_png, flush=True)
            browser.close()
    finally:
        webui_shot.stop_all()
        shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    main()
