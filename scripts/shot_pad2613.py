"""PAD-2613 proof: the bot's report with its games on the playfield, from the data of a real run (scripts/rig_pad2554.py).

    python scripts/shot_pad2613.py <repo> <out dir> <before|after> <run dir> [--only a,b] [--film] [--light] [--phone] [--bare] [--tag x]

Serves <repo> on scratch settings and puts <run dir>'s saved report on the Modes page; the page's bot_field and bot_game
calls are answered from the same run. a = <prefix>_bot-report-finished, b = <prefix>_bot-report-stuck. --film: the same two
as looping GIFs at real speed. --bare: as a title with no playfield picture. Nothing real is touched.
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
import shot_pad232 as S  # noqa: E402

NAMES = {"a": "bot-report-finished", "b": "bot-report-stuck"}
OPEN = """async (bot) => { const st = await import('/static/js/core/store.js'); st.state.modes.bot = bot;
    const b = await import('/static/js/tabs/modes_bot.js'); b.openBot(); }"""


def main():
    repo, out, prefix, run = (os.path.abspath(a) if i != 2 else a for i, a in enumerate(sys.argv[1:5]))

    def opt(name, default=""):
        return sys.argv[sys.argv.index(name) + 1] if name in sys.argv else default
    film, light, phone, bare = ("--" + n in sys.argv for n in ("film", "light", "phone", "bare"))
    if os.environ.get("PAD_PWLIB"):
        sys.path.insert(0, os.environ["PAD_PWLIB"])
    sys.path.insert(0, repo)
    from pinball_decryptor.plugins.stern import block_modes as BM
    os.makedirs(out, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="PAD-2613-")
    project = S._project(scratch, "GZ 1.15 Pro Extract")
    slug = BM.new_blocks_mode(project, "RAMP RUSH", example="ramps")[0]
    proc, url = S._serve(repo, scratch, project)
    now = {}

    def answer(route):
        asked = json.loads(route.request.post_data or "{}")
        if os.environ.get("PAD_SHOT_TALK"):
            print("asked", str(asked)[:120], flush=True)
        if asked.get("m") == "modes.bot_field":
            r = None if bare else now["field"]
        elif asked.get("m") == "modes.bot_game":
            r = next(g for g in now["games"] if g["n"] == asked["a"][0])
        else:
            return route.continue_()
        return route.fulfill(json={"ok": True, "r": r})
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            webui_shot.api(url, "ui.select_tab", "modes")
            time.sleep(3)
            webui_shot.api(url, "modes.select", slug, "code")
            time.sleep(1)
            for key in opt("--only", "a,b").split(","):
                for name in ("field", "games"):
                    path = os.path.join(run, "%s.%s.json" % (key, name))
                    now[name] = json.load(open(path, encoding="utf-8")) if os.path.isfile(path) else None
                with open(os.path.join(run, key + ".json"), encoding="utf-8") as f:
                    bot = dict(json.load(f), open=slug, slug=slug, offer=True)
                size = {"width": 420, "height": 900} if phone else {"width": 1280, "height": 900}
                page = p.chromium.launch(channel="msedge").new_page(viewport=size)
                page.on("pageerror", lambda e: print("PAGE ERROR", e, flush=True))
                page.on("console", lambda m: print("CONSOLE", m.text[:300], flush=True) if m.type == "error" else None)
                page.add_init_script("try { localStorage.setItem('pad.log.open', '0'); localStorage.setItem('pad.hint.mymachines', '1'); } catch (e) {}")
                page.route("**/api*", answer)
                page.goto(url + ("&motion=1" if film else ""))
                page.wait_for_function("window.__padReady === true", timeout=60000)
                page.wait_for_selector(".bk-vars", timeout=60000)
                time.sleep(1)
                if light:
                    page.evaluate("document.documentElement.classList.add('light')")
                shape = os.path.join(out, "%s_%s%s" % (prefix, NAMES[key], opt("--tag")))
                if film:
                    record(page, bot, now, shape)
                else:
                    page.evaluate(OPEN, bot)
                    page.wait_for_timeout(1500)                 # not a sleep: the routes above answer in it
                    if prefix == "after" and not bare:
                        page.wait_for_selector(".bf-game", timeout=15000)
                    page.screenshot(path=shape + ".png")
                print(shape, flush=True)
                page.context.browser.close()
    finally:
        proc.terminate()
        webui_shot.stop_all()
        shutil.rmtree(scratch, ignore_errors=True)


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
