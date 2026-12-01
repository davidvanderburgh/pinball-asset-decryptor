"""PAD-1711 emulator proof: the four Godzilla showcase video modes, each played to a win inside a real game.

    python scripts/proof_pad1711_rig.py <modes dir> <out dir> --slot N [--only <folder>] [--scratch <dir>]

<modes dir> is what scripts/make_godzilla_video_modes.py wrote. One scratch project of Godzilla LE 1.16 holds the
four. The app is served headless from this tree on rig slot N (taken for PAD-1711; never David's own), hidden and
muted; Try it builds the card and boots it, a game is started. Then for each mode: the bot's winning run on the pack
the machine builds (recorded here, scripts/pad1711_capture.bot_run) is put in /dump, the mode is started, the runtime
holds at two steps in each phase for the rig's frame to be shot (rig_<folder>_<step>.png), and its END must be the
native engine's: won, the same steps and draw list hash.

The way of scripts/proof_pad1670_rig.py (the starters' proof), with its rig helper. Saved in <out>: the shots,
mode.log, result.json.
"""
import json
import os
import subprocess
import sys
import tempfile
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, REPO)
import webui_shot  # noqa: E402
import rig_scratch  # noqa: E402  (PAD-1706: the scratch is removed when the run ends)
import proof_pad1660_rig as P  # noqa: E402
import proof_pad1670_rig as P70  # noqa: E402
import pad1711_capture as CAP  # noqa: E402

WHO = os.environ.get("PAD_PROOF_WHO", "PAD-1711")   # PAD-1745 runs it for its own modes
say = P.say


def holds_of(run):
    """Two steps well inside each phase's play, never in a clip or on a title card."""
    ph, _clips = CAP.spans(run)
    out = []
    for _pid, a, b in ph:
        a2 = a + 100
        if b - a2 > 60:
            out += [a2 + int((b - a2) * 0.4), a2 + int((b - a2) * 0.8)]
    return out


def main():
    modes_dir, out = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2])
    slot = sys.argv[sys.argv.index("--slot") + 1] if "--slot" in sys.argv else ""
    only = sys.argv[sys.argv.index("--only") + 1] if "--only" in sys.argv else ""
    if slot not in ("1", "2", "3", "4", "5"):
        print("refused: --slot must be a rig slot of 1 to 5 taken for %s, not %r" % (WHO, slot))
        return 2
    card, ver, label = P.CARDS["godzilla"]
    os.makedirs(out, exist_ok=True)
    from pinball_decryptor.plugins.stern import video_mode_build as VMB
    base = sys.argv[sys.argv.index("--scratch") + 1] if "--scratch" in sys.argv else None
    if base:
        os.makedirs(base, exist_ok=True)
    scratch = rig_scratch.make("pad1711rig-", base)
    CAP.CARD = card
    project, names = CAP.project_with(modes_dir, scratch, only)
    result = {"card": label, "modes": {}}
    for n in names:
        run = CAP.bot_run(project, n, out, seed=1)      # the machine's replay file says seed 1 (play_win)
        assert run["end"].get("outcome") == "1", (n, run["end"])
        result["modes"][n] = {"native": run["end"], "holds": holds_of(run), "inputs": run["inputs"]}
        say(n, "native", run["end"], "holds", result["modes"][n]["holds"])
    VMB.refresh(project, log=say)
    P.RIG_HELPER = P.RIG_HELPER.replace("PAD-1660", WHO)
    rig = P.Rig(slot, out)
    lock_sh = P.win_to_wsl(os.path.join(REPO, "tools", "spike2_emu", "riglock.sh"))
    alive = threading.Event()

    def keep_lease():                # the lock is a lease that lapses 5 minutes after its last use
        while not alive.wait(60):
            r = subprocess.run(["wsl", "-d", "PAD-Runtime", "-u", "root", "--", "bash", lock_sh, "use", slot, WHO,
                                "Godzilla showcase video modes"], capture_output=True, text=True,
                               env=dict(os.environ, MSYS_NO_PATHCONV="1"))
            if r.returncode:
                say("lease: " + (r.stdout + r.stderr).strip()[-160:])
    threading.Thread(target=keep_lease, daemon=True).start()
    real = os.path.expandvars(r"%APPDATA%\pinball_decryptor\settings.json")
    with open(real, encoding="utf-8") as f:
        codes = json.load(f).get("preview_codes", [])
    launcher = os.path.join(scratch, "launch1711.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(P.LAUNCHER % REPO)
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern", "preview_codes": codes,
                   "emulate_card": card, "manufacturers": {"stern": {"extract_output": project, "write_assets": project}}}, f)
    cfgdir = os.path.join(scratch, "cfg", "pinball_decryptor")      # a rig run is always muted
    os.makedirs(cfgdir, exist_ok=True)
    with open(os.path.join(cfgdir, "audio_ctl.json"), "w", encoding="utf-8") as f:
        json.dump({"gain": 0.0, "muted": True}, f)
    import site
    tmp = os.path.join(scratch, "tmp")
    os.makedirs(tmp, exist_ok=True)
    env = {"PYTHONPATH": site.getusersitepackages(), "TEMP": tmp, "TMP": tmp, "PAD_UI_NO_RIG": "",
           "PAD_UI_NO_PREREQS": "1", "PAD_SLOT": slot, "PAD_TICKET": "", "PAD_LABEL": WHO,
           "PAD_HIDDEN": "1", "PAD_AUDIO": "0"}
    proc, url = webui_shot.start_server(settings, scratch, app_cmd=[sys.executable, launcher], extra_env=env)
    say("server", url.split("?")[0], "scratch", scratch)
    try:
        webui_shot.api(url, "ui.pick_manufacturer", "stern")
        webui_shot.api(url, "ui.select_tab", "modes")
        time.sleep(23)                       # the Emulate tab's own start-up check first (it reads as "running")
        webui_shot.api(url, "modes.tryit")
        t0, last, ts, pressed = time.time(), None, {}, time.time()
        while time.time() - t0 < 3600:
            ts = (webui_shot.state(url).get("modes", {}) or {}).get("tryit") or {}
            if ts.get("state") in (None, "", "idle") and time.time() - pressed > 30 and time.time() - t0 < 600:
                say("tryit still idle: pressed again")
                webui_shot.api(url, "modes.tryit")
                pressed = time.time()
            now = (ts.get("state"), (ts.get("reason") or "")[:300])
            if now != last:
                say("%5ds tryit %s" % (time.time() - t0, now))
                last = now
            if ts.get("state") in ("live", "ended", "failed"):
                break
            time.sleep(10)
        result["tryit"] = {"state": ts.get("state"), "reason": ts.get("reason")}
        if (ts.get("state") or "") != "live":
            return 2
        time.sleep(90)
        say("coin", rig("coin").strip()[-120:])
        say("game", rig("game").strip()[-200:])
        time.sleep(20)
        rig.shot("rig_game_before.png")
        for n in names:
            st = result["modes"][n]
            got = P70.play_win(rig, n, st["inputs"], st["holds"], out)
            e = got.get("end") or {}
            got["won"] = e.get("outcome") == "1"
            got["same_as_native"] = bool(e) and e.get("hash") == st["native"]["hash"] and e.get("steps") == st["native"]["steps"]
            st["machine"] = got
            say(n, "won" if got["won"] else "NOT WON", "same as native" if got["same_as_native"] else "DIFFERS")
            with open(os.path.join(out, "result.json"), "w", encoding="utf-8") as f:
                json.dump(result, f, indent=1)
        with open(os.path.join(out, "mode.log"), "w", encoding="utf-8") as f:
            f.write(rig.log())
    finally:
        try:
            webui_shot.api(url, "ui.select_tab", "emulate")
            st = webui_shot.state(url).get("emulate", {})
            if st.get("up") or st.get("running"):
                webui_shot.api(url, "emulate.toggle")
                time.sleep(20)
        except Exception as e:                        # noqa: BLE001
            print("stop:", e, flush=True)
        proc.terminate()
        alive.set()
        say("rig after:", rig("ps").strip() or "(nothing running)")
        with open(os.path.join(out, "result.json"), "w", encoding="utf-8") as f:
            json.dump(result, f, indent=1)
    ok = all((s.get("machine") or {}).get("won") and (s.get("machine") or {}).get("same_as_native")
             for s in result["modes"].values())
    say("ALL WON, SAME AS NATIVE" if ok else "NOT ALL PROVEN")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
