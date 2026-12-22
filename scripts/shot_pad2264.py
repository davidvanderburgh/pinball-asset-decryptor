r"""PAD-2264 proof shots and page walk: folders in the Modes list.

    python scripts/shot_pad2264.py <app tree> <out_dir> <prefix> [stern|jjp|all]

Serves <app tree> on scratch settings (a scratch Beatles project with drop_targets_0 to _3 and UserMode1, and a scratch
Guns N' Roses modes folder) and writes <prefix>_modes_list.png and <prefix>_modes_list_jjp.png. Where the tree has
folders, it makes them through the page itself (mouse and keyboard) and checks each step: the dialog, fold, the arrow
keys, a drag, the right-click menu, rename, remove, and a reload. A step that goes wrong prints FAIL and the exit code is 1.
"""
import json
import os
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402
from shot_pad2221 import _browser, _env, _serve  # noqa: E402

NAMES = ["drop_targets_0", "drop_targets_1", "drop_targets_2", "drop_targets_3", "UserMode1"]
CARD = "beatles-1_29_0.spike2.Release.8G.sdcard.raw"
BAD = []


def ok(what, good, got=""):
    print("%s  %s %s" % ("ok  " if good else "FAIL", what, "" if good else got), flush=True)
    if not good:
        BAD.append(what)


def clip(page, sel, path, pad=10, min_h=520):
    page.mouse.move(700, 5)          # no hover tip over the list
    time.sleep(0.5)
    b = page.locator(sel).first.bounding_box()
    page.screenshot(path=path, clip={"x": max(0, b["x"] - pad), "y": max(0, b["y"] - pad),
                                     "width": b["width"] + 2 * pad, "height": max(min_h, b["height"] + 2 * pad)})
    print("shot", path, flush=True)


def walk(page, api, out_dir, prefix, card, row, screen, kept):
    """The whole feature through the page. *row* is a mode's row selector, *kept* reads the groups on disk."""
    rows = lambda: [t.split("\n")[0].strip() for t in page.locator(card + " " + row).all_inner_texts()]    # noqa: E731
    heads = lambda: page.locator(card + " .mg-head .mg-name").all_inner_texts()                            # noqa: E731
    before = rows()
    page.locator(card + " .mg-new").click()
    page.wait_for_function("() => (document.activeElement || {}).id === 'mg-name'")     # its name box has the focus
    page.keyboard.type("Drop targets")
    for n in NAMES[:3]:
        page.locator(".mg-dialog .mg-pick", has_text=n).click()
    time.sleep(0.5)
    page.screenshot(path=os.path.join(out_dir, "%s_%s_dialog.png" % (prefix, screen)))
    page.locator(".mg-dialog").get_by_role("button", name="Make folder").click()
    time.sleep(1)
    ok("three ticked modes are in the new folder", kept() == [("Drop targets", 3)], kept())
    ok("the folder shows by its typed name", heads() == ["Drop targets"], heads())
    # drag the fourth one in
    page.locator(card + " " + row, has_text=NAMES[3]).drag_to(page.locator(card + " .mg-head"))
    time.sleep(1)
    ok("a drag puts the fourth in", kept() == [("Drop targets", 4)], kept())
    ok("the folder's modes come first, then the loose ones", sorted(rows()[:4]) == NAMES[:4] and len(rows()) == len(before), rows())
    clip(page, card, os.path.join(out_dir, "%s_%s_closeup.png" % (prefix, screen)))
    page.screenshot(path=os.path.join(out_dir, "%s_%s.png" % (prefix, screen)))
    # fold
    page.locator(card + " .mg-fold").click()
    time.sleep(0.5)
    ok("folding hides its modes", not set(rows()) & set(NAMES[:4]) and "UserMode1" in rows(), rows())
    clip(page, card, os.path.join(out_dir, "%s_%s_folded.png" % (prefix, screen)))
    page.reload()
    page.wait_for_function("window.__padReady === true", timeout=60000)
    time.sleep(3)
    ok("the folder is still folded after a reload", not set(rows()) & set(NAMES[:4]) and heads() == ["Drop targets"], rows())
    page.locator(card + " .mg-fold").click()
    time.sleep(0.5)
    # right-click out of the folder
    page.locator(card + " " + row, has_text=NAMES[0]).click(button="right")
    time.sleep(0.4)
    page.screenshot(path=os.path.join(out_dir, "%s_%s_menu.png" % (prefix, screen)))
    page.get_by_role("menuitem", name="Take out of its folder").click()
    time.sleep(1)
    ok("right-click takes one out", kept() == [("Drop targets", 3)], kept())
    page.locator(card + " " + row, has_text=NAMES[0]).click(button="right")
    page.get_by_role("menuitem", name="Drop targets").click()
    time.sleep(1)
    ok("right-click puts it back", kept() == [("Drop targets", 4)], kept())
    # rename from the folder's own menu
    page.locator(card + " .mg-more").click()
    page.get_by_role("menuitem", name="Edit folder").click()
    page.wait_for_function("() => (document.activeElement || {}).id === 'mg-name'")     # its name box has the focus
    page.keyboard.press("Control+a")
    page.keyboard.type("Targets")
    page.keyboard.press("Enter")
    time.sleep(1)
    ok("Enter in the dialog renames it", kept() == [("Targets", 4)] and heads() == ["Targets"], kept())
    page.locator(card + " .mg-new").click()
    page.wait_for_function("() => (document.activeElement || {}).id === 'mg-name'")     # its name box has the focus
    page.keyboard.type("targets")
    page.keyboard.press("Enter")
    time.sleep(0.6)
    ok("a name already used is refused in words", "already" in page.locator(".mg-dialog").inner_text().lower(),
       page.locator(".mg-dialog").inner_text())
    page.keyboard.press("Escape")
    time.sleep(0.4)
    page.locator(card + " .mg-head").click(button="right")
    page.get_by_role("menuitem", name="Remove folder").click()
    time.sleep(1)
    ok("removing the folder keeps every mode", kept() == [] and rows() == before, (kept(), rows()))


def groups_in(folder):
    p = os.path.join(folder, "groups.json")
    if not os.path.isfile(p):
        return []
    with open(p, encoding="utf-8") as f:
        return [(g["name"], len(g["modes"])) for g in json.load(f)["groups"]]


def stern(tree, out_dir, prefix):
    sys.path.insert(0, tree)
    from pinball_decryptor.plugins.stern import block_modes as BM
    with open(os.path.expandvars(r"%APPDATA%\pinball_decryptor\settings.json"), encoding="utf-8") as f:
        codes = json.load(f).get("preview_codes", [])
    scratch = tempfile.mkdtemp(prefix="pad2264s-")
    project = os.path.join(scratch, "Beatles 1.29 Extract")
    os.makedirs(project)
    with open(os.path.join(project, ".extract_source.json"), "w", encoding="utf-8") as f:
        json.dump({"input_path": os.path.join(project, CARD), "input_name": CARD}, f)
    for n in NAMES:
        BM.new_blocks_mode(project, n)
    doc = {"disclaimer_accepted": True, "last_manufacturer": "stern", "preview_codes": codes,
           "manufacturers": {"stern": {"extract_output": project, "write_assets": project}}}
    proc, url = _serve(tree, scratch, doc, dict(_env(scratch), PAD_TITLE_CACHE=os.path.join(scratch, "titles")))
    api = lambda m, *a: webui_shot.api(url, m, *a)                  # noqa: E731
    try:
        api("ui.select_tab", "modes")
        time.sleep(3)

        def shots(page):
            api("modes.select", "drop_targets_1", "code")
            time.sleep(3)
            if not page.locator(".mg-new").count():
                page.screenshot(path=os.path.join(out_dir, "%s_modes_list.png" % prefix))
                clip(page, ".modes-list", os.path.join(out_dir, "%s_modes_list_closeup.png" % prefix))
                return
            opts = page.locator(".modes-list [role=option]")
            walk(page, api, out_dir, prefix, ".modes-list", "[role=option]:not(.game)", "modes_list",
                 lambda: groups_in(os.path.join(project, "modes")))
            # the arrow keys go through the rows as drawn
            api("modes.list_group", "set", {"old": "", "name": "Last two", "modes": ["drop_targets_2", "drop_targets_3"]})
            time.sleep(1)
            opts.first.click()
            time.sleep(1.5)
            seen = []
            for _ in range(5):
                seen.append(page.evaluate("() => (document.querySelector('.modes-list [aria-selected=true] .ellip')||{}).textContent"))
                page.keyboard.press("ArrowDown")
                time.sleep(1.5)
            ok("the arrow keys walk the rows as drawn", seen == ["drop_targets_2", "drop_targets_3", "drop_targets_0",
                                                                 "drop_targets_1", "UserMode1"], seen)
            page.set_viewport_size({"width": 840, "height": 900})
            page.mouse.move(700, 5)
            time.sleep(1)
            page.screenshot(path=os.path.join(out_dir, "%s_modes_list_narrow.png" % prefix))
        _browser(url, shots, height=950, init=" localStorage.setItem('pad.modes.blockspage', '\"blocks\"');")
    finally:
        proc.terminate()


def jjp(tree, out_dir, prefix):
    scratch = tempfile.mkdtemp(prefix="pad2264j-")
    modes = os.path.join(scratch, "modes")
    os.makedirs(modes)
    card = os.path.join(scratch, "GunsNRoses-v03.03.iso")
    open(card, "wb").close()
    proc, url = _serve(tree, scratch, {"disclaimer_accepted": True, "last_manufacturer": "jjp"},
                       dict(_env(scratch), PAD_JJP_MODES_DIR=modes))
    api = lambda m, *a: webui_shot.api(url, m, *a)                  # noqa: E731
    try:
        api("ui.pick_manufacturer", "jjp")
        api("ui.set", "extract", "input", card)
        api("ui.select_tab", "modes")
        time.sleep(4)
        for n in NAMES:
            api("modes.jjp_new", n, "form")
        time.sleep(3)

        def folder():
            for root, _d, files in os.walk(modes):
                if any(f.endswith(".mode") for f in files):
                    return root
            return modes

        def shots(page):
            if not page.locator(".mg-new").count():
                page.screenshot(path=os.path.join(out_dir, "%s_modes_list_jjp.png" % prefix))
                return
            walk(page, api, out_dir, prefix, ".jjpm-list-card", ".jjpm-mode", "modes_list_jjp", lambda: groups_in(folder()))
        _browser(url, shots, height=950)
    finally:
        proc.terminate()


def main():
    tree, out_dir, prefix = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2]), sys.argv[3]
    which = sys.argv[4] if len(sys.argv) > 4 else "all"
    os.makedirs(out_dir, exist_ok=True)
    if which in ("all", "stern"):
        stern(tree, out_dir, prefix)
    if which in ("all", "jjp"):
        jjp(tree, out_dir, prefix)
    print("FAILED: %s" % BAD if BAD else "all good", flush=True)
    return 1 if BAD else 0


if __name__ == "__main__":
    sys.exit(main())
