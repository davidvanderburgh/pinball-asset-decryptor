"""PR #87 (PAD-2083) proof shots: My machines as a drop-down, network first, and a machine's SD card read.

    python scripts/shot_pr87.py <repo to run> <out dir> <prefix> <card image (WSL path)>

A real Stern card image stands in for a machine: it is attached READ-ONLY in WSL's Ubuntu (a loop device), its
system, games and data partitions mounted read-only where a machine has them, and an SSH server on this PC
(paramiko, 127.0.0.1) logs the app in.  Only the card survey's own scripts (machine_survey: they print ``@@``
sections) are run, with the machine's paths pointed at the mounted card; every other command is refused, so
nothing the app sends runs loose in Ubuntu.  The machine is remembered in a scratch settings folder with the
app's key, then <repo>'s app is served there and shot:

* ``<prefix>my_machines.png``  My machines opened from the top bar, after a network search;
* ``<prefix>onboard_info.png`` the machine's card shown (after: the Onboard Image Information slide-out; before:
  the Remote panel, the nearest thing main has).
"""
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402

DISTRO = "Ubuntu"
R = "/run/pad2083"
NAME = "Garage Turtles"
SEED = r'''
import sys
from pinball_decryptor.core import pad_ssh_key, remote_send
host, port, name = sys.argv[1], int(sys.argv[2]), sys.argv[3]
pad_ssh_key.ensure()
m = remote_send.SshMachine(host, port)
addr = "%s:%d" % (host, port)
pad_ssh_key.remember_machine(addr, host_key=m.identity, game="turtles_le")
pad_ssh_key.name_machine(addr, name)
m.close()
print("SEED", addr)
'''


def wsl(script):
    p = subprocess.run(["wsl", "-d", DISTRO, "-u", "root", "--", "sh", "-s"], input=script.encode(),
                       capture_output=True)
    return p.returncode, p.stdout.decode("utf-8", "replace"), p.stderr.decode("utf-8", "replace")


_keep = []


def attach(img):
    # WSL stops an idle distro after a few seconds and its mounts go with it: hold it open for the run
    _keep.append(subprocess.Popen(["wsl", "-d", DISTRO, "-u", "root", "--", "sleep", "3599"]))
    rc, out, err = wsl(f"""set -e
L=$(losetup -r -P --find --show '{img}'); mkdir -p {R}/p2 {R}/games {R}/data
mount -o ro,noload ${{L}}p2 {R}/p2; mount -o ro,noload ${{L}}p3 {R}/games; mount -o ro,noload ${{L}}p5 {R}/data
echo ${{L##*/}}
""")
    assert rc == 0, err
    return out.strip()


def detach(loop):
    wsl(f"umount {R}/p2 {R}/games {R}/data; losetup -d /dev/{loop}; rmdir {R}/p2 {R}/games {R}/data {R}; pkill -f 'sleep 3599'")
    for k in _keep:
        k.kill()


class StandIn:
    """An SSH machine on 127.0.0.1 whose card is the attached image."""

    def __init__(self, loop):
        import paramiko
        self.paramiko, self.loop = paramiko, loop
        self.key = paramiko.RSAKey.generate(2048)
        self.sock = socket.socket()
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(8)
        self.port = self.sock.getsockname()[1]
        self.ran, self.refused, self.transports = 0, [], []
        threading.Thread(target=self._accept, daemon=True).start()

    def _accept(self):
        while True:
            try:
                conn, _ = self.sock.accept()
            except OSError:
                return
            t = self.paramiko.Transport(conn)
            t.add_server_key(self.key)
            # the app opens SFTP as it connects; the stock interface refuses every file operation
            t.set_subsystem_handler("sftp", self.paramiko.SFTPServer, self.paramiko.SFTPServerInterface)
            self.transports.append(t)
            try:
                t.start_server(server=_iface(self))
            except Exception as e:                       # noqa: BLE001
                print("stand-in: handshake failed:", e, flush=True)

    def to_card(self, cmd):
        L = self.loop
        for a, b in (("/sys/block/mmcblk0/device/", "/nonexistent/"), ("/sys/block/sd[a-z]", "/nonexistent/sd[a-z]"),
                     ("/games/", R + "/games/"), ("/data/", R + "/data/"), ("/etc/hostname", R + "/p2/etc/hostname"),
                     ("/usr/local/", R + "/p2/usr/local/"), ("mmcblk0", L)):
            cmd = cmd.replace(a, b)
        return cmd

    def from_card(self, out):
        L = self.loop
        for a, b in ((R + "/games", "/games"), (R + "/data", "/data"), (R + "/p2", "/"), ("//", "/"),
                     (L + "p", "mmcblk0p"), ("/" + L + " ", "/mmcblk0 ")):
            out = out.replace(a, b)
        return out

    def run(self, chan, command):
        cmd = command.decode("utf-8", "replace") if isinstance(command, bytes) else command
        time.sleep(0.3)         # let paramiko confirm the exec before the channel can close
        if "echo \"@@" not in cmd:
            self.refused.append(cmd.strip().splitlines()[0][:80] if cmd.strip() else "")
            chan.send_exit_status(1)
            chan.close()
            return
        self.ran += 1
        rc, out, err = wsl(self.to_card(cmd))
        chan.sendall(self.from_card(out).encode())
        chan.send_exit_status(rc)
        chan.close()

    def stop(self):
        self.sock.close()
        for t in self.transports:
            t.close()


def _iface(st):
    paramiko = st.paramiko

    class Iface(paramiko.ServerInterface):
        def check_channel_request(self, kind, chanid):
            return paramiko.OPEN_SUCCEEDED if kind == "session" else paramiko.OPEN_FAILED_ADMINISTRATIVELY_PROHIBITED

        def get_allowed_auths(self, username):
            return "publickey"

        def check_auth_publickey(self, username, key):
            return paramiko.AUTH_SUCCESSFUL if username == "root" else paramiko.AUTH_FAILED

        def check_channel_exec_request(self, channel, command):
            threading.Thread(target=st.run, args=(channel, command), daemon=True).start()
            return True
    return Iface()


def main():
    repo, out_dir, prefix, img = sys.argv[1:5]
    repo = os.path.abspath(repo)
    os.makedirs(out_dir, exist_ok=True)
    loop = attach(img)
    st = StandIn(loop)
    scratch = tempfile.mkdtemp(prefix="pr87-")
    proc = None
    try:
        import site
        pypath = os.pathsep.join([repo, site.getusersitepackages()])
        cfg = os.path.join(scratch, "cfg")
        os.makedirs(os.path.join(cfg, "pinball_decryptor"), exist_ok=True)
        env = dict(os.environ, APPDATA=cfg, XDG_CONFIG_HOME=cfg, PYTHONPATH=pypath)
        seed = subprocess.run([sys.executable, "-c", SEED, "127.0.0.1", str(st.port), NAME], env=env, cwd=repo,
                              capture_output=True, text=True, timeout=120)
        assert "SEED" in seed.stdout, seed.stdout + seed.stderr[-2000:]
        addr = seed.stdout.split("SEED", 1)[1].strip()
        settings = os.path.join(scratch, "settings.json")
        with open(settings, "w", encoding="utf-8") as f:
            json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern"}, f)
        proc, url = webui_shot.start_server(settings, scratch, extra_env={"PYTHONPATH": pypath, "PAD_SHOT_ONLINE": addr})
        if os.environ.get("PAD_PWLIB"):
            sys.path.insert(0, os.environ["PAD_PWLIB"])
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1500, "height": 1000})
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0'); } catch (e) {}")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            page.wait_for_timeout(1500)
            page.locator(".sx-mach-open").first.click()
            page.wait_for_selector("[aria-label='My machines']", timeout=20000)
            sx = webui_shot.state(url)["shellx"]
            if "netlook" in sx:                         # the PR: search the network as its button does
                webui_shot.api(url, "shellx.machines_look")
                t0 = time.time()
                while time.time() - t0 < 90:
                    page.wait_for_timeout(1000)
                    nl = webui_shot.state(url)["shellx"].get("netlook") or {}
                    if nl.get("looked") and not nl.get("looking"):
                        break
                print("network look:", nl.get("count"), "devices,", len(nl.get("stock") or []), "machines,",
                      "router", (nl.get("router") or {}).get("maker"), flush=True)
            page.wait_for_timeout(2500)
            page.screenshot(path=os.path.join(out_dir, prefix + "my_machines.png"))
            boot = page.locator(".mach-boot-btn")
            if boot.count():
                boot.first.click()
                t0 = time.time()
                while time.time() - t0 < 120:
                    page.wait_for_timeout(1000)
                    sv = webui_shot.state(url)["shellx"].get("msurvey") or {}
                    if addr in (sv.get("views") or {}) or (sv.get("notes") or {}).get(addr):
                        break
                v = (sv.get("views") or {}).get(addr) or {}
                print("card read:", v.get("summary"), "| parts", [(x["n"], x["size"], x["used"]) for x in v.get("parts", [])],
                      "| note", (sv.get("notes") or {}).get(addr), flush=True)
            else:
                page.locator(".mach-remote-btn").first.click()
            page.wait_for_timeout(3500)
            page.screenshot(path=os.path.join(out_dir, prefix + "onboard_info.png"))
            browser.close()
    finally:
        if proc is not None:
            proc.terminate()
        st.stop()
        detach(loop)
        print("stand-in ran", st.ran, "survey scripts; refused", len(set(st.refused)), "other commands:",
              sorted(set(st.refused))[:8], flush=True)
        shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    main()
