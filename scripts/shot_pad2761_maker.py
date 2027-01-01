"""PAD-2761: another maker's page (modes_jjp.js) runs its views from the same watch state. The emulator is not started:
the state is put in by hand, second by second, so this shows the shared page and nothing of the maker's runtime.

    python scripts/shot_pad2761_maker.py <out dir> [--game beetlejuice]
"""
import importlib
import json
import os
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.dirname(HERE)]
import rig_pad2579 as Q  # noqa: E402
import look_pad2761 as LOOK  # noqa: E402

R, api = Q.R, Q.webui_shot.api
PUT = r'''
import sys
sys.path.insert(0, %r)
import pinball_decryptor.webui.modes_blockwatch as B


@B.rpc
def watch_put(self, now):
    self.set(watch=now)


B.BlockWatchMixin.watch_put = watch_put
from pinball_decryptor.webui import host
sys.argv = ["host"] + sys.argv[1:]
sys.exit(host.main())
'''


def main():
    out, game = os.path.abspath(sys.argv[1]), Q.arg("--game", "beetlejuice")
    maker, label, stock = R.GAMES[game]
    ns, plugin, _core, env_name = R.MAKER[maker]
    scratch = tempfile.mkdtemp(prefix="pad2761-")
    own = {env_name: os.path.join(scratch, "modes"), "PAD_AUDIO": "0"}
    os.environ.update(own)
    M = importlib.import_module("pinball_decryptor.plugins." + plugin)
    folder = M.title_dir(label, seed=False)
    os.makedirs(folder, exist_ok=True)
    a, b, _c = Q.pick(Q.switches(label))
    num = lambda v: {"k": "num", "v": v}                     # noqa: E731
    prog = {"format": 1, "name": "LIVE", "seconds": 20, "vars": [{"name": "hits", "reset": "mode"}], "timers": [], "scripts": [
        {"hat": {"kind": "shot", "shot": a, "when": "idle"}, "do": [{"op": "start_mode"}]},
        {"hat": {"kind": "mode_start"}, "do": [{"op": "set", "var": "hits", "value": num(0)}]},
        {"hat": {"kind": "every", "seconds": 5}, "do": [{"op": "change", "var": "hits", "by": num(1)}]},
        {"hat": {"kind": "shot", "shot": b, "when": "running"}, "do": [{"op": "score", "points": num(1000)}]}]}
    with open(os.path.join(folder, "live.mode"), "w", encoding="utf-8", newline="\n") as f:
        f.write("name = LIVE\ntitle = LIVE\nseconds = 20\npoints = 0\n")
    with open(os.path.join(folder, "live.blocks.json"), "w", encoding="utf-8") as f:
        json.dump(prog, f)
    launcher, settings = os.path.join(scratch, "launch.py"), os.path.join(scratch, "settings.json")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(PUT % R.REPO)
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": maker}, f)
    import site
    proc, url = Q.webui_shot.start_server(settings, scratch, app_cmd=[sys.executable, launcher], extra_env=dict(
        own, PYTHONPATH=site.getusersitepackages()))
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            page = p.chromium.launch(channel="msedge").new_page(viewport={"width": 1400, "height": 1000})
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            api(url, "ui.pick_manufacturer", maker)
            api(url, "ui.set", "extract", "input", Q.safe(os.path.join(R.IMAGES, stock)))
            api(url, "ui.select_tab", "modes")
            time.sleep(3)
            api(url, "modes.%s_open" % ns, "live.mode")
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0'); localStorage.setItem('pad.hint.mymachines', '1'); } catch (e) {}")
            page.add_init_script(LOOK.SPY)
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            page.wait_for_selector(".jjpm-blocks", timeout=20000)

            def put(ran, secs, **more):
                api(url, "modes.watch_put", dict({"slug": "live", "paused": False, "stepping": False, "heard": True, "stale": False, "on": True,
                                                  "secs": secs, "player": 1, "held": "", "ran": ran, "vars": {"hits": 1}, "timers": {}}, **more))
            for v in ("timeline", "story", "graph", "cards", "table", "playfield"):
                page.click("[role=tab]:text-is('%s')" % LOOK.VIEWS[v])
                page.wait_for_timeout(300)
                put({"scripts/2/hat": 1}, 16)
                page.wait_for_timeout(300)
                page.evaluate("window.__lit.length = 0")
                put({"scripts/2/hat": 2, "scripts/2/do/0": 3, "scripts/3/hat": 4}, 15)
                page.wait_for_timeout(200)
                page.screenshot(path=os.path.join(out, "%s_%s.png" % (game, v)))
                print(v, "|", page.inner_text(".bk-watch [role=status]"), "| line", page.evaluate("window.__line()"), "| box",
                      page.evaluate("(document.querySelector('[data-watch-lit] .st-title') || {}).textContent"), "|",
                      [x[1] for x in page.evaluate("window.__lit")])
                for why in ({"slug": "live", "absent": True}, None):
                    api(url, "modes.watch_put", why)
                    page.wait_for_timeout(200)
                    print("   ", "absent" if why else "no run", "| line", page.evaluate("window.__line()"), "| lit boxes",
                          page.evaluate("document.querySelectorAll('[data-watch-lit]').length"))
            print("errors", errors)
    finally:
        proc.terminate()
        Q.webui_shot.stop_all()


if __name__ == "__main__":
    main()
