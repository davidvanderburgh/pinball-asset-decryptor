"""PR #111 (PAD-2417) emulator proof of its second commit, with characters on (STANDARD is then a folder of its
versions), on Godzilla LE 1.17.

    python scripts/proof_pr111_home_rig.py <out> home|version --slot N [--card image.raw]

home: the game's Home Team screen is brought up over its start menu. The emulator has no Insider network, so the game's
network checks in menu-only code are answered yes in the running game's memory; and no team, so the game always opens on
its game mode select, never on the roster with the start menu's cursor on STANDARD (what a machine with a team does): the
overlay's two state words are put back to the roster there. COMPETITION is taken first (the roster must have no line of
PAD's menu over it), then with STANDARD under the roster Action is pressed: the first press must be the game's.
version: STANDARD's enhanced version is begun on PAD's menu: ball 1 must not ask for the version again.
Run it from a tree of main for the before.

Saved in <out>: steps.txt (the overlay's state words and what mode.log said after every press), mode.log, a frame a step.
"""
import json
import os
import re
import site
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import proof_pad2004_rig as Q  # noqa: E402
from proof_pr101_rig import ACTION, CARD, LEFT, RIGHT  # noqa: E402

P, REPO, say = Q.P, Q.REPO, Q.say
# 1.17's "bl network_up" of the start menu's login overlay (address: its own word), each answered yes
NET = {0x3a493c: 0xeb012dc5, 0x2997fc: 0xeb0428b1, 0x3ae970: 0xebffd454, 0x3ae9d0: 0xebffd43c}
OVERLAY = (0x7b6ce4, 0x7b6c94)     # its state (5 Home Team, 6 + game mode select) and sub-state
# guestmem.py takes the machine's first game, whatever its slot: this takes slot N's alone, and writes nothing unless every
# word there is the one expected
MEM = """import os, struct, subprocess, sys
slot, net, overlay = sys.argv[1], %r, %r
pids = [p for p in subprocess.run(["pgrep", "-x", "game"], capture_output=True, text=True).stdout.split()
        if ("PAD_SLOT=" + slot).encode() in open("/proc/%%s/environ" %% p, "rb").read().split(b"\\0")]
if len(pids) != 1:
    sys.exit("no single game in slot %%s: %%s" %% (slot, pids))
base = 0
for ln in open("/proc/%%s/maps" %% pids[0]):
    q = ln.split()
    if len(q) >= 6 and q[2] == "00000000" and os.path.basename(q[5]) == "game":
        base = int(q[0].split("-")[0], 16) - 0x8000
        break
with open("/proc/%%s/mem" %% pids[0], "rb" if sys.argv[2] == "overlay" else "r+b", buffering=0) as f:
    def rd(a):
        f.seek(a + base)
        return struct.unpack("<I", f.read(4))[0]
    if sys.argv[2] == "home":
        if any(rd(a) != w for a, w in net.items()):
            sys.exit("not 1.17's words, nothing written: %%s" %% [hex(rd(a)) for a in net])
        for a in net:
            f.seek(a + base)
            f.write(struct.pack("<I", 0xe3a00001))
        print("home: pid %%s of slot %%s, 4 words written" %% (pids[0], slot))
    elif sys.argv[2] == "roster":
        if tuple(rd(a) for a in overlay) != (6, 4):
            sys.exit("not in the game mode select, nothing written")
        for a, v in zip(overlay, (5, 3)):
            f.seek(a + base)
            f.write(struct.pack("<I", v))
        print("roster: pid %%s of slot %%s, 6/4 -> 5/3" %% (pids[0], slot))
    else:
        print("overlay %%d/%%d" %% tuple(rd(a) for a in overlay))
""" % (NET, OVERLAY)
P.RIG_HELPER = P.RIG_HELPER.replace("PAD-2004", "PAD-2417").replace("PAD-2253", "PAD-2417").replace(
    "    tilt) ",
    "    again)   python3 swpoke.py %d 1100 & python3 swpoke.py %d 1100; wait; sleep ${2:-0.1}; python3 swpoke.py %d 150 ;;\n"
    "    mem)     python3 \"$2\" %%(slot)s $3 ;;\n"
    "    stop)    PAD_SLOT=%%(slot)s PAD_LABEL=PAD-2417 bash killgame.sh 2>&1 | tail -3 ;;\n"
    "    tilt) " % (RIGHT, LEFT, ACTION))
if "--card" in sys.argv:
    CARD = sys.argv[sys.argv.index("--card") + 1]


def main():
    out, part, slot = os.path.abspath(sys.argv[1]), sys.argv[2], sys.argv[sys.argv.index("--slot") + 1]
    os.makedirs(out, exist_ok=True)
    sys.path.insert(0, REPO)
    from pinball_decryptor.plugins.stern import (block_modes as BM, coop_play as CP, practice_menu as PM,
                                                 service_menu as SM, video_mode_build as VMB)
    rig = P.Rig(slot, out)
    mem = os.path.join(out, "slotmem.py")
    with open(mem, "w", encoding="utf-8", newline="\n") as f:
        f.write(MEM)
    mem = P.win_to_wsl(mem)
    say("clear:", rig("stop").strip()[-200:])
    scratch = P.rig_scratch.make("pr111home-")
    project = os.path.join(scratch, "Godzilla LE 1.17 Extract")
    os.makedirs(os.path.join(project, "modes"))
    P.PROJ.make(project, "Right scoop", media=False)
    BM.save(project, P.PROJ.BLOCKS, BM.load(project, P.PROJ.BLOCKS))
    VMB.refresh(project, log=say)
    with open(os.path.join(project, ".extract_source.json"), "w", encoding="utf-8") as f:
        json.dump({"input_path": CARD, "input_name": os.path.basename(CARD), "card_version": "1.17"}, f)
    SM.save(project, {"on": ["mode_select"], "values": {}})
    CP.save(project, True)
    CP.save_characters(project, {"pick": True, "list": [{"name": "ALPHA", "ability": "longer_save"},
                                                        {"name": "BRAVO", "ability": ""}]})   # a version needs a pick
    with open(os.path.join(out, "layout.json"), "w", encoding="utf-8") as f:
        json.dump({"map": [[n["name"], n["kind"], len(n.get("items") or [])] for n in PM.load(project)], "off": [n["name"] for n in PM.load_unused(project)]}, f, indent=1)
    say(open(os.path.join(out, "layout.json"), encoding="utf-8").read())
    launcher = os.path.join(scratch, "launch.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(P.LAUNCHER % REPO)
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern", "emulate_card": CARD,
                   "manufacturers": {"stern": {"extract_output": project, "write_assets": project}}}, f)
    cfgdir = os.path.join(scratch, "cfg", "pinball_decryptor")
    os.makedirs(cfgdir, exist_ok=True)
    with open(os.path.join(cfgdir, "audio_ctl.json"), "w", encoding="utf-8") as f:
        json.dump({"gain": 0.0, "muted": True}, f)
    tmp = os.path.join(scratch, "tmp")
    os.makedirs(tmp, exist_ok=True)
    proc, url = P.webui_shot.start_server(settings, scratch, app_cmd=[sys.executable, launcher], extra_env={
        "PYTHONPATH": site.getusersitepackages(), "TEMP": tmp, "TMP": tmp, "PAD_UI_NO_RIG": "",
        "PAD_UI_NO_PREREQS": "1", "PAD_SLOT": slot, "PAD_TICKET": "", "PAD_LABEL": "PAD-2417", "PAD_HIDDEN": "1",
        "PAD_AUDIO": "0"})
    api, state = P.webui_shot.api, P.webui_shot.state
    steps = open(os.path.join(out, "steps.txt"), "w", encoding="utf-8")

    def note(what, wait=1.0):
        time.sleep(wait)
        steps.write("== %s\n" % what)
        if part == "home":
            steps.write("   %s\n" % rig("mem", mem, "overlay").strip())
        for ln in rig.new_lines():
            steps.write("   %s\n" % ln.strip()[-220:])
        steps.flush()
        rig.shot(what.replace(" ", "_") + ".png")
        say("step:", what)
    def wait(pat, seconds):
        t = time.time()
        while time.time() - t < seconds:                  # the menu closes by itself in seconds: look often
            new = [ln.strip()[-220:] for ln in rig.new_lines()]
            steps.writelines("   %s\n" % ln for ln in new)
            if any(re.search(pat, ln) for ln in new):
                return True
            time.sleep(0.3)
        say("not seen:", pat)
        return False
    def press_until(button, pat, tries=4):
        """A press can be lost on a busy PC: press again only while the log shows no answer to it."""
        for _ in range(tries):
            rig("press", button, 150)
            if wait(pat, 2.5):
                return True
        return False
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
            return 1
        P.wait_line(rig, r"armed", 180, [])
        time.sleep(8)
        for _ in range(3):
            rig("coin")
        if part == "home":
            say(rig("mem", mem, "home"))
        note("00 attract")
        for _ in range(5):
            rig("both", 1600)
            seen = wait(r"MODE CHALLENGE shows STANDARD, a folder", 5)
            at = rig("mem", mem, "overlay").strip() if part == "home" else ""
            say("menu", "open" if seen else "not open", at)
            if seen and (part != "home" or "overlay 6/4" in at):
                break
            time.sleep(12)                                # the plain menu, or none: let it close
        else:
            return 1
        note("01 menu open", 0.2)
        if part == "home":                                # COMPETITION, no folder: taken, the Home Team roster is back
            if not press_until(RIGHT, r"shows COMPETITION"):
                return 1
            note("10 COMPETITION", 0.3)
            rig("press", ACTION, 150)
            note("11 taken - the Home Team screen", 1.5)
            for _ in range(4):                            # its cursor starts on a player or on GAME MODE SELECT (5/3)
                if "overlay 5/3" in rig("mem", mem, "overlay"):
                    break
                rig("press", RIGHT, 150)
                time.sleep(0.6)
            else:
                say("GAME MODE SELECT not reached")
                return 1
            rig("press", ACTION, 150)                     # the game mode select again, and on to STANDARD, a folder
            # it opens at the top, on STANDARD (v2.35.0); before that on the entry taken, COMPETITION
            if not wait(r"shows STANDARD, a folder", 2.5) and not press_until(LEFT, r"shows STANDARD, a folder"):
                return 1
            note("12 STANDARD in the game mode select", 0.3)
            say(rig("mem", mem, "roster").strip())
            note("13 the Home Team screen, STANDARD under it", 0.8)
            for k in (1, 2):
                rig("press", ACTION, 150)
                note("2%d Action press %d on the Home Team screen" % (k, k), 1.5)
            return 0
        rig("press", ACTION, 150)
        if not wait(r"Action on the folder STANDARD", 4):
            return 1
        note("10 STANDARD opened", 0.2)
        for _ in range(2):
            rig("press", RIGHT, 150)
            time.sleep(0.4)
        note("11 on its enhanced version", 0.2)
        rig("press", ACTION, 150)
        note("12 Action on it", 1.5)
        note("40 ball 1", 8)
        note("41 later", 6)
        return 0
    finally:
        with open(os.path.join(out, "mode.log"), "w", encoding="utf-8") as f:
            f.write(rig("modelog"))
        try:
            api(url, "ui.select_tab", "emulate")
            st = state(url).get("emulate", {})
            if st.get("up") or st.get("running"):
                api(url, "emulate.toggle")
                time.sleep(15)
        except Exception as e:                            # noqa: BLE001
            print("stop:", e, flush=True)
        proc.terminate()
        say("stop:", rig("stop").strip()[-200:])           # Try it leaves its game up: this slot's alone
        say("rig after:", rig("ps").strip() or "(nothing running)")


if __name__ == "__main__":
    sys.exit(main())
