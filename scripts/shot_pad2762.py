r"""PAD-2762 proof shots: Play and Stop in the screen layout editor, on a Jersey Jack title.

    python scripts/shot_pad2762.py <app tree> <out dir> <prefix> <modes folder>

Serves <app tree> on scratch settings with a stand-in card named like Guns N' Roses 03.03 and a copy of <modes folder>
(tools/jjp_emu/proof/pad2762/mkmodes.py makes it).  Shoots the three editors: <prefix>_mode_screen.png,
<prefix>_progress_board.png, <prefix>_game_type_menu.png.  Where the editor has a Play button the stills are taken while
it plays, each play is filmed at real speed (<prefix>_<screen>-motion.gif, and the mode's frames with their times in
<prefix>_mode_frames/), and real drags are made: after Stop, and during play.  Nothing is built, nothing real is touched.
"""
import io
import json
import os
import shutil
import site
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402

LAUNCHER = "import sys\nsys.path.insert(0, %r)\nfrom pinball_decryptor.webui import host\n" \
           "sys.argv = ['host'] + sys.argv[1:]\nsys.exit(host.main())\n"
TITLE = "GunsNRoses-v03.03"


def film(page, box, seconds):
    """[(ms since the start, picture)] of *box*, as fast as the page gives them, until *seconds* or Play is over."""
    from PIL import Image
    out, t0 = [], time.time()
    while time.time() - t0 < seconds:
        at = time.time()
        png = page.screenshot(clip=box, type="jpeg", quality=88)
        out.append(((at + time.time()) / 2 - t0, Image.open(io.BytesIO(png)).convert("RGB")))
        if not page.locator(".jjpl-canvas.playing").count():
            break
    return out


def gif(path, shots, width=640):
    from PIL import Image
    keep, last = [], -1.0
    for t, im in shots:
        if t - last >= 0.095:                            # ten a second, each held its real time
            keep.append((t, im.resize((width, round(im.height * width / im.width)), Image.LANCZOS)))
            last = t
    ims = [im.convert("P", palette=Image.ADAPTIVE, colors=96) for _t, im in keep]
    held = [int(round((b[0] - a[0]) * 100)) * 10 for a, b in zip(keep, keep[1:])] + [900]
    ims[0].save(path, save_all=True, append_images=ims[1:], duration=held, loop=0, optimize=True)
    print("gif %s: %d frames, %.1f s, %.1f MB" % (os.path.basename(path), len(ims), sum(held) / 1000, os.path.getsize(path) / 1e6))


def main():
    tree, out, prefix, modes = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2]), sys.argv[3], sys.argv[4]
    os.makedirs(out, exist_ok=True)
    scratch = os.path.join(r"C:\tmp\PAD-2762", "_scratch_" + prefix + os.environ.get("MODE_ONLY", ""))
    shutil.rmtree(scratch, ignore_errors=True)
    folder = os.path.join(scratch, "modes", TITLE)
    shutil.copytree(modes, folder)
    card = os.path.join(scratch, TITLE + ".iso")
    open(card, "wb").close()
    launcher = os.path.join(scratch, "launch.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % tree)
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "jjp",
                   "manufacturers": {"jjp": {"extract_input": card}}}, f)
    env = {"PYTHONPATH": site.getusersitepackages(), "PAD_UI_NO_RIG": "1", "PAD_UI_NO_PREREQS": "1",
           "PAD_JJP_MODES_DIR": os.path.join(scratch, "modes"), "PAD_SPACE_KEEPER": "0", "PAD_DISK_GIVEBACK": "0"}
    proc, url = webui_shot.start_server(settings, scratch, extra_env=env, app_cmd=[sys.executable, launcher])
    api = lambda m, *a: webui_shot.api(url, m, *a)                  # noqa: E731
    from playwright.sync_api import sync_playwright
    errors = []
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1400, "height": 1000})
            page.set_default_timeout(15000)
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0');"
                                 " localStorage.setItem('pad.colorbar.open', '0'); } catch (e) {}")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            api("ui.pick_manufacturer", "jjp")
            api("ui.set", "extract", "input", card)
            api("ui.select_tab", "modes")
            time.sleep(3)

            def mode_file(fn):
                with open(os.path.join(folder, fn), encoding="utf-8") as f:
                    return f.read()

            def show(screen):
                ed = page.locator('.jjpl[data-screen="%s"]' % screen).first
                ed.wait_for()
                ed.evaluate("e => { let p = e.parentElement; while (p && p.scrollHeight <= p.clientHeight + 2) p = p.parentElement;"
                            " if (p) p.scrollTop += e.getBoundingClientRect().top - p.getBoundingClientRect().top - 60; }")
                time.sleep(2)
                return ed

            def shot(name):
                page.screenshot(path=os.path.join(out, "%s_%s.png" % (prefix, name)))
                print("shot", name)

            def drag(el, dx, dy):
                b = el.bounding_box()
                x, y = b["x"] + 12, b["y"] + b["height"] - 8      # the title, total and timer lie over its middle
                page.mouse.move(x, y)
                page.mouse.down()
                page.mouse.move(x + dx / 2, y + dy / 2, steps=4)
                page.mouse.move(x + dx, y + dy, steps=4)
                time.sleep(0.2)
                page.mouse.up()
                time.sleep(1.5)

            def saved(was):
                """The mode's panel_at once it is not *was* (a save takes a moment), and how long that took."""
                t0 = time.time()
                while time.time() - t0 < 15:
                    now = [ln for ln in mode_file("1_encore.mode").splitlines() if "_at = " in ln and "picture" not in ln]
                    if now != was:
                        return now, "saved in %.1f s" % (time.time() - t0)
                    time.sleep(0.1)
                return was, "NOT SAVED"

            def run(screen, name, still_at, longest):
                ed = show(screen)
                play = ed.locator(".jjpl-hd button", has_text="Play")
                if not play.count():
                    shot(name)
                    return None
                c = ed.locator(".jjpl-canvas")
                play.click()
                page.mouse.move(5, 5)
                page.locator(".jjpl-canvas.playing").wait_for()
                shots = film(page, c.bounding_box(), longest)
                print(name, "played %.1f s; playing after: %d" % (shots[-1][0], page.locator(".jjpl-canvas.playing").count()))
                gif(os.path.join(out, "%s_%s-motion.gif" % (prefix, name)), shots)
                if page.locator(".jjpl-canvas.playing").count():
                    ed.locator(".jjpl-hd button", has_text="Stop").click()
                time.sleep(0.5)
                play.click()
                page.mouse.move(5, 5)
                time.sleep(still_at)
                shot(name)
                ed.locator(".jjpl-hd button", has_text="Stop").click()
                time.sleep(0.4)
                print("  stopped: playing %d, boxes outlined: %s" % (page.locator(".jjpl-canvas.playing").count(), ed.locator(
                    ".jjpl-el").first.evaluate("e => getComputedStyle(e).outlineStyle")))
                return ed, shots

            api("modes.jjp_open", "1_encore.mode")
            time.sleep(2)
            got = run("mode", "mode_screen", 6.6, 20)
            if got:
                ed, shots = got
                fr = os.path.join(out, "%s_mode_frames" % prefix)
                shutil.rmtree(fr, ignore_errors=True)
                os.makedirs(fr)
                for t, im in shots:
                    im.save(os.path.join(fr, "%06d.jpg" % round(t * 1000)), quality=90)
                text = lambda k: ed.locator(".jjpl-el", has=page.locator(".jjpl-tag", has_text=k)).locator(".jjpl-text").inner_text()   # noqa: E731
                print("samples back:", text("Total"), "|", text("Timer"))
                panel = ed.locator(".jjpl-el.k-panel")
                drag(panel, 0, -60)
                first, took = saved([])
                print("drag after Stop:", first, took)
                ed.locator(".jjpl-hd button", has_text="Play").click()
                time.sleep(2.5)
                drag(panel, 0, -60)
                print("drag in play: playing %d," % page.locator(".jjpl-canvas.playing").count(), *saved(first))
            if os.environ.get("MODE_ONLY"):
                return
            api("modes.jjp_open", "2_tour.mode")
            time.sleep(2)
            run("progress", "progress_board", 2.5, 12)
            page.locator(".jjpm-title-card .hd").first.click()
            time.sleep(2)
            run("menu", "game_type_menu", 2.2, 42)
            browser.close()
    finally:
        webui_shot.stop_all()
        print("page errors:", errors)


if __name__ == "__main__":
    main()
