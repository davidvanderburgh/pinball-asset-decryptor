"""PAD-1706 emulator proof: rig proof runs leave no scratch behind and keep no card cache of their own.

    python scripts/proof_pad1706_rig.py <out dir> --slot N [--runs 3] [--kill 2]

Runs ``once`` (below) ``--runs`` times one after another, as one ticket's proof runs do: each is the app served
from this tree with its TEMP in a private rig_scratch folder (as every proof_pad<N>_rig.py does), a scratch
project of Godzilla LE 1.16 holding the starter video mode night-harbour, and Try it pressed until the game is
live on rig slot N (hidden, muted). Run ``--kill`` is killed outright (TerminateProcess: no finally, no atexit)
once its game is live. Every 5 s it samples the size of every pad*rig-* folder in %TEMP%, the shared card cache,
and C:'s free space. Saved in <out>: samples.json, result.json, run<i>.log.

    python scripts/proof_pad1706_rig.py once <out dir> --slot N          # one run (what the driver starts)
"""
import json
import os
import shutil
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
import rig_scratch  # noqa: E402
import proof_pad1660_rig as P  # noqa: E402

WHO = "PAD-1706"
STARTER = "night-harbour"
say = P.say


def lock(slot, what):
    sh = P.win_to_wsl(os.path.join(REPO, "tools", "spike2_emu", "riglock.sh"))
    return subprocess.run(["wsl", "-d", "PAD-Runtime", "-u", "root", "--", "bash", sh, "use", slot, WHO, what],
                          capture_output=True, text=True, env=dict(os.environ, MSYS_NO_PATHCONV="1"))


def killgame(slot):
    sh = P.win_to_wsl(os.path.join(REPO, "tools", "spike2_emu", "killgame.sh"))
    subprocess.run(["wsl", "-d", "PAD-Runtime", "-u", "root", "--", "env", "PAD_SLOT=" + slot, "PAD_LABEL=" + WHO,
                    "bash", sh], capture_output=True, text=True, env=dict(os.environ, MSYS_NO_PATHCONV="1"),
                   timeout=120)


def once(out, slot):
    from pinball_decryptor.core.video_mode import starters as ST
    from pinball_decryptor.plugins.stern import video_mode_build as VMB
    card, ver, label = P.CARDS["godzilla"]
    os.makedirs(out, exist_ok=True)
    scratch = rig_scratch.make("pad1706rig-", log=say)
    say("scratch", scratch)
    project = os.path.join(scratch, "%s Extract" % label)
    os.makedirs(os.path.join(project, "modes"))
    with open(os.path.join(project, ".extract_source.json"), "w", encoding="utf-8") as f:
        json.dump({"input_path": card, "input_name": os.path.basename(card), "card_version": ver}, f)
    ST.copy_into(STARTER, os.path.join(project, "modes", STARTER.replace("-", "_")), STARTER, "")
    VMB.refresh(project, log=say)
    alive = threading.Event()

    def keep_lease():
        while not alive.wait(60):
            lock(slot, "scratch clean-up proof: Try it")
    threading.Thread(target=keep_lease, daemon=True).start()
    real = os.path.expandvars(r"%APPDATA%\pinball_decryptor\settings.json")
    with open(real, encoding="utf-8") as f:
        codes = json.load(f).get("preview_codes", [])
    launcher = os.path.join(scratch, "launch1706.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(P.LAUNCHER % REPO)
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern", "preview_codes": codes,
                   "emulate_card": card, "manufacturers": {"stern": {"extract_output": project,
                                                                     "write_assets": project}}}, f)
    cfgdir = os.path.join(scratch, "cfg", "pinball_decryptor")      # a rig run is always muted
    os.makedirs(cfgdir, exist_ok=True)
    with open(os.path.join(cfgdir, "audio_ctl.json"), "w", encoding="utf-8") as f:
        json.dump({"gain": 0.0, "muted": True}, f)
    import site
    tmp = os.path.join(scratch, "tmp")
    os.makedirs(tmp, exist_ok=True)
    env = {"PYTHONPATH": site.getusersitepackages(), "TEMP": tmp, "TMP": tmp, "PAD_UI_NO_RIG": "",
           "PAD_UI_NO_PREREQS": "1", "PAD_SLOT": slot, "PAD_TICKET": "", "PAD_LABEL": WHO,
           "PAD_HIDDEN": "1", "PAD_AUDIO": "0", "PAD_PWLIB": r"C:\tmp\pwlib"}
    proc, url = webui_shot.start_server(settings, scratch, app_cmd=[sys.executable, launcher], extra_env=env)
    say("server", url.split("?")[0])
    state = ""
    try:
        webui_shot.api(url, "ui.pick_manufacturer", "stern")
        webui_shot.api(url, "ui.select_tab", "modes")
        time.sleep(23)
        webui_shot.api(url, "modes.tryit")
        t0, last, pressed = time.time(), None, time.time()
        while time.time() - t0 < 1800:
            ts = (webui_shot.state(url).get("modes", {}) or {}).get("tryit") or {}
            if ts.get("state") in (None, "", "idle") and time.time() - pressed > 30 and time.time() - t0 < 600:
                webui_shot.api(url, "modes.tryit")
                pressed = time.time()
            now = (ts.get("state"), (ts.get("reason") or "")[:200])
            if now != last:
                say("%5ds tryit %s" % (time.time() - t0, now))
                last = now
            state = ts.get("state") or ""
            if state in ("live", "ended", "failed"):
                break
            time.sleep(5)
        if state == "live":
            say("LIVE")
            time.sleep(30)
        webui_shot.api(url, "ui.select_tab", "emulate")
        st = webui_shot.state(url).get("emulate", {})
        if st.get("up") or st.get("running"):
            webui_shot.api(url, "emulate.toggle")
            time.sleep(20)
    finally:
        alive.set()
        proc.terminate()
    say("END", state)
    return 0 if state == "live" else 1


# ---- the driver --------------------------------------------------------------------------------------------------
def _du(path):
    total = 0
    for root, _d, files in os.walk(path):
        for n in files:
            try:
                total += os.lstat(os.path.join(root, n)).st_size
            except OSError:
                pass
    return total


def sample(temp):
    rigs = {n: _du(os.path.join(temp, n)) for n in os.listdir(temp)
            if n.startswith("pad") and "rig-" in n and os.path.isdir(os.path.join(temp, n))}
    cache = os.path.join(temp, "spike2_card_cache")
    return {"t": time.time(), "rig_dirs": rigs, "rig_bytes": sum(rigs.values()),
            "card_cache_bytes": _du(cache) if os.path.isdir(cache) else 0,
            "card_cache_entries": sorted(os.listdir(cache)) if os.path.isdir(cache) else [],
            "c_free": shutil.disk_usage(temp).free}


def drive(out, slot, runs, kill):
    temp = tempfile.gettempdir()
    os.makedirs(out, exist_ok=True)
    samples, result = [], {"runs": []}
    gone = rig_scratch.sweep(temp, log=say)
    result["swept_before"] = gone
    result["before"] = sample(temp)
    say("before: rig dirs %s, card cache %.2f GB, C: free %.1f GB" % (
        list(result["before"]["rig_dirs"]), result["before"]["card_cache_bytes"] / 1e9,
        result["before"]["c_free"] / 1e9))
    for i in range(1, runs + 1):
        log = os.path.join(out, "run%d.log" % i)
        with open(log, "w", encoding="utf-8") as lf:
            p = subprocess.Popen([sys.executable, os.path.abspath(__file__), "once", out, "--slot", slot],
                                 stdout=lf, stderr=subprocess.STDOUT, cwd=REPO)
        killed, t0 = False, time.time()
        while p.poll() is None:
            s = sample(temp)
            s["run"] = i
            samples.append(s)
            with open(log, encoding="utf-8", errors="replace") as f:
                txt = f.read()
            if i == kill and "LIVE" in txt and not killed:
                say("run %d is live: killing it outright (pid %d)" % (i, p.pid))
                p.kill()
                killed = True
            time.sleep(5)
        p.wait()
        if killed:
            killgame(slot)          # the game it left on the rig; its scratch stays for the next run's sweep
        s = sample(temp)
        s["run"] = i
        samples.append(s)
        with open(log, encoding="utf-8", errors="replace") as f:
            txt = f.read()
        r = {"run": i, "rc": p.returncode, "killed": killed, "live": "LIVE" in txt, "secs": round(time.time() - t0),
             "rig_dirs_after": s["rig_dirs"], "swept": [ln for ln in txt.splitlines() if "rig_scratch: removed" in ln]}
        result["runs"].append(r)
        say("run %d: rc %s, live %s, killed %s, %ds; pad*rig-* after: %s" % (
            i, p.returncode, r["live"], killed, r["secs"], {k: round(v / 1e9, 2) for k, v in s["rig_dirs"].items()}))
        subprocess.run([sys.executable, r"C:\Users\david\Documents\development\pad-triage\padtriage_cli.py",
                        "progress", "PAD-1706", "run %d of %d: %s%s, pad*rig-* left: %d" % (
                            i, runs, "live" if r["live"] else "NOT live", " then killed" if killed else "",
                            len(s["rig_dirs"])), "--step", "proof runs", "--count", "%d/%d" % (i, runs)],
                       capture_output=True)
    result["after"] = sample(temp)
    peak = max(samples, key=lambda s: s["rig_bytes"] + s["card_cache_bytes"])
    b, a = result["before"], result["after"]
    result["peak_private_gb"] = round(max(s["rig_bytes"] for s in samples) / 1e9, 3)
    result["peak_growth_gb"] = round((peak["rig_bytes"] + peak["card_cache_bytes"]
                                      - b["rig_bytes"] - b["card_cache_bytes"]) / 1e9, 3)
    result["end_growth_gb"] = round((a["rig_bytes"] + a["card_cache_bytes"]
                                     - b["rig_bytes"] - b["card_cache_bytes"]) / 1e9, 3)
    result["card_cache_growth_gb"] = round((a["card_cache_bytes"] - b["card_cache_bytes"]) / 1e9, 3)
    with open(os.path.join(out, "samples.json"), "w", encoding="utf-8") as f:
        json.dump(samples, f)
    with open(os.path.join(out, "result.json"), "w", encoding="utf-8") as f:
        json.dump(result, f, indent=1)
    say("after: rig dirs %s; peak private %.2f GB, peak growth %.2f GB, end growth %.2f GB, card cache +%.2f GB" % (
        list(a["rig_dirs"]), result["peak_private_gb"], result["peak_growth_gb"], result["end_growth_gb"],
        result["card_cache_growth_gb"]))
    # what may grow: the ONE shared card cache, by at most this card's one entry (the first run that ever boots it)
    entries = lambda s: s.get("card_cache_entries", [])          # noqa: E731
    result["card_cache_new_entries"] = sorted(set(entries(a)) - set(entries(b)))
    ok = (not a["rig_dirs"] and a["rig_bytes"] == 0 and all(r["live"] for r in result["runs"])
          and len(result["card_cache_new_entries"]) <= 1)
    say("PROVEN" if ok else "NOT PROVEN")
    return 0 if ok else 1


def main():
    args = sys.argv[1:]
    mode = "drive"
    if args and args[0] == "once":
        mode, args = "once", args[1:]
    out = os.path.abspath(args[0])
    slot = args[args.index("--slot") + 1] if "--slot" in args else ""
    if slot not in ("1", "2", "3", "4", "5"):
        print("refused: --slot must be a rig slot of 1 to 5 taken for %s, not %r" % (WHO, slot))
        return 2
    if mode == "once":
        return once(out, slot)
    runs = int(args[args.index("--runs") + 1]) if "--runs" in args else 3
    kill = int(args[args.index("--kill") + 1]) if "--kill" in args else 2
    return drive(out, slot, runs, kill)


if __name__ == "__main__":
    sys.exit(main())
