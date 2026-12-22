r"""PAD-2221 proof shots: the Notes page of a mode, on each mode maker.

    python scripts/shot_pad2221.py <app tree> <out_dir> <prefix>

Serves <app tree> on scratch settings (scratch projects and modes folders, nothing real touched) and writes
<prefix>_<screen>.png for: form_mode, blocks_mode, code_mode, video_mode (a Stern Godzilla project) and jjp_mode
(a blocks mode on a Guns N' Roses stand-in card). Where the tree has a Notes page, the shot types notes in through
the page's own save and opens it; where it has none (the before shots), the shot shows the mode's pages as they are.
"""
import json
import os
import site
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402

LAUNCHER = r'''
import sys
sys.path.insert(0, %r)
from pinball_decryptor.webui import host
sys.argv = ["host"] + sys.argv[1:]
sys.exit(host.main())
'''

NOTES = ("Ramp Frenzy\n\nStarts after 3 left ramps. Each ramp in the 30 seconds adds 250,000 to the bonus, and the "
         "right orbit collects it.\n\nTo try: lower the start to 2 ramps on a 3-ball game.\nTo do: a light show for "
         "the collect.")


def _env(scratch):
    return {"PYTHONPATH": site.getusersitepackages(), "PAD_UI_NO_RIG": "1", "PAD_UI_NO_PREREQS": "1",
            "PAD_SPACE_KEEPER": "0", "PAD_DISK_GIVEBACK": "0",
            "PYTHONUSERBASE": os.path.join(os.environ.get("APPDATA", ""), "Python")}


def _serve(tree, scratch, settings_doc, env):
    launcher = os.path.join(scratch, "launch.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % tree)
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump(settings_doc, f)
    return webui_shot.start_server(settings, scratch, extra_env=env, app_cmd=[sys.executable, launcher])


def _browser(url, fn, height=1100, init=""):
    if os.environ.get("PAD_PWLIB"):
        sys.path.insert(0, os.environ["PAD_PWLIB"])
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge")
        page = browser.new_page(viewport={"width": 1500, "height": height})
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.add_init_script("try { localStorage.setItem('pad.log.open', '0');"
                             " localStorage.setItem('pad.colorbar.open', '0');" + init + " } catch (e) {}")
        page.goto(url)
        page.wait_for_function("window.__padReady === true", timeout=60000)
        time.sleep(4)
        page.evaluate("""() => { const b = [...document.querySelectorAll('button')].find(x => x.textContent.trim().startsWith('Hide log'));
            if (b) b.click(); }""")
        got = page.get_by_role("button", name="Got it")
        if got.count():
            got.first.click()
            time.sleep(0.5)
        fn(page)
        browser.close()
        if errors:
            print("PAGE ERRORS:", errors, flush=True)


def _notes_tab(page):
    """Open the Notes tab where there is one: True when it was opened."""
    tab = page.get_by_role("tab", name="Notes", exact=True)
    if tab.count():
        tab.first.click()
        time.sleep(1.5)
        return True
    return False


def _tab_key(page, box):
    """Tab in the notes box, with real key presses: what the box holds and who has the focus after each."""
    keep = box.input_value()

    def said(what):
        print("tab key: %-34s %r focus=%s" % (what, box.input_value(), page.evaluate("document.activeElement.className")),
              flush=True)
    box.fill("one\ntwo\nthree")
    box.click()
    page.keyboard.press("Control+Home")
    page.keyboard.press("Tab")
    said("Tab at the start")
    page.keyboard.press("Control+z")
    said("Ctrl+Z")
    page.keyboard.press("Control+a")
    page.keyboard.press("Tab")
    said("Tab, all selected")
    page.keyboard.press("Tab")
    page.keyboard.press("Shift+Tab")
    said("Tab, Shift+Tab, all selected")
    page.keyboard.press("Control+z")
    page.keyboard.press("Control+z")
    page.keyboard.press("Control+z")
    said("Ctrl+Z three times")
    page.keyboard.press("Escape")
    page.keyboard.press("Tab")
    said("Esc, Tab")
    box.fill(keep)


def stern(tree, out_dir, prefix):
    sys.path.insert(0, tree)
    from pinball_decryptor.plugins.stern import mode_project as MP
    from pinball_decryptor.plugins.stern import block_modes as BM
    real = os.path.expandvars(r"%APPDATA%\pinball_decryptor\settings.json")
    with open(real, encoding="utf-8") as f:
        codes = json.load(f).get("preview_codes", [])
    scratch = tempfile.mkdtemp(prefix="pad2221s-")
    project = os.path.join(scratch, "GZ 1.15 Pro Extract")
    os.makedirs(project)
    card = "godzilla_pro-1_15_0_spike2.Release.8G.sdcard.raw"
    with open(os.path.join(project, ".extract_source.json"), "w", encoding="utf-8") as f:
        json.dump({"input_path": os.path.join(project, card), "input_name": card}, f)
    form_slug = MP.new_mode(project, spec=MP.ModeSpec(name="TARGET RUSH", title=MP.GODZILLA_PRO_1_15.key))
    form_slug = form_slug[0] if isinstance(form_slug, tuple) else form_slug
    blocks_slug, _ = BM.new_blocks_mode(project, "RAMP FRENZY", example="ramps")
    doc = {"disclaimer_accepted": True, "last_manufacturer": "stern", "preview_codes": codes,
           "manufacturers": {"stern": {"extract_output": project, "write_assets": project}}}
    proc, url = _serve(tree, scratch, doc, _env(scratch))
    api = lambda m, *a: webui_shot.api(url, m, *a)                  # noqa: E731
    try:
        api("ui.select_tab", "modes")
        time.sleep(3)
        code_slug = api("modes.new_code_mode", "BONUS RUN")
        code_slug = os.path.basename(os.path.dirname(code_slug)) if code_slug and os.sep in str(code_slug) else code_slug
        print("code mode", code_slug, flush=True)

        def shots(page):
            for screen, slug, kind in (("form_mode", form_slug, "form"), ("blocks_mode", blocks_slug, "code"),
                                       ("code_mode", code_slug, "code")):
                api("modes.select", slug, kind)
                time.sleep(3)
                if screen == "code_mode":
                    page.get_by_role("tab", name="Code", exact=True).click()
                    time.sleep(1.5)
                    _tab_key(page, page.locator("textarea.ce-ta").first)
                if page.get_by_role("tab", name="Notes", exact=True).count():
                    api("modes.notes_save", NOTES.replace("Ramp Frenzy", slug.replace("_", " ").title()))
                    time.sleep(1)
                _notes_tab(page)
                out = os.path.join(out_dir, "%s_%s.png" % (prefix, screen))
                page.screenshot(path=out)
                print("shot", out, flush=True)
            # a video mode of the same project, on the Video modes tab
            api("ui.select_tab", "vmodes")
            time.sleep(3)
            api("vmodes.new_mode", "Kaiju Dash")
            time.sleep(4)
            have = page.locator(".vm-notes").count()
            if have:
                api("vmodes.notes_save", NOTES.replace("Ramp Frenzy", "Kaiju Dash"))
                time.sleep(1.5)
                page.evaluate("() => document.querySelector('.vm-notes').scrollIntoView({block: 'end'})")
            else:
                page.evaluate("() => [...document.querySelectorAll('.vm-page .card')].pop().scrollIntoView({block: 'end'})")
            time.sleep(1.5)
            out = os.path.join(out_dir, "%s_video_mode.png" % prefix)
            page.screenshot(path=out)
            print("shot", out, flush=True)
        _browser(url, shots, init=" localStorage.setItem('pad.modes.page', '\"mode\"');"
                                  " localStorage.setItem('pad.modes.blockspage', '\"blocks\"');"
                                  " localStorage.setItem('pad.modes.codepage', '\"code\"');")
    finally:
        proc.terminate()


def jjp(tree, out_dir, prefix):
    scratch = tempfile.mkdtemp(prefix="pad2221j-")
    modes = os.path.join(scratch, "modes")
    os.makedirs(modes)
    card = os.path.join(scratch, "GunsNRoses-v03.03.iso")
    open(card, "wb").close()
    env = dict(_env(scratch), PAD_JJP_MODES_DIR=modes)
    proc, url = _serve(tree, scratch, {"disclaimer_accepted": True, "last_manufacturer": "jjp"}, env)
    api = lambda m, *a: webui_shot.api(url, m, *a)                  # noqa: E731
    try:
        api("ui.pick_manufacturer", "jjp")
        api("ui.set", "extract", "input", card)
        api("ui.select_tab", "modes")
        time.sleep(4)
        fn = api("modes.jjp_new", "Spin Frenzy", "blocks")
        time.sleep(3)

        def shot(page):
            if page.get_by_role("tab", name="Notes", exact=True).count():
                api("modes.jjp_notes_save", NOTES.replace("Ramp Frenzy", "Spin Frenzy"))
                time.sleep(1)
            _notes_tab(page)
            out = os.path.join(out_dir, "%s_jjp_mode.png" % prefix)
            page.screenshot(path=out)
            print("shot", out, flush=True)
            # the typed path: words typed in the box are kept on disk by themselves, a moment after typing stops
            box = page.locator("textarea.mode-notes-text")
            if box.count():
                box.click()
                page.keyboard.press("Control+End")
                for ch in "\n\nShots\n\tLeft ramp\n\t\t250,000 each\n\tRight orbit\n\t\tcollects the bonus":
                    page.keyboard.press("Tab") if ch in "\t" else page.keyboard.type(ch)
                time.sleep(1.5)
                page.screenshot(path=os.path.join(out_dir, "%s_tab_key.png" % prefix))
                _tab_key(page, box)
                box.click()
                page.keyboard.press("Control+End")
                page.keyboard.type("\nTyped in the box.")
                time.sleep(2)
                import glob
                kept = glob.glob(os.path.join(modes, "**", "*.notes.md"), recursive=True)
                for k in kept:
                    print("kept", os.path.basename(k), repr(open(k, encoding="utf-8").read()[-40:]), flush=True)
                print("status", page.locator(".mode-notes-hd").inner_text().splitlines()[-1], flush=True)
        print("jjp mode", fn, flush=True)
        _browser(url, shot, init=" localStorage.setItem('pad.modes.jjppage', '\"blocks\"');")
    finally:
        proc.terminate()


def main():
    tree, out_dir, prefix = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2]), sys.argv[3]
    os.makedirs(out_dir, exist_ok=True)
    which = sys.argv[4] if len(sys.argv) > 4 else "all"
    if which in ("all", "stern"):
        stern(tree, out_dir, prefix)
    if which in ("all", "jjp"):
        jjp(tree, out_dir, prefix)


if __name__ == "__main__":
    main()
