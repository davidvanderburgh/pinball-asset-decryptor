"""PAD-1670 emulator proof: each starter video mode played to a win inside a real game on Godzilla.

    python scripts/proof_pad1670_rig.py <out dir> --slot N [--card godzilla|xmen] [--only <starter>] [--scratch <dir>]

One scratch project of the card's holds all three starters, copied in as the New mode wizard copies them
(core/video_mode/starters.copy_into). The app is served headless from this tree on rig slot N (never David's own),
hidden and muted; Try it builds the card and boots it, a game is started. Then for each starter: the bot's winning
run on the pack the machine builds (tests/data/video_mode/starters/<starter>_bot.inputs; its native END worked out
here from this project's own build) is put in /dump, the mode is started, the runtime holds at two chosen steps for
the rig's frame to be shot (rig_<starter>_<step>.png), and its END must be the native's: won, the same hash.

Reuses scripts/proof_pad1660_rig.py's rig helper. Saved in <out>: the shots, mode.log, result.json.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, REPO)
import webui_shot  # noqa: E402
import rig_scratch  # noqa: E402  (PAD-1706: the scratch is removed when the run ends)
import proof_pad1660_rig as P  # noqa: E402

STARTERS = ["night-harbour", "star-hopper", "rooftop-showdown"]
DATA = os.path.join(REPO, "tests", "data", "video_mode", "starters")
MAX = 20000
say = P.say


def folder_slug(sid):
    return sid.replace("-", "_")          # the machine's file names take underscores


def vmrun(pack_path, args):
    from pinball_decryptor.core.video_mode import harness as Hs
    exe = Hs.native_runner(os.path.join(tempfile.gettempdir(), "pad1670_vmrun"))
    r = subprocess.run(exe + [pack_path] + args + ["--seed", "1", "--max", str(MAX)], capture_output=True, text=True,
                       check=True)
    lines = r.stdout.splitlines()
    end = [x for x in lines if x.startswith("END")][-1]
    ev = [[int(v) for v in x.split()[1:]] for x in lines if x.startswith("E ")]
    return dict(kv.split("=") for kv in end.split()[1:]), ev


def chosen(ev):
    """Two steps well inside the first two phases' play (after each title card), never in a clip."""
    out, at, clip = [], None, False
    for step, typ, *_ in ev:
        if typ == 1:
            clip = True
        elif typ == 2:
            clip = False
        elif typ == 3:
            at = step
        elif typ in (4, 5) and at is not None and not clip:
            out.append((at + 90 + step) // 2)
            at = None
    return out[:2]


def start_mode(rig, slug, tries=4):
    ln = None
    for _ in range(tries):
        rig.new_lines()
        rig("touch", slug + ".start")
        ln, _m = P.wait_line(rig, r"vm %s: (begins|not started)" % slug, 60)
        if ln and "begins" in ln:
            return ln
        say("start refused:", ln and ln[-90:], "- coin and Start:", rig("coin").strip()[-40:], rig("game").strip()[-90:])
        time.sleep(30)
    return ln


def play_win(rig, slug, inputs, holds, out):
    for f in (".go", ".start", ".stop"):
        rig("rm", slug + f)
    rig.put(inputs, slug + ".inputs")
    tmp = os.path.join(out, "tmp_" + slug)
    os.makedirs(tmp, exist_ok=True)
    with open(os.path.join(tmp, "replay"), "w", newline="\n") as f:
        f.write("seed 1 level 0 offset 0\n")
    with open(os.path.join(tmp, "holds"), "w", newline="\n") as f:
        f.write(" ".join(str(s) for s in holds) + "\n")
    rig.put(os.path.join(tmp, "replay"), slug + ".replay")
    rig.put(os.path.join(tmp, "holds"), slug + ".holds")
    got = {"held": [], "end": None}
    got["begin"] = start_mode(rig, slug)
    say(slug, got["begin"])
    if not got["begin"] or "not started" in got["begin"]:
        return got
    rig("rm", slug + ".replay")
    t0 = time.time()
    while time.time() - t0 < 900:
        ln, m = P.wait_line(rig, r"vm %s: .*(?:held at step (\d+)|END steps=(\d+) hash=(\w+) outcome=(-?\d+) "
                                 r"score=(-?\d+) \((.*)\))" % slug, 300)
        if not ln:
            break
        if m.group(1):
            n = int(m.group(1))
            time.sleep(1.5)
            p = rig.shot("rig_%s_%05d.png" % (slug, n))
            got["held"].append([n, bool(p)])
            say(slug, "held at", n, "shot", bool(p))
            rig("rm", slug + ".go")
            rig("touch", slug + ".go")
        else:
            got["end"] = {"steps": m.group(2), "hash": m.group(3), "outcome": m.group(4), "score": m.group(5),
                          "why": m.group(6)}
            say(slug, "END", got["end"])
            break
    for f in (".inputs", ".holds", ".go"):
        rig("rm", slug + f)
    time.sleep(3)
    rig.shot("rig_%s_after.png" % slug)
    return got


def main():
    out = os.path.abspath(sys.argv[1])
    slot = sys.argv[sys.argv.index("--slot") + 1] if "--slot" in sys.argv else ""
    card_key = sys.argv[sys.argv.index("--card") + 1] if "--card" in sys.argv else "godzilla"
    only = sys.argv[sys.argv.index("--only") + 1] if "--only" in sys.argv else ""
    if slot not in ("1", "2", "3", "4", "5"):
        print("refused: --slot must be a rig slot of 1 to 5 taken for PAD-1670, not %r" % slot)
        return 2
    card, ver, label = P.CARDS[card_key]
    os.makedirs(out, exist_ok=True)
    from pinball_decryptor.core.video_mode import document as D, starters as ST
    from pinball_decryptor.plugins.stern import video_mode_build as VMB
    base = sys.argv[sys.argv.index("--scratch") + 1] if "--scratch" in sys.argv else None   # a drive with room for
    if base:                                                                                # the card's build
        os.makedirs(base, exist_ok=True)
    scratch = rig_scratch.make("pad1670rig-", base)
    project = os.path.join(scratch, "%s Extract" % label)
    os.makedirs(os.path.join(project, "modes"))
    with open(os.path.join(project, ".extract_source.json"), "w", encoding="utf-8") as f:
        json.dump({"input_path": card, "input_name": os.path.basename(card), "card_version": ver}, f)
    want = [only] if only else STARTERS
    result = {"card": label, "starters": {}}
    for sid in want:
        md = os.path.join(project, "modes", folder_slug(sid))
        doc = ST.copy_into(sid, md, sid, "")
        comp, _ = VMB.compile_for_machine(md, doc)
        assert comp.ok, comp.problems
        pp = os.path.join(out, folder_slug(sid) + ".pack")
        with open(pp, "wb") as f:
            f.write(comp.pack)
        inputs = os.path.join(DATA, sid + "_bot.inputs")
        end, ev = vmrun(pp, ["--inputs", inputs])
        with open(os.path.join(DATA, "golden.json"), encoding="utf-8") as f:
            g = json.load(f)[sid]
        result["starters"][sid] = {"native": end, "golden_hash": g["hash"], "holds": chosen(ev)}
        say(sid, "native", end, "golden", g["hash"], "holds", result["starters"][sid]["holds"])
        assert end["outcome"] == "1", (sid, end)
    VMB.refresh(project, log=say)
    rig = P.Rig(slot, out)
    # the rig lock is a lease that lapses 5 minutes after its last use: the card's build and the emulator's first
    # caching of the card take longer than that, so say "I am using it" every minute while this runs
    import threading
    lock_sh = P.win_to_wsl(os.path.join(REPO, "tools", "spike2_emu", "riglock.sh"))
    alive = threading.Event()

    def keep_lease():
        while not alive.wait(60):
            r = subprocess.run(["wsl", "-d", "PAD-Runtime", "-u", "root", "--", "bash", lock_sh, "use", slot, "PAD-1670",
                                "starter video modes on Godzilla"], capture_output=True, text=True,
                               env=dict(os.environ, MSYS_NO_PATHCONV="1"))
            if r.returncode:
                say("lease: " + (r.stdout + r.stderr).strip()[-160:])
    threading.Thread(target=keep_lease, daemon=True).start()
    real = os.path.expandvars(r"%APPDATA%\pinball_decryptor\settings.json")
    with open(real, encoding="utf-8") as f:
        codes = json.load(f).get("preview_codes", [])
    launcher = os.path.join(scratch, "launch1670.py")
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
           "PAD_UI_NO_PREREQS": "1", "PAD_SLOT": slot, "PAD_TICKET": "", "PAD_LABEL": "PAD-1670",
           "PAD_HIDDEN": "1", "PAD_AUDIO": "0", "PAD_PWLIB": r"C:\tmp\pwlib"}
    proc, url = webui_shot.start_server(settings, scratch, app_cmd=[sys.executable, launcher], extra_env=env)
    say("server", url.split("?")[0], "scratch", scratch)
    try:
        webui_shot.api(url, "ui.pick_manufacturer", "stern")
        webui_shot.api(url, "ui.select_tab", "modes")
        time.sleep(3)
        time.sleep(20)                       # the Emulate tab's own start-up check first (it reads as "running")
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
        for sid in want:
            slug = folder_slug(sid)
            st = result["starters"][sid]
            got = play_win(rig, slug, os.path.join(DATA, sid + "_bot.inputs"), st["holds"], out)
            e = got.get("end") or {}
            got["won"] = e.get("outcome") == "1"
            got["same_as_native"] = bool(e) and e.get("hash") == st["native"]["hash"] and e.get("steps") == st["native"]["steps"]
            st["machine"] = got
            say(sid, "won" if got["won"] else "NOT WON", "same as native" if got["same_as_native"] else "DIFFERS")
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
             for s in result["starters"].values())
    say("ALL WON, SAME AS NATIVE" if ok else "NOT ALL PROVEN")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
