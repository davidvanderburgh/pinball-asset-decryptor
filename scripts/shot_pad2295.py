r"""PAD-2295 proof shots: each opening caught partway through its morph (before the change: the same moment, a cut).

    python scripts/shot_pad2295.py <app tree> <out_dir> <prefix> --project DIR [--zoom 1.25] [--theme light]
        [--only a,b] [--reduce] [--gif]

Serves <app tree> on scratch settings with a copy of the Stern project DIR (its pictures and scenes, not its audio),
opens each preview and page with real clicks, stops the animation partway and writes <prefix>_<screen>.png for
maker_card_morph, machine_row_morph, thumbnail_morph, scene_morph, plugin_shot_morph, plugin_shot_close and
sprite_morph. Prints for each how many transitions ran and whether any name was left behind. --reduce asks for less
motion, as the system setting does. --gif also writes <prefix>_<screen>-motion.gif: the paused animation stepped through
20 ms at a time and played back at that speed, with the real wait before it.
"""
import argparse
import atexit
import io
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

LONG_MS, STEP_MS = 240, 20      # the morph's length in app.css, and a GIF frame (the shortest that players honour)
AT_MS = 40          # of 240: the curve is quick at the start, so this is about halfway there

LAUNCHER = r'''
import sys
sys.path.insert(0, %r)
from pinball_decryptor.webui import host
sys.argv = ["host"] + sys.argv[1:]
sys.exit(host.main())
'''

INIT = """
Object.defineProperty(Navigator.prototype, 'webdriver', { get: () => false });
try { localStorage.setItem('pad.log.open', '0'); localStorage.setItem('pad.hint.mymachines', '1'); } catch (e) {}
window.__vt = { n: 0, ready: 0, skipped: 0, freeze: false, held: null };
addEventListener('click', () => { window.__vt.clicked = performance.now(); }, true);
if (document.startViewTransition) {
  const start = Document.prototype.startViewTransition;
  Document.prototype.startViewTransition = function (cb) {
    const v = window.__vt; v.n += 1; v.wait = performance.now() - v.clicked;
    const t = start.call(this, cb);
    t.ready.then(() => {
      v.ready += 1;
      if (!v.freeze) return;
      v.held = document.getAnimations().filter((a) => a.animationName === 'plg-dark' || (a.effect && a.effect.pseudoElement));
      for (const a of v.held) { a.pause(); a.currentTime = %d; }
    }, () => { v.skipped += 1; });
    return t;
  };
}
""" % AT_MS

LEFT = """() => [...document.querySelectorAll('[style*=view-transition-name]')].length
  + (document.documentElement.classList.contains('morph-page') ? 1 : 0)"""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("tree")
    ap.add_argument("out")
    ap.add_argument("prefix")
    ap.add_argument("--project", required=True)
    ap.add_argument("--zoom", default="")
    ap.add_argument("--theme", default="dark")
    ap.add_argument("--only", default="")
    ap.add_argument("--reduce", action="store_true")
    ap.add_argument("--gif", action="store_true")
    a = ap.parse_args()
    tree, out = os.path.abspath(a.tree), os.path.abspath(a.out)
    only = [x for x in a.only.split(",") if x]
    os.makedirs(out, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad2295-")
    project = os.path.join(scratch, "AC-DC")
    # an older extract, without the scene editor's tree: its Scenes tab shows the picked picture on its own
    shutil.copytree(a.project, project, ignore=shutil.ignore_patterns(
        "audio", "audio_spike_menu", "video", *([] if not only or {"thumbnail_morph", "scene_morph"} & set(only)
                                               else ["images"]), "logs", "scene_tree.json", ".write_cache"))
    card = os.path.join(scratch, "godzilla_le-1_16_0.raw")
    with open(card, "wb") as f:
        f.write(b"\0" * 4096)
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "theme": a.theme,
                   "manufacturers": {"stern": {"extract_output": project, "write_assets": project}},
                   "machines": [{"id": "d1", "name": "Game room Godzilla", "manufacturer": "stern", "card": card,
                                 "size": 4096, "label": "Godzilla LE 1.16", "official": False,
                                 "address": "192.0.2.10"}]}, f)
    launcher = os.path.join(scratch, "launch.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % tree)
    env = {"PYTHONPATH": site.getusersitepackages(), "PAD_SPACE_KEEPER": "0", "PAD_DISK_GIVEBACK": "0",
           "PYTHONUSERBASE": os.path.join(os.environ.get("APPDATA", ""), "Python"), "PAD_SHOT_ONLINE": "192.0.2.10"}
    proc, url = webui_shot.start_server(settings, scratch, extra_env=env, app_cmd=[sys.executable, launcher])
    api = lambda m, *args: webui_shot.api(url, m, *args)            # noqa: E731
    if os.environ.get("PAD_PWLIB"):
        sys.path.insert(0, os.environ["PAD_PWLIB"])
    from playwright.sync_api import sync_playwright
    bad = []
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge")
        atexit.register(webui_shot.stop_all)        # a failed step must not leave the app running
        page = browser.new_page(viewport={"width": 1500, "height": 950},
                                reduced_motion="reduce" if a.reduce else "no-preference")
        page.set_default_timeout(8000)
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
        page.add_init_script(INIT)
        if a.zoom:
            page.add_init_script("try { localStorage.setItem('pad.zoom', '%s'); } catch (e) {}" % a.zoom)
        page.goto(url)
        page.wait_for_function("window.__padReady === true", timeout=60000)
        time.sleep(2)
        api("ui.set_theme", a.theme)
        if a.zoom:
            page.evaluate("(z) => { document.documentElement.style.zoom = z; }", a.zoom)

        def want(*names):
            return not only or any(n in only for n in names)

        def tidy():
            got = page.get_by_role("button", name="Got it")
            if got.count() and got.first.is_visible():
                got.first.click()
                time.sleep(0.4)

        def motion(name, first, lit):
            """The held animation, frame by frame, as a looping GIF at real speed."""
            from PIL import Image
            wait = page.evaluate("window.__vt.wait")
            shots = [(first, 1000 if lit else 1000 + wait)] + ([(lit, max(wait, STEP_MS))] if lit else [])
            for ms in range(0, LONG_MS + 1, STEP_MS):
                page.evaluate("(ms) => { for (const x of window.__vt.held) x.currentTime = ms; }", ms)
                shots.append((page.screenshot(), 1400 if ms == LONG_MS else STEP_MS))
            pics = [Image.open(io.BytesIO(b)).convert("RGB").resize((1200, 760), Image.LANCZOS) for b, _ in shots]
            both = Image.new("RGB", (1200, 1520))       # one palette for all frames, or still parts flicker
            both.paste(pics[0], (0, 0))
            both.paste(pics[-1], (0, 760))
            pal = both.quantize(256)
            pics = [im.quantize(palette=pal, dither=Image.Dither.NONE) for im in pics]
            pics[0].save(os.path.join(out, "%s_%s-motion.gif" % (a.prefix, name)), save_all=True, append_images=pics[1:],
                         duration=[int(round(ms / 10.0) * 10) for _, ms in shots], loop=0, disposal=1)
            print("%-20s gif: %d frames, waited %d ms" % (name, len(pics), wait), flush=True)

        def opening(name, click, landed):
            """click opens it, landed is true once it is there."""
            if only and name not in only:
                click()
                time.sleep(1.5)
                return
            page.evaluate("Object.assign(window.__vt, { n: 0, ready: 0, skipped: 0, freeze: true, held: null })")
            first, lit = page.screenshot() if a.gif else None, None
            click()
            if a.gif and name == "maker_card_morph":
                try:
                    page.wait_for_selector(".mfrcard.morph-wait", timeout=1200)
                    lit = page.screenshot()
                except Exception:                                   # noqa: BLE001
                    pass                                            # the tabs were in already: no wait to show
            try:
                page.wait_for_function("window.__vt.held || window.__vt.skipped", timeout=2500)
            except Exception:                                       # noqa: BLE001
                pass                                                # a cut: no transition to stop
            page.screenshot(path=os.path.join(out, "%s_%s.png" % (a.prefix, name)))
            if a.gif and page.evaluate("!!(window.__vt.held && window.__vt.held.length)"):
                motion(name, first, lit)
            page.evaluate("() => { const v = window.__vt; v.freeze = false; for (const x of v.held || []) x.play(); }")
            time.sleep(1.2)
            vt = page.evaluate("({ n: window.__vt.n, ready: window.__vt.ready, skipped: window.__vt.skipped })")
            left, there = page.evaluate(LEFT), page.evaluate(landed)
            print("%-20s %s left=%d landed=%s" % (name, vt, left, there), flush=True)
            if left or not there:
                bad.append(name)

        tidy()
        if page.locator(".sx-gs-close").count():        # Getting started lies over the maker cards on a first run
            page.locator(".sx-gs-close").click()
            time.sleep(0.6)
        opening("maker_card_morph", lambda: page.locator(".mfrcard", has_text="Stern").first.click(),
                "!document.querySelector('.mfrcard') && !!document.querySelector('main.main .page')"
                " && !/has no tabs/.test(document.querySelector('main.main').textContent)")
        time.sleep(2)
        tidy()
        api("ui.set_era", "spike2")

        if want("machine_row_morph"):
            api("shellx.machines_open")
            page.locator(".mach-item").first.wait_for()
            time.sleep(1.5)
            tidy()

            page.locator(".mach-item").first.get_by_role("button", name="More").click()
            time.sleep(0.5)
            opening("machine_row_morph", lambda: page.get_by_text("Remote access on the Network tab").click(),
                    "!document.querySelector('.mach-item') && !!document.querySelector('main.main')")

        if want("thumbnail_morph"):
            api("ui.select_tab", "images")
            for _ in range(90):
                if not webui_shot.state(url).get("images", {}).get("scanning"):
                    break
                time.sleep(1)
            time.sleep(3)
            tidy()
            if not page.locator(".img-mini img").count():
                page.locator(".img-chev").first.click()
                time.sleep(1.5)
            page.locator(".tr .img-mini img").nth(1).click()
            time.sleep(1.5)
            opening("thumbnail_morph", lambda: page.locator(".tr .img-mini img").nth(6).click(),
                    "!!document.querySelector('.thumb.img-op img')")

        if want("scene_morph"):
            api("ui.select_tab", "scenes")
            time.sleep(5)
            tidy()
            st = webui_shot.state(url).get("text_scenes", {})
            for sc in (st.get("scenes") or [])[:40]:
                api("text_scenes.select", sc["d"])
                time.sleep(1.2)
                if page.locator(".sc-item .sc-pic img").count() > 1:
                    break
            time.sleep(1.5)
            opening("scene_morph", lambda: page.locator(".sc-item", has=page.locator(".sc-pic img")).first.click(),
                    "!!document.querySelector('.scenes-thumb img')")

        if want("plugin_shot_morph", "plugin_shot_close"):
            api("ui.select_tab", "plugins")
            time.sleep(2.5)
            tidy()
            page.locator(".plg-shot").first.scroll_into_view_if_needed()
            time.sleep(1)
            opening("plugin_shot_morph", lambda: page.locator(".plg-shot").first.click(),
                    "!!document.querySelector('.plg-big img')")
            opening("plugin_shot_close", lambda: page.locator(".plg-big").click(position={"x": 20, "y": 20}),
                    "!document.querySelector('.plg-big')")

        if want("sprite_morph"):
            api("ui.select_tab", "vmodes")
            time.sleep(2)
            tidy()
            api("vmodes.new_mode", "Kaiju Dash", None, (webui_shot.state(url)["vmodes"].get("starters") or [{}])[0].get("id"))
            page.locator(".vm-sprite canvas").nth(2).wait_for(timeout=30000)
            time.sleep(2)
            page.evaluate("document.querySelector('.vm-insp').scrollIntoView({ block: 'end' })")
            time.sleep(1)
            page.screenshot(path=os.path.join(scratch, "vm.png"))
            opening("sprite_morph", lambda: page.locator(".vm-sprite", has=page.locator("canvas")).last.click(),
                    "!!document.querySelector('.vm-insp canvas')")
        browser.close()
    webui_shot.stop_all()
    print("page errors:", errors or "none", "| wrong:", bad or "none")


if __name__ == "__main__":
    main()
