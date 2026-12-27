"""PAD-2570 proof shots: a long blocks mode, and (after) the editor over the whole window.

    python scripts/shot_pad2570.py <repo to run> <out dir> --prefix before|after [--jjp <JJP image>]

Serves <repo> as shot_pad2268 does and shoots <prefix>_blocks-editor.png (Stern) or, with --jjp,
<prefix>_blocks-editor-jjp.png, with Full screen pressed where this tree has it. Nothing is built.
"""
import copy
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import shot_pad2268 as S  # noqa: E402
import webui_shot  # noqa: E402


def long_program(program):
    """*program* with its scripts three times over, the ifs nested: more than any window shows."""
    p = copy.deepcopy(program)
    more = []
    for n in range(3):
        for s in copy.deepcopy(program["scripts"]):
            for i, b in enumerate(s["do"]):
                if b["op"] == "if":
                    s["do"][i] = dict(copy.deepcopy(b), then=[b] + copy.deepcopy(b["then"]))
            more.append(s)
    p["scripts"] = more
    return p


def full(page):
    b = page.get_by_role("button", name="Full screen", exact=True)
    if b.count():
        b.first.click()
        time.sleep(0.6)


def open_jjp(page, api, url, image):
    """The page on the Modes tab with a new long JJP blocks mode open."""
    page.add_init_script("try { localStorage.setItem('pad.log.open', '0');"
                         " localStorage.setItem('pad.colorbar.open', '0'); } catch (e) {}")
    page.goto(url)
    S.ready(page)
    api("ui.pick_manufacturer", "jjp")
    time.sleep(1)
    api("ui.set", "extract", "input", image)
    api("ui.select_tab", "modes")
    time.sleep(6)
    fn = api("modes.jjp_new", "Monster Rush", "blocks")
    fn = fn.get("fn") if isinstance(fn, dict) else fn
    time.sleep(2)
    api("modes.jjp_blocks_save", fn, long_program(S.JJP_PROGRAM))
    time.sleep(2)
    page.goto(url)
    S.ready(page)
    page.wait_for_selector(".bk-pal", timeout=180000)
    time.sleep(2)


def main():
    a = sys.argv[1:]
    prefix = a[a.index("--prefix") + 1] if "--prefix" in a else "after"
    image = a[a.index("--jjp") + 1] if "--jjp" in a else ""
    repo, out = (os.path.abspath(x) for x in a[:2])
    os.makedirs(out, exist_ok=True)
    from playwright.sync_api import sync_playwright
    api, url, _project, _settings = S.serve(repo)
    try:
        with sync_playwright() as p:
            page = p.chromium.launch(channel="msedge").new_page(viewport={"width": S.W, "height": S.H})
            page.on("pageerror", lambda e: print("PAGE ERROR", e, flush=True))
            if not image:
                S.open_blocks(page, api, url, long_program(S.PROGRAM))
                full(page)
                S.shot(page, out, prefix, "blocks-editor")
            else:
                open_jjp(page, api, url, image)
                full(page)
                S.shot(page, out, prefix, "blocks-editor-jjp")
    finally:
        webui_shot.stop_all()


if __name__ == "__main__":
    main()
