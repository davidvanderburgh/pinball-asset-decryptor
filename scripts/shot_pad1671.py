"""PAD-1671: every screen of the video mode editor, shot at any window size, scaling and theme.

    python scripts/shot_pad1671.py <repo> <out dir> [--prefix after|before] [--light] [--w 1600] [--h 1000]
                                   [--scale 1] [--tag ""] [--only stage,keys,...] [--audit]

Serves <repo> (this branch, or an export of main for the before shots) on a scratch project holding the Night
Harbour starter and an empty mode, and shoots <prefix>_<screen><tag>.png for each screen in SCREENS. With --audit it
also writes <prefix>_audit<tag>.json: for each screen, the parts of the editor that overflow the window, that are
clipped by their own box, and the focusable controls with no hover help.
"""
import json
import os
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402

LAUNCHER = r'''
import sys
sys.path.insert(0, %r)
from pinball_decryptor.webui import host, drops
# A browser has no app window, so nothing tells Python where a dropped file lives. For the proof the window's half
# is stood in for: a dropped file's name is looked up in PAD1671_DROP_DIR. The page's drop handling, the call and
# the import are the app's own.
import os
_take = drops.DropBox.take
def _take_from_dir(self, names, wait=2.0):
    d = os.environ.get("PAD1671_DROP_DIR")
    got = [os.path.join(d, str(n)) for n in names or []] if d else []
    return got if got and all(os.path.exists(g) for g in got) else _take(self, names, 0.2)
drops.DropBox.take = _take_from_dir
sys.argv = ["host"] + sys.argv[1:]
sys.exit(host.main())
'''


def _arg(name, default):
    return sys.argv[sys.argv.index(name) + 1] if name in sys.argv else default


def _wait(url, ns, ok, what, seconds=60):
    t0 = time.time()
    while time.time() - t0 < seconds:
        s = webui_shot.state(url).get(ns) or {}
        if ok(s):
            return s
        time.sleep(0.4)
    raise SystemExit("timed out waiting for " + what)


def make_project(repo, scratch):
    sys.path.insert(0, repo)
    from pinball_decryptor.core.video_mode import starters, kinds as K, document as D
    project = os.path.join(scratch, "Night Harbour project")
    starters.copy_into("night-harbour", os.path.join(project, "modes", "night-harbour"), "night-harbour", "Night Harbour")
    doc, _ = K.new_doc("custom", "blank", "Blank")
    doc["phases"][0]["place"] = []
    blank = os.path.join(project, "modes", "blank")
    os.makedirs(blank, exist_ok=True)
    D.save(os.path.join(blank, D.FILE_NAME), doc)
    return project


# the audit run in the page: what leaves the window, what is cut off by its own box, what has no hover help
AUDIT = r"""() => {
  const root = document.querySelector(".vme") || document.querySelector(".vm-page") || document.body;
  const W = window.innerWidth, H = window.innerHeight, out = { off: [], cut: [], notip: [], nohelp: [] };
  const name = (el) => (el.className && el.className.baseVal === undefined ? "." + String(el.className).trim().split(/\s+/).slice(0, 2).join(".") : el.tagName) +
      " '" + (el.innerText || el.getAttribute("aria-label") || "").trim().slice(0, 28) + "'";
  for (const el of root.querySelectorAll("button, input, select, textarea, [tabindex], .chip, .vme-lab, .field > span")) {
    const r = el.getBoundingClientRect();
    if (!r.width || !r.height) continue;
    const sc = el.closest(".vme-dock-scroll, .vme-pal-list, .vme-keys-b, .vtl, .vst-board, .modal-body, .content, .vm-page");
    if (!sc && (r.right > W + 1 || r.bottom > H + 1 || r.left < -1 || r.top < -1)) out.off.push(name(el));
    if (sc) { const s = sc.getBoundingClientRect(); if (r.right > s.right + 1 && r.left < s.right) out.cut.push(name(el)); }
    if (el.matches("button, select") && el.scrollWidth > el.clientWidth + 1 && getComputedStyle(el).overflow !== "visible" && getComputedStyle(el).textOverflow !== "ellipsis") out.cut.push("text " + name(el));
    if (el.matches("button, input, select, textarea") && !el.disabled) {
      let t = el, has = false;
      for (let k = 0; k < 3 && t; k++, t = t.parentElement) if (t.dataset && (t.dataset.tip != null || t.dataset.tipHead != null || t.hasAttribute("data-tip") || t.__tip)) { has = true; break; }
      if (!has && !el.closest(".vme-pal-list, .modal-foot, .menu")) (el.matches("button") ? out.nohelp : out.notip).push(name(el));
    }
  }
  return out;
}"""


def main():
    repo = os.path.abspath(sys.argv[1])
    out = os.path.abspath(sys.argv[2])
    prefix = _arg("--prefix", "after")
    light = "--light" in sys.argv
    w, h, scale = int(_arg("--w", "1600")), int(_arg("--h", "1000")), float(_arg("--scale", "1"))
    tag = _arg("--tag", "")
    only = [x for x in _arg("--only", "").split(",") if x]
    os.makedirs(out, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad1671-")
    project = make_project(repo, scratch)
    launcher = os.path.join(scratch, "launch1671.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % repo)
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern", "theme": "light" if light else "dark",
                   "manufacturers": {"stern": {"extract_output": project, "write_assets": project,
                                               "write_output": scratch}}}, f)
    import site
    proc, url = webui_shot.start_server(settings, scratch, app_cmd=[sys.executable, launcher],
                                        extra_env={"PYTHONPATH": site.getusersitepackages()})
    errors, audit, done = [], {}, []
    try:
        webui_shot.api(url, "ui.pick_manufacturer", "stern")
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            b = p.chromium.launch(channel="msedge", args=["--mute-audio"])
            pg = b.new_page(viewport={"width": w, "height": h}, device_scale_factor=scale)
            pg.on("pageerror", lambda e: (errors.append(str(e)), print("PAGE ERROR:", e)))
            pg.add_init_script("try { localStorage.setItem('vme.tour', '1'); localStorage.setItem('pad.vm.tour', '1'); } catch (e) {}")
            pg.goto(url)
            pg.wait_for_function("window.__padReady === true", timeout=90000)
            webui_shot.api(url, "ui.select_tab", "vmodes")
            _wait(url, "vmodes", lambda s: s.get("modes"), "the modes")
            try:
                pg.click("button:has-text('Hide log')", timeout=3000)
            except Exception:  # noqa: BLE001 - the log is already folded
                pass

            def shot(name):
                if "--audit" in sys.argv:
                    try:
                        audit[name] = pg.evaluate(AUDIT)
                    except Exception as e:  # noqa: BLE001
                        audit[name] = {"error": str(e)[:200]}
                pg.screenshot(path=os.path.join(out, "%s_%s%s.png" % (prefix, name, tag)))
                done.append(name)
                print("shot", name, flush=True)

            def open_editor(slug):
                webui_shot.api(url, "vmodes.select", slug)
                _wait(url, "vmodes", lambda s: s.get("slug") == slug, "the mode " + slug)
                time.sleep(1.0)
                pg.click(".vm-page .pagehead button:has-text('Edit')")
                pg.wait_for_function("window.__vmEditor && window.__vmEditor.ready", timeout=30000)
                time.sleep(0.8)
                for _ in range(2):                      # the first-run tour, when it shows
                    if pg.locator(".vmt-tour").count():
                        pg.keyboard.press("Escape")
                        time.sleep(0.4)

            def close_editor():
                pg.click(".vme-top button:has-text('Done')")
                time.sleep(0.8)

            def esc():
                pg.keyboard.press("Escape")
                time.sleep(0.35)

            def stage_focus():
                pg.evaluate("document.querySelector('.vme-stage').focus()")

            def s_page():
                webui_shot.api(url, "vmodes.select", "night-harbour")
                _wait(url, "vmodes", lambda s: s.get("slug") == "night-harbour", "the mode")
                time.sleep(1.5)
                shot("page")

            def s_new():
                pg.locator("button:has-text('New')").first.click()
                time.sleep(0.8)
                shot("new")
                esc()

            def s_empty():
                open_editor("blank")
                shot("empty")
                close_editor()

            def s_stage():
                open_editor("night-harbour")
                pg.evaluate("window.__vmEditor.phase('chase')")
                time.sleep(0.5)
                pg.evaluate("window.__vmEditor.selectIndex(0)")
                time.sleep(0.6)
                shot("stage")

            def s_menu():
                # a right-click on the picked thing
                x, y = pg.evaluate("(() => { const c = window.__vmEditor.centreOf(0); return window.__vmEditor.toPage(c[0], c[1]); })()")
                pg.mouse.click(x, y, button="right")
                time.sleep(0.5)
                shot("menu_stage")
                esc()
                row = pg.locator(".vme-lay[data-i]").first
                row.click(button="right")
                time.sleep(0.5)
                shot("menu_layers")
                esc()

            def s_phase():
                pg.evaluate("window.__vmEditor.selectIndex([])")
                time.sleep(0.5)
                shot("phase")

            def s_multi():
                pg.evaluate("window.__vmEditor.selectIndex([0, 1])")
                time.sleep(0.5)
                shot("multi")
                pg.evaluate("window.__vmEditor.selectIndex(0)")

            def s_palette():
                stage_focus()
                pg.keyboard.press("Control+k")
                time.sleep(0.5)
                pg.keyboard.type("a")
                time.sleep(0.3)
                shot("palette")
                esc()

            def s_keys():
                stage_focus()
                pg.keyboard.press("?")
                time.sleep(0.5)
                shot("keys")
                esc()

            def s_picker():
                stage_focus()
                pg.keyboard.press("Control+p")
                time.sleep(0.8)
                shot("picker")
                esc()

            def s_story():
                pg.click(".vme-top button:has-text('Storyboard')")
                pg.wait_for_function("window.__vmStory && window.__vmStory.ready", timeout=20000)
                time.sleep(0.6)
                shot("storyboard")
                pg.click(".vme-top button:has-text('Storyboard')")
                time.sleep(0.5)

            def s_timeline():
                pg.evaluate("window.__vmEditor.phase('boss')")
                time.sleep(0.5)
                pg.evaluate("window.__vmEditor.selectIndex(0)")
                pg.evaluate("window.__vmEditor.seek(120)")
                time.sleep(0.6)
                shot("timeline")

            def s_hud():
                ids = pg.evaluate("(window.__vmEditor.doc().hud || []).map((h) => h.id)")
                if ids:
                    pg.evaluate("(id) => window.__vmEditor.selectHud(id)", ids[0])
                    time.sleep(0.5)
                shot("hud")
                pg.evaluate("window.__vmEditor.ed.setHud(-1)")

            def s_style():
                pg.evaluate("window.__vmEditor.selectIndex([])")
                pg.evaluate("window.__vmEditor.showStyle()")
                time.sleep(0.6)
                shot("style")

            def s_history():
                btn = pg.locator(".vme-top .vme-hist-btn")
                if btn.count():
                    btn.first.click()
                    time.sleep(0.6)
                shot("history")
                esc()

            def s_play():
                stage_focus()
                pg.evaluate("window.__vmEditor.phase('chase')")
                time.sleep(0.3)
                pg.keyboard.press("F5")
                pg.wait_for_function("window.__vmPlayer", timeout=30000)
                time.sleep(2.5)
                shot("play")
                esc()
                time.sleep(0.6)

            screens = [("page", s_page), ("new", s_new), ("empty", s_empty), ("stage", s_stage), ("menu", s_menu),
                       ("phase", s_phase), ("multi", s_multi), ("palette", s_palette), ("keys", s_keys),
                       ("picker", s_picker), ("storyboard", s_story), ("timeline", s_timeline), ("hud", s_hud),
                       ("style", s_style), ("history", s_history), ("play", s_play)]
            for name, fn in screens:
                if only and name not in only and name != "stage":
                    continue
                try:
                    fn()
                except Exception as e:  # noqa: BLE001 - one screen failing must not lose the rest
                    print("FAILED", name, str(e)[:400], flush=True)
                    errors.append("%s: %s" % (name, str(e)[:300]))
                    for _ in range(2):
                        try:
                            pg.keyboard.press("Escape")
                        except Exception:  # noqa: BLE001
                            pass
            b.close()
    finally:
        proc.terminate()
    if "--audit" in sys.argv:
        with open(os.path.join(out, "%s_audit%s.json" % (prefix, tag)), "w", encoding="utf-8") as f:
            json.dump(audit, f, indent=1)
    print(json.dumps({"shot": done, "errors": errors}))


if __name__ == "__main__":
    main()
