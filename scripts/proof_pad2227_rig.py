r"""PAD-2227 emulator proof: a Spike 2 Emulate start in PAD-Runtime with no 32-bit ARM handler
in the WSL VM's binfmt table (the state a WSL restart leaves), Ubuntu not asked for anything.

    python scripts/proof_pad2227_rig.py <out dir> <app tree> <card> --slot N [--clear] [--fail-hop]
        [--shot NAME]

The app is served from <app tree> (hidden, muted) on rig slot N with PAD_UI_NO_PREREQS=1, <card>
picked and Start pressed. --clear first empties the table of every 32-bit ARM entry (as root in
PAD-Runtime). --fail-hop makes the rig's root step fail (PAD_ROOT_HOP=false through WSLENV), for
the failed-start error path. When the game comes up: coins + Start + Action (plunge.py game,
swpoke 34) and the slot's game state. --shot NAME saves the Emulate tab as NAME.png in <out>.
Kept in <out>: session.log, result.json.
"""
import json
import os
import re
import site
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402
import rig_scratch  # noqa: E402

LAUNCHER = r'''
import sys
sys.path.insert(0, %r)
from pinball_decryptor.webui import host
sys.argv = ["host"] + sys.argv[1:]
sys.exit(host.main())
'''


def say(*a):
    print(*a, flush=True)


def wsl_root(script_text, slot=None):
    env = ("export PAD_SLOT=%s HOME=/home/pad PAD_SW_FILE=/mnt/wsl/paddata/spike2/padslots/%s/root/dump/padsw; " % (slot, slot)) if slot else ""
    r = subprocess.run(["wsl.exe", "-d", "PAD-Runtime", "-u", "root", "--", "bash", "-c",
                        env + script_text], capture_output=True, timeout=300)
    return (r.stdout + r.stderr).decode("utf-8", "replace").replace("\0", "")


def main():
    a = sys.argv[1:]
    out, tree, card = (os.path.abspath(a[0]), os.path.abspath(a[1]), os.path.abspath(a[2]))
    slot = a[a.index("--slot") + 1]
    shot = a[a.index("--shot") + 1] if "--shot" in a else ""
    os.makedirs(out, exist_ok=True)
    result = {"tree": tree, "card": card, "slot": slot}
    if "--clear" in a:
        result["clear"] = wsl_root("bash /mnt/c/tmp/pad2227_clear.sh").strip()
        say("clear:", result["clear"])
    scratch = rig_scratch.make("pad2227rig-")
    launcher = os.path.join(scratch, "launch2227.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % tree)
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern", "emulate_card": card,
                   "manufacturers": {"stern": {"extract_input": card}}}, f)
    cfgdir = os.path.join(scratch, "cfg", "pinball_decryptor")
    os.makedirs(cfgdir, exist_ok=True)
    with open(os.path.join(cfgdir, "audio_ctl.json"), "w", encoding="utf-8") as f:
        json.dump({"gain": 0.0, "muted": True}, f)
    tmp = os.path.join(scratch, "tmp")
    os.makedirs(tmp, exist_ok=True)
    env = {"PYTHONPATH": site.getusersitepackages(), "TEMP": tmp, "TMP": tmp, "PAD_UI_NO_RIG": "",
           "PAD_UI_NO_PREREQS": "1", "PAD_SLOT": slot, "PAD_TICKET": "", "PAD_LABEL": "PAD-2227",
           "PAD_HIDDEN": "1", "PAD_AUDIO": "0", "PAD_SPACE_KEEPER": "0", "PAD_DISK_GIVEBACK": "0"}
    if "--fail-hop" in a:
        env["PAD_ROOT_HOP"] = "false"
        env["WSLENV"] = (os.environ.get("WSLENV", "") + ":PAD_ROOT_HOP/u").lstrip(":")
    proc, url = webui_shot.start_server(settings, scratch, app_cmd=[sys.executable, launcher],
                                        extra_env=env)
    slog = os.path.join(cfgdir, "logs", "session.log")

    def log_text():
        try:
            with open(slog, encoding="utf-8", errors="replace") as f:
                return f.read()
        except OSError:
            return ""

    def emu():
        return webui_shot.state(url).get("emulate", {}) or {}

    from playwright.sync_api import sync_playwright
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1400, "height": 1000})
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            webui_shot.api(url, "ui.pick_manufacturer", "stern")
            webui_shot.api(url, "ui.select_tab", "emulate")
            webui_shot.api(url, "ui.set", "emulate", "card", card)
            time.sleep(8)
            webui_shot.api(url, "emulate.toggle")
            say("started")
            t0 = time.time()
            outcome = "timeout"
            while time.time() - t0 < 900:
                st = emu()
                text = log_text()
                if st.get("up"):
                    outcome = "up"
                    break
                if "Exec format error" in text and not _launched(st, text):
                    pass
                if re.search(r"\[emulate\] The emulator (did not start|stopped before)", text):
                    outcome = "refused"
                    break
                if outcome == "timeout" and time.time() - t0 > 60 and \
                        not st.get("busy") and "[guest]" in text and \
                        "Exec format error" in text:
                    # the old code: watch.sh gone, the tab back to Start, no reason given
                    time.sleep(20)
                    if not emu().get("up"):
                        outcome = "silent"
                        break
                time.sleep(3)
            result["outcome"] = outcome
            result["secs_to_outcome"] = int(time.time() - t0)
            st = emu()
            result["state_up"] = st.get("up")
            result["state_error"] = st.get("error", "(no error key)")
            result["hint"] = st.get("hint")
            say("outcome:", outcome, "after", result["secs_to_outcome"], "s")
            if outcome == "up":
                time.sleep(120)         # attract scene and first clip (rig-start-waits-for-attract-clip)
                rig = "/mnt/c" + tree[2:].replace("\\", "/") + "/tools/spike2_emu"
                result["plunge_game"] = wsl_root("python3 %s/plunge.py game 2>&1 | tail -12" % rig,
                                                 slot).strip()
                say(result["plunge_game"])
                time.sleep(8)
                result["action"] = wsl_root(
                    "for i in 1 2 3; do python3 %s/swpoke.py 34 150; sleep 3; done 2>&1 | tail -4; "
                    "python3 %s/plunge.py plunge 2>&1 | tail -3" % (rig, rig), slot).strip()
                say(result["action"])
                time.sleep(10)
                result["status"] = wsl_root("bash %s/status.sh 2>&1 | head -30" % rig, slot).strip()
                say(result["status"])
                result["running_distros"] = subprocess.run(
                    ["wsl.exe", "-l", "--running"], capture_output=True).stdout.decode(
                    "utf-16-le", "replace").strip()
            if shot:
                time.sleep(2)
                for sel in (".emu-hint", "button:has-text('Start emulator')"):
                    try:
                        page.locator(sel).first.scroll_into_view_if_needed(timeout=3000)
                        page.evaluate("window.scrollBy(0, 0)")
                        break
                    except Exception:                       # noqa: BLE001
                        pass
                time.sleep(1)
                page.screenshot(path=os.path.join(out, shot + ".png"))
            browser.close()
    finally:
        try:
            if emu().get("up"):
                webui_shot.api(url, "emulate.toggle")
                time.sleep(25)
        except Exception as e:                               # noqa: BLE001
            say("stop:", e)
        proc.terminate()
        text = log_text()
        with open(os.path.join(out, "session%s.log" % ("_" + shot if shot else "")), "w",
                  encoding="utf-8") as f:
            f.write(text)
        result["guest_lines"] = re.findall(r"\[emulate\] (\[guest\][^\n]*)", text)[:40]
        result["exec_format_error"] = "Exec format error" in text
        result["mac_sentence"] = "This is the Mac's container" in text
        result["registered_line"] = "registered its own" in text
        result["table_after"] = wsl_root("ls /proc/sys/fs/binfmt_misc | tr '\\n' ' '; "
                                         "head -3 /proc/sys/fs/binfmt_misc/qemu-arm 2>&1").strip()
        with open(os.path.join(out, "result%s.json" % ("_" + shot if shot else "")), "w",
                  encoding="utf-8") as f:
            json.dump(result, f, indent=1)
        rig_scratch.cleanup()
    say(json.dumps({k: v for k, v in result.items() if k != "guest_lines"}, indent=1))
    return 0


def _launched(st, text):
    return bool(st.get("up"))


if __name__ == "__main__":
    sys.exit(main())
