"""PAD-2420 emulator proof: the start menu PAD draws and the game's Home Team screens, on Godzilla Premium/LE 1.16.

    python scripts/proof_pad2420_rig.py <out> --slot N --card <stock 1.16 card image>

A project like DoomWalrus666's (a map of its own: STANDARD, CO-OP and TEAM PLAY by style, a PRACTICE MODE folder with
most of the battles; co-op with characters on) through the app's Try it (Write's own code) on rig slot N, hidden and
muted. It then stays up until <out>/stop appears, and is driven by <out>/pad1668_rig.sh (press, both, shot, poke,
modelog). The emulator has no Insider Connected: `home` opens the start menu's code on the Home Team screens.
"""
import json
import os
import site
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import proof_pad2004_rig as Q  # noqa: E402

P, REPO, say = Q.P, Q.REPO, Q.say
# this slot's own game: guestmem.py alone takes the first one on the machine
MEM = """mem() { python3 - "$@" <<'PY'
import os, subprocess, sys
sys.path.insert(0, ".")
import guestmem as G
want = ("PAD_SLOT=" + os.environ["PAD_SLOT"]).encode()
def mine(p):
    try:
        return want in open("/proc/%%s/environ" %% p, "rb").read().split(bytes(1))
    except OSError:
        return False
pids = [int(p) for p in subprocess.run(["pgrep", "-x", "game"], capture_output=True, text=True).stdout.split() if mine(p)]
if len(pids) != 1:
    sys.exit("this slot has no single game: %%s" %% pids)
G.guest_pid = lambda: pids[0]
sys.exit(G.CMDS[sys.argv[1]](sys.argv[2:]))
PY
}
"""
# a slot whose run ended goes to the next session that asks: no verb touches one that is not this ticket's any more
GUARD = """case "$1" in ps|alive) ;; *) bash riglock.sh use "$PAD_SLOT" PAD-2420 home team proof >/dev/null 2>&1 \\
    || { echo "NOT MINE: slot $PAD_SLOT is another session's"; exit 3; } ;; esac
[ "$1" = mine ] && { ps -eo args | grep -q "[p]adslots/$PAD_SLOT/padglhost" && echo mine-up || echo mine-down; exit; }
"""
P.RIG_HELPER = P.RIG_HELPER.replace("PAD-2004", "PAD-2420").replace(
    '    modelog)',
    '    poke) mem "$@" ;;\n    peek) shift; mem read "$@" ;;\n'
    # LE 1.16: no "network down: back to the plain menu", and the menu opens on Home Team
    '    home)    mem poke 0x29a9bc=0xe3a00001 0x42305c=0xe3a00001 0x2a49f0=0xe3a00001 0x2a4a50=0xe3a00001 ;;\n'
    '    modelog)', 1).replace('case "$1" in', MEM + GUARD + 'case "$1" in', 1)
CHARS = [{"name": n, "ability": a} for n, a in (("MOTHRA", ""), ("RODAN", ""), ("ANGUIRUS", ""), ("GIGAN", ""))]


def make(project, card, ver="1.16"):
    """The project: characters on, and a start menu map with battles left out of the owner's folder."""
    from pinball_decryptor.plugins.stern import (block_modes as BM, coop_play as CP, practice_menu as PM,
                                                 service_menu as SM, video_mode_build as VMB)
    os.makedirs(os.path.join(project, "modes"))
    P.PROJ.make(project, "Right scoop", media=False)
    BM.save(project, P.PROJ.BLOCKS, BM.load(project, P.PROJ.BLOCKS))
    VMB.refresh(project, log=say)
    with open(os.path.join(project, ".extract_source.json"), "w", encoding="utf-8") as f:
        json.dump({"input_path": card, "input_name": os.path.basename(card), "card_version": ver}, f)
    CP.save(project, True)
    CP.save_characters(project, {"pick": True, "bonus": True, "list": CHARS})
    SM.save(project, {"on": ["mode_select"], "values": {}})
    tree = PM.load(project)
    modes = [n for _p, n in PM._walk(tree) if n["kind"] == "mode"]
    say("the game's modes:", [n["name"] for n in modes])
    tree = [n for n in tree if n["name"] not in (PM.MODES_HOME, "CHALLENGE")]
    tree.append({"name": "PRACTICE MODE", "kind": "folder", "items": modes[:-2]})
    PM.save(project, tree, [], from_map=True)
    return PM


def main():
    out, slot = os.path.abspath(sys.argv[1]), sys.argv[sys.argv.index("--slot") + 1]
    card = os.path.abspath(sys.argv[sys.argv.index("--card") + 1])
    os.makedirs(out, exist_ok=True)
    sys.path.insert(0, REPO)
    rig = P.Rig(slot, out)
    scratch = P.rig_scratch.make("pad2420rig-")
    project = os.path.join(scratch, "Godzilla LE 1.16 Extract")
    PM = make(project, card)
    with open(os.path.join(out, "layout.json"), "w", encoding="utf-8") as f:
        json.dump(PM.shape(PM.load(project)), f, indent=1)
    say("map:", [(n["name"], [k["name"] for k in n.get("items") or []]) for n in PM.load(project)])
    if "--project-only" in sys.argv:
        say("project", project)
        return 0
    launcher = os.path.join(scratch, "launch.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(P.LAUNCHER % REPO)
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern", "emulate_card": card,
                   "manufacturers": {"stern": {"extract_output": project, "write_assets": project}}}, f)
    cfgdir = os.path.join(scratch, "cfg", "pinball_decryptor")
    os.makedirs(cfgdir, exist_ok=True)
    with open(os.path.join(cfgdir, "audio_ctl.json"), "w", encoding="utf-8") as f:
        json.dump({"gain": 0.0, "muted": True}, f)
    tmp = os.path.join(scratch, "tmp")
    os.makedirs(tmp, exist_ok=True)
    proc, url = P.webui_shot.start_server(settings, scratch, app_cmd=[sys.executable, launcher], extra_env={
        "PYTHONPATH": site.getusersitepackages(), "TEMP": tmp, "TMP": tmp, "PAD_UI_NO_RIG": "",
        "PAD_UI_NO_PREREQS": "1", "PAD_SLOT": slot, "PAD_TICKET": "", "PAD_LABEL": "PAD-2420", "PAD_HIDDEN": "1",
        "PAD_AUDIO": "0"})
    api, state = P.webui_shot.api, P.webui_shot.state
    try:
        api(url, "ui.pick_manufacturer", "stern")
        api(url, "ui.select_tab", "modes")
        time.sleep(3)
        t0, last, ts, asked = time.time(), None, {}, 0.0
        while time.time() - t0 < 1500:
            ts = (state(url).get("modes", {}) or {}).get("tryit") or {}
            now = (ts.get("state"), (ts.get("reason") or "")[:300])
            if now != last:
                say("%4ds tryit %s" % (time.time() - t0, now))
                last = now
            if now[0] in ("live", "ended", "failed"):
                break
            if now[0] in (None, "idle") and time.time() - asked > 15:
                asked = time.time()
                say("tryit asked:", api(url, "modes.tryit"))
            time.sleep(2)
        if ts.get("state") != "live":
            say("RIG FAILED")
            return 1
        P.wait_line(rig, r"armed", 180, [])
        say(rig("home").strip()[-300:] if "--home" in sys.argv else "no Home Team")
        for _ in range(3):
            rig("coin")
        say("RIG READY", rig.sh)
        while not os.path.exists(os.path.join(out, "stop")) and time.time() - t0 < 7200:
            if int(time.time()) % 20 < 2 and "mine-up" not in rig("mine"):
                say("RIG LOST: the game ended, or the slot is another session's")
                break
            time.sleep(2)
        return 0
    finally:
        with open(os.path.join(out, "mode.log"), "w", encoding="utf-8") as f:
            f.write(rig("modelog"))
        try:
            api(url, "ui.select_tab", "emulate")
            st = state(url).get("emulate", {})
            if "mine-up" in rig("mine") and (st.get("up") or st.get("running")):
                api(url, "emulate.toggle")
                time.sleep(15)
        except Exception as e:                            # noqa: BLE001
            print("stop:", e, flush=True)
        proc.terminate()
        say("rig after:", rig("ps").strip() or "(nothing running)")
        say("RIG DONE")


if __name__ == "__main__":
    sys.exit(main())
