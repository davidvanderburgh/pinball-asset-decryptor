"""PAD-1715 emulator proof: Godzilla's video modes on David's own card - the start menu's VIDEO MODES folder and the
game's mystery award - a project built and booted by Try it, hidden and muted, on a rig slot of its own.

    python scripts/proof_pad1715_rig.py <out dir> --slot N --project <project> --card <card.raw> [--version 1.16.0]

The project is a copy of David's HEISEI + daveyvandy modes one with make_pad1715_modes.py (David's private godzilla-modes repo) run on it (the four
PAD-1711 video modes, vm_* challenges of their own in the menu folder VIDEO MODES, vm_mystery on the mystery award).
The app is served headless from this tree; Try it builds the card and boots it; then:
  the start menu (both flippers held in attract) gets MODE CHALLENGE; one left press wraps onto it; right presses walk
  its top steps until it shows the folder VIDEO MODES (the 13 modes of the card on the way);
  Action on the folder opens it and no game begins; right presses walk its four video modes; a press past the last
  shuts it (back on VIDEO MODES); Action opens it again, one right press, Start begins TITAN CLASH's challenge game:
  the video mode plays (nothing pressed in it) and the mode ends when it is over;
  then the ball is drained (the one-ball challenge game is over), a normal game started, and the right scoop made
  again and again until the game gives a mystery award: the mystery_award event starts MYSTERY VIDEO, which plays the
  first video mode in turn.
Saved in <out>: rig shots, mode.log, result.json.
"""

import json
import os
import re
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, REPO)
import rig_scratch  # noqa: E402  (PAD-1706: the scratch is removed when the run ends)
import webui_shot  # noqa: E402
from proof_pad1030_rig import LAUNCHER, win_to_wsl  # noqa: E402

SCOOP, SCOOP_MS = 53, 2500                    # Godzilla's Right scoop
MASER = 48                                    # its Maser Target: advances the mystery
ACTION = 34                                   # its Action button (the port's switch 34)
RIG_HELPER = """#!/bin/bash
export PAD_SLOT=%(slot)s PAD_LABEL=PAD-1715 PAD_HOME=/mnt/wsl/paddata/spike2 HOME=/home/david
RIG=%(rig)s
cd "$RIG" || exit 9
. "$RIG/padpath.sh"
ROOT=$PAD_HOME/padslots/%(slot)s/root
[ -f "$ROOT/dump/mode.log" ] || ROOT=/home/pad/padslots/%(slot)s/root
case "$1" in
    shot)    bash glshot.sh "$2" ;;
    coin)    python3 plunge.py coin 4 ;;
    game)    python3 plunge.py game ;;
    plunge)  python3 plunge.py plunge ;;
    drain)   python3 plunge.py drain ;;
    press)   python3 swpoke.py "$2" "$3" ;;
    both)    python3 swpoke.py "$2" "$4" & python3 swpoke.py "$3" "$4"; wait ;;
    list)    cat "$ROOT"/dump/tables/godzilla_le/switch_list.txt 2>/dev/null ;;
    modelog) bash riglock.sh use %(slot)s PAD-1715 menu-folders proof >/dev/null 2>&1   # renew the lease: a long
             cat "$ROOT/dump/mode.log" 2>/dev/null ;;                                  # proof looks idle
    ps)      ps -eo pid,etime,args | grep -E 'qemu|padglhost|watch.sh' | grep "padslots/%(slot)s" | grep -v grep | cut -c1-160 ;;
esac
"""


def say(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


class Rig:
    def __init__(self, slot, out):
        self.slot, self.out = slot, out
        self.win = os.path.join(out, "pad1715_rig.sh")
        with open(self.win, "w", encoding="utf-8", newline="\n") as f:
            f.write(RIG_HELPER % {"slot": slot, "rig": win_to_wsl(os.path.join(REPO, "tools", "spike2_emu"))})
        self.sh = win_to_wsl(self.win)
        self.seen = 0
        self.lines = []

    def __call__(self, *args, timeout=180, tries=4):
        for _ in range(tries):
            try:
                r = subprocess.run(["wsl", "-d", os.environ.get("PAD1715_DISTRO", "PAD-Runtime"), "-u", "root", "--", "bash", self.sh] + [str(a) for a in args],
                                   capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout,
                                   env=dict(os.environ, MSYS_NO_PATHCONV="1"))
            except subprocess.TimeoutExpired:
                r = None
            if r is not None and "Wsl/Service" not in (r.stdout or "") + (r.stderr or "").replace(chr(0), ""):
                return (r.stdout or "") + (r.stderr or "")
            time.sleep(10)
        return "(WSL did not answer)"

    def shot(self, name):
        dst = os.path.join(self.out, name)
        self("shot", win_to_wsl(dst))
        say("shot", name, "ok" if os.path.isfile(dst) else "MISSING")
        return dst if os.path.isfile(dst) else None

    def new_lines(self):
        lines = self("modelog").splitlines()
        if len(lines) < self.seen:                     # the log began again (a reboot)
            self.seen = 0
        new = lines[self.seen:]
        self.seen = len(lines)
        self.lines += new
        return new

    def wait(self, pat, seconds):
        """The first new line matching pat within seconds: (line, match) or (None, None)."""
        t0 = time.time()
        while True:
            back = getattr(self, "backlog", [])
            batch, self.backlog = back + self.new_lines(), []
            for k, ln in enumerate(batch):
                m = re.search(pat, ln)
                if m:
                    self.backlog = batch[k + 1:]           # the lines after it wait for the next wait
                    return ln, m
            if time.time() - t0 >= seconds:
                return None, None
            time.sleep(1.5)


def end_game(rig):
    """Try it may start a game of its own after boot: end it by tilt (three warnings, then a drain, ball by ball -
    drains alone are saved back) until in_game stays 0, so the start menu can be opened in attract."""
    def state():
        st = None
        for x in rig.lines:
            m = re.search(r"in_game (\d)(?: -> (\d))?", x)
            if m:
                st = m.group(2) or m.group(1)
        return st
    for ball in range(16):
        rig.new_lines()
        if state() == "0":
            say("end game: in attract (in_game 0)")
            return True
        for _ in range(3):
            rig("press", 38, 120)
            time.sleep(4.5)
        time.sleep(3)
        rig("drain")
        time.sleep(30)
        say("end game: ball", ball + 1, "tilted")
    return False


def switch_ids(rig):
    text = rig("list")
    def sw(pat):
        for ln in text.splitlines():
            f = ln.split()
            if f and f[0].isdigit() and re.search(pat, " ".join(f[4:]).upper()):
                return int(f[0])
        return None
    return sw(r"^START BUTTON$"), sw(r"^(L|LEFT) FLIPPER BUTTON$"), sw(r"^(R|RIGHT) FLIPPER BUTTON$")


SHOWS = r"challenge menu: MODE CHALLENGE shows (.+?)(, a folder - Action opens it)? \((\d+) of (\d+)( in (.+))?\)$"


def step(rig, sw, ms=150):
    rig("press", sw, ms)
    ln, m = rig.wait(SHOWS, 6)
    return m and {"name": m.group(1), "folder": bool(m.group(2)), "at": int(m.group(3)), "of": int(m.group(4)),
                  "in": m.group(6) or ""}


def menu_proof(rig, out, result):
    start, left, right = switch_ids(rig)
    result["switches"] = {"start": start, "left": left, "right": right}
    say("switches", result["switches"])
    if None in (start, left, right):
        return False
    rig("coin")
    time.sleep(2)
    app = None
    for _ in range(3):
        rig("both", left, right, 2500)
        app, _m = rig.wait(r"challenge menu: MODE CHALLENGE appended.*", 10)
        if app:
            break
    result["appended"] = app and app[-200:]
    say("appended:", result["appended"])
    if not app:
        return False
    rig("press", left, 150)
    ln, m = rig.wait(SHOWS, 8)
    first = m and {"name": m.group(1), "folder": bool(m.group(2)), "at": int(m.group(3)), "of": int(m.group(4))}
    say("on the entry:", first)
    top = [first] if first else []
    cur = first
    for _ in range(40):                                # walk the top steps until the folder shows
        if cur and cur["folder"]:
            break
        cur = step(rig, right)
        if cur:
            top.append(cur)
    result["top_steps"] = top
    if not (cur and cur["folder"]):
        return False
    rig.shot("rig_menu_folder.png")
    rig("press", ACTION, 400)
    opened, _m = rig.wait(r"Action on a folder of MODE CHALLENGE - opened.*", 8)
    ln, m = rig.wait(SHOWS, 6)
    rig.new_lines()
    result["opened"] = opened and opened[-160:]
    result["no_game_on_open"] = not any("in_game 0 -> 1" in x for x in rig.lines)
    inside = [m and {"name": m.group(1), "in": m.group(6) or "", "at": int(m.group(3)), "of": int(m.group(4))}]
    rig.shot("rig_menu_in_folder_1.png")
    for k in range(3):
        inside.append(step(rig, right))
        rig.shot("rig_menu_in_folder_%d.png" % (k + 2))
    result["inside"] = inside
    shut = step(rig, right)                            # past the last: shut, back on the folder
    result["past_the_end"] = shut
    shut_line = [x for x in rig.lines if "its folder" in x or "past" in x][-3:]
    say("inside:", [i and i["name"] for i in inside], "past the end:", shut)
    rig("press", ACTION, 400)
    rig.wait(r"Action on a folder of MODE CHALLENGE - opened.*", 8)
    rig.wait(SHOWS, 6)
    pick = step(rig, right)
    result["pick"] = pick
    say("picking", pick)
    rig.shot("rig_menu_pick.png")
    rig("press", start, 400)
    ln, m = rig.wait(r"challenge \d+ \((.+?)\) picked on the start menu.*", 30)
    result["picked"] = ln and ln[-200:]
    ln, m = rig.wait(r"the challenge plays (gz_\w+)|vm gz_\w+: begins.*", 90)
    result["plays"] = ln and ln[-200:]
    say("picked:", result["picked"], "| plays:", result["plays"])
    time.sleep(8)
    rig.shot("rig_challenge_video.png")
    ln, m = rig.wait(r"the video mode is over", 600)
    result["video_over"] = ln and ln[-200:]
    result["game_started"] = any("in_game 0 -> 1" in x for x in rig.lines)
    say("video over:", result["video_over"])
    result["shut_lines"] = shut_line
    return bool(result["picked"] and result["video_over"])


def mystery_proof(rig, out, result):
    for _ in range(4):                                 # the one-ball challenge game: over
        rig("plunge")
        time.sleep(3)
        rig("drain")
        time.sleep(5)
    time.sleep(30)
    start_at = len(rig.lines)
    for k in range(4):
        rig("coin")
        rig("game")
        ln, _m = rig.wait(r"in_game 0 -> 1", 40)
        if ln:
            break
    result["normal_game"] = bool(ln)
    time.sleep(8)
    rig("plunge")
    time.sleep(5)
    got = None
    for k in range(30):                                # the right scoop again and again until a mystery is given
        for _ in range(3):                             # the Maser target advances the mystery (lights it)
            rig("press", MASER, 150)
            time.sleep(0.6)
        rig("press", SCOOP, SCOOP_MS)
        ln, m = rig.wait(r"MYSTERY VIDEO: a mystery award plays (gz_\w+)", 14)
        if ln:
            got = (k + 1, ln)
            break
    result["scoops_to_mystery"] = got and got[0]
    result["mystery"] = got and got[1][-200:]
    say("mystery:", result["mystery"], "after", result["scoops_to_mystery"], "scoop(s)")
    if got:
        time.sleep(6)
        rig.shot("rig_mystery_video.png")
        ln, _m = rig.wait(r"MYSTERY VIDEO: gz_\w+ is over", 600)
        result["mystery_over"] = ln and ln[-200:]
    result["mystery_lines"] = [x[-220:] for x in rig.lines[start_at:] if re.search(r"(?i)mystery|scoop:", x)][-40:]
    return bool(got)


def main():
    a = sys.argv
    out = os.path.abspath(a[1])
    slot = a[a.index("--slot") + 1] if "--slot" in a else ""
    if slot not in ("1", "2", "3", "4", "5"):
        print("refused: --slot must be a rig slot of 1 to 5 taken for PAD-1715, not %r" % slot)
        return 2
    project = os.path.abspath(a[a.index("--project") + 1])
    card = a[a.index("--card") + 1]
    ver = a[a.index("--version") + 1] if "--version" in a else "1.16.0"
    os.makedirs(out, exist_ok=True)
    result = {"project": project, "card": card}
    rig = Rig(slot, out)
    if "--attach" in a:                               # drive a run already live on the slot (Try it done)
        rc = 1
        try:
            rig.new_lines()
            result["menu_ok"] = menu_proof(rig, out, result)
            result["mystery_ok"] = mystery_proof(rig, out, result)
            rc = 0 if result["menu_ok"] and result["mystery_ok"] else 1
            return rc
        finally:
            with open(os.path.join(out, "mode.log"), "w", encoding="utf-8") as f:
                f.write(rig("modelog"))
            with open(os.path.join(out, "result.json"), "w", encoding="utf-8") as f:
                json.dump(result, f, indent=1, default=str)
            say("DONE rc=%s" % rc)
    from pinball_decryptor.plugins.stern import block_modes as BM, video_mode_build as VMB
    for name in sorted(os.listdir(os.path.join(project, "modes"))):
        if name.startswith("vm_"):
            BM.save(project, name, BM.load(project, name))
    VMB.refresh(project, log=say)
    with open(os.path.join(project, ".extract_source.json"), "w", encoding="utf-8") as f:
        json.dump({"input_path": card, "input_name": os.path.basename(card), "card_version": ver}, f)
    scratch = rig_scratch.make("pad1715rig-")
    real = os.path.expandvars(r"%APPDATA%\pinball_decryptor\settings.json")
    with open(real, encoding="utf-8") as f:
        codes = json.load(f).get("preview_codes", [])
    launcher = os.path.join(scratch, "launch1715.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % REPO)
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern", "preview_codes": codes,
                   "emulate_card": card, "manufacturers": {"stern": {"extract_output": project, "write_assets": project}}}, f)
    cfgdir = os.path.join(scratch, "cfg", "pinball_decryptor")
    os.makedirs(cfgdir, exist_ok=True)
    with open(os.path.join(cfgdir, "audio_ctl.json"), "w", encoding="utf-8") as f:
        json.dump({"gain": 0.0, "muted": True}, f)
    import site
    tmp = os.path.join(scratch, "tmp")
    os.makedirs(tmp, exist_ok=True)
    env = {"PYTHONPATH": site.getusersitepackages(), "TEMP": tmp, "TMP": tmp, "PAD_UI_NO_RIG": "",
           "PAD_UI_NO_PREREQS": "1", "PAD_SLOT": slot, "PAD_TICKET": "", "PAD_LABEL": "PAD-1715",
           "PAD_HIDDEN": "1", "PAD_AUDIO": "0", "PAD_PWLIB": r"C:\tmp\pwlib"}
    proc, url = webui_shot.start_server(settings, scratch, app_cmd=[sys.executable, launcher], extra_env=env)
    say("server", url.split("?")[0], "scratch", scratch)
    rc = 1
    try:
        webui_shot.api(url, "ui.pick_manufacturer", "stern")
        webui_shot.api(url, "ui.select_tab", "modes")
        time.sleep(3)
        say("rig before:", rig("ps").strip() or "(nothing running)")
        webui_shot.api(url, "modes.tryit")
        t0, last, ts = time.time(), None, {}
        while time.time() - t0 < 5400:
            ts = (webui_shot.state(url).get("modes", {}) or {}).get("tryit") or {}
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
        rig.new_lines()
        result["game_ended"] = end_game(rig)
        result["armed"] = [x[-220:] for x in rig.lines if re.search(r"mystery_award|events: \d+ of|challenge %s|in the "
                                                                    r"start menu's folder" % "\\d+ \\(", x)][:30]
        rig.shot("rig_attract.png")
        result["menu_ok"] = menu_proof(rig, out, result)
        result["mystery_ok"] = mystery_proof(rig, out, result)
        rc = 0 if result["menu_ok"] and result["mystery_ok"] else 1
        return rc
    finally:
        rig.new_lines()
        with open(os.path.join(out, "mode.log"), "w", encoding="utf-8") as f:
            f.write(rig("modelog"))
        with open(os.path.join(out, "result.json"), "w", encoding="utf-8") as f:
            json.dump(result, f, indent=1, default=str)
        try:
            webui_shot.api(url, "ui.select_tab", "emulate")
            st = webui_shot.state(url).get("emulate", {})
            if st.get("up") or st.get("running"):
                webui_shot.api(url, "emulate.toggle")
                time.sleep(20)
        except Exception as e:                        # noqa: BLE001
            print("stop:", e, flush=True)
        proc.terminate()
        say("rig after:", rig("ps").strip() or "(nothing running)")
        say("DONE rc=%s" % rc)


if __name__ == "__main__":
    sys.exit(main() or 0)
