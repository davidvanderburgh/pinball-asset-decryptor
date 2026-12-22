r"""PAD-2263 proof shots: sorting the modes list by name, or putting it in an order of your own.

    python scripts/shot_pad2263.py <app tree> <out dir> <prefix before|after> [stern|jjp]

Serves <app tree> on scratch settings and a scratch project holding the reporter's list (blocks modes renamed after
they were made, so their folders sort one way and their names another), and shoots the Modes tab. With "after" it
also drives the feature in a real browser and checks each step: the default, Z to A, dragging a mode, Alt+Down,
Move up, and the order still there after the app is closed and started again. Nothing real is touched.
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
import shot_pad232 as S  # noqa: E402

#: (made as, then renamed to): the folder keeps the first name
STERN = [("drop a", "drop_targets_0"), ("drop b", "drop_targets_2"), ("drop c", "drop_targets_3"),
         ("drop d", "drop_targets_1"), ("UserMode1", "UserMode1"), ("drop e", "drop_targets_10")]
JJP = [("1_a.mode", "Tornado Alley"), ("2_b.mode", "Emerald Rush"), ("3_c.mode", "Poppy Field"),
       ("4_d.mode", "Broomstick")]
ROW = {"stern": ".modes-list [role=option]:not(.game)", "jjp": ".jjpm-mode"}
NAME = {"stern": ".ellip", "jjp": ".ellip"}


def _names(page, ns):
    return page.eval_on_selector_all(ROW[ns], "(els, n) => els.map(e => e.querySelector(n).textContent.trim())",
                                     NAME[ns])


def _start(tree, scratch, ns, src):
    launcher = os.path.join(scratch, "launch.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(S.LAUNCHER % tree)
    env = {"PYTHONPATH": site.getusersitepackages(), "PAD_UI_NO_RIG": "1", "PAD_UI_NO_PREREQS": "1",
           "PAD_JJP_MODES_DIR": os.path.join(scratch, "jjp"), "PAD_SPACE_KEEPER": "0", "PAD_DISK_GIVEBACK": "0",
           "PAD_UI_CAPTURE": ""}                          # this run saves its (scratch) settings: the restart reads them
    settings = os.path.join(scratch, "settings.json")
    _proc, url = webui_shot.start_server(settings, scratch, extra_env=env, app_cmd=[sys.executable, launcher])
    if ns == "jjp":
        webui_shot.api(url, "ui.pick_manufacturer", "jjp")
        webui_shot.api(url, "ui.set", "extract", "input", src)
    webui_shot.api(url, "ui.select_tab", "modes")
    time.sleep(4)
    return url


def _page(p, url, ns):
    page = p.chromium.launch(channel="msedge").new_page(viewport={"width": 1440, "height": 860})
    page.on("pageerror", lambda e: print("PAGE ERROR", e, flush=True))
    page.add_init_script("try { localStorage.setItem('pad.log.open', '0'); } catch (e) {}")
    page.goto(url)
    page.wait_for_function("window.__padReady === true", timeout=60000)
    page.wait_for_selector(ROW[ns], timeout=60000)
    time.sleep(2)
    got = page.get_by_role("button", name="Got it")      # the first-run hint covers the list
    if got.count():
        got.first.click()
        time.sleep(.5)
    return page


def _folders(page, ns, mine, want, check, shot):
    """PAD-2264's folders with an order: the list is in My order when this starts."""
    def drag(name, onto, after):
        row = lambda n: page.locator(ROW[ns]).filter(has=page.get_by_text(n, exact=True))   # noqa: E731
        box = row(onto).bounding_box()
        row(name).drag_to(row(onto), target_position={"x": box["width"] / 2, "y": box["height"] - 3 if after else 3})
        time.sleep(1)

    def menu(item):
        page.locator(".mode-sort-btn").click()
        page.get_by_role("menuitem", name=item).click()
        time.sleep(1)

    a, b, c, d = mine[:4]
    rest = mine[4:]
    page.locator(".mg-new").click()
    page.locator("#mg-name").fill("Drops")
    for n in (c, d):
        page.locator(".mg-pick").filter(has=page.get_by_text(n, exact=True)).click()
    page.get_by_role("button", name="Make folder").click()
    time.sleep(1)
    check("a folder of two", _names(page, ns), [c, d, a, b] + rest)
    drag(d, c, False)
    check("re-ordered inside the folder", _names(page, ns), [d, c, a, b] + rest)
    drag(a, d, True)
    check("My order: dropped in the folder at its place", _names(page, ns), [d, a, c, b] + rest)
    page.locator(ROW[ns]).nth(1).click()
    time.sleep(2)
    menu("Move up")
    check("Move up in the folder", _names(page, ns), [a, d, c, b] + rest)
    page.locator(".mode-sort-btn").click()
    check("Move up stops at the folder's top",
          page.get_by_role("menuitem", name="Move up").evaluate("e => e.disabled || e.getAttribute('aria-disabled') === 'true'"), True)
    page.keyboard.press("Escape")
    time.sleep(.5)

    def az(names):
        return [n for n in want if n in names]
    menu("Name A to Z")
    check("A to Z in and out of the folder", _names(page, ns), az([a, c, d]) + az([b] + rest))
    drag(b, az([a, c, d])[0], False)
    check("A to Z: dropped in the folder, still A to Z", _names(page, ns), az([a, b, c, d]) + az(rest))
    page.screenshot(path=shot)
    if rest:
        drag(d, rest[0], True)
        check("A to Z: dragged out of the folder", _names(page, ns), az([a, b, c]) + az([d] + rest))
    menu("My order")
    if rest:
        check("My order kept through the folder moves", _names(page, ns), [b, a, c, d] + rest)


def main():
    tree, out, prefix = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2]), sys.argv[3]
    ns = sys.argv[4] if len(sys.argv) > 4 else "stern"
    sys.path.insert(0, tree)
    os.makedirs(out, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad2263-")
    st, src = {"disclaimer_accepted": True, "last_manufacturer": ns}, ""
    if ns == "stern":
        from pinball_decryptor.plugins.stern import block_modes as BM
        project = S._project(scratch, "Beatles modes")
        for made, name in STERN:
            slug = BM.new_blocks_mode(project, made, example="ramps")[0]
            folder = os.path.join(project, "modes", slug)
            for fn in os.listdir(folder):                 # its name is in the program, the C and assets.json
                with open(os.path.join(folder, fn), encoding="utf-8") as f:
                    t = f.read()
                with open(os.path.join(folder, fn), "w", encoding="utf-8", newline="\n") as f:
                    f.write(t.replace('"%s"' % made, '"%s"' % name))
        st["manufacturers"] = {"stern": {"extract_output": project, "write_assets": project}}
        with open(os.path.expandvars(r"%APPDATA%\pinball_decryptor\settings.json"), encoding="utf-8") as f:
            st["preview_codes"] = json.load(f).get("preview_codes", [])
        want = sorted((n for _m, n in STERN), key=lambda n: (n.startswith("U"), int(n.split("_")[-1]) if "_" in n else 0))
    else:
        from pinball_decryptor.plugins.jjp import custom_modes as CM
        os.environ["PAD_JJP_MODES_DIR"] = os.path.join(scratch, "jjp")
        label = next(t["label"] for t in CM.titles() if t["label"].startswith("WizardOfOz"))
        src = os.path.join(scratch, label + ".iso")
        open(src, "wb").close()
        d = CM.title_dir(label)
        for fn in CM.mode_files(label):
            os.remove(os.path.join(d, fn))
        for fn, name in JJP:
            with open(os.path.join(d, fn), "w", encoding="utf-8") as f:
                f.write("name = %s\nseconds = 30\n" % name)
        want = sorted(n for _f, n in JJP)
    with open(os.path.join(scratch, "settings.json"), "w", encoding="utf-8") as f:
        json.dump(st, f)
    if os.environ.get("PAD_PWLIB"):
        sys.path.insert(0, os.environ["PAD_PWLIB"])
    from playwright.sync_api import sync_playwright

    def check(what, got, exp):
        print("%s %s: %s" % ("ok  " if got == exp else "FAIL", what, got), flush=True)
        if got != exp:
            page.screenshot(path=os.path.join(scratch, "fail.png"))
            raise SystemExit(1)

    try:
        with sync_playwright() as p:
            url = _start(tree, scratch, ns, src)
            page = _page(p, url, ns)
            shot = os.path.join(out, "%s_%s_modes_list.png" % (prefix, ns))
            if prefix == "before":
                print("before:", _names(page, ns), flush=True)
                page.screenshot(path=shot)
                return
            check("default is A to Z", _names(page, ns), want)
            page.screenshot(path=shot)
            for lang in ("de", "es", "fr", "en") if ns == "stern" else ():
                fits = page.evaluate("""async (l) => { await (await import('/static/js/core/i18n.js')).setLanguage(l);
                    await new Promise((r) => setTimeout(r, 400));
                    const h = document.querySelector('.modes-list > .hd'), b = h.getBoundingClientRect();
                    const k = [...h.children].map((e) => e.getBoundingClientRect());
                    return [k.every((r) => r.right <= b.right - 8), Math.round(b.height), Math.round(b.width), k.map((r) => Math.round(r.width)).join(' '),
                            h.querySelector('.btn.primary').textContent]; }""", lang)
                print("     title line in", lang, fits, flush=True)
                check("title line fits in " + lang, fits[0] and (lang != "en" or fits[1] < 55), True)
            btn = page.locator(".mode-sort-btn")
            btn.click()
            time.sleep(.6)
            page.screenshot(path=shot.replace("_list.png", "_list_menu.png"))
            page.get_by_role("menuitem", name="Name Z to A").click()
            time.sleep(1)
            check("Z to A", _names(page, ns), want[::-1])
            btn.click()
            page.get_by_role("menuitem", name="Name A to Z").click()
            time.sleep(1)
            rows = page.locator(ROW[ns])
            box = rows.nth(0).bounding_box()
            rows.nth(len(want) - 1).drag_to(rows.nth(0), target_position={"x": box["width"] / 2, "y": 3})
            time.sleep(1)
            mine = [want[-1]] + want[:-1]
            check("drag the last to the top", _names(page, ns), mine)
            rows.nth(0).drag_to(rows.nth(2), target_position={"x": box["width"] / 2, "y": box["height"] - 3})
            time.sleep(1)
            mine = mine[1:3] + [mine[0]] + mine[3:]
            check("drag the first under the third", _names(page, ns), mine)
            rows.nth(1).click()
            time.sleep(2)
            btn.click()
            page.get_by_role("menuitem", name="Move up").click()
            time.sleep(1)
            mine[0], mine[1] = mine[1], mine[0]
            check("Move up", _names(page, ns), mine)
            if ns == "stern":
                rows.nth(0).focus()
                page.keyboard.press("Alt+ArrowDown")
                time.sleep(1)
                mine[0], mine[1] = mine[1], mine[0]
                check("Alt+Down", _names(page, ns), mine)
            btn.click()
            page.get_by_role("menuitem", name="Name Z to A").click()
            time.sleep(1)
            btn.click()
            page.get_by_role("menuitem", name="My order").click()
            time.sleep(1)
            check("My order comes back after a sort", _names(page, ns), mine)
            page.screenshot(path=os.path.join(scratch, "mine.png"))
            page.close()
            webui_shot.stop_all()
            # what the app saved is what it starts with (start_server copies this file into place)
            shutil.copy2(os.path.join(scratch, "cfg", "pinball_decryptor", "settings.json"),
                         os.path.join(scratch, "settings.json"))
            url = _start(tree, scratch, ns, src)
            page = _page(p, url, ns)
            check("kept after a restart", _names(page, ns), mine)
            _folders(page, ns, mine, want, check, shot.replace("_list.png", "_folders.png"))
    finally:
        webui_shot.stop_all()
        shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    main()
