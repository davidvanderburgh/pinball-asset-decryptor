"""PAD-2579 proof shots: the bot on a maker's Blocks page.

    python scripts/shot_pad2579.py <tree> <out> <prefix> <game of rig_pad2392.py>[,...] [--reports <rig out>]

writes <out>/<prefix>_<game>-blocks.png, and with the report of a rig run (<rig out>/<game>/a.json, b.json)
<prefix>_<game>-bot-a.png and -b.png: that report opened on the page.
"""
import importlib
import json
import os
import site
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.dirname(HERE)]
import rig_pad2579 as Q  # noqa: E402

R = Q.R
OPEN = """async (bot) => { const st = await import('/static/js/core/store.js');
    st.state.modes.bot = bot; const b = await import('/static/js/tabs/modes_bot.js'); b.openBot(); }"""


def shoot(tree, out, prefix, game, reports):
    maker, label, stock = R.GAMES[game]
    page_id, plugin, _core, env_name = R.MAKER[maker]
    if maker == "jjp":
        stock = os.path.join("JJP", os.path.basename(stock))
    stock = Q.safe(os.path.join(R.IMAGES, stock))
    scratch = Q.rig_scratch.make("PAD-2579-shot-")
    own = {env_name: os.path.join(scratch, "modes")}
    os.environ.update(own)
    if maker in ("ap", "dp"):
        from pinball_decryptor.plugins import proc_modes
        M = proc_modes.maker(plugin)
    else:
        M = importlib.import_module("pinball_decryptor.plugins." + plugin)
    names = Q.switches(label)
    a, b, c = Q.pick(names)
    folder = M.title_dir(label) if maker == "jjp" else M.title_dir(label, seed=False)
    os.makedirs(folder, exist_ok=True)
    Q.write_modes(M, maker, label, folder, a, b, c)
    settings, launcher = os.path.join(scratch, "settings.json"), os.path.join(scratch, "launch.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(R.LAUNCHER % tree)
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": maker}, f)
    proc, url = Q.webui_shot.start_server(settings, scratch, app_cmd=[sys.executable, launcher], extra_env=dict(
        own, PYTHONPATH=site.getusersitepackages(), PAD_UI_NO_RIG=""))
    api = Q.webui_shot.api
    try:
        api(url, "ui.pick_manufacturer", maker)
        api(url, "ui.set", "extract", "input", stock)
        api(url, "ui.select_tab", "modes")
        time.sleep(3)
        api(url, "modes.%s_open" % page_id, "bot_a.mode")
        time.sleep(2)
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0');"
                                 " localStorage.setItem('pad.hint.mymachines', '1'); } catch (e) {}")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            page.wait_for_selector(".bk-vars", timeout=60000)
            page.locator("section.jjpm-try").first.evaluate("e => e.scrollIntoView({block: 'center'})")
            time.sleep(2)
            page.screenshot(path=os.path.join(out, "%s_%s-blocks.png" % (prefix, game)))
            for key in "ab":
                src = os.path.join(reports, game, key + ".json") if reports else ""
                if not os.path.isfile(src):
                    continue
                with open(src, encoding="utf-8") as f:
                    bot = json.load(f)
                if bot.get("state") != "done":
                    continue
                page.evaluate(OPEN, dict(bot, open="bot_a.mode", slug="bot_a.mode"))
                time.sleep(1)
                page.screenshot(path=os.path.join(out, "%s_%s-bot-%s.png" % (prefix, game, key)))
                page.keyboard.press("Escape")
            browser.close()
    finally:
        proc.terminate()
        Q.webui_shot.stop_all()


def shoot_s3(tree, out, prefix, reports):
    """The same on a Spike 3 card's Modes tab (Fallout)."""
    card = Q.safe(os.path.join(R.IMAGES, "Stern", "spike3", "fallout_le-0_83_0_spike3.Release.64G.sdcard-secure.raw"))
    scratch = Q.rig_scratch.make("PAD-2579-shot-")
    project = os.path.join(scratch, "Fallout Extract")
    os.makedirs(project)
    from pinball_decryptor.plugins.stern import block_modes as BM
    shots, slugs = ("Right ramp made opto", "Jump ramp opto", "Loop ramp opto"), {}
    for key, prog in {"a": Q.program("CAN DO", 2, *shots[:2], shots[0]), "b": Q.program("CANNOT", 3, *shots)}.items():
        slugs[key] = BM.new_blocks_mode(project, prog["name"], example="ramps")[0]
        BM.save(project, slugs[key], BM.normalize(prog))
    with open(os.path.join(project, ".extract_source.json"), "w", encoding="utf-8") as f:
        json.dump({"input_path": card, "input_name": os.path.basename(card), "card_version": "0.83"}, f)
    with open(os.path.expandvars(r"%APPDATA%\pinball_decryptor\settings.json"), encoding="utf-8") as f:
        codes = json.load(f).get("preview_codes", [])
    settings, launcher = os.path.join(scratch, "settings.json"), os.path.join(scratch, "launch.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(R.LAUNCHER % tree)
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern", "preview_codes": codes, "emulate_card": card,
                   "manufacturers": {"stern": {"extract_output": project, "write_assets": project}}}, f)
    proc, url = Q.webui_shot.start_server(settings, scratch, app_cmd=[sys.executable, launcher], extra_env={
        "PYTHONPATH": site.getusersitepackages()})
    api = Q.webui_shot.api
    try:
        api(url, "ui.pick_manufacturer", "stern")
        api(url, "ui.select_tab", "modes")
        time.sleep(4)
        api(url, "modes.select", slugs["a"], "code")
        time.sleep(3)
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0');"
                                 " localStorage.setItem('pad.hint.mymachines', '1'); } catch (e) {}")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            page.wait_for_selector(".bk-vars", timeout=60000)
            time.sleep(2)
            page.screenshot(path=os.path.join(out, prefix + "_fallout-blocks.png"))
            browser.close()
    finally:
        proc.terminate()
        Q.webui_shot.stop_all()


def main():
    if len(sys.argv) < 5:
        sys.exit(__doc__)
    tree, out, prefix = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2]), sys.argv[3]
    reports = Q.arg("--reports")
    os.makedirs(out, exist_ok=True)
    for game in sys.argv[4].split(","):
        try:
            shoot_s3(tree, out, prefix, reports) if game == "fallout" else shoot(tree, out, prefix, game, reports)
            print("shot", prefix, game, flush=True)
        except Exception as e:                              # noqa: BLE001
            print("NO SHOT", prefix, game, str(e)[:300], flush=True)


if __name__ == "__main__":
    main()
