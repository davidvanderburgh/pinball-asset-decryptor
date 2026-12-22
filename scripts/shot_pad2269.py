"""PAD-2269 proof shots: the Variables of a mode made of blocks.

    python scripts/shot_pad2269.py <repo> <out dir> [--prefix before|after] [--sort]

Serves <repo> on scratch settings with a scratch Godzilla Pro 1.15 project of three blocks modes that reuse each
other's variable names, and opens the first:

* <prefix>_variables.png - the top of its Blocks page;
* <prefix>_variables_resized.png - after dragging the Name column wider (a tree with the table only), which also
  checks the width is kept over a reload, and that the Also in column follows a typed name and the shared tick.

--sort instead walks the column titles and writes <prefix>_variables_sort.png, the table sorted by Name.

Nothing real is touched.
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

VARS = {
    "DROP TARGET LEVELS": [("drop_target_level", "game", True), ("drop_targets_stage_total", "game", False),
                           ("ramps_made", "ball", False), ("my_own_counter", "mode", False),
                           ("kaiju_defeated", "game", True)],
    "KAIJU RUSH": [("drop_target_level", "game", True), ("ramps_made", "ball", False),
                   ("drop_targets_stage_total", "game", True)],
    "TANK ATTACK": [("Drop target level", "game", True), ("kaiju_defeated", "ball", False)],
}


def _open(page, url):
    page.goto(url)
    page.wait_for_function("window.__padReady === true", timeout=60000)
    page.wait_for_selector(".bk-vars", timeout=60000)
    time.sleep(2)
    page.evaluate("document.querySelector('.bk-vars').scrollIntoView({block: 'center'})")
    time.sleep(.5)


def _cells(page):
    return page.evaluate("[...document.querySelectorAll('.bk-vt-in')].map((e) => e.innerText.trim())")


def _names(page):
    return page.evaluate("[...document.querySelectorAll('.bk-vt-row')].map((r) => r.querySelector('input').value)")


def _sorting(page, url, out, prefix, saved):
    """Every title: up, down, the added order again. Then: typing moves nothing, a kept sort, adding, removing, undo."""
    head = page.locator(".bk-vt-head button")
    was, on_disk = _names(page), saved()
    print("added order:", was, flush=True)
    for i in range(head.count()):
        for _ in range(3):
            head.nth(i).click()
            time.sleep(.2)
            print("  %-12r" % head.nth(i).inner_text(), _names(page), flush=True)
        assert _names(page) == was
    head.nth(0).click()
    page.mouse.move(5, 5)
    time.sleep(.8)
    page.screenshot(path=os.path.join(out, prefix + "_variables_sort.png"))
    up = _names(page)
    assert up == sorted(was, key=str.lower) and saved() == on_disk, "sorting is a view only"
    first = page.locator(".bk-vt-row").first.locator("input").first
    first.click()
    page.keyboard.press("End")
    page.keyboard.type("_z")
    page.keyboard.press("Home")
    page.keyboard.type("zz_")
    time.sleep(2)
    typed = ["zz_" + up[0] + "_z"] + up[1:]
    assert _names(page) == typed, _names(page)
    assert saved() == [typed[0] if n == up[0] else n for n in on_disk], saved()
    page.locator(".bk-vars button", has_text="Variable").first.click()
    time.sleep(.3)
    assert _names(page) == typed + ["count 1"], _names(page)
    page.locator(".bk-vt-row").nth(1).locator("button").last.click()
    time.sleep(2)
    left = typed[:1] + typed[2:] + ["count 1"]
    assert _names(page) == left and sorted(saved()) == sorted(left), (_names(page), saved())
    _open(page, url)
    assert _names(page) == sorted(left, key=str.lower), "opened again: sorted by the kept title"
    print("typing, adding, removing, reopening: ok", _names(page), flush=True)


def main():
    repo, out = (os.path.abspath(a) for a in sys.argv[1:3])
    prefix = sys.argv[sys.argv.index("--prefix") + 1] if "--prefix" in sys.argv else "after"
    sys.path.insert(0, repo)
    from pinball_decryptor.plugins.stern import block_modes as BM
    os.makedirs(out, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad2269-")
    project = S._project(scratch, "GZ 1.15 Pro Extract")
    slugs = []
    for name, rows in VARS.items():
        slug = BM.new_blocks_mode(project, name, example="ramps")[0]
        prog = BM.load(project, slug)
        prog["vars"] = [{"name": n, "reset": r, "shared": s} for n, r, s in rows]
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
            page.screenshot(path=os.path.join(out, prefix + "_variables.png"))
            if "--sort" in sys.argv:
                _sorting(page, url, out, prefix, lambda: [v["name"] for v in BM.load(project, slugs[0])["vars"]])
            elif page.locator(".bk-vt").count():
                print("also in:", _cells(page), flush=True)
                width = "document.querySelector('.bk-vt-row .field').getBoundingClientRect().width"
                w0 = page.evaluate(width)
                g = page.locator(".bk-vt .col-grip").first.bounding_box()
                x, y = g["x"] + g["width"] / 2, g["y"] + g["height"] / 2
                page.mouse.move(x, y)
                page.mouse.down()
                page.mouse.move(x + 60, y, steps=4)
                page.mouse.move(x + 120, y, steps=4)
                page.mouse.up()
                time.sleep(.5)
                w1 = page.evaluate(width)
                page.screenshot(path=os.path.join(out, prefix + "_variables_resized.png"))
                _open(page, url)
                print("name width: %d, dragged: %d, reloaded: %d" % (w0, w1, page.evaluate(width)), flush=True)
                page.locator(".bk-vt-row input:not([type=checkbox])").nth(3).fill("Kaiju Defeated")
                page.locator(".bk-vt-row").nth(1).locator("label").first.click()
                time.sleep(2.5)
                print("after a rename and a shared tick:", _cells(page), flush=True)
                for vw in (1100, 760):
                    page.set_viewport_size({"width": vw, "height": 900})
                    time.sleep(1)
                    print(vw, "table overflow px:", page.evaluate(
                        "(() => { const t = document.querySelector('.bk-vt'); return t.scrollWidth - t.clientWidth; })()"),
                        "page:", page.evaluate("document.documentElement.scrollWidth - innerWidth"), flush=True)
            print("page errors:", errors, flush=True)
            browser.close()
    finally:
        proc.terminate()
        webui_shot.stop_all()
        shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    main()
