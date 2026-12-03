"""PAD-1795 proof shots and end-to-end run: Report a problem sends the machine's
logs and history with the report.

    python scripts/shot_pad1795.py <repo> <out_dir> [<prefix>] [--slot-root R]

A rig slot stands in for the machine: an SSH server on this PC (paramiko)
logs the app in as root and runs every command, and every file the app puts
there, in WSL chrooted into the slot's card filesystem (PAD-Runtime,
``/home/pad/padslots/4/root`` by default), so the card's own BusyBox answers
and the slot's recorded games, crashes and health are what comes back.

Runs <repo>'s own Worker (tools/donations_worker/worker.js) on this PC over a
real SQLite database (local_worker.mjs).  Seeds a scratch settings folder
with the app's key, the machine (named "Garage Godzilla") and the history
this computer already collected from it, then serves <repo>'s app there and
shoots, with <prefix> (``after_`` by default) on each name:

* ``report.png``      Report a problem as it opens, the machine on (after:
  "Include my machine's logs" ticked, what is in the zip and its size);
* ``sent.png``        the window once the report went;
* ``report_off.png``  opened again with the machine off (after: the history
  this computer kept of it offered instead, unticked).

Then, as pad-triage would, it marks the report taken and waits for the
follow-up the app sends with ``machine-logs.zip``, decodes the zip and checks
it opens and holds the machine's status, logs and game history.  Needs Node
22.5+, Playwright (PAD_PWLIB or the user site), Edge and WSL's PAD-Runtime.
"""
import base64
import io
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402

LOCAL_WORKER = os.path.join(os.path.dirname(HERE), "tools", "donations_worker",
                            "local_worker.mjs")
APP_KEY = "pad-shelters-2026"
DISTRO = "PAD-Runtime"
SLOT_ROOT = "/home/pad/padslots/4/root"
WHAT = ("Godzilla stopped in the middle of a game, the screen froze and it "
        "rebooted on its own.")
NAME = "Garage Godzilla"

HELPER = """#!/bin/bash
# PAD-1795 stand-in: run a command file, put a file, or remove one, inside the slot
R="$1"; what="$2"; shift 2
case "$what" in
  run) n="pad1795-$$-$(basename "$1")"; mkdir -p "$R/run"; cp "$1" "$R/run/$n"
       chroot "$R" /bin/sh "/run/$n"; rc=$?; rm -f "$R/run/$n"; exit $rc ;;
  put) mkdir -p "$(dirname "$R$2")"; cp "$1" "$R$2" ;;
  rm)  rm -f "$R$1" ;;
esac
"""

SEED = r'''
import json, sys
from pinball_decryptor.core import pad_ssh_key, remote_send, machine_history
host, port, name = sys.argv[1], int(sys.argv[2]), sys.argv[3]
pad_ssh_key.ensure()
m = remote_send.SshMachine(host, port)
addr = "%s:%d" % (host, port)
pad_ssh_key.remember_machine(addr, host_key=m.identity, game="godzilla_le")
pad_ssh_key.name_machine(addr, name)
res = machine_history.collect(m, game="godzilla_le")
m.close()
mid = machine_history.id_for_address(addr)
print("SEED", json.dumps({"address": addr, "collect": str(res)[:300],
                          "kept": len(machine_history.kept(mid))}))
'''


def _wsl(p):
    p = os.path.abspath(p).replace("\\", "/")
    return "/mnt/" + p[0].lower() + p[2:]


def _free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class StandIn:
    """An SSH machine on 127.0.0.1 whose shell is the rig slot's card."""

    def __init__(self, scratch, root):
        import paramiko
        self.paramiko = paramiko
        self.root, self.dir = root, os.path.join(scratch, "standin")
        os.makedirs(self.dir, exist_ok=True)
        self.helper = os.path.join(self.dir, "standin.sh")
        with open(self.helper, "w", newline="\n") as f:
            f.write(HELPER)
        self.key = paramiko.RSAKey.generate(2048)
        self.sock = socket.socket()
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(8)
        self.port = self.sock.getsockname()[1]
        self.transports, self.n, self.cmds = [], 0, 0
        self.lock = threading.Lock()
        threading.Thread(target=self._accept, daemon=True).start()

    def helper_call(self, *args, stdin=None):
        return subprocess.Popen(
            ["wsl", "-d", DISTRO, "-u", "root", "-e", "bash", _wsl(self.helper), self.root]
            + list(args), stdin=stdin or subprocess.DEVNULL,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE)

    def _file(self, data):
        with self.lock:
            self.n += 1
            p = os.path.join(self.dir, "f%d" % self.n)
        with open(p, "wb") as f:
            f.write(data)
        return p

    def _accept(self):
        while True:
            try:
                conn, _ = self.sock.accept()
            except OSError:
                return
            t = self.paramiko.Transport(conn)
            t.add_server_key(self.key)
            t.set_subsystem_handler("sftp", self.paramiko.SFTPServer, _sftp_for(self))
            self.transports.append(t)
            try:
                t.start_server(server=_iface_for(self))
            except Exception as e:                       # noqa: BLE001
                print("stand-in: handshake failed:", e, flush=True)

    def run(self, chan, command):
        cmd = command.decode("utf-8", "surrogateescape") if isinstance(command, bytes) else command
        cf = self._file(cmd.encode("utf-8", "surrogateescape") + b"\n")
        self.cmds += 1
        proc = self.helper_call("run", _wsl(cf), stdin=subprocess.PIPE)

        def feed():
            try:
                while True:
                    d = chan.recv(1 << 16)
                    if not d:
                        break
                    proc.stdin.write(d)
            except Exception:                            # noqa: BLE001
                pass
            try:
                proc.stdin.close()
            except Exception:                            # noqa: BLE001
                pass

        def err():
            for d in iter(lambda: proc.stderr.read1(1 << 16), b""):
                chan.sendall_stderr(d)

        a = threading.Thread(target=feed, daemon=True)
        b = threading.Thread(target=err, daemon=True)
        a.start()
        b.start()
        for d in iter(lambda: proc.stdout.read1(1 << 16), b""):
            chan.sendall(d)
        rc = proc.wait()
        b.join(5)
        chan.send_exit_status(rc)
        chan.close()
        try:
            os.remove(cf)
        except OSError:
            pass

    def stop(self):
        self.sock.close()
        for t in self.transports:
            t.close()


def _iface_for(st):
    paramiko = st.paramiko

    class Iface(paramiko.ServerInterface):
        def check_channel_request(self, kind, chanid):
            return (paramiko.OPEN_SUCCEEDED if kind == "session"
                    else paramiko.OPEN_FAILED_ADMINISTRATIVELY_PROHIBITED)

        def get_allowed_auths(self, username):
            return "publickey"

        def check_auth_publickey(self, username, key):
            return paramiko.AUTH_SUCCESSFUL if username == "root" else paramiko.AUTH_FAILED

        def check_channel_exec_request(self, channel, command):
            threading.Thread(target=st.run, args=(channel, command), daemon=True).start()
            return True

        def check_channel_subsystem_request(self, channel, name):
            return super().check_channel_subsystem_request(channel, name)

    return Iface()


def _sftp_for(st):
    paramiko = st.paramiko

    class Handle(paramiko.SFTPHandle):
        def __init__(self, path):
            super().__init__()
            self.path, self.buf = path, io.BytesIO()

        def write(self, offset, data):
            self.buf.seek(offset)
            self.buf.write(data)
            return paramiko.SFTP_OK

        def close(self):
            p = st._file(self.buf.getvalue())
            st.helper_call("put", _wsl(p), self.path).wait()
            os.remove(p)
            return super().close()

    class Sftp(paramiko.SFTPServerInterface):
        def open(self, path, flags, attr):
            if not flags & (os.O_WRONLY | os.O_RDWR):
                return paramiko.SFTP_OP_UNSUPPORTED
            return Handle(path)

        def remove(self, path):
            st.helper_call("rm", path).wait()
            return paramiko.SFTP_OK

    return Sftp


def _call(base, method, path, body=None, admin=False):
    h = {"content-type": "application/json", "User-Agent": "pad1795-rig"}
    if admin:
        h["X-PAD-Admin"] = "adm"
    else:
        h["X-PAD-Key"] = APP_KEY
    req = urllib.request.Request(
        base + path, method=method, headers=h,
        data=json.dumps(body).encode() if body is not None else None)
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


def _machine(url):
    return webui_shot.state(url)["shellx"]["report"].get("machine") or {}


def _wait_machine(url, ok, secs):
    end = time.time() + secs
    m = {}
    while time.time() < end:
        m = _machine(url)
        if ok(m):
            return m
        time.sleep(0.5)
    raise AssertionError("machine row never settled: %r" % {k: m.get(k) for k in (
        "state", "include", "busy", "error")})


def main():
    args = sys.argv[1:]
    root = SLOT_ROOT
    if "--slot-root" in args:
        i = args.index("--slot-root")
        root = args[i + 1]
        del args[i:i + 2]
    repo, out_dir = args[:2]
    prefix = args[2] if len(args) > 2 else "after_"
    repo = os.path.abspath(repo)
    os.makedirs(out_dir, exist_ok=True)
    print("code under test:", repo, "| machine: slot root", root, flush=True)
    scratch = tempfile.mkdtemp(prefix="pad1795-")
    port = _free_port()
    wk = subprocess.Popen(
        ["node", "--no-warnings", LOCAL_WORKER, str(port), "--dir",
         os.path.join(repo, "tools", "donations_worker"),
         "--db", os.path.join(scratch, "reports.db")],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    assert "local worker on" in wk.stdout.readline()
    base = "http://127.0.0.1:%d" % port
    st = StandIn(scratch, root)
    proc = None
    try:
        cfg = os.path.join(scratch, "cfg")
        os.makedirs(os.path.join(cfg, "pinball_decryptor"), exist_ok=True)
        import site
        pypath = os.pathsep.join([repo, site.getusersitepackages()])
        env = dict(os.environ, APPDATA=cfg, XDG_CONFIG_HOME=cfg, PYTHONPATH=pypath)
        t0 = time.time()
        seed = subprocess.run([sys.executable, "-c", SEED, "127.0.0.1", str(st.port), NAME],
                              env=env, capture_output=True, text=True, timeout=900)
        line = [x for x in seed.stdout.splitlines() if x.startswith("SEED ")]
        assert line, seed.stdout[-2000:] + seed.stderr[-3000:]
        seeded = json.loads(line[0][5:])
        print("seeded in %.0f s:" % (time.time() - t0), seeded, flush=True)

        settings = os.path.join(scratch, "settings.json")
        with open(settings, "w", encoding="utf-8") as f:
            json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern"}, f)
        proc, url = webui_shot.start_server(
            settings, scratch,
            extra_env={"PYTHONPATH": pypath, "PAD_REPORTS_URL": base,
                       "PAD_REPORT_MACHINE_RETRY_S": "3"})
        if os.environ.get("PAD_PWLIB"):
            sys.path.insert(0, os.environ["PAD_PWLIB"])
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1500, "height": 1100})
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            time.sleep(1.5)

            # Report a problem, the machine on
            page.locator("button.sx-rep-btn").first.click()
            page.wait_for_selector(".sx-report textarea", timeout=20000)
            new = "machine" in webui_shot.state(url)["shellx"]["report"]
            if new:
                t0 = time.time()
                m = _wait_machine(url, lambda m: m.get("bundle") and not m.get("busy"), 600)
                print("machine on: read in %.0f s, %d commands so far;" % (
                    time.time() - t0, st.cmds), {k: m.get(k) for k in (
                        "state", "include", "label")}, m["bundle"], flush=True)
                assert m["state"] == "on" and m["include"] and m["bundle"]["source"] == "machine"
            time.sleep(1.5)
            page.locator(".sx-report textarea").first.fill(WHAT)
            time.sleep(0.5)
            page.locator(".sx-report").first.screenshot(
                path=os.path.join(out_dir, prefix + "report.png"))

            page.locator(".sx-report button", has_text="Send").last.click()
            page.wait_for_selector(".sx-report .note", timeout=60000)
            time.sleep(1.5)
            page.locator(".sx-report").first.screenshot(
                path=os.path.join(out_dir, prefix + "sent.png"))
            print("sent notes:", page.locator(".sx-report .note").all_inner_texts(),
                  flush=True)

            # pad-triage's half: take the report in, then the follow-up comes
            s, out = _call(base, "GET", "/v1/admin/reports", admin=True)
            rows = out.get("rows") or []
            assert s == 200 and len(rows) == 1, out
            rep = rows[0]
            print("report filed:", rep["id"], "| title:", rep.get("title"), "| keys:",
                  sorted(rep), flush=True)
            files = rep.get("files") or []
            rec = ""
            for f in files:
                if f.get("name") == "pad-report.txt":
                    rec = base64.b64decode(f["b64"]).decode("utf-8", "replace")
            rec = rec or rep.get("body") or ""
            ml = [x for x in rec.splitlines() if x.startswith("Machine logs:")]
            print("record line:", ml, flush=True)
            assert _call(base, "POST", "/v1/admin/reports/%s/taken" % rep["id"],
                         admin=True)[0] == 200
            zrow = None
            if new:
                assert ml, rec[:800]
                end = time.time() + 120
                while time.time() < end and zrow is None:
                    s, out = _call(base, "GET", "/v1/admin/replies", admin=True)
                    for r in out.get("rows") or []:
                        if r["id"] == rep["id"] and any(
                                f["name"] == "machine-logs.zip" for f in r["files"]):
                            zrow = r
                    time.sleep(1)
                assert zrow, "the machine's logs never followed the report"
                f = next(f for f in zrow["files"] if f["name"] == "machine-logs.zip")
                data = base64.b64decode(f["b64"])
                z = zipfile.ZipFile(io.BytesIO(data))
                assert z.testzip() is None
                names = z.namelist()
                print("follow-up:", repr(zrow["message"]), "| file", f["name"], f["type"],
                      len(data), "bytes,", len(names), "entries", flush=True)
                for n in names:
                    print("   ", n, z.getinfo(n).file_size, flush=True)
                assert "report.txt" in names and "README.txt" in names, names
                hist = [n for n in names if "pad_history" in n or n.startswith("history/")]
                assert hist, names
                print("report.txt:", z.read("report.txt").decode("utf-8", "replace")[:600],
                      flush=True)
                with open(os.path.join(out_dir, prefix + "machine-logs.zip"), "wb") as fz:
                    fz.write(data)
                time.sleep(4)
                waiting = _machine(url).get("waiting")
                print("still waiting to go:", waiting, flush=True)

            # opened again, the machine off
            st.stop()
            page.reload()
            page.wait_for_function("window.__padReady === true", timeout=60000)
            time.sleep(1)
            page.locator("button.sx-rep-btn").first.click()
            page.wait_for_selector(".sx-report textarea", timeout=20000)
            if new:
                m = _wait_machine(url, lambda m: m.get("state") == "off", 60)
                print("machine off:", {k: m.get(k) for k in ("state", "include", "kept")},
                      flush=True)
                assert not m["include"] and m["kept"]
                time.sleep(1.5)
                page.locator(".sx-report").first.screenshot(
                    path=os.path.join(out_dir, prefix + "report_off.png"))
                page.locator(".sx-report").get_by_text(
                    "Include what this computer kept").first.click()
                m = _wait_machine(url, lambda m: m.get("bundle") and not m.get("busy"), 60)
                print("PC copy:", m["bundle"], flush=True)
                assert m["bundle"]["source"] == "pc"
            else:
                time.sleep(1.5)
                page.locator(".sx-report").first.screenshot(
                    path=os.path.join(out_dir, prefix + "report_off.png"))
            browser.close()
        print("END TO END: OK", flush=True)
    finally:
        if proc is not None:
            proc.terminate()
            try:
                proc.wait(10)
            except Exception:                               # noqa: BLE001
                proc.kill()
        st.stop()
        wk.terminate()
        shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    main()
