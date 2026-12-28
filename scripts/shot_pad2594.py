"""PAD-2594 proof: a real Stern Write whose WSL is dead until it is restarted.

    python scripts/shot_pad2594.py <repo to run> <card.raw> <project> <out dir> before|yes|no|remote|cores_before|cores_yes|cores_no

Serves <repo> headless on a scratch settings folder and builds <project> onto a copy of <card.raw>.  From the
moment the bigger clips are to be copied into the card (case "remote": from the remote access step) every command into
the default Linux FAILS until WSL is shut down, and the shutdown is FAKED too (it only lifts the fault): nothing
here ever restarts WSL, whose other Linuxes may be running somebody's emulator.  After it the commands are real, so
"yes" ends with the files really on the card.  The build is left at C:/tmp/PAD-2594/<case>/out.raw for a check.

Cases "cores_*": Windows has no room in memory for WSL, and the fault lifts only once WSL was shut down AND the
scratch .wslconfig gives it 4 processor cores or fewer.  This PC's own .wslconfig is never read or written.

Shots: <case>_question.png (the question, when there is one) and <case>_end.png (the end box and the log)."""
import json
import os
import re
import shutil
import site
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402

LAUNCHER = r'''
import os, subprocess, sys
sys.path.insert(0, %r)
ERR = "Catastrophic failure" + chr(10) + "Error code: Wsl/Service/CreateInstance/E_UNEXPECTED"
FLAG = os.path.join(%r, "restarted")
ARMED = FLAG + "-armed"
CASE = %r
CORES = CASE.startswith("cores")
CONF = os.path.join(os.path.dirname(FLAG), ".wslconfig")
if CORES:
    ERR = ("Insufficient system resources exist to complete the requested service." + chr(10)
           + "Error code: Wsl/Service/CreateInstance/CreateVm/HCS/ERROR_NO_SYSTEM_RESOURCES")
def _lifted():
    if not os.path.exists(FLAG) or not CORES:
        return os.path.exists(FLAG)
    text = open(CONF).read() if os.path.exists(CONF) else ""
    return any(line.startswith("processors=") and int(line[11:]) <= 4 for line in text.splitlines())
_Real = subprocess.Popen
def _kind(args):
    words = [str(x) for x in args] if isinstance(args, (list, tuple)) else str(args).split()
    exe = os.path.basename(words[0]).lower() if words else ""
    line = " ".join(words).lower()
    if "--shutdown" in line or "--terminate" in line or "wslservice" in line:
        return "stop"
    if exe.startswith("wsl") and any(w in words for w in ("--", "-e", "--exec", "-u")):
        return "start"
    return ""
class _Popen(_Real):
    def __init__(self, args, *a, **k):
        kind = _kind(args)
        if kind == "stop":
            open(FLAG, "w").close()
            args = [sys.executable, "-c", "pass"]
        elif kind == "start" and os.path.exists(ARMED) and not _lifted():
            args = [sys.executable, "-c", "import sys; sys.stderr.write(%%r); sys.exit(1)" %% ERR]
        super().__init__(args, *a, **k)
subprocess.Popen = _Popen
from pinball_decryptor.core import runtime
runtime.wsl_distro = lambda runner=None: None          # the reporter's PC: its own Linux, not the app's
try:
    from pinball_decryptor.core import wslconfig
    wslconfig.path = lambda: CONF
except ImportError:                                    # the app before this change
    pass
from pinball_decryptor.core import ssh_card
from pinball_decryptor.plugins.stern import engine
def _arm(mod, name):
    real = getattr(mod, name)
    def fn(*a, **k):
        if not os.path.exists(ARMED + ".first"):       # the first of two Writes works
            open(ARMED, "w").close()
        return real(*a, **k)
    setattr(mod, name, fn)
_arm(*((ssh_card, "apply_to_build") if CASE == "remote" else (engine, "_grow_whole")))
from pinball_decryptor.webui import host
sys.argv = ["host"] + sys.argv[1:]
sys.exit(host.main())
'''


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    repo, card, project, out, case = sys.argv[1:6]
    second = "2" in case
    repo, out = os.path.abspath(repo), os.path.abspath(out)
    scratch = os.path.join(r"C:\tmp\PAD-2594", case)
    shutil.rmtree(scratch, ignore_errors=True)
    mine = os.path.join(scratch, "Godzilla mod")
    os.makedirs(os.path.join(scratch, "tmp"))
    # the project's own copy, by hard links (the build only reads the clips)
    shutil.copytree(project, mine, copy_function=lambda a, b: os.link(a, b))
    for name in os.listdir(mine):                       # its records are rewritten by a build: real copies
        p = os.path.join(mine, name)
        if os.path.isfile(p):
            data = open(p, "rb").read()
            os.remove(p)
            open(p, "wb").write(data)
    with open(os.path.join(mine, ".staged_changes.json"), "w", encoding="utf-8") as f:
        clips = [n for n in ("ThatIsAllHAHA_VO6.mp4", "WeAreTheXilien_VO1.mp4")]
        if second:                                      # the first Write changes one clip, the second both
            stock = os.path.join(r"C:\tmp\PAD-2594", clips[1][:-4] + ".orig.mp4")
            later = os.path.join(mine, "video", clips[1])
            os.remove(later)
            shutil.copyfile(stock, later)
        side = {"video": {"video/" + n: os.path.join(mine, "video", n) for n in clips[:1 if second else 2]}}
        if case == "remote":
            side["extras"] = {"ssh": {"enabled": False, "public_keys": ""}}
        json.dump(side, f)
    launcher, settings = os.path.join(scratch, "launch.py"), os.path.join(scratch, "settings.json")
    build = os.path.join(scratch, "out.raw")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % (repo, scratch, case))
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "donations": {"prompted": True}, "last_manufacturer": "stern",
                   "manufacturers": {"stern": {"write_original": card, "write_assets": mine, "extract_output": mine,
                                               "write_output": scratch}}}, f)
    env = {"PYTHONPATH": site.getusersitepackages(), "TEMP": os.path.join(scratch, "tmp"),
           "TMP": os.path.join(scratch, "tmp"), "PAD_AUDIO": "0", "PAD_UI_VENV_RELAUNCHED": "1"}
    first = os.path.join(scratch, "restarted-armed.first")

    def session():
        proc, url = webui_shot.start_server(settings, scratch, app_cmd=[sys.executable, launcher], extra_env=env)
        api, state = webui_shot.api, webui_shot.state

        def boxes():
            return (state(url).get("modals") or {}).get("open") or []

        def go(*a):
            threading.Thread(target=lambda: api(url, *a), daemon=True).start()
        t0 = time.time()
        try:
            from playwright.sync_api import sync_playwright
            with sync_playwright() as p:
                page = p.chromium.launch(channel="msedge").new_page(viewport={"width": 1280, "height": 1000})
                page.add_init_script("try { localStorage.setItem('pad.log.open', '1'); } catch (e) {}")
                page.goto(url)
                page.wait_for_function("window.__padReady === true", timeout=60000)
                got = page.get_by_role("button", name="Got it")
                if got.count():
                    got.first.click()
                api(url, "ui.select_tab", "write")
                time.sleep(3)
                go("write.primary")
                while time.time() - t0 < 40 and not state(url).get("write", {}).get("flash_dlg"):
                    time.sleep(.3)
                for k, v in (("build", True), ("write", False)):
                    api(url, "write.flash_set", k, v)
                print(json.dumps(state(url)["write"]["flash_dlg"])[:900], flush=True)
                go("write.flash_start")
                began, seen = time.time(), set()
                while time.time() - began < 420:
                    for m in boxes():
                        if m.get("id") in seen:
                            continue
                        seen.add(m.get("id"))
                        title = m.get("title") or ""
                        print("%5.1fs BOX %s: %s" % (time.time() - began, title, m.get("message")), flush=True)
                        time.sleep(1)
                        page.mouse.move(2, 2)
                        if title == "Restart WSL":
                            page.screenshot(path=os.path.join(out, "%s_question.png" % case))
                            page.get_by_role("button", name="No" if case.startswith("no") or case.endswith("_no") else "Yes", exact=True).first.click()
                        elif title.startswith(("Write", "Update built")):
                            page.screenshot(path=os.path.join(out, "%s_end.png" % case))
                            page.get_by_role("button", name="OK").first.click()
                            time.sleep(1.5)
                            page.screenshot(path=os.path.join(out, "%s_log.png" % case))
                            return
                        else:
                            page.screenshot(path=os.path.join(scratch, "other.png"))
                            page.get_by_role("button", name=re.compile("^(Yes|OK)$")).first.click()
                    time.sleep(.4)
                page.screenshot(path=os.path.join(scratch, "stuck.png"))
                print("no end box; output", os.path.exists(build))
        finally:
            with open(os.path.join(scratch, "state.json"), "w", encoding="utf-8") as f:
                json.dump(state(url), f)
            proc.kill()
            log = os.path.join(scratch, "cfg", "pinball_decryptor", "logs", "session.log")
            shutil.copyfile(log, os.path.join(scratch, "session.txt"))

    if second:
        open(first, "w").close()
        session()
        os.remove(first)
        os.remove(later)
        os.link(os.path.join(project, "video", clips[1]), later)
        with open(os.path.join(mine, ".staged_changes.json"), encoding="utf-8") as f:
            side = json.load(f)
        side.setdefault("video", {})["video/" + clips[1]] = later
        with open(os.path.join(mine, ".staged_changes.json"), "w", encoding="utf-8") as f:
            json.dump(side, f)
        print("---- second Write", flush=True)
    session()


if __name__ == "__main__":
    main()
