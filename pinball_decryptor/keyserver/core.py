"""PAD's key server: this PC lends its JJP security keys to machines and
other PCs on the network (PAD-1936).

The keys (purple Sentinel HL, one per title) stay plugged into one always-on
PC.  usbipd-win, a Windows service that runs whether PAD does or not, does
the USB work.  What this adds:

* which key belongs to which game.  Every Sentinel key has the same hardware
  id and no serial number, so Windows can only tell them apart by the USB
  port they sit in.  The owner names each key's game once; the name is kept
  for that port.
* a DIRECTORY (one UDP port): a machine asks "who has the key for
  GunsNRoses?" and is told this PC's bus id for it, or who is using it.  The
  machine side is tools/jjp_emu/padkeyclient.py.
* who is using each key right now, from usbipd's own state.

Nothing here needs the PAD window: ``python -m pinball_decryptor.keyserver``
(or the installed app with ``--key-server``) runs it in the notification
area.  One key serves one user at a time; that is the key's own rule.
"""

import base64
import ipaddress
import json
import os
import re
import socket
import subprocess
import sys
import threading
import time

from ..core import config
from ..plugins.jjp.config import KNOWN_GAMES

USBIP_PORT = 3240
DIR_PORT = 3241
KEY_HWID = "VID_0529&PID_0001"
FIREWALL_RULE = "PAD key server"
LABELS_FILE = os.path.join(os.path.dirname(config.SETTINGS_FILE),
                           "jjp_key_server.json")
#: GAMENAME as each title's own setenv.sh spells it -> the name people know.
GAMES = dict(KNOWN_GAMES)
GAMES.update({
    "HarryPotter": "Harry Potter",
    "Sonic": "Sonic the Hedgehog",
    "Pirates": "Pirates of the Caribbean",
    "DialedIn": "Dialed In!",
    "ToyStory": "Toy Story 4",
    "WizardOfOz": "The Wizard of Oz",
})
_CREATE_FLAGS = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0


def norm(game):
    """Game names compared loosely: "The Godfather" is "Godfather"."""
    s = re.sub(r"[^a-z0-9]", "", str(game or "").lower())
    return s[3:] if s.startswith("the") and len(s) > 5 else s


def display(game):
    for k, v in GAMES.items():
        if norm(k) == norm(game):
            return v
    return str(game or "")


class Key:
    """One security key plugged into this PC."""

    def __init__(self, instance, busid, shared, client):
        self.instance, self.busid = instance, busid
        self.shared, self.client = shared, client
        self.game = ""

    def __repr__(self):
        return "Key(%s %s %s)" % (self.busid, self.game or "?",
                                  self.client or "free")


def usbipd_path():
    for base in (os.environ.get("ProgramFiles", r"C:\Program Files"),
                 os.environ.get("ProgramW6432", "")):
        p = os.path.join(base, "usbipd-win", "usbipd.exe") if base else ""
        if p and os.path.isfile(p):
            return p
    return None


def _run(args, timeout=30):
    out = subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                         timeout=timeout, creationflags=_CREATE_FLAGS)
    return out.returncode, out.stdout.decode("utf-8", "replace").strip()


def parse_state(text):
    """``usbipd state``'s JSON -> the keys plugged in, by bus id."""
    try:
        devices = json.loads(text).get("Devices") or []
    except (ValueError, AttributeError):
        return []
    out = []
    for d in devices:
        inst = str(d.get("InstanceId") or "")
        if KEY_HWID not in inst.upper() or not d.get("BusId"):
            continue
        out.append(Key(inst, str(d["BusId"]), bool(d.get("PersistedGuid")),
                       str(d.get("ClientIPAddress") or "")))
    return sorted(out, key=lambda k: [int(n) if n.isdigit() else 0
                                      for n in k.busid.split("-")])


def read_keys(run=_run):
    """The keys plugged in now, or None when usbipd cannot be asked."""
    exe = usbipd_path()
    if not exe:
        return None
    try:
        rc, text = run([exe, "state"])
    except (OSError, subprocess.SubprocessError):
        return None
    return parse_state(text) if rc == 0 else None


# --------------------------------------------------------------------- labels
def load_labels(path=None):
    try:
        with open(path or LABELS_FILE, encoding="utf-8") as f:
            data = json.load(f)
        return {str(k): str(v) for k, v in (data.get("keys") or {}).items()}
    except (OSError, ValueError, AttributeError):
        return {}


def save_labels(labels, path=None):
    path = path or LABELS_FILE
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump({"keys": labels}, f, indent=1)
    os.replace(tmp, path)


# ------------------------------------------------------------------ who has it
def local_addresses():
    out = set()
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None,
                                       socket.AF_INET):
            out.add(info[4][0])
    except OSError:
        pass
    return out


def is_this_pc(ip, local=None):
    """usbipd names its client by address.  WSL on this PC is this PC: its
    address is on the same virtual network as one of ours."""
    try:
        a = ipaddress.ip_address(ip)
    except ValueError:
        return False
    if a.is_loopback:
        return True
    for mine in (local_addresses() if local is None else local):
        if ip == mine:
            return True
        try:
            if a in ipaddress.ip_network(mine + "/20", strict=False) \
                    and ipaddress.ip_address(mine) in \
                    ipaddress.ip_network("172.16.0.0/12"):
                return True
        except ValueError:
            continue
    return False


def local_peer(addr):
    """Only the local network gets an answer."""
    try:
        ip = ipaddress.ip_address(addr.split("%")[0])
    except ValueError:
        return False
    return ip.is_private or ip.is_loopback or ip.is_link_local


class Directory:
    """What the key server knows, and the UDP port machines ask."""

    HELLO_KEEP = 7 * 24 * 3600

    def __init__(self, labels_path=None, read=read_keys, local=None):
        self.labels_path = labels_path
        self.labels = load_labels(labels_path)
        self._read, self._local = read, local
        self.keys = []
        self.usbipd = True
        self.hellos = {}            # ip -> {"name", "game", "t"}
        self.asked = {}             # norm(game) -> {"game", "name", "ip", "t"}
        self.lock = threading.Lock()
        self.sock = None
        self.on_show = None         # a second start asks the first to show
        self.on_view = None         # PAD's Key Server tab asks what the window shows
        self.on_quit = None         # ...and can stop the key server

    # -- state
    def refresh(self):
        keys = self._read()
        with self.lock:
            self.usbipd = keys is not None
            for k in keys or []:
                k.game = self.labels.get(k.instance, "")
            self.keys = keys or []
        return self.keys

    def set_game(self, instance, game):
        with self.lock:
            if game:
                self.labels[instance] = game
            else:
                self.labels.pop(instance, None)
            for k in self.keys:
                if k.instance == instance:
                    k.game = game
            save_labels(self.labels, self.labels_path)

    def key_for(self, game):
        for k in self.keys:
            if k.game and norm(k.game) == norm(game):
                return k
        return None

    def user(self, key):
        """Who has *key*, in words, or "" when it is free."""
        ip = key.client
        if not ip:
            return ""
        if is_this_pc(ip, self._local):
            return "This PC (PAD's emulator)"
        h = self.hellos.get(ip)
        if h:
            what = display(h.get("game")) or "JJP"
            return "The %s machine (%s, %s)" % (what, h.get("name") or "?", ip)
        return "A PC or machine at %s" % ip

    def waiting(self):
        """Machines that asked in the last minute for a game no key here is
        named for: the window says so, so the owner can name the key."""
        now = time.time()
        with self.lock:
            return [a for a in self.asked.values()
                    if now - a["t"] < 60 and not self.key_for(a["game"])]

    def game_choices(self):
        """Games to offer for a key: the known titles, plus any a machine
        asked for under a name not in the list."""
        out = dict(GAMES)
        for a in self.asked.values():
            if not any(norm(a["game"]) == norm(k) for k in out):
                out[a["game"]] = a["game"]
        return out

    # -- the wire
    def answer(self, msg, ip):
        """The reply to one request, or None for no reply."""
        if not isinstance(msg, dict) or msg.get("pad_keys") != 1:
            return None
        if msg.get("show"):
            if is_this_pc(ip, self._local) and self.on_show:
                self.on_show()
            return {"pad_keys": 1, "shown": 1}
        if msg.get("local"):
            # PAD's own tab on this PC: never answered to the network
            if not is_this_pc(ip, self._local):
                return None
            what = msg["local"]
            if what == "view":
                return {"pad_keys": 1,
                        "view": self.on_view() if self.on_view else None}
            if what == "name":
                self.set_game(str(msg.get("key") or ""),
                              str(msg.get("game") or ""))
                return {"pad_keys": 1, "ok": 1}
            if what == "quit" and self.on_quit:
                self.on_quit()
                return {"pad_keys": 1, "ok": 1}
            return None
        game = str(msg.get("game") or "")[:64]
        name = str(msg.get("name") or "")[:64]
        now = time.time()
        with self.lock:
            self.hellos[ip] = {"name": name, "game": game, "t": now}
            for old in [i for i, h in self.hellos.items()
                        if now - h["t"] > self.HELLO_KEEP]:
                del self.hellos[old]
            if game:
                self.asked[norm(game)] = {"game": game, "name": name,
                                          "ip": ip, "t": now}
            key = self.key_for(game) if game else None
            reply = {"pad_keys": 1, "name": socket.gethostname(),
                     "port": USBIP_PORT, "busid": "", "state": "none",
                     "user": ""}
            if key:
                reply["busid"] = key.busid
                if not key.shared:
                    reply["state"] = "unshared"
                elif key.client and key.client != ip:
                    reply["state"], reply["user"] = "used", self.user(key)
                else:
                    reply["state"] = "free"
        return reply

    def open(self, port=DIR_PORT, host="0.0.0.0"):
        """Listen.  False when another key server already does."""
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        if sys.platform == "win32":
            s.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        try:
            s.bind((host, port))
        except OSError:
            s.close()
            return False
        s.settimeout(1.0)
        self.sock = s
        return True

    def serve_once(self):
        try:
            data, (ip, port) = self.sock.recvfrom(4096)
        except (socket.timeout, ConnectionError):
            return
        if not local_peer(ip):
            return
        try:
            reply = self.answer(json.loads(data.decode("utf-8", "replace")), ip)
        except ValueError:
            return
        if reply is not None:
            try:
                self.sock.sendto(json.dumps(reply).encode(), (ip, port))
            except OSError:
                pass

    def serve(self, stop, every=2.0):
        """Answer machines and keep the keys' state fresh until *stop*."""
        last = 0.0
        while not stop.is_set():
            if time.time() - last >= every:
                self.refresh()
                last = time.time()
            self.serve_once()

    def close(self):
        if self.sock:
            self.sock.close()
            self.sock = None


def ask_local(what, port=None, timeout=1.5, **more):
    """Ask the key server running on this PC: *what* "view", "name" (key=,
    game=) or "quit".  -> its reply, or None when none is running."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.settimeout(timeout)
        s.sendto(json.dumps(dict(more, pad_keys=1, local=what)).encode(),
                 ("127.0.0.1", port or DIR_PORT))
        reply = json.loads(s.recvfrom(65535)[0].decode("utf-8", "replace"))
        return reply if isinstance(reply, dict) else None
    except (OSError, ValueError):
        return None
    finally:
        s.close()


def ask_show(port=DIR_PORT):
    """Tell the key server already running to show its window."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.settimeout(1.0)
        s.sendto(json.dumps({"pad_keys": 1, "show": 1}).encode(),
                 ("127.0.0.1", port))
        s.recvfrom(1024)
        return True
    except OSError:
        return False
    finally:
        s.close()


# -------------------------------------------------------------------- actions
def firewall_open(run=_run):
    """Does Windows let machines ask the directory?"""
    try:
        rc, _out = run(["netsh", "advfirewall", "firewall", "show", "rule",
                        "name=" + FIREWALL_RULE])
    except (OSError, subprocess.SubprocessError):
        return False
    return rc == 0


def share_cmd(busids, firewall=True):
    """One elevated PowerShell that shares each key's USB port with usbipd
    and lets the local network ask the directory.  None without usbipd."""
    exe = usbipd_path()
    if not exe:
        return None
    ps = ("$p = Start-Process -FilePath powershell.exe -ArgumentList "
          "'-NoProfile','-NonInteractive','-EncodedCommand','%s' -Verb RunAs "
          "-WindowStyle Hidden -Wait -PassThru; exit $p.ExitCode"
          % base64.b64encode(
              share_script(exe, busids, firewall).encode("utf-16-le")).decode())
    return ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", ps]


def share_script(exe, busids, firewall=True):
    """What the elevated PowerShell runs.  It exits with the first failing
    bind's exit code."""
    steps = ["& '%s' bind --busid %s; if ($LASTEXITCODE) { exit $LASTEXITCODE }"
             % (exe.replace("'", "''"), b)
             for b in busids if re.fullmatch(r"[0-9]+(-[0-9]+)+", b)]
    if firewall:
        steps.append(
            "netsh advfirewall firewall delete rule name='%s' | Out-Null; "
            "netsh advfirewall firewall add rule name='%s' dir=in action=allow "
            "protocol=UDP localport=%d remoteip=localsubnet | Out-Null; "
            "exit $LASTEXITCODE" % (FIREWALL_RULE, FIREWALL_RULE, DIR_PORT))
    return "\n".join(steps) + "\n"


def share(busids, firewall=True, run=_run):
    """-> (ok, what Windows said)."""
    cmd = share_cmd(busids, firewall)
    if not cmd:
        return False, "usbipd-win is not installed"
    try:
        rc, out = run(cmd, timeout=120)
    except (OSError, subprocess.SubprocessError) as e:
        return False, str(e)
    return rc == 0, out


def take_back(busid, run=_run):
    """Take a key away from whoever has it (usbipd detach)."""
    exe = usbipd_path()
    if not exe:
        return False, "usbipd-win is not installed"
    try:
        rc, out = run([exe, "detach", "--busid", busid])
    except (OSError, subprocess.SubprocessError) as e:
        return False, str(e)
    return rc == 0, out


# ----------------------------------------------------------- start with Windows
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_NAME = "PAD Key Server"


def start_command(hidden=True):
    """The command that starts the key server by itself: *hidden*, in the
    notification area only, or with its window."""
    cmd = _start_command()
    return cmd if hidden else cmd[:-len(" --hidden")]


def _start_command():
    if getattr(sys, "frozen", False):
        return '"%s" --key-server --hidden' % sys.executable
    exe = sys.executable
    w = os.path.join(os.path.dirname(exe), "pythonw.exe")
    exe = w if os.path.isfile(w) else exe
    # PAD-1949: pythonw.exe under the key server's own name and icon, which
    # is what Windows shows for its tray icon and in Task Manager (the
    # Windows build makes it; a checkout or a quarantined copy has none)
    from . import winexe
    exe = winexe.beside(exe) or exe
    # the app's own start script, beside the package in an installed app and
    # in a checkout alike: it puts the package on the path from any folder
    pyw = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__)))), "Pinball Asset Decryptor.pyw")
    if os.path.isfile(pyw):
        return '"%s" "%s" --key-server --hidden' % (exe, pyw)
    return '"%s" -m pinball_decryptor.keyserver --hidden' % exe


def starts_with_windows():
    if sys.platform != "win32":
        return False
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            return bool(winreg.QueryValueEx(k, RUN_NAME)[0])
    except OSError:
        return False


def refresh_start_with_windows():
    """Bring a sign-in start written by an older version up to date: one
    from before PAD-1949 starts the key server as pythonw.exe, which Windows
    lists as "Python".  True when it changed anything."""
    if sys.platform != "win32":
        return False
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            current = winreg.QueryValueEx(k, RUN_NAME)[0]
    except OSError:
        return False
    if not current or current == start_command():
        return False
    try:
        set_start_with_windows(True)
    except OSError:
        return False
    return True


def set_start_with_windows(on):
    if sys.platform != "win32":
        return False
    import winreg
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
        if on:
            winreg.SetValueEx(k, RUN_NAME, 0, winreg.REG_SZ, start_command())
        else:
            try:
                winreg.DeleteValue(k, RUN_NAME)
            except OSError:
                pass
    return True
