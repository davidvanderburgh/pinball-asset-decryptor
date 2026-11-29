"""PAD-1674 proof shots: video modes on a JJP game (Wonka 03.03), the JJP Modes page and the Video modes editor.

    python scripts/shot_pad1674.py <repo> <out dir> <scratch data dir> [--prefix after|before]

<scratch data dir> holds what both runs open (made once by this branch, so before and after show the same files):
    jjp_modes/Wonka-v03.03/   9_night_harbour.mode + Night Harbour (the plan's worked example, original placeholder art)
                              10_masher.mode + Masher (one mash phase: its prompt names the cabinet's third button)
    project/modes/masher/     the same Masher, in a Stern project (what main's player shows for it)

Serves <repo> headless (PAD_JJP_MODES_DIR at the scratch folder: David's own jjp_modes is never opened) with the Wonka
ISO as the selected card, and shoots:

  <prefix>_jjp_modes.png      the Modes tab on Wonka, Night Harbour's row open
  <prefix>_jjp_new_mode.png   its New mode window (after: a fourth way, Video mode)
  <prefix>_vmodes_jjp.png     the Video modes tab as the JJP page leaves it (after: on Wonka, its place bar)
  <prefix>_vmodes_play.png    Masher in the app's player, mashing (after: on Wonka, MASH START!; before: main's
                              player on the Stern project, MASH ACTION!)
"""
import json
import os
import shutil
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
ISO = r"D:\Pinball\images\JJP\Wonka-v03.03.iso"
LABEL = "Wonka-v03.03"


def _arg(name, default):
    return sys.argv[sys.argv.index(name) + 1] if name in sys.argv else default


def make_data(data):
    """The scratch folders both runs open, made with this branch's build (PAD_JJP_MODES_DIR)."""
    sys.path.insert(0, os.path.dirname(HERE))
    os.environ["PAD_JJP_MODES_DIR"] = os.path.join(data, "jjp_modes")
    import pad1674_runs
    pad1674_runs.setup(os.path.join(data, "runs"), LABEL)          # Night Harbour in <data>/runs/jjp_modes
    src = os.path.join(data, "runs", "jjp_modes", LABEL)
    dst = os.path.join(data, "jjp_modes", LABEL)
    if not os.path.isdir(dst):
        shutil.copytree(src, dst)
        for n in ("1_example.mode", "2_multiball.mode"):
            p = os.path.join(dst, n)
            if os.path.exists(p):
                os.remove(p)
    os.environ["PAD_JJP_MODES_DIR"] = os.path.join(data, "jjp_modes")       # (setup pointed it at its own folder)
    from pinball_decryptor.plugins.jjp import video_modes as JV
    if not JV.mode_file_of(LABEL, "masher"):
        JV.new_video_mode(LABEL, "Masher", "mash")
    JV.refresh(LABEL)
    proj = os.path.join(data, "project", "modes", "masher")
    if not os.path.isdir(proj):
        shutil.copytree(JV.doc_dir(LABEL, "masher"), proj, ignore=shutil.ignore_patterns("jjp"))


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
    data = os.path.abspath(sys.argv[3])
    prefix = _arg("--prefix", "after")
    os.makedirs(out, exist_ok=True)
    if not os.path.isdir(os.path.join(data, "jjp_modes", LABEL)):
        make_data(data)
    scratch = tempfile.mkdtemp(prefix="pad1674shot-")
    modes = os.path.join(scratch, "jjp_modes")
    shutil.copytree(os.path.join(data, "jjp_modes"), modes)          # each run on its own copy: the app may write
    project = os.path.join(scratch, "Masher project")
    shutil.copytree(os.path.join(data, "project"), project)
    launcher = os.path.join(scratch, "launch1674.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % repo)
    real = os.path.expandvars(r"%APPDATA%\pinball_decryptor\settings.json")
    with open(real, encoding="utf-8") as f:
        codes = json.load(f).get("preview_codes", [])
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "jjp", "preview_codes": codes, "theme": "dark",
                   "manufacturers": {"jjp": {"extract_input": ISO, "extract_output": os.path.join(scratch, "jjp_out")},
                                     "stern": {"extract_output": project, "write_assets": project,
                                               "write_output": scratch}}}, f)
    import site
    tmp = os.path.join(scratch, "tmp")
    os.makedirs(tmp, exist_ok=True)
    env = {"PYTHONPATH": site.getusersitepackages(), "PAD_JJP_MODES_DIR": modes, "TEMP": tmp, "TMP": tmp,
           "PAD_UI_NO_PREREQS": "1", "PAD_HIDDEN": "1", "PAD_AUDIO": "0"}
    proc, url = webui_shot.start_server(settings, scratch, app_cmd=[sys.executable, launcher], extra_env=env)

    def shot(pg, name):
        pg.screenshot(path=os.path.join(out, "%s_%s.png" % (prefix, name)))
        print("shot", name)
    try:
        webui_shot.api(url, "ui.pick_manufacturer", "jjp")
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            b = p.chromium.launch(channel="msedge", args=["--mute-audio"])
            pg = b.new_page(viewport={"width": 1600, "height": 1000})
            pg.goto(url)
            pg.wait_for_function("window.__padReady === true", timeout=90000)
            webui_shot.api(url, "ui.select_tab", "modes")
            _wait(url, "modes", lambda s: ((s.get("jjp") or {}).get("modes")), "the JJP modes")
            webui_shot.api(url, "modes.jjp_open", "9_night_harbour.mode")
            time.sleep(3)
            shot(pg, "jjp_modes")
            pg.click(".jjpm-list-card button:has-text('New mode')")
            time.sleep(1.5)
            shot(pg, "jjp_new_mode")
            pg.keyboard.press("Escape")
            time.sleep(0.8)
            after = prefix == "after"
            if after:
                webui_shot.api(url, "modes.jjp_open_video")
                _wait(url, "vmodes", lambda s: s.get("slug") == "night_harbour" and s.get("pictures"), "Night Harbour")
            else:
                webui_shot.api(url, "ui.select_tab", "vmodes")
            time.sleep(3)
            shot(pg, "vmodes_jjp")
            if after:
                webui_shot.api(url, "vmodes.select", "masher")
            else:
                webui_shot.api(url, "ui.pick_manufacturer", "stern")
                webui_shot.api(url, "ui.select_tab", "vmodes")
                webui_shot.api(url, "vmodes.refresh")
                _wait(url, "vmodes", lambda s: s.get("modes"), "the Stern project's video modes")
                webui_shot.api(url, "vmodes.select", "masher")
            _wait(url, "vmodes", lambda s: s.get("slug") == "masher", "Masher")
            time.sleep(2)
            pg.click(".vm-page .pagehead button:has-text('Play')")
            pg.wait_for_selector(".vmp-stage canvas", timeout=30000)
            pg.wait_for_function("window.__vmPlayer && window.__vmPlayer.ready", timeout=30000)
            time.sleep(2.6)                         # past the phase's title card, into the mashing
            for _ in range(14):
                pg.keyboard.down("Space"); time.sleep(0.05); pg.keyboard.up("Space"); time.sleep(0.07)
            shot(pg, "vmodes_play")
            b.close()
    finally:
        webui_shot.api(url, "ui.quit") if False else None
        proc.terminate()


if __name__ == "__main__":
    main()
