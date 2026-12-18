"""PAD-2208 proof shot: a Godzilla multi-boot row on My machines once its card is read, with Stern's 1.17 waiting on
the machine and the daily game-code check off (eyeamred2u's row: "Stern 1.17 waiting" and no Update to).

    python scripts/shot_pad2208.py <repo to run> <out dir> <prefix> <card image (WSL path)> <the same card (Windows path)>

The PR #94 rig (``shot_pr94.py``: the card attached READ-ONLY in WSL behind an SSH stand-in on 127.0.0.1, its survey
saying Godzilla 1.17's ``.spk`` is downloaded and held), plus a My machines row for the card itself linked to the
stand-in.  The card is read from the row's Onboard Image Information, the slide-out closed again, and the row shot:
``<prefix>my_machines_row.png``.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import shot_pr94  # noqa: E402

P = shot_pr94.shot_pr87
webui_shot = P.webui_shot

import paramiko  # noqa: E402


UPLOADS = {}


class _Upload(paramiko.SFTPHandle):
    def __init__(self, path):
        super().__init__()
        self.path = path
        UPLOADS[path] = b""

    def write(self, offset, data):
        UPLOADS[self.path] = UPLOADS[self.path][:offset] + data
        return paramiko.SFTP_OK


class _NoFiles(paramiko.SFTPServerInterface):
    """The stand-in's SFTP: it takes the long scripts the app sends as a file (``remote_send.sh``: a multi-boot
    card's partition script is one) and says every other file is missing, as a machine says of a menu picture it
    doesn't have."""
    def open(self, path, flags, attr):
        if path.startswith("/run/pad-send-") and flags & os.O_WRONLY:
            return _Upload(path)
        return paramiko.SFTP_NO_SUCH_FILE

    def stat(self, path):
        return paramiko.SFTP_NO_SUCH_FILE

    lstat = stat


_run = P.StandIn.run


def _run_upload(self, chan, command):
    """``/bin/sh /run/pad-send-N.sh; ...`` runs the script the app sent before it."""
    cmd = command.decode("utf-8", "replace") if isinstance(command, bytes) else command
    if cmd.startswith("/bin/sh /run/pad-send-"):
        cmd = UPLOADS.pop(cmd.split()[1].rstrip(";"), b"").decode("utf-8", "surrogateescape")
    return _run(self, chan, cmd)


P.StandIn.run = _run_upload
paramiko.SFTPServerInterface = _NoFiles


def main():
    repo, out_dir, prefix, img, card = sys.argv[1:6]
    repo = os.path.abspath(repo)
    os.makedirs(out_dir, exist_ok=True)
    loop = P.attach(img)
    st = P.StandIn(loop)
    scratch = tempfile.mkdtemp(prefix="pad2208-")
    proc = None
    try:
        import site
        pypath = os.pathsep.join([repo, site.getusersitepackages()])
        cfg = os.path.join(scratch, "cfg")
        os.makedirs(os.path.join(cfg, "pinball_decryptor"), exist_ok=True)
        env = dict(os.environ, APPDATA=cfg, XDG_CONFIG_HOME=cfg, PYTHONPATH=pypath)
        seed = subprocess.run([sys.executable, "-c", P.SEED, "127.0.0.1", str(st.port), P.NAME], env=env, cwd=repo,
                              capture_output=True, text=True, timeout=120)
        assert "SEED" in seed.stdout, seed.stdout + seed.stderr[-2000:]
        addr = seed.stdout.split("SEED", 1)[1].strip()
        row = {"id": "pad2208row01", "name": P.NAME, "manufacturer": "stern", "added": "",
               "card": card, "size": os.path.getsize(card), "print": "",
               "sidx": "godzilla_le-1_16_0.sidx", "label": "Godzilla LE 1.16", "official": False,
               "address": addr}
        settings = os.path.join(scratch, "settings.json")
        with open(settings, "w", encoding="utf-8") as f:
            json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern", "machines": [row]}, f)
        proc, url = webui_shot.start_server(settings, scratch, extra_env={"PYTHONPATH": pypath, "PAD_SHOT_ONLINE": addr})
        if os.environ.get("PAD_PWLIB"):
            sys.path.insert(0, os.environ["PAD_PWLIB"])
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1500, "height": 900})
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0'); } catch (e) {}")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            page.wait_for_timeout(1500)
            page.locator(".sx-mach-open").first.click()
            page.wait_for_selector("[aria-label='My machines']", timeout=20000)
            page.wait_for_timeout(2500)
            page.locator(".mach-boot-btn").first.click()
            sv = {}
            t0 = time.time()
            while time.time() - t0 < 180:
                page.wait_for_timeout(1000)
                sv = webui_shot.state(url)["shellx"].get("msurvey") or {}
                if addr in (sv.get("views") or {}) or (sv.get("notes") or {}).get(addr):
                    break
            v = (sv.get("views") or {}).get(addr) or {}
            print("card read:", v.get("summary"), "| game_dir", v.get("game_dir"), "| update",
                  v.get("stern_update"), "| note", (sv.get("notes") or {}).get(addr), flush=True)
            webui_shot.api(url, "shellx.machines_remote", addr, False)
            page.mouse.move(5, 590)         # off the buttons: no tooltip over the row
            page.wait_for_timeout(2500)
            rows = webui_shot.state(url)["shellx"]["machines"]["rows"]
            print("row newer:", [(r.get("name"), r.get("newer"), r.get("multi"), r.get("transfer")) for r in rows],
                  flush=True)
            page.screenshot(path=os.path.join(out_dir, prefix + "my_machines_row.png"))
            browser.close()
    finally:
        if proc is not None:
            proc.terminate()
        st.stop()
        P.detach(loop)
        shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    main()
