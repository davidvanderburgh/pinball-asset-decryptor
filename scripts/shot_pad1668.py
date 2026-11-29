"""PAD-1668 proof shots: what a video mode pays into the pinball game, in the app's player.

    python scripts/shot_pad1668.py <repo> <out dir> [--prefix after|before]

Serves <repo> on a scratch project holding Night Harbour (original placeholder art, scripts/vm_demo_art.py), opens
its player, and replays the engine's own bot playing it to a win (vmrun --bot on the very pack the app serves), so the
player's side panel shows a whole play. Shoots <prefix>_vmodes_pays.png (the player at the play's end, the panel in
view) and, after, <prefix>_vmodes_pays_x3.png (the same replay with a 3x multiplier passed in) and writes
<prefix>_pays.json (the panel's numbers and vmrun's PAYS line for the same buttons).
"""
import base64
import json
import os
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


def bot_recording(repo, pack_b64, pays_words):
    """The bot's play on the app's own pack, as the player's replay takes it, and vmrun's lines for it."""
    sys.path.insert(0, repo)
    from pinball_decryptor.core.video_mode.engine import build
    scratch = tempfile.mkdtemp(prefix="pad1668-bot-")
    exe = build.build_native(scratch)
    pack = os.path.join(scratch, "app.pack")
    with open(pack, "wb") as f:
        f.write(base64.b64decode(pack_b64))
    rec = os.path.join(scratch, "bot.inputs")
    cmd = [exe, pack, "--bot", "--record", rec, "--quiet"]
    if pays_words is not None:
        import struct
        pf = os.path.join(scratch, "app.pays")
        with open(pf, "wb") as f:
            f.write(struct.pack("<%di" % len(pays_words), *pays_words))
        cmd += ["--pays", pf]
    lines = subprocess.run(cmd, capture_output=True, text=True).stdout.strip().splitlines()
    end = dict(kv.split("=", 1) for kv in lines[-1].split()[1:])
    with open(rec, "rb") as f:
        data = f.read()
    return {"seed": 1, "card": -1, "card_id": "", "audio_offset": 0, "steps": len(data), "hash": end["hash"],
            "data": base64.b64encode(data).decode("ascii")}, lines[-2:], exe, pack, cmd


def main():
    repo = os.path.abspath(sys.argv[1])
    out = os.path.abspath(sys.argv[2])
    prefix = _arg("--prefix", "after")
    after = prefix == "after"
    os.makedirs(out, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad1668-")
    project = os.path.join(scratch, "Night Harbour project")
    vm_demo_art.make_mode(os.path.join(project, "modes", "night-harbour"))
    vm_demo_art.make_media(os.path.join(project, "modes", "night-harbour"))
    launcher = os.path.join(scratch, "launch1668.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % repo)
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern", "theme": "dark",
                   "manufacturers": {"stern": {"extract_output": project, "write_assets": project,
                                               "write_output": scratch}}}, f)
    import site
    env = {"PYTHONPATH": site.getusersitepackages()}
    proc, url = webui_shot.start_server(settings, scratch, app_cmd=[sys.executable, launcher], extra_env=env)
    res = {}
    try:
        webui_shot.api(url, "ui.pick_manufacturer", "stern")
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            b = p.chromium.launch(channel="msedge", args=["--autoplay-policy=no-user-gesture-required", "--mute-audio"])
            pg = b.new_page(viewport={"width": 1600, "height": 1000})
            pg.on("pageerror", lambda e: print("PAGEERROR", e, flush=True))
            pg.on("console", lambda m: m.type in ("error", "warning") and print("CONSOLE", m.type, m.text[:300], flush=True))
            pg.goto(url)
            pg.wait_for_function("window.__padReady === true", timeout=90000)
            webui_shot.api(url, "ui.select_tab", "vmodes")
            _wait(url, "vmodes", lambda s: s.get("modes"), "the modes")
            webui_shot.api(url, "vmodes.select", "night-harbour")
            _wait(url, "vmodes", lambda s: s.get("slug") == "night-harbour" and s.get("pictures"), "the pictures")
            time.sleep(1.5)
            pg.click(".vm-page .pagehead button:has-text('Play')")
            try:
                pg.wait_for_function("window.__vmPlayer && window.__vmPlayer.ready", timeout=60000)
            except Exception:
                pg.screenshot(path=os.path.join(out, "%s_debug.png" % prefix))
                raise
            inf = pg.evaluate("({pack: window.__vmPlayer.run.info.pack, pays: window.__vmPlayer.run.info.pays || null})")
            rec, lines, exe, pack, cmd = bot_recording(repo, inf["pack"], (inf.get("pays") or {}).get("words"))
            res["vmrun"] = lines

            def replay(name):
                pg.evaluate("r => window.__vmPlayer.replay(r)", rec)
                pg.wait_for_function("window.__vmPlayer.verdict()", timeout=240000)
                time.sleep(0.8)
                pg.mouse.move(600, 500)
                pg.evaluate("(() => { const g = [...document.querySelectorAll('.vmp-dock .vmp-group')].find(g => /pays/i.test(g.innerText)); if (g) g.scrollIntoView({block: 'nearest'}); })()")
                time.sleep(0.4)
                res[name] = {"verdict": pg.evaluate("window.__vmPlayer.verdict()"),
                             "panel": pg.evaluate("[...document.querySelectorAll('.vmp-dock .vmp-group')].map(g => g.innerText).filter(t => /pays/i.test(t))")}
                pg.screenshot(path=os.path.join(out, "%s_%s.png" % (prefix, name)))
                print("shot", name, json.dumps(res[name])[:300], flush=True)

            replay("vmodes_pays")
            if after:
                pg.click(".vmp-mult button:has-text('3×')")
                time.sleep(0.5)
                replay("vmodes_pays_x3")
                x3 = subprocess.run(cmd + ["--mult", "3"], capture_output=True, text=True).stdout.strip().splitlines()
                res["vmrun_x3"] = x3[-2:]
            b.close()
    finally:
        proc.terminate()
    with open(os.path.join(out, "%s_pays.json" % prefix), "w") as f:
        json.dump(res, f, indent=1)
    print(json.dumps(res, indent=1)[:1500])


if __name__ == "__main__":
    main()
