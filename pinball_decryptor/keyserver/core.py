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

from .. import __version__
from ..core import config
from ..plugins.jjp.config import KNOWN_GAMES

USBIP_PORT = 3240
DIR_PORT = 3241
KEY_HWID = "VID_0529&PID_0001"
FIREWALL_RULE = "PAD key server"
LABELS_FILE = os.path.join(os.path.dirname(config.SETTINGS_FILE),
                           "jjp_key_server.json")
#: how the key server ran when an update closed it, so the updated app starts
#: it again the same way (PAD-1961)
RESTART_FILE = os.path.join(os.path.dirname(config.SETTINGS_FILE),
                            "key_server_restart.json")
#: the key servers on other PCs the owner added by hand (PAD-1960)
OTHERS_FILE = os.path.join(os.path.dirname(config.SETTINGS_FILE),
                           "jjp_key_servers.json")
#: Tailscale's addresses (carrier-grade NAT space): Python does not call them
#: private, but a PC there is as much "ours" as one on the LAN.
TAILNET = ipaddress.ip_network("100.64.0.0/10")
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


def game_of(name):
    """The key server's own name for a game named in words ("Guns N'
    Roses" -> "GunsNRoses"), else *name* as it is."""
    for k, v in GAMES.items():
        if norm(v) == norm(name) or norm(k) == norm(name):
            return k
    return str(name or "")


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


def host_is_this_pc(host):
    """Is *host* (a name or an address) this PC?"""
    h = str(host or "").strip().lower()
    if h in ("localhost", socket.gethostname().lower()):
        return True
    try:
        ip = socket.gethostbyname(h) if h else ""
    except OSError:
        return False
    return bool(ip) and is_this_pc(ip)


def local_peer(addr):
    """Only the local network gets an answer."""
    try:
        ip = ipaddress.ip_address(addr.split("%")[0])
    except ValueError:
        return False
    return (ip.is_private or ip.is_loopback or ip.is_link_local
            or (ip.version == 4 and ip in TAILNET))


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
        self.on_shown = None        # is the window on screen? (PAD-1961)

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

    def listing(self, asker):
        """Every key here with its game and who has it, for PAD on another
        PC (PAD-1960).  Asking is not a machine saying hello: nothing is
        remembered about the asker."""
        with self.lock:
            keys = list(self.keys)
        out = []
        for k in keys:
            user = ""
            if not k.shared:
                state = "unshared"
            elif not k.client:
                state = "free"
            elif k.client == asker:
                state = "yours"
            else:
                state = "used"
                user = ("%s itself (PAD's emulator)" % socket.gethostname()
                        if is_this_pc(k.client, self._local) else self.user(k))
            out.append({"busid": k.busid, "game": k.game, "state": state,
                        "user": user})
        return {"pad_keys": 1, "name": socket.gethostname(),
                "port": USBIP_PORT, "keys": out}

    def name_borrowed(self, busid, game, ip):
        """PAD at *ip* found which game the key it borrowed opens (PAD-2216):
        name that key.  Only the PC that has the key may name it, so nobody
        else on the network can rename the owner's keys."""
        with self.lock:
            keys = list(self.keys)
        if busid:
            keys = [k for k in keys if k.busid == busid]
        mine = [k for k in keys if k.client and (
            k.client == ip
            or (is_this_pc(ip, self._local)
                and is_this_pc(k.client, self._local)))]
        if not game or len(mine) != 1:
            return {"pad_keys": 1, "ok": 0,
                    "why": "not yours" if keys else "no such key"}
        self.set_game(mine[0].instance, game)
        return {"pad_keys": 1, "ok": 1, "game": game}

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
                # PAD-1961: the version and whether the window is showing, so
                # an updated app can tell an older key server is running and
                # start the new one the same way
                return {"pad_keys": 1,
                        "view": self.on_view() if self.on_view else None,
                        "version": __version__,
                        "shown": bool(self.on_shown and self.on_shown())}
            if what == "name":
                self.set_game(str(msg.get("key") or ""),
                              str(msg.get("game") or ""))
                return {"pad_keys": 1, "ok": 1}
            if what == "quit" and self.on_quit:
                self.on_quit()
                return {"pad_keys": 1, "ok": 1}
            return None
        if msg.get("list"):
            return self.listing(ip)
        if "name_key" in msg:
            return self.name_borrowed(str(msg.get("name_key") or ""),
                                      str(msg.get("game") or "")[:64], ip)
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


def ask_name(host, busid, game, port=DIR_PORT, timeout=1.5):
    """Tell the key server on *host* which game the key this PC borrowed
    (*busid*, or "" for its one key) opens (PAD-2216).  -> True when it
    named the key, False when it would not, None when nothing answered or
    the key server is older than this request."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.settimeout(timeout)
        s.sendto(json.dumps({"pad_keys": 1, "name_key": busid or "",
                             "game": game}).encode(), (host, port))
        reply = json.loads(s.recvfrom(65535)[0].decode("utf-8", "replace"))
    except (OSError, ValueError):
        return None
    finally:
        s.close()
    if not isinstance(reply, dict) or "ok" not in reply:
        return None
    return bool(reply.get("ok"))


def ask_list(host, port=DIR_PORT, timeout=1.5):
    """Ask the key server on another PC for its keys.  -> its reply, or None
    when nothing answers."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.settimeout(timeout)
        s.sendto(json.dumps({"pad_keys": 1, "list": 1}).encode(),
                 (host, port))
        reply = json.loads(s.recvfrom(65535)[0].decode("utf-8", "replace"))
        return reply if isinstance(reply, dict) \
            and reply.get("pad_keys") == 1 else None
    except (OSError, ValueError):
        return None
    finally:
        s.close()


def broadcasts(local=None):
    """The broadcast address of each private network this PC is on, taken
    as a /24 (the home and shop networks PAD meets)."""
    out = []
    for mine in sorted(local_addresses() if local is None else local):
        try:
            a = ipaddress.ip_address(mine)
        except ValueError:
            continue
        if a.version == 4 and a.is_private and not a.is_loopback:
            b = str(ipaddress.ip_network(mine + "/24",
                                         strict=False).broadcast_address)
            if b not in out:
                out.append(b)
    return out


def discover(port=DIR_PORT, timeout=1.0):
    """Ask the whole local network at once: {ip: reply} from every key
    server that answers.  Tailscale does not carry this; a PC there is found
    by its address (Others.add, or the Emulate tab's key server)."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    found = {}
    try:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        s.settimeout(0.2)
        ask = json.dumps({"pad_keys": 1, "list": 1}).encode()
        # Windows sends 255.255.255.255 out of one adapter only: each
        # network of ours is asked by its own broadcast address too
        for to in ["255.255.255.255"] + broadcasts():
            try:
                s.sendto(ask, (to, port))
            except OSError:
                pass
        end = time.time() + timeout
        while time.time() < end:
            try:
                data, (ip, _p) = s.recvfrom(65535)
            except socket.timeout:
                continue
            try:
                reply = json.loads(data.decode("utf-8", "replace"))
            except ValueError:
                continue
            if isinstance(reply, dict) and reply.get("pad_keys") == 1:
                found[ip] = reply
    except OSError:
        pass
    finally:
        s.close()
    return found


def load_others(path=None):
    try:
        with open(path or OTHERS_FILE, encoding="utf-8") as f:
            data = json.load(f)
        return [str(h) for h in data.get("servers") or [] if h]
    except (OSError, ValueError, AttributeError):
        return []


def save_others(hosts, path=None):
    path = path or OTHERS_FILE
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump({"servers": hosts}, f, indent=1)
    os.replace(tmp, path)


def host_of(text):
    """What the owner typed for another PC -> its address, without a port.
    ValueError with a sentence when it is not one."""
    from ..plugins.jjp import remote_key
    return remote_key.parse_server(text)[0]


def configured_server():
    """The key server the Emulate tab is set to borrow from, or ""."""
    try:
        from ..plugins.jjp import remote_key
        remote = remote_key.current()
    except Exception:                                      # noqa: BLE001
        return ""
    return remote.host if remote is not None else ""


class Others:
    """The key servers on other PCs and the keys they share (PAD-1960):
    the ones the owner added, the one the Emulate tab borrows from, and any
    that answer on the local network."""

    EVERY = 10.0

    def __init__(self, path=None, ask=None, find=None, configured=None,
                 local=None, probe=None):
        self.path = path
        # looked up when used, so a test or a proof can stand in for them
        self._ask = ask or (lambda h: ask_list(h))
        self._find = find or (lambda: discover())
        self._configured = configured or (lambda: configured_server())
        self._probe = probe or (lambda h: usbip_answers(h))
        self._local = local
        self.answers = {}           # host -> {"reply": dict|None, "t", "found"}
        self.lock = threading.Lock()
        self._checking = threading.Lock()
        self._last = 0.0

    def saved(self):
        return load_others(self.path)

    def add(self, text):
        host = host_of(text)
        hosts = self.saved()
        if host not in hosts:
            hosts.append(host)
            save_others(hosts, self.path)
        return host

    def forget(self, host):
        save_others([h for h in self.saved() if h != host], self.path)
        with self.lock:
            self.answers.pop(host, None)

    def hosts(self):
        """Who to ask, in order: added, configured, found on the network."""
        out = []
        with self.lock:
            found = [h for h, a in self.answers.items() if a.get("found")]
        for h in self.saved() + [self._configured()] + found:
            if h and h not in out and not is_this_pc(h, self._local):
                out.append(h)
        return out

    def check(self):
        """Ask every key server once (blocking, a second or two)."""
        found = {ip: r for ip, r in (self._find() or {}).items()
                 if not is_this_pc(ip, self._local)}
        now = time.time()
        with self.lock:
            for ip, reply in found.items():
                self.answers[ip] = {"reply": reply, "t": now, "found": True}
        for h in self.hosts():
            if h in found:
                continue
            reply = self._ask(h)
            # PAD-1961: silent, but is the PC itself there?  usbipd answers
            # on its own port whether PAD runs or not
            up = None if reply else bool(self._probe(h))
            with self.lock:
                old = self.answers.get(h) or {}
                self.answers[h] = {"reply": reply, "t": now, "up": up,
                                   "found": old.get("found") and bool(reply)}
        self._last = time.time()

    def check_soon(self, every=None):
        """Ask again in the background when the last look is *every* seconds
        old.  Never blocks."""
        if time.time() - self._last < (self.EVERY if every is None else every):
            return
        if not self._checking.acquire(blocking=False):
            return

        def run():
            try:
                self.check()
            finally:
                self._checking.release()
        threading.Thread(target=run, daemon=True,
                         name="pad-keyserver-others").start()

    def rows(self):
        """Each other PC, as the windows show it."""
        saved = self.saved()
        configured = self._configured()
        with self.lock:
            answers = dict(self.answers)
        out = []
        for h in self.hosts():
            a = answers.get(h)
            reply = (a or {}).get("reply")
            name = (reply or {}).get("name") or ""
            row = {"host": h, "title": "%s (%s)" % (name, h) if name else h,
                   "saved": h in saved, "emulate": h == configured,
                   "keys": [], "note": ""}
            if a is None:
                row["note"] = "Asking…"
            elif reply is None:
                row["note"] = OTHER_SILENT_UP if a.get("up") else OTHER_SILENT
            elif not isinstance(reply.get("keys"), list):
                row["note"] = OTHER_OLD
            elif not reply["keys"]:
                row["note"] = OTHER_NO_KEYS
            for k in (reply or {}).get("keys") or []:
                if not isinstance(k, dict):
                    continue
                state = k.get("state")
                row["keys"].append({
                    "game": display(k.get("game")) or OTHER_NO_GAME,
                    "named": bool(k.get("game")),
                    "busid": str(k.get("busid") or ""),
                    "port": "USB port %s" % (k.get("busid") or "?"),
                    "status": other_status(state, k.get("user")),
                    "free": state == "free",
                    "used": state in ("used", "yours")})
            out.append(row)
        return out


OTHER_SILENT = ("No answer. That PC may be off, or its Key Server is not "
                "running or is blocked by its firewall.")
OTHER_SILENT_UP = ("That PC is on, but its Key Server does not answer. Start "
                   "the Key Server there. If it is running, open it there "
                   "and press Share keys with the network, so other PCs can "
                   "reach it.")
OTHER_OLD = ("Its key server is from an older PAD and cannot list its keys. "
             "Update PAD on that PC.")
OTHER_NO_KEYS = "No security key is plugged into that PC."
OTHER_NO_GAME = "No game picked for this key yet"


def usbip_answers(host, timeout=1.0, port=None):
    """Does *host* take a connection on usbipd's port (or *port*)?  Then the
    PC is on."""
    try:
        with socket.create_connection((host, port or USBIP_PORT),
                                      timeout=timeout):
            return True
    except OSError:
        return False


def other_status(state, user=""):
    if state == "free":
        return "Free"
    if state == "yours":
        return "In use by this PC"
    if state == "used":
        return "In use by: " + (user or "another PC")
    if state == "unshared":
        return "Not shared with the network yet"
    return "Unknown"


def key_on(reply, busid=""):
    """The key a key server's list says is at *busid* (or its one key when
    *busid* is empty), else None."""
    keys = [k for k in (reply or {}).get("keys") or [] if isinstance(k, dict)]
    if busid:
        keys = [k for k in keys if k.get("busid") == busid]
    return keys[0] if len(keys) == 1 else None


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
    return rc == 0 and "100.64.0.0" in str(_out)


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
            "protocol=UDP localport=%d remoteip=localsubnet,%s | Out-Null; "
            "exit $LASTEXITCODE" % (FIREWALL_RULE, FIREWALL_RULE, DIR_PORT,
                                    TAILNET))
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


# ------------------------------------------------------------ across updates
# PAD-1961.  The key server is a program of its own and outlives the app, so
# an update left it running the old version's code (David's ran v1.730's for
# a day after v1.731 added "Keys on other PCs").  Worse, the in-place update
# renames the app's folder to <app>.old under it, and Windows keeps a tray
# icon's shown/hidden choice per executable path: an icon from the .old path
# was a new icon, hidden.  So an update's close quits it and notes how it
# ran, and the updated app starts it again from the installed path; an app
# that finds an older one running (an update from a version without this)
# swaps it for its own.

CREATE_FLAGS = 0x08000000 if sys.platform == "win32" else 0     # no console


def _version_tuple(text):
    try:
        return tuple(int(p) for p in str(text).split("."))
    except ValueError:
        return ()


def _start(hidden, popen=None):
    (popen or subprocess.Popen)(start_command(hidden=hidden),
                                creationflags=CREATE_FLAGS, close_fds=True)


def _gone(ask, wait=10.0):
    """Wait for the key server that was asked to quit to stop answering."""
    end = time.time() + wait
    while time.time() < end:
        if ask("view", timeout=0.5) is None:
            return True
        time.sleep(0.25)
    return False


def quit_for_update(ask=None, path=None):
    """An update's close: quit the key server running on this PC and note
    whether its window was showing.  -> a line for the log, or None when
    none is running."""
    ask = ask or ask_local
    reply = ask("view")
    if reply is None:
        return None
    path = path or RESTART_FILE
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"hidden": not reply.get("shown")}, f)
    except OSError:
        return None             # nothing would start it again: leave it be
    ask("quit")
    return ("Closed the Key Server for the update. The updated app starts "
            "it again.")


def restart_after_update(version=None, ask=None, popen=None, path=None):
    """The updated app's start: bring the key server back on this version.
    A note from the update's close starts it again as it was; a key server
    of an older version still running (no note: the version that updated
    did not know to close it) is quit and started again the same way, its
    window shown only if it was.  -> a line for the log, or None."""
    ask = ask or ask_local
    version = version or __version__
    path = path or RESTART_FILE
    note = None
    try:
        with open(path, encoding="utf-8") as f:
            note = json.load(f)
    except (OSError, ValueError):
        pass
    try:
        os.remove(path)
    except OSError:
        pass
    reply = ask("view")
    if reply is None:
        if not isinstance(note, dict):
            return None
        try:
            _start(bool(note.get("hidden", True)), popen)
        except OSError as e:
            return "Couldn't start the Key Server again after the update: %s" % e
        return "Started the Key Server again after the update."
    theirs = reply.get("version") or ""
    if theirs and _version_tuple(theirs) >= _version_tuple(version):
        return None
    ask("quit")
    if not _gone(ask):
        return ("The Key Server is still running v%s. Quit it from its icon "
                "and start it again to update it." % (theirs or "older"))
    try:
        _start(not reply.get("shown"), popen)
    except OSError as e:
        return "Couldn't start the Key Server again after the update: %s" % e
    return ("Restarted the Key Server on v%s (it was running %s)."
            % (version, "v" + theirs if theirs else "an older version"))


# ------------------------------------------------------------ the tray icon
NOTIFY_KEY = r"Control Panel\NotifyIconSettings"


def _icon_records(winreg):
    """Windows 11's record of each tray icon it has seen: (subkey name,
    ExecutablePath, InitialTooltip, IsPromoted or None)."""
    out = []
    try:
        root = winreg.OpenKey(winreg.HKEY_CURRENT_USER, NOTIFY_KEY)
    except OSError:
        return out
    with root:
        i = 0
        while True:
            try:
                name = winreg.EnumKey(root, i)
            except OSError:
                break
            i += 1
            try:
                with winreg.OpenKey(root, name) as k:
                    vals = {}
                    for v in ("ExecutablePath", "InitialTooltip",
                              "IsPromoted"):
                        try:
                            vals[v] = winreg.QueryValueEx(k, v)[0]
                        except OSError:
                            vals[v] = None
            except OSError:
                continue
            out.append((name, str(vals["ExecutablePath"] or ""),
                        str(vals["InitialTooltip"] or ""), vals["IsPromoted"]))
    return out


def _same_exe(record_path, exe):
    """Windows writes the path with a known folder's id in front of it
    ({6D809377-...}\\Pinball Asset Decryptor\\...): compare what follows."""
    tail = re.sub(r"^\{[0-9A-Fa-f-]+\}", "", record_path)
    return bool(tail) and os.path.normcase(exe).endswith(os.path.normcase(tail))


#: the key server's tray icon as the user last left it: shown or not, and the
#: executable it was for (PAD-1961)
ICON_FILE = os.path.join(os.path.dirname(config.SETTINGS_FILE),
                         "key_server_icon.json")


def load_icon_choice(path=None):
    try:
        with open(path or ICON_FILE, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) and data.get("exe") else None
    except (OSError, ValueError):
        return None


def save_icon_choice(exe, shown, path=None):
    path = path or ICON_FILE
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"exe": exe, "shown": bool(shown)}, f)
        os.replace(tmp, path)
    except OSError:
        pass


def icon_to_promote(records, exe, tooltip, choice=None):
    """The record of *exe*'s icon to mark shown, or None.

    Windows keeps "shown" per executable path, so a new path is a new icon,
    hidden.  *choice* is the user's last one (:func:`load_icon_choice`): it
    was "shown" for another path, so show it at this one too.  Without one
    (a key server from before PAD-1961 kept none) the key server's icons at
    other paths say: shown at some (an older exe name, a .old folder) and
    hidden at none.  The same path is Windows' own business either way: it
    kept the user's choice for it."""
    ours = [r for r in records if r[2] == tooltip]
    mine = [r for r in ours if _same_exe(r[1], exe)]
    if len(mine) != 1 or mine[0][3] == 1:
        return None
    if choice is not None:
        if os.path.normcase(str(choice.get("exe"))) == os.path.normcase(exe):
            return None
        return mine[0][0] if choice.get("shown") else None
    others = [r[3] for r in ours if not _same_exe(r[1], exe)]
    if 1 in others and 0 not in others:
        return mine[0][0]
    return None


def keep_icon_shown(tooltip, exe=None, wait=60.0, winreg=None, path=None,
                    stop=None, every=30.0):
    """PAD-1961: David showed the key server's icon on the taskbar, and it
    went back into the hidden icons whenever its executable path changed
    (the .old folder an update renames, PAD-1949's new exe name), because
    Windows keeps that choice per path.  Carry "shown" over to this path,
    then keep noting what the user picks for it (every *every* seconds
    until *stop* is set; once without *stop*).  Explorer makes the record
    when the icon first appears, so wait for it.  True when it marked it.

    It cannot be read off the record alone: Explorer writes IsPromoted=0 for
    a live icon by itself, so a 0 is not always the user's choice."""
    if sys.platform != "win32" and winreg is None:
        return False
    if winreg is None:
        import winreg
    exe = os.path.abspath(exe or sys.executable)
    end = time.time() + wait

    def mine(records):
        got = [r for r in records if r[2] == tooltip and _same_exe(r[1], exe)]
        return got[0] if len(got) == 1 else None

    while True:
        records = _icon_records(winreg)
        if mine(records):
            break
        if time.time() >= end:
            return False
        time.sleep(2.0)
    marked = False
    name = icon_to_promote(records, exe, tooltip, load_icon_choice(path))
    if name:
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                                NOTIFY_KEY + "\\" + name, 0,
                                winreg.KEY_SET_VALUE) as k:
                winreg.SetValueEx(k, "IsPromoted", 0, winreg.REG_DWORD, 1)
            marked = True
        except OSError:
            pass
    while True:
        rec = mine(_icon_records(winreg))
        if rec:
            save_icon_choice(exe, rec[3] == 1, path)
        if stop is None or stop.wait(every):
            return marked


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
