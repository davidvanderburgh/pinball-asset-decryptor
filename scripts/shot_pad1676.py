"""PAD-1676 proof shots: the dots preview in the app's player and the dots band in the editor.

    python scripts/shot_pad1676.py <repo> <out dir> [--prefix after|before]

Serves <repo> (main's export for before, the ticket's worktree for after) on a scratch project holding the worked
example, Night Harbour, with its original placeholder art (scripts/vm_demo_art.py). Shoots:

  <prefix>_vmodes_play.png   the player in the chase, paused 3 s in. After: the Dots view on, the 128 x 32 panel under
                             the stage drawn by the machines' own renderer, the band outlined on the stage
  <prefix>_vmodes_edit.png   the editor on the boss phase with the dot-matrix machine picked and Glass on. After: the
                             phase's own band (200) shown, and the Dots band fields in the phase and stage groups
After also writes after_dots.json: the dots the page drew (a hash) and the band it used.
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
from pinball_decryptor.webui import host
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
        time.sleep(0.5)
    raise SystemExit("timed out waiting for " + what)


def main():
    repo = os.path.abspath(sys.argv[1])
    out = os.path.abspath(sys.argv[2])
    prefix = _arg("--prefix", "after")
    after = prefix == "after"
    os.makedirs(out, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad1676-")
    project = os.path.join(scratch, "Night Harbour project")
    md = os.path.join(project, "modes", "night-harbour")
    sys.path.insert(0, os.path.join(repo, "scripts"))          # the served repo's own example (main's has no bands)
    import vm_demo_art
    vm_demo_art.make_mode(md)
    vm_demo_art.make_media(md)
    launcher = os.path.join(scratch, "launch1676.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % repo)
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern", "theme": "dark",
                   "manufacturers": {"stern": {"extract_output": project, "write_assets": project,
                                               "write_output": scratch}}}, f)
    import site
    proc, url = webui_shot.start_server(settings, scratch, app_cmd=[sys.executable, launcher],
                                        extra_env={"PYTHONPATH": site.getusersitepackages()})
    shot = lambda pg, name: pg.screenshot(path=os.path.join(out, "%s_%s.png" % (prefix, name)))  # noqa: E731
    try:
        webui_shot.api(url, "ui.pick_manufacturer", "stern")
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            b = p.chromium.launch(channel="msedge", args=["--mute-audio"])
            pg = b.new_page(viewport={"width": 1600, "height": 1000})
            pg.goto(url)
            pg.wait_for_function("window.__padReady === true", timeout=90000)
            webui_shot.api(url, "ui.select_tab", "vmodes")
            _wait(url, "vmodes", lambda s: s.get("modes"), "the modes")
            webui_shot.api(url, "vmodes.select", "night-harbour")
            _wait(url, "vmodes", lambda s: s.get("slug") == "night-harbour", "the mode"); time.sleep(3)
            webui_shot.api(url, "vmodes.set_machine", "dots")
            time.sleep(1)
            pg.click(".vm-page .pagehead button:has-text('Edit')", timeout=15000)
            pg.wait_for_function("window.__vmEditor && window.__vmEditor.ready", timeout=60000)
            # the player, in the chase, paused 3 s in
            pg.click(".vme-top button:has-text('Play')")
            pg.wait_for_function("window.__vmPlayer && window.__vmPlayer.ready", timeout=60000)
            pg.evaluate("window.__vmPlayer.startAt('c_chase')")
            if after:
                pg.click(".vmp-bar button:has-text('Dots')")
                pg.wait_for_function("window.__vmPlayer.run.dots && window.__vmPlayer.run.dotsDrawn", timeout=60000)
            pg.keyboard.down("Space")
            time.sleep(3.0)
            pg.keyboard.up("Space")
            pg.keyboard.press("p")
            time.sleep(0.8)
            shot(pg, "vmodes_play")
            if after:
                res = pg.evaluate("""() => { const r = window.__vmPlayer.run, px = r.dotsDrawn; let h = 2166136261;
                    for (const v of px) { h ^= v; h = Math.imul(h, 16777619) >>> 0; }
                    return { step: r.e.stepNo(), band: r.e.dotsBand(), fnv: h.toString(16), lit: px.filter((v) => v).length }; }""")
                with open(os.path.join(out, "after_dots.json"), "w") as f:
                    json.dump(res, f, indent=1)
                print(json.dumps(res))
            # the editor: the dot-matrix machine, Glass on, the boss phase
            pg.click(".vmp-top button:has-text('Back to editing')")
            time.sleep(1.5)
            pg.wait_for_function("window.__vmEditor && window.__vmEditor.ready", timeout=60000)
            pg.evaluate("window.__vmEditor.phase('boss')")
            glass = pg.locator("button.vme-opt:has-text('Glass')")
            if glass.count() and "on" not in (glass.first.get_attribute("class") or ""):
                glass.first.click()
            time.sleep(2)
            shot(pg, "vmodes_edit")
            b.close()
    finally:
        proc.terminate()


if __name__ == "__main__":
    main()
