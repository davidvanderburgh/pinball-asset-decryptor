"""PAD-2254 proof: a session's app (PAD_LABEL, PAD_HIDDEN=1) starts a Spike 3
card from the Emulate tab - the run must post to the rig board labelled with
the ticket and hidden, put its game window on a private display, and open no
playfield window on the desktop.

    python scripts/proof_pad2254_hidden_s3.py OUTDIR --slot 3 --card <raw>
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
from proof_pad1030_rig import LAUNCHER  # noqa: E402
import rig_scratch  # noqa: E402


def say(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


def win_procs(pat):
    out = subprocess.run(["powershell", "-NoProfile", "-c",
                          ("Get-CimInstance Win32_Process | ? { $_.CommandLine -match '%s' } | "
                          "% { $_.ProcessId.ToString() + ' ' + $_.CommandLine }").replace("%s", pat, 1)],
                         capture_output=True, text=True).stdout
    return [ln for ln in out.splitlines() if ln.strip() and "Get-CimInstance" not in ln]


def wsl(cmd):
    return subprocess.run(["wsl.exe", "-d", "PAD-Runtime", "-u", "root", "-e", "bash", "-c", cmd],
                          capture_output=True, text=True).stdout


def main():
    out, slot, card = sys.argv[1], sys.argv[sys.argv.index("--slot") + 1], \
        sys.argv[sys.argv.index("--card") + 1]
    os.makedirs(out, exist_ok=True)
    scratch = rig_scratch.make("pad2254-")
    launcher = os.path.join(scratch, "launch2254.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % REPO)
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        with open(os.path.expandvars(r"%APPDATA%\pinball_decryptor\settings.json"),
                  encoding="utf-8") as g:
            codes = json.load(g).get("preview_codes", [])
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern",
                   "preview_codes": codes, "emulate_card": card}, f)
    tmp = os.path.join(scratch, "tmp")
    os.makedirs(tmp, exist_ok=True)
    import site
    env = {"PYTHONPATH": site.getusersitepackages(), "PAD_UI_NO_RIG": "", "TEMP": tmp, "TMP": tmp, "PAD_UI_NO_PREREQS": "1", "PAD_SLOT": slot,
           "PAD_TICKET": "", "PAD_LABEL": "PAD-2254", "PAD_HIDDEN": "1", "PAD_AUDIO": "0"}
    proc, url = webui_shot.start_server(settings, scratch, app_cmd=[sys.executable, launcher],
                                        extra_env=env)
    board = os.path.expandvars(r"%USERPROFILE%\.pad-rig")
    rec_path = os.path.join(board, "spike3-%s.run" % slot)
    result, rc = {"card": os.path.basename(card)}, 1
    try:
        webui_shot.api(url, "ui.pick_manufacturer", "stern")
        webui_shot.api(url, "ui.select_tab", "emulate")
        time.sleep(3)
        webui_shot.api(url, "emulate.toggle")
        t0 = time.time()
        rec = None
        last = None
        while time.time() - t0 < 900:
            em = webui_shot.state(url).get("emulate", {}) or {}
            now = {k: em.get(k) for k in ("state", "refusal", "last_refusal", "run_label", "footer")
                   if em.get(k)}
            if now != last:
                say("%4ds emulate %s" % (time.time() - t0, json.dumps(now)[:400]))
                last = now
            if os.path.exists(rec_path):
                with open(rec_path, encoding="utf-8") as f:
                    rec = json.load(f)
                if rec.get("label"):
                    break
            time.sleep(5)
        say("board record", rec)
        result["record"] = rec
        time.sleep(60)                          # the playfield line comes after the tables
        logs = "\n".join((webui_shot.state(url).get("emulate", {}) or {}).get("log", [])[-400:]) \
            if isinstance((webui_shot.state(url).get("emulate", {}) or {}).get("log"), list) else ""
        result["hidden_line"] = [ln for ln in logs.splitlines() if "private display" in ln][-1:]
        result["playfield_windows"] = win_procs("playfield.py")
        result["s3run_display"] = wsl("for p in $(pgrep -f 'padglhost'); do tr '\\0' '\\n' < /proc/$p/environ"
                                      " | grep -E '^(DISPLAY|PAD_SLOT|PAD_LABEL)='; echo --; done")
        say("hidden line", result["hidden_line"])
        say("playfield windows", result["playfield_windows"])
        say("renderer env\n" + result["s3run_display"])
        ok = (rec and rec.get("label") == "PAD-2254" and rec.get("hidden") is True
              and not result["playfield_windows"])
        rc = 0 if ok else 1
    finally:
        try:
            webui_shot.api(url, "emulate.toggle")
            time.sleep(20)
        except Exception as e:                           # noqa: BLE001
            say("stop:", e)
        proc.terminate()
        result["rc"] = rc
        with open(os.path.join(out, "result.json"), "w", encoding="utf-8") as f:
            json.dump(result, f, indent=1)
        say("DONE rc", rc)
    return rc


if __name__ == "__main__":
    sys.exit(main())
