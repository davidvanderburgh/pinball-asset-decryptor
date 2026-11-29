"""PAD-1669 proof shots: trying a video mode on the machine from the editor, the match check and the budget meter.

    python scripts/shot_pad1669.py <repo> <out dir> [--prefix after|before] [--match DIR]

Serves <repo> on a scratch project holding the worked example, Night Harbour (original placeholder art,
scripts/vm_demo_art.py), and shoots:

  <prefix>_vmodes_page.png     the mode's page: its head with Play (after: Try on the machine beside it)
  <prefix>_vmodes_player.png   the player, the engine's bot replayed to the boss phase, the budget meters showing
  <prefix>_vmodes_match.png    after: the match check's result in the player (with --match DIR: a finished check's
                               result.json and pairs, as scripts/proof_pad1669_rig.py leaves them, shown by the tab);
                               before: the player at the same step (there was no check)

Needs Playwright (the user site-packages one) and the installed Edge. Never touches the emulator.
"""
import base64
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402
import vm_demo_art  # noqa: E402

LAUNCHER = r'''
import sys
sys.path.insert(0, %r)
from pinball_decryptor.webui import host
sys.argv = ["host"] + sys.argv[1:]
sys.exit(host.main())
'''
SLUG = "night-harbour"
STEP = 3643            # the losing play's boss phase: its weak points glow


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


def loss_recording(repo, md, scratch):
    """Nothing pressed, each clip ended 120 steps in: the bytes (the native engine, built from <repo>)."""
    sys.path.insert(0, os.path.dirname(HERE))      # this script's own tree: main had no match module
    from pinball_decryptor.plugins.stern import video_mode_build as VMB
    from pinball_decryptor.plugins.stern import video_mode_match as V
    from pinball_decryptor.core.video_mode import document as D
    comp, _ = VMB.compile_for_machine(md, D.load(os.path.join(md, "video_mode.json")))
    pack = os.path.join(scratch, "nh.pack")
    with open(pack, "wb") as f:
        f.write(comp.pack)
    rec = os.path.join(scratch, "loss.inputs")
    V.record(pack, rec, bot=False)
    with open(rec, "rb") as f:
        data = f.read()
    cut = os.path.join(scratch, "cut.inputs")
    with open(cut, "wb") as f:
        f.write(data[:STEP])
    out = V.native(pack, ["--inputs", cut, "--quiet", "--max", STEP])
    return data, V.END_RE.search(out).group(2)


def main():
    repo = os.path.abspath(sys.argv[1])
    out = os.path.abspath(sys.argv[2])
    prefix = _arg("--prefix", "after")
    after = prefix == "after"
    os.makedirs(out, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad1669shot-")
    project = os.path.join(scratch, "Godzilla LE 1.16 Extract")
    md = os.path.join(project, "modes", SLUG)
    vm_demo_art.make_mode(md)
    data, cut_hash = loss_recording(repo, md, scratch)
    with open(os.path.join(scratch, "launch.py"), "w", encoding="utf-8") as f:
        f.write(LAUNCHER % repo)
    card = r"D:\Pinball\images\Stern\spike2\godzilla_le-1_16_0_spike2.Release.8G.sdcard.raw"
    with open(os.path.join(project, ".extract_source.json"), "w", encoding="utf-8") as f:
        json.dump({"input_path": card, "input_name": os.path.basename(card), "card_version": "1.16"}, f)
    if after and _arg("--match", ""):
        dst = os.path.join(md, "match")
        shutil.copytree(_arg("--match", ""), dst)
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern", "theme": "dark", "emulate_card": card,
                   "manufacturers": {"stern": {"extract_output": project, "write_assets": project,
                                               "write_output": scratch}}}, f)
    import site
    env = {"PYTHONPATH": site.getusersitepackages(), "PAD_UI_NO_RIG": "1", "PAD_UI_NO_PREREQS": "1"}
    proc, url = webui_shot.start_server(settings, scratch, app_cmd=[sys.executable, os.path.join(scratch, "launch.py")],
                                        extra_env=env)
    shot = lambda pg, name: pg.screenshot(path=os.path.join(out, "%s_%s.png" % (prefix, name)))  # noqa: E731
    try:
        webui_shot.api(url, "ui.pick_manufacturer", "stern")
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            b = p.chromium.launch(channel="msedge", args=["--mute-audio", "--autoplay-policy=no-user-gesture-required"])
            pg = b.new_page(viewport={"width": 1600, "height": 1000})
            pg.on("pageerror", lambda e: print("PAGE ERROR:", e))
            pg.goto(url)
            pg.wait_for_function("window.__padReady === true", timeout=90000)
            webui_shot.api(url, "ui.select_tab", "vmodes")
            _wait(url, "vmodes", lambda s: s.get("modes"), "the modes")
            try:
                pg.click("button:has-text('Hide log')", timeout=3000)
            except Exception:  # noqa: BLE001 - the log is already folded
                pass
            webui_shot.api(url, "vmodes.select", SLUG)
            _wait(url, "vmodes", lambda s: s.get("slug") == SLUG and s.get("pictures"), "the pictures")
            time.sleep(2)
            shot(pg, "vmodes_page")
            pg.click(".vm-page .pagehead button:has-text('Play')")
            pg.wait_for_function("window.__vmPlayer && window.__vmPlayer.ready", timeout=30000)
            time.sleep(2)
            rec = {"data": base64.b64encode(data[:STEP]).decode("ascii"), "seed": 1, "level": 0, "card": -1,
                   "audio_offset": 0, "steps": STEP, "hash": cut_hash}
            pg.evaluate("r => { window.__vmPlayer.run.speed = 8; window.__vmPlayer.replay(r); }", rec)
            pg.wait_for_function("window.__vmPlayer.verdict()", timeout=600000)
            time.sleep(1.5)
            shot(pg, "vmodes_player")
            if "--debug-match" in sys.argv:
                pg.on("console", lambda m: print("CONSOLE", m.type, m.text[:300]))
                pg.click(".vmp-dock button:has-text('Match check')")
                for _ in range(90):
                    st = webui_shot.state(url).get("vmodes") or {}
                    print("STATE", json.dumps({k: (st.get(k) or {}).get("state") for k in ("vm_match", "vm_machine")}),
                          ((st.get("vm_machine") or {}).get("text") or "")[:120], ((st.get("vm_match") or {}).get("text") or "")[:120])
                    time.sleep(2)
                return
            if after and _arg("--match", ""):
                webui_shot.api(url, "vmodes.match_open")
                time.sleep(2)
            shot(pg, "vmodes_match")
            b.close()
    finally:
        proc.terminate()
    print("shots in", out)


if __name__ == "__main__":
    main()
