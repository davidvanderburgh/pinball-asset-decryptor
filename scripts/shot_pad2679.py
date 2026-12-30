"""PAD-2679 proof: a bot's games on the playfield on Spike 3, JJP, Spooky, BoF and the others, from a real run's data.

    python scripts/shot_pad2679.py <tree> <out dir> <before|after> <run dir> <game> <name>
                                   [--only a,b] [--film] [--light] [--phone] [--tag x]

Serves <tree> on scratch settings with the maker's own Modes page open, and puts <run dir>'s saved report (rig_pad2579.py,
rig_pad2579_s3.py) in the bot's window; its bot_field and bot_game calls are answered from the same run. <game> is one of
rig_pad2392.GAMES, or "pokemon" (Spike 3). Writes <prefix>_bot-report-<name>.png, b with -stuck. before = as that tree shows
the run: these makers' helpers sent no playfield, so nothing is drawn. --film: a looping GIF at real speed.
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

R, webui_shot, arg = Q.R, Q.webui_shot, Q.arg
S3 = {"pokemon": (r"Stern\spike3\pokemon_le-0_88_0_spike3.Release.64G.sdcard-secure.raw", "0.88",
                  ("Left ramp made 1 opto", "Right ramp made opto", "Spinner opto"))}
OPEN = """async (bot) => { const st = await import('/static/js/core/store.js'); st.state.modes.bot = bot;
    const b = await import('/static/js/tabs/modes_bot.js'); b.openBot(); }"""


def serve(tree, scratch, last, extra, own):
    settings, launcher = os.path.join(scratch, "settings.json"), os.path.join(scratch, "launch.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(R.LAUNCHER % tree)
    with open(settings, "w", encoding="utf-8") as f:
        json.dump(dict({"disclaimer_accepted": True, "last_manufacturer": last}, **extra), f)
    return webui_shot.start_server(settings, scratch, app_cmd=[sys.executable, launcher], extra_env=dict(
        own, PYTHONPATH=site.getusersitepackages()))


def maker_page(tree, scratch, game):
    """(process, address, the open mode) with the maker's page on two modes of its own."""
    maker, label, stock = R.GAMES[game]
    ns, plugin, _core, env_name = R.MAKER[maker]
    stock = Q.safe(arg("--iso") or os.path.join(R.IMAGES, "JJP" if maker == "jjp" else "", os.path.basename(stock)
                                               if maker == "jjp" else stock))
    own = {env_name: os.path.join(scratch, "modes")}
    os.environ.update(own)
    if maker in ("ap", "dp"):
        from pinball_decryptor.plugins import proc_modes
        M = proc_modes.maker(plugin)
    else:
        M = importlib.import_module("pinball_decryptor.plugins." + plugin)
    folder = M.title_dir(label) if maker == "jjp" else M.title_dir(label, seed=False)
    os.makedirs(folder, exist_ok=True)
    Q.write_modes(M, maker, label, folder, *Q.pick(Q.switches(label)))
    proc, url = serve(tree, scratch, maker, {}, dict(own, PAD_UI_NO_RIG=""))
    api = webui_shot.api
    api(url, "ui.pick_manufacturer", maker)
    api(url, "ui.set", "extract", "input", stock)
    api(url, "ui.select_tab", "modes")
    time.sleep(3)
    for left in range(30, -1, -1):
        try:
            if maker == "jjp":
                api(url, "modes.jjp_set_iso", stock)
            api(url, "modes.%s_open" % ns, "bot_a.mode")
            break
        except Exception:                                   # noqa: BLE001  (the image is still being looked into)
            if not left:
                raise
            time.sleep(2)
    return proc, url, "bot_a.mode"


def stern_page(tree, scratch, game):
    image, ver, shots = S3[game]
    card = Q.safe(os.path.join(R.IMAGES, image))
    project = os.path.join(scratch, "Pokemon Extract")
    os.makedirs(project)
    from pinball_decryptor.plugins.stern import block_modes as BM
    slug = BM.new_blocks_mode(project, "CAN DO", example="ramps")[0]
    BM.save(project, slug, BM.normalize(Q.program("CAN DO", 2, *shots[:2], shots[0])))
    with open(os.path.join(project, ".extract_source.json"), "w", encoding="utf-8") as f:
        json.dump({"input_path": card, "input_name": os.path.basename(card), "card_version": ver}, f)
    with open(os.path.expandvars(r"%APPDATA%\pinball_decryptor\settings.json"), encoding="utf-8") as f:
        codes = json.load(f).get("preview_codes", [])
    proc, url = serve(tree, scratch, "stern", {"preview_codes": codes, "emulate_card": card, "manufacturers": {
        "stern": {"extract_output": project, "write_assets": project}}}, {})
    webui_shot.api(url, "ui.pick_manufacturer", "stern")
    webui_shot.api(url, "ui.select_tab", "modes")
    time.sleep(4)
    webui_shot.api(url, "modes.select", slug, "code")
    return proc, url, slug


def main():
    if len(sys.argv) < 7:
        sys.exit(__doc__)
    tree, out, run = (os.path.abspath(sys.argv[i]) for i in (1, 2, 4))
    prefix, game, title = sys.argv[3], sys.argv[5], sys.argv[6]
    film, light, phone = ("--" + n in sys.argv for n in ("film", "light", "phone"))
    os.makedirs(out, exist_ok=True)
    scratch = Q.rig_scratch.make("PAD-2679-shot-")
    now = {}

    def answer(route):
        asked = json.loads(route.request.post_data or "{}")
        if asked.get("m") == "modes.bot_field":
            r = now["field"]
        elif asked.get("m") == "modes.bot_game":
            r = next(g for g in now["games"] if g["n"] == asked["a"][0])
        else:
            return route.continue_()
        return route.fulfill(json={"ok": True, "r": r})

    def load(name):
        with open(os.path.join(run, name), encoding="utf-8") as f:
            return json.load(f)
    proc, url, slug = (stern_page if game in S3 else maker_page)(tree, scratch, game)
    try:
        time.sleep(3)
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            for key in arg("--only", "a").split(","):
                bot = dict(load(key + ".json"), open=slug, slug=slug, offer=True)
                if prefix == "before":
                    bot.pop("drawn", None)
                    now.update(field=None, games=[])
                else:
                    now.update(field=load(key + ".field.json"), games=load(key + ".games.json"))
                browser = p.chromium.launch(channel="msedge")
                page = browser.new_page(viewport={"width": 420, "height": 900} if phone else {"width": 1280, "height": 900})
                page.on("pageerror", lambda e: print("PAGE ERROR", e, flush=True))
                page.add_init_script("try { localStorage.setItem('pad.log.open', '0');"
                                     " localStorage.setItem('pad.hint.mymachines', '1'); } catch (e) {}")
                page.route("**/api*", answer)
                page.goto(url + ("&motion=1" if film else ""))
                page.wait_for_function("window.__padReady === true", timeout=60000)
                page.wait_for_selector(".bk-vars", state="attached", timeout=60000)
                page.wait_for_timeout(1000)
                if light:
                    page.evaluate("document.documentElement.classList.add('light')")
                shape = os.path.join(out, "%s_bot-report-%s%s%s" % (prefix, title, "-stuck" if key == "b" else "", arg("--tag")))
                if film:
                    record(page, bot, now, shape)
                else:
                    page.evaluate(OPEN, bot)
                    page.wait_for_timeout(1500)
                    if prefix == "after":
                        page.wait_for_selector(".bf-game", timeout=15000)
                    page.screenshot(path=shape + ".png")
                print(shape, flush=True)
                browser.close()
    finally:
        proc.terminate()
        webui_shot.stop_all()


def record(page, bot, now, shape):
    import shot_pad2294_motion as M
    page.evaluate(OPEN, bot)
    page.wait_for_selector(".bf-game")
    box = page.locator(".bf-game").bounding_box()
    clip = {"x": box["x"] - 8, "y": box["y"] - 8, "width": box["width"] + 16, "height": box["height"] + 16}
    film = M.Film(page, clip, 0.75)
    film.start()
    page.evaluate("[...document.querySelectorAll('.bf-side button')].find((b) => b.textContent.includes('Play again')).click()")
    page.clock.run_for(20)
    shots = sum(len(s["path"]) > 1 for s in next(g for g in now["games"] if g["n"] == bot["report"]["best"])["steps"])
    film.run(int(min(12000, 500 * shots)) + 2600, step=60)
    save(film.frames[3:], shape + "-motion.gif")            # the first ones still show the tab behind the dialog


def save(frames, path):
    """One set of colours for the whole film, most of them kept for the coloured parts: they are small, and a set picked
    by area alone turns the green labels grey."""
    import numpy as np
    from PIL import Image
    seen = np.concatenate([np.asarray(im).reshape(-1, 3) for im, _ms, _m in frames[::max(1, len(frames) // 12)]])
    colour = (seen.max(1).astype(int) - seen.min(1)) > 30

    def pick(px, n):
        px = px[:len(px) // 400 * 400].reshape(-1, 400, 3)
        return Image.fromarray(px).quantize(n, method=Image.Quantize.MAXCOVERAGE).getpalette()[:3 * n]
    pal = Image.new("P", (1, 1))
    pal.putpalette((pick(seen[colour], 150) + pick(seen[~colour], 105))[:768])
    done = [im.quantize(palette=pal, dither=Image.Dither.NONE) for im, _ms, _m in frames]
    done[0].save(path, save_all=True, append_images=done[1:], duration=[ms for _im, ms, _m in frames], loop=0, disposal=1)
    print("film", path, done[0].size, len(done), "frames", os.path.getsize(path) // 1024, "KB", flush=True)


if __name__ == "__main__":
    main()
