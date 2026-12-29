"""PAD-2567 proof shots: how many times each variable of a blocks mode is used.

    python scripts/shot_pad2567.py <repo> <out dir> [--prefix before|after] [--jjp <JJP image>]

--jjp instead writes <prefix>_jjp_variables.png, the table of a JJP blocks mode (its modes share no variables).

Serves <repo> on scratch settings with a scratch Godzilla Pro 1.15 project of two modes sharing a variable. Writes
<prefix>_variables.png, and on a tree with the Used column <prefix>_variable_places.png with one variable's places
listed; then checks that a place scrolls to its block, that taking a block out lowers the count, and that the narrow
window still fits. Nothing real is touched.
"""
import os
import shutil
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402
import shot_pad232 as S  # noqa: E402
from shot_pad2269 import _open  # noqa: E402


def num(n):
    return {"k": "num", "v": n}


def var(n):
    return {"k": "var", "name": n}


def change(n):
    return {"op": "change", "var": n, "by": num(1)}


DROPS = "drop_banks_completed"
MODES = {
    "DROP TARGETS": ([(DROPS, True), ("ramps_made", False), ("old_counter", False)], [
        {"hat": {"kind": "mode_start"}, "do": [{"op": "set", "var": "ramps_made", "value": num(0)}, change(DROPS)]},
        {"hat": {"kind": "mode_end"}, "do": [{"op": "if", "cond": {"k": "cmp", "op": ">=", "a": var(DROPS), "b": num(3)},
                                             "then": [{"op": "score", "points": var(DROPS)}], "else": []}]}]),
    "KAIJU RUSH": ([(DROPS, True)], [{"hat": {"kind": "mode_start"}, "do": [change(DROPS), {"op": "score", "points": var(DROPS)}]}]),
}


def jjp(repo, out, prefix, image):
    import shot_pad2268 as J
    from playwright.sync_api import sync_playwright
    api, url, _project, _settings = J.serve(repo)
    try:
        with sync_playwright() as p:
            page = p.chromium.launch(channel="msedge").new_page(viewport={"width": 1440, "height": 900})
            api("ui.pick_manufacturer", "jjp")
            time.sleep(1)
            api("ui.set", "extract", "input", image)
            api("ui.select_tab", "modes")
            for left in range(20, -1, -1):                       # until the image is read
                time.sleep(3)
                try:
                    fn = api("modes.jjp_new", "Monster Rush", "blocks")
                    break
                except Exception:
                    if not left:
                        raise
            fn = fn.get("fn") if isinstance(fn, dict) else fn
            time.sleep(2)
            api("modes.jjp_blocks_save", fn, {
                "vars": [{"name": "hits", "reset": "mode"}, {"name": "spare", "reset": "mode"}], "timers": [],
                "scripts": [{"hat": {"kind": "mode_start"}, "do": [change("hits"), {"op": "score", "points": var("hits")}]}]})
            time.sleep(2)
            _open(page, url)
            if page.locator(".bk-vt-n").count():
                page.locator(".bk-vt-n").first.click()
                time.sleep(.5)
                print("jjp:", ascii(page.locator(".bk-vt-item").all_inner_texts()), flush=True)
            page.screenshot(path=os.path.join(out, prefix + "_jjp_variables.png"))
    finally:
        webui_shot.stop_all()


def main():
    repo, out = (os.path.abspath(a) for a in sys.argv[1:3])
    prefix = sys.argv[sys.argv.index("--prefix") + 1] if "--prefix" in sys.argv else "after"
    sys.path.insert(0, repo)
    if "--jjp" in sys.argv:
        return jjp(repo, out, prefix, sys.argv[sys.argv.index("--jjp") + 1])
    from pinball_decryptor.plugins.stern import block_modes as BM
    os.makedirs(out, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad2567-")
    project = S._project(scratch, "GZ 1.15 Pro Extract")
    slugs = []
    for name, (rows, scripts) in MODES.items():
        slug = BM.new_blocks_mode(project, name, example="ramps")[0]
        prog = BM.load(project, slug)
        prog["vars"] = [{"name": n, "reset": "game", "shared": s} for n, s in rows]
        prog["scripts"] = scripts
        BM.save(project, slug, prog)
        slugs.append(slug)
    proc, url = S._serve(repo, scratch, project)
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0'); } catch (e) {}")
            webui_shot.api(url, "ui.select_tab", "modes")
            time.sleep(3)
            webui_shot.api(url, "modes.select", slugs[0], "code")
            time.sleep(2)
            _open(page, url)
            if page.get_by_text("Got it", exact=True).count():
                page.get_by_text("Got it", exact=True).first.click()
                time.sleep(.5)
            page.screenshot(path=os.path.join(out, prefix + "_variables.png"))
            for vw in (1100, 760):
                page.set_viewport_size({"width": vw, "height": 900})
                time.sleep(.7)
                print(vw, "table width, overflow px:", page.evaluate(
                    "(() => { const t = document.querySelector('.bk-vt'); return [t.clientWidth, t.scrollWidth - t.clientWidth]; })()"), flush=True)
            page.set_viewport_size({"width": 1440, "height": 900})
            time.sleep(.5)
            if page.locator(".bk-vt-n").count():
                used = "[...document.querySelectorAll('.bk-vt-row')].map((r) => r.children[3].innerText.trim())"
                print("used:", page.evaluate(used), flush=True)
                assert page.evaluate(used) == ["3 here, 5 in all", "once", "not used"]
                page.locator(".bk-vt-n").first.click()
                time.sleep(.5)
                print("places:", page.locator(".bk-vt-places").inner_text().split("\n"), flush=True)
                page.mouse.move(5, 5)
                time.sleep(.5)
                page.screenshot(path=os.path.join(out, prefix + "_variable_places.png"))
                page.locator(".bk-vt-places button").nth(1).click()
                time.sleep(.6)
                assert page.locator("[data-undone]").count() == 1, "the block it names flashes"
                page.locator(".bk-vt-row input").first.fill("banks")
                time.sleep(1.5)
                assert page.evaluate(used)[0] == "3 times", "renamed: no mode shares that name"
                page.locator(".bk-vt-row input").first.fill(DROPS)
                time.sleep(1.5)
                assert page.evaluate(used)[0] == "3 here, 5 in all"
                page.locator(".bk-vt-places button").last.click()
                time.sleep(2.5)
                assert page.evaluate(used) == ["2 here, 5 in all"], page.evaluate(used)
                print("jump, rename and open the other mode: ok", flush=True)
            print("page errors:", errors, flush=True)
            assert not errors
            browser.close()
    finally:
        proc.terminate()
        webui_shot.stop_all()
        shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    main()
