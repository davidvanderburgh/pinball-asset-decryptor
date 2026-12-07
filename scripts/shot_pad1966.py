"""PAD-1966 proof shots: what JJP's Extract and Install Missing say when WSL itself is stuck.

    python scripts/shot_pad1966.py <repo to run> <out dir> --prefix before|after

Serves <repo> on a copy of David's settings (JJP selected, output in a scratch folder) with a
SIMULATED stuck WSL: every command into PAD-Runtime fails with the real
Wsl/Service/CreateInstance/HCS_E_CONNECTION_TIMEOUT text David's machine gave.  Nothing really
restarts WSL and no installer opens: both are replaced by a log line.

Shots: <prefix>_extract_log.png (Extract pressed, log open) and <prefix>_install_missing.png
(Install Missing pressed: whatever it asks or logs).
"""
import json
import os
import re
import sys
import tempfile
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402

HCS = ("The operation timed out because a response was not received from the virtual machine "
       "or container.\nError code: Wsl/Service/CreateInstance/HCS_E_CONNECTION_TIMEOUT")

LAUNCHER = r'''
import subprocess, sys
sys.path.insert(0, %r)
HCS = %r
import os as _os
_RealPopen = subprocess.Popen
def _classify(argv):
    words = [str(x) for x in argv] if isinstance(argv, (list, tuple)) else [str(argv)]
    exe = _os.path.basename(words[0]).lower() if words else ""
    joined = " ".join(words).lower()
    stopping = ("--shutdown" in words or ("wslservice" in joined and
                (exe.startswith("taskkill") or "restart" in joined or "stop-service" in joined)))
    starting = (exe.startswith("wsl") and any(w in words for w in ("-d", "--", "-e", "--exec", "-u"))
                and not any("pad-runtime.json" in w for w in words))
    if exe.startswith("wsl") or stopping:
        with open(_os.environ["PAD1966_OUT"] + ".trace", "a", encoding="utf-8") as _t:
            _t.write("%%s %%s" %% ("FAKE" if (stopping or starting) else "real", words[:9]) + chr(10))
    return stopping, starting
class _FakePopen(_RealPopen):
    def __init__(self, args, *a, **k):
        stopping, starting = _classify(args)
        if stopping:
            args = [sys.executable, "-c", "pass"]
        elif starting:
            args = [sys.executable, "-c", "import sys; sys.stderr.write(%%r); sys.exit(1)" %% HCS]
        if stopping or starting:
            k.pop("shell", None)
            if a:
                a = ()
        super().__init__(args, *a, **k)
subprocess.Popen = _FakePopen
from pinball_decryptor.core import prereqs as P
P._remembered_pass = lambda cmd: None
from pinball_decryptor import app as A
def _no_installer(self, script, wsl_only=False):
    self.msg_queue.put(A.LogMsg("[shot] Install Missing now opens the full prerequisite "
                                "installer in an administrator PowerShell window (not opened in this shot).", "info"))
A.App._run_install_prereqs_win = _no_installer
import os as _os
_real_start = A.App._start_extract
def _scratch_start(self):
    self.window.extract_output_var.set(_os.environ["PAD1966_OUT"])
    return _real_start(self)
A.App._start_extract = _scratch_start
_real_route = A.App._install_route_win
def _traced_route(self):
    from pinball_decryptor.core import wsl_rescue as _R
    try:
        got = _real_route(self)
    except BaseException as _e:
        got = "raised %%r" %% (_e,)
        import traceback as _tb
        got += chr(10) + _tb.format_exc()
    open(_os.environ["PAD1966_OUT"] + ".trace", "a").write(
        "route %%r failed_recently=%%r" %% (got, _R.failed_recently()) + chr(10))
    if isinstance(got, str):
        raise RuntimeError(got)
    return got
A.App._install_route_win = _traced_route
open(_os.environ["PAD1966_OUT"] + ".trace", "a").write("launcher patched pid %%d" %% _os.getpid() + chr(10))
from pinball_decryptor.webui import host
sys.argv = ["host"] + sys.argv[1:]
sys.exit(host.main())
'''


def venv_python(repo):
    """The checkout venv's python.exe the host would relaunch into (patches must live in it)."""
    sys.path.insert(0, repo)
    from pinball_decryptor.webui import host
    found = host._checkout_venv(repo)
    if not found:
        return sys.executable
    exe = os.path.join(found[0], "Scripts", "python.exe")
    return exe if os.path.isfile(exe) else sys.executable


def main():
    repo, out = (os.path.abspath(a) for a in sys.argv[1:3])
    prefix = sys.argv[sys.argv.index("--prefix") + 1] if "--prefix" in sys.argv else "after"
    os.makedirs(out, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad1966-")
    real = os.path.expandvars(r"%APPDATA%\pinball_decryptor\settings.json")
    with open(real, encoding="utf-8") as f:
        s = json.load(f)
    s["last_manufacturer"] = "jjp"
    j = s.setdefault("manufacturers", {}).setdefault("jjp", {})
    j["extract_output"] = os.path.join(scratch, "out")
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump(s, f)
    launcher = os.path.join(scratch, "launch.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % (repo, HCS))
    proc, url = webui_shot.start_server(
        settings, scratch, app_cmd=[venv_python(repo), launcher],
        extra_env={"PYTHONUSERBASE": os.path.expandvars(r"%APPDATA%\Python"),
                   "PAD1966_OUT": os.path.join(scratch, "out"),
                   "PAD_UI_VENV_RELAUNCHED": "1"})
    api = lambda m, *a: webui_shot.api(url, m, *a)                  # noqa: E731
    from playwright.sync_api import sync_playwright
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1400, "height": 1250})
            page.add_init_script("try { localStorage.setItem('pad.log.open', '1'); } catch (e) {}")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            time.sleep(3)
            def go(m):
                try:
                    print(m, "->", api(m), flush=True)
                except Exception as e:                      # noqa: BLE001
                    print(m, "failed:", e, flush=True)
            threading.Thread(target=go, args=("extract.start",), daemon=True).start()
            try:
                page.wait_for_selector("text=/Missing prerequisites/", timeout=90000)
            except Exception:
                page.screenshot(path=os.path.join(out, "debug_%s.png" % prefix))
                raise
            time.sleep(2)
            page.screenshot(path=os.path.join(out, "%s_extract_log.png" % prefix))
            page.get_by_role("button", name="OK").first.click()
            time.sleep(1)
            threading.Thread(target=go, args=("shellx.install_prereqs",), daemon=True).start()
            time.sleep(12)
            page.mouse.move(2, 2)
            page.screenshot(path=os.path.join(out, "%s_install_missing.png" % prefix))
            # after: answer Yes to the restart question (the restart itself
            # is faked above; the fake WSL stays stuck, so the log ends on
            # "restart Windows")
            yes = page.get_by_role("button", name="Yes")
            if yes.count():
                yes.first.click()
                try:
                    page.wait_for_selector("text=/Re-check/", timeout=120000)
                except Exception:                           # noqa: BLE001
                    pass
                time.sleep(2)
                page.mouse.move(2, 2)
                page.screenshot(path=os.path.join(out, "%s_restart.png" % prefix))
            browser.close()
    finally:
        webui_shot.stop_all()


if __name__ == "__main__":
    main()
