"""PAD-1944 emulator proof: Bond LE 1.06's Spectre weapons while a blocking mode of ours runs.

    python scripts/proof_pad1944_rig.py <out_dir> [--keep] [--slot N]

The Bond owner: "I was playing a mini wizard mode (Bond Vs Sumo) and noticed I could qualify a spectre weapon
during this mode. Starting a weapon is locked out, but when you qualify you get the roving inserts cycling all
around the 6 weapons which should be prevented too."

A blocks mode BOND VS SUMO (the game's modes: cannot start, the usual) is built with Try it from this tree on a
pinned rig slot (never David's: no PAD_TICKET), muted and hidden. A game is started, the ball plunged, the mode
started (Start mode now), then the seven Rocket targets (S-P-E-C-T-R-E) hit. The game's memory is sampled twice
a second: the ready flag (FG_SPECTRE_GADGETS_MODE_READY, game flag 62) and player 1's selected gadget (0x81f0e4:
the rove steps it round the six). Then the mode is ended (End mode) and sampled again. --keep ticks "Spectre
Weapons" under the game's features that keep counting: the check is then not refused, as on main.
Writes <out_dir>/samples.json, the mode log and glass shots.
"""
import json
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, REPO)
import webui_shot  # noqa: E402
import rig_scratch  # noqa: E402

LAUNCHER = r'''
import sys
sys.path.insert(0, %r)
if __name__ == "__main__":
    from pinball_decryptor.webui import host
    sys.argv = ["host"] + sys.argv[1:]
    sys.exit(host.main())
'''
CARD = r"D:\Pinball\images\Stern\spike2\james_bond_le-1_06_0.Release.16G.sdcard.raw"
SLOT = sys.argv[sys.argv.index("--slot") + 1] if "--slot" in sys.argv else "4"
RIGSH_WIN = r"C:\tmp\PAD-1944\rig_%s.sh" % SLOT
RIGSH = "/mnt/c/tmp/PAD-1944/rig_%s.sh" % SLOT
MEMPY_WIN = r"C:\tmp\PAD-1944\mem1944.py"
MEMPY = r'''
import os, struct, sys
slot = sys.argv[1]
best = None
def in_slot(p, slot):
    # the slot's game runs in its own mount namespace (root reads "/"): an ancestor's command line names the slot
    mark = "padslots/%s/" % slot
    for _ in range(12):
        try:
            cmd = open("/proc/%s/cmdline" % p, "rb").read().replace(b"\0", b" ").decode("latin-1")
            if mark in os.readlink("/proc/%s/root" % p) + "/" or mark in cmd:
                return True
            p = open("/proc/%s/stat" % p).read().rsplit(")", 1)[1].split()[1]
        except OSError:
            return False
        if p in ("0", "1"):
            return False
    return False
for p in os.listdir("/proc"):
    if not p.isdigit():
        continue
    try:
        if open("/proc/%s/comm" % p).read().strip() != "game":
            continue
        if not in_slot(p, slot):
            continue
        rss = int(open("/proc/%s/statm" % p).read().split()[1])
    except OSError:
        continue
    if best is None or rss > best[0]:
        best = (rss, int(p))
if best is None:
    print("nogame"); sys.exit(0)
m = open("/proc/%d/mem" % best[1], "rb")
base = 0
for line in open("/proc/%d/maps" % best[1]):
    parts = line.split()
    if len(parts) >= 6 and parts[2] == "00000000" and os.path.basename(parts[5]) == "game":
        base = int(parts[0].split("-")[0], 16) - 0x8000
        break
def rd(a):
    m.seek(a + base); return struct.unpack("<I", m.read(4))[0]
bits = rd(0x00829200 + 4)
print("flag62=%d sel=%d ready_byte=%d" % ((rd(bits + 4) >> 30) & 1, rd(0x0081f0e4), rd(0x008268bc) & 0xff))
'''
RIG_HELPER = """#!/bin/bash
export PAD_SLOT=%(slot)s PAD_LABEL=PAD-1944-check PAD_HOME=/mnt/wsl/paddata/spike2
RIG=%(rig)s
cd "$RIG" || exit 9
. "$RIG/padpath.sh"
case "$1" in
    shot)    bash glshot.sh "$2" ;;
    coin)    python3 plunge.py coin 8 ;;
    game)    python3 plunge.py game ;;
    plunge)  python3 plunge.py plunge ;;
    press)   python3 swpoke.py "$2" "${3:-150}" ;;
    mem)     python3 /mnt/c/tmp/PAD-1944/mem1944.py %(slot)s ;;
    modelog) cat "$PAD_HOME/padslots/%(slot)s/root/dump/mode.log" 2>/dev/null ;;
    ps)      ps -eo pid,etime,args | grep -E 'qemu|padglhost|watch.sh' | grep "padslots/%(slot)s" | grep -v grep | cut -c1-160 ;;
esac
"""
TARGETS = [94, 95, 96, 97, 98, 99, 100]          # Rocket target 1-7


def rig(*args, timeout=120):
    r = subprocess.run(["wsl", "-d", "PAD-Runtime", "-u", "root", "--", "bash", RIGSH] + list(args),
                       capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout)
    return (r.stdout or "") + (r.stderr or "")


def win_to_wsl(path):
    p = os.path.abspath(path).replace("\\", "/")
    return "/mnt/%s%s" % (p[0].lower(), p[2:])


def mem():
    out = rig("mem").strip().splitlines()
    line = out[-1] if out else ""
    vals = dict(kv.split("=") for kv in line.split() if "=" in kv)
    return {k: int(v) for k, v in vals.items()} if vals else {"raw": line}


def sample(log, label, secs, out_dir, shots=()):
    t0 = time.time()
    rows = []
    while time.time() - t0 < secs:
        m = mem()
        m["t"] = round(time.time() - t0, 1)
        rows.append(m)
        if any(abs(m["t"] - s) < 0.3 for s in shots):
            rig("shot", win_to_wsl(os.path.join(out_dir, "glass_%s_%02d.png" % (label, int(m["t"])))))
        time.sleep(0.4)
    sels = [r.get("sel") for r in rows]
    changes = sum(1 for a, b in zip(sels, sels[1:]) if a != b)
    log[label] = {"rows": rows, "sel_changes": changes, "flag62": sorted({r.get("flag62") for r in rows}, key=str)}
    print("%-12s flag62 %s  sel %s  changes %d" % (label, log[label]["flag62"], "".join(str(s) for s in sels),
                                                 changes), flush=True)


def main():
    args = [a for i, a in enumerate(sys.argv[1:], 1) if not a.startswith("--") and sys.argv[i - 1] != "--slot"]
    out_dir = os.path.abspath(args[0] if args else os.path.join("C:/tmp/PAD-1944", "proof_" + SLOT))
    keep = "--keep" in sys.argv
    os.makedirs(out_dir, exist_ok=True)
    with open(RIGSH_WIN, "w", encoding="utf-8", newline="\n") as f:
        f.write(RIG_HELPER % {"slot": SLOT, "rig": win_to_wsl(os.path.join(REPO, "tools", "spike2_emu"))})
    with open(MEMPY_WIN, "w", encoding="utf-8", newline="\n") as f:
        f.write(MEMPY)
    from pinball_decryptor.plugins.stern import block_modes as BM
    from pinball_decryptor.plugins.stern import mode_project as MP
    scratch = rig_scratch.make("pad1944rig-")
    project = os.path.join(scratch, "Bond LE 1.06 Extract")
    os.makedirs(project)
    with open(os.path.join(project, ".extract_source.json"), "w", encoding="utf-8") as f:
        json.dump({"input_path": CARD, "input_name": os.path.basename(CARD), "card_version": "1.06"}, f)
    prof = MP.profile_for_card("james_bond_le", "1.06")
    print("game rules:", [n for _i, n in prof.game_rules], flush=True)
    shots = [n for n, _m in prof.shots]
    slug, _ = BM.new_blocks_mode(project, "BOND VS SUMO", shots=shots)
    p = BM.starter("BOND VS SUMO", shots)
    p.update({"name": "BOND VS SUMO", "seconds": 300, "ends_on_drain": False, "screen": False, "music": ""})
    if keep:
        p["keep_rules"] = ["Spectre Weapons"]
    for s in p["scripts"]:                          # started only by Start mode now
        if (s.get("hat") or {}).get("when") == "idle":
            s["do"][0]["cond"]["b"] = {"k": "num", "v": 99}
    BM.save(project, slug, p)
    print("mode", slug, "keep", p.get("keep_rules"), "problems",
          BM.problems(BM.load(project, slug), folder=MP.mode_folder(project, slug)), flush=True)
    real = os.path.expandvars(r"%APPDATA%\pinball_decryptor\settings.json")
    with open(real, encoding="utf-8") as f:
        codes = json.load(f).get("preview_codes", [])
    launcher = os.path.join(scratch, "launch1944.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % REPO)
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern", "preview_codes": codes,
                   "emulate_card": CARD,
                   "manufacturers": {"stern": {"extract_output": project, "write_assets": project}}}, f)
    cfgdir = os.path.join(scratch, "cfg", "pinball_decryptor")
    os.makedirs(cfgdir, exist_ok=True)
    with open(os.path.join(cfgdir, "audio_ctl.json"), "w", encoding="utf-8") as f:
        json.dump({"gain": 0.0, "muted": True}, f)
    import site
    tmp = os.path.join(scratch, "tmp")
    os.makedirs(tmp, exist_ok=True)
    env = {"PYTHONPATH": site.getusersitepackages(), "TEMP": tmp, "TMP": tmp,
           "PAD_UI_NO_RIG": "", "PAD_UI_NO_PREREQS": "1", "PAD_SLOT": SLOT, "PAD_TICKET": "",
           "PAD_LABEL": "PAD-1944-check", "PAD_HIDDEN": "1", "PAD_AUDIO": "0"}
    proc, url = webui_shot.start_server(settings, scratch, app_cmd=[sys.executable, launcher], extra_env=env)
    print("server", url.split("?")[0], "scratch", scratch, flush=True)
    log = {"keep": keep, "slot": SLOT}
    try:
        webui_shot.api(url, "ui.pick_manufacturer", "stern")
        webui_shot.api(url, "ui.select_tab", "modes")
        time.sleep(3)
        webui_shot.api(url, "modes.select", slug, "code")
        time.sleep(2)
        webui_shot.api(url, "modes.tryit")
        t0, last, ts = time.time(), None, {}
        while time.time() - t0 < 3600:
            ts = (webui_shot.state(url).get("modes", {}) or {}).get("tryit") or {}
            now = (ts.get("state"), (ts.get("reason") or "")[:200])
            if now != last:
                print("%5ds tryit %s" % (time.time() - t0, now), flush=True)
                last = now
            if ts.get("state") in ("live", "ended", "failed"):
                break
            time.sleep(10)
        if (ts.get("state") or "") != "live":
            return
        time.sleep(90)
        for attempt in range(4):                    # Bond's plunge.py game often needs a few tries
            print("coin", rig("coin").strip()[-120:], flush=True)
            g = rig("game").strip()
            print("game", g[-200:], flush=True)
            if any(w in g.lower() for w in ("in game", "in-game", "ball is in play")):
                break
            time.sleep(10)
        time.sleep(25)
        rig("plunge")
        time.sleep(15)
        print("before mode:", mem(), flush=True)
        webui_shot.api(url, "modes.start_now")
        time.sleep(4)
        for sw in TARGETS:                          # S-P-E-C-T-R-E
            rig("press", str(sw), "150")
            time.sleep(1.5)
        sample(log, "mode_running", 15, out_dir, shots=(2, 10))
        webui_shot.api(url, "modes.end_now")
        time.sleep(1)
        sample(log, "mode_ended", 15, out_dir, shots=(10,))
        ml = rig("modelog")
        with open(os.path.join(out_dir, "mode.log"), "w", encoding="utf-8") as f:
            f.write(ml)
        for ln in ml.splitlines():
            if "block" in ln or "rule" in ln:
                print("  log:", ln[:220], flush=True)
    finally:
        with open(os.path.join(out_dir, "samples.json"), "w", encoding="utf-8") as f:
            json.dump(log, f, indent=1)
        try:                                        # the emulator off (Emulate's toggle), as PAD-1030's proof
            webui_shot.api(url, "ui.select_tab", "emulate")
            time.sleep(2)
            st = webui_shot.state(url).get("emulate", {}) or {}
            if st.get("up") or st.get("running"):
                webui_shot.api(url, "emulate.toggle")
                time.sleep(20)
        except Exception as e:                     # noqa: BLE001
            print("stop:", e, flush=True)
        webui_shot.stop_all()


if __name__ == "__main__":
    main()
