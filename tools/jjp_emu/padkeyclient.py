#!/usr/bin/env python3
"""PAD key client: a JJP machine borrows its security key from a PC on the
same network (PAD-1936).

WHAT.  The reverse of padkeyshare.py.  The purple keys live in one always-on
PC (PAD's key server: usbipd-win plus a small directory that knows which key
belongs to which game).  This runs on the machine, put there by a key server
stick (pinball_decryptor/plugins/jjp/keyclient.py).  It asks the PC for this
game's key and attaches it over USB/IP, so the machine's own system sees a
key in one of its USB ports and the game starts as it always does.

It is the client half of ``usbip attach``, which no JJP image ships: one
request to the server, then the connection is handed to the kernel
(vhci-hcd.ko, which every JJP Ubuntu image ships).

A KEY IN THE MACHINE WINS.  With a real key plugged into the machine nothing
is borrowed.  Without one, the game's own launcher (scripts/rungame.sh)
shows "SECURITY KEY MISSING ... Game will rescan" every few seconds until
the borrowed key is there, then the game starts by itself.

ONE KEY, ONE USER.  While PAD on the PC (or another machine) has the key,
this waits and asks again.  If the PC goes away mid-game the key goes with
it, exactly as if it were pulled out.

FINDING THE PC.  The machine asks the network "who has the key for
<game>?" (one UDP broadcast on the directory port) and the key server
answers, so no address is typed and a PC whose address changes is found
again.  ``--server`` names a PC to ask directly as well; with a plain USB/IP
server and no directory, the only key it offers (or ``--busid``) is taken.

Python 3.9 standard library only: that is what the machine has.
``python3 padkeyclient.py --log FILE`` runs it; the stick's hook starts it
once per boot.
"""

import argparse
import json
import os
import signal
import socket
import struct
import sys
import time

VERSION = 0x0111                 # USB/IP protocol 1.1.1
OP_REQ_DEVLIST, OP_REP_DEVLIST = 0x8005, 0x0005
OP_REQ_IMPORT, OP_REP_IMPORT = 0x8003, 0x0003
ST_OK, ST_NA, ST_DEV_BUSY, ST_NODEV = 0, 1, 2, 4
PORT = 3240                      # USB/IP
DIR_PORT = 3241                  # PAD key server's directory (UDP)
KEY_IDS = ("0529", "0001")       # every HASP / Sentinel key
KEY_VID, KEY_PID = 0x0529, 0x0001
SYS = "/sys/bus/usb"
VHCI = "/sys/devices/platform/vhci_hcd.0"
SETENV = "/jjpe/gen1/setenv.sh"
#: struct usbip_usb_device without its interfaces
DEV_FMT = "!256s32sIIIHHHBBBBBB"
DEV_LEN = struct.calcsize(DEV_FMT)
#: vhci port states: 4 free, 6 a device attached
VDEV_FREE = 4
SPEED_SUPER = 5
ASK_EVERY = 3.0                  # seconds between tries while there is no key
HELLO_EVERY = 30.0               # "still using it", so the PC can name us

_log_file = None
_last = [None]


def log(msg):
    """One line per CHANGE: a machine waiting an hour for the PC writes the
    reason once, not twelve hundred times."""
    if msg == _last[0]:
        return
    _last[0] = msg
    line = "%s padkeyclient: %s\n" % (time.strftime("%F %T"), msg)
    try:
        if _log_file:
            with open(_log_file, "a") as f:
                f.write(line)
        else:
            sys.stderr.write(line)
    except OSError:
        pass


def _read(path, default=""):
    try:
        with open(path) as f:
            return f.read().strip()
    except OSError:
        return default


# ---------------------------------------------------------------- the machine
def game_name(setenv=SETENV):
    """The title this machine runs, as its own setenv.sh names it."""
    for line in _read(setenv).splitlines():
        line = line.strip()
        if line.startswith("export "):
            line = line[7:].strip()
        if line.startswith("GAMENAME="):
            return line.split("=", 1)[1].strip().strip("'\"")
    return ""


def keys(root=SYS):
    """(real, borrowed): bus ids of the keys plugged into the machine itself
    and of the ones attached over the network."""
    real, borrowed = [], []
    base = root + "/devices"
    try:
        names = os.listdir(base)
    except OSError:
        return real, borrowed
    for n in sorted(names):
        if ":" in n or n.startswith("usb"):
            continue
        d = os.path.join(base, n)
        if (_read(d + "/idVendor"), _read(d + "/idProduct")) != KEY_IDS:
            continue
        (borrowed if "vhci_hcd" in os.path.realpath(d) else real).append(n)
    return real, borrowed


def free_port(speed, vhci=VHCI):
    """A free port of the network USB hub, or None.  The status file reads
    ``hub port sta spd dev sockfd local_busid``, one line per port."""
    want = "ss" if speed >= SPEED_SUPER else "hs"
    for line in _read(vhci + "/status").splitlines()[1:]:
        f = line.split()
        try:
            if len(f) >= 3 and f[0] == want and int(f[2]) == VDEV_FREE:
                return int(f[1])
        except ValueError:
            continue
    return None


# ------------------------------------------------------------------- the wire
def _recv(conn, n):
    buf = b""
    while len(buf) < n:
        part = conn.recv(n - len(buf))
        if not part:
            raise EOFError("the server closed the connection")
        buf += part
    return buf


def _header(conn, want):
    ver, code, st = struct.unpack("!HHI", _recv(conn, 8))
    if code != want:
        raise OSError("the server answered %04x, not %04x" % (code, want))
    return st


def parse_server(text, port=PORT):
    """"host" or "host:port" -> (host, port)."""
    text = (text or "").strip()
    if not text:
        return None
    host, _sep, p = text.partition(":")
    try:
        return host, int(p) if p else port
    except ValueError:
        return host, port


def offered(server, timeout=5):
    """Bus ids of the security keys a plain USB/IP server offers."""
    out = []
    with socket.create_connection(server, timeout=timeout) as c:
        c.sendall(struct.pack("!HHI", VERSION, OP_REQ_DEVLIST, 0))
        if _header(c, OP_REP_DEVLIST) != ST_OK:
            return out
        (count,) = struct.unpack("!I", _recv(c, 4))
        for _ in range(min(count, 64)):
            rec = struct.unpack(DEV_FMT, _recv(c, DEV_LEN))
            _recv(c, 4 * rec[13])                       # its interfaces
            if (rec[5], rec[6]) == (KEY_VID, KEY_PID):
                out.append(rec[1].split(b"\0")[0].decode("ascii", "replace"))
    return out


def borrow(server, busid, vhci=VHCI, timeout=5):
    """Attach *busid* from *server*.  -> "attached", "busy", "nokey",
    "noport" or "refused"."""
    conn = socket.create_connection(server, timeout=timeout)
    try:
        conn.sendall(struct.pack("!HHI", VERSION, OP_REQ_IMPORT, 0)
                     + busid.encode("ascii")[:31].ljust(32, b"\0"))
        st = _header(conn, OP_REP_IMPORT)
        if st == ST_DEV_BUSY:
            return "busy"
        if st == ST_NODEV:
            return "nokey"
        if st != ST_OK:
            return "refused"
        rec = struct.unpack(DEV_FMT, _recv(conn, DEV_LEN))
        busnum, devnum, speed = rec[2], rec[3], rec[4]
        port = free_port(speed, vhci)
        if port is None:
            return "noport"
        conn.settimeout(None)
        conn.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
        conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        with open(vhci + "/attach", "w") as f:
            f.write("%u %d %u %u" % (port, conn.fileno(),
                                     (busnum << 16) | devnum, speed))
        return "attached"
    finally:
        conn.close()                    # the kernel holds its own reference


# -------------------------------------------------------------- the directory
def ask_directory(game, name, servers=(), port=DIR_PORT, timeout=1.5,
                  using=""):
    """Ask PAD's key server which key is *game*'s.  -> (address, answer) or
    None.  Asked of each known server and of the whole local network."""
    msg = json.dumps({"pad_keys": 1, "game": game, "name": name,
                      "using": using}).encode()
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        s.settimeout(timeout)
        for host in list(servers) + ["255.255.255.255"]:
            try:
                s.sendto(msg, (host, port))
            except OSError:
                pass
        end = time.time() + timeout
        while time.time() < end:
            try:
                data, (addr, _p) = s.recvfrom(4096)
            except OSError:
                break
            try:
                ans = json.loads(data.decode("utf-8", "replace"))
            except ValueError:
                continue
            if isinstance(ans, dict) and ans.get("pad_keys") == 1 \
                    and "state" in ans:
                return addr, ans
    finally:
        s.close()
    return None


# ------------------------------------------------------------------ the client
class Client:
    def __init__(self, game, server=None, busid="", name="", root=SYS,
                 vhci=VHCI, dir_port=DIR_PORT, state_file=None):
        self.game, self.busid = game, busid
        self.server = server            # (host, port) typed on the stick
        self.name = name or socket.gethostname()
        self.root, self.vhci, self.dir_port = root, vhci, dir_port
        self.state_file = state_file
        self.found = _read(state_file) if state_file else ""
        self.hello_at = 0.0
        self.source = None              # (host, port) the key came from

    def _servers(self):
        out = []
        for h in ((self.server or ("",))[0], self.found):
            if h and h not in out:
                out.append(h)
        return out

    def _remember(self, addr):
        if addr == self.found or not self.state_file:
            self.found = addr
            return
        self.found = addr
        try:
            with open(self.state_file, "w") as f:
                f.write(addr + "\n")
        except OSError:
            pass

    def _target(self):
        """(server, busid) to borrow, or None after saying why not."""
        got = ask_directory(self.game, self.name, self._servers(),
                            self.dir_port)
        if got:
            addr, ans = got
            self._remember(addr)
            pc = ans.get("name") or addr
            if ans.get("state") == "none" or not ans.get("busid"):
                log("%s has no key for %s plugged in" % (pc, self.game))
                return None
            if ans.get("state") == "used":
                log("the %s key at %s is in use by %s; waiting"
                    % (self.game, pc, ans.get("user") or "someone else"))
                return None
            return (addr, int(ans.get("port") or PORT)), str(ans["busid"])
        if not self.server:
            log("no PAD key server answered on this network; asking again")
            return None
        try:
            there = offered(self.server)
        except (OSError, EOFError, struct.error) as e:
            log("%s does not answer (%s); asking again" % (self.server[0], e))
            return None
        if self.busid:
            return self.server, self.busid
        if len(there) == 1:
            return self.server, there[0]
        log("%s offers %d keys and no directory: which one is %s's is not "
            "known" % (self.server[0], len(there), self.game))
        return None

    def step(self):
        """One look.  -> "local", "borrowed", "attached" or "waiting"."""
        real, borrowed = keys(self.root)
        if borrowed:
            if time.time() - self.hello_at > HELLO_EVERY and self.source:
                self.hello_at = time.time()
                ask_directory(self.game, self.name, [self.source[0]],
                              self.dir_port, timeout=0.2, using="yes")
            return "borrowed"
        if real:
            log("a security key is plugged into this machine: nothing is "
                "borrowed")
            return "local"
        if not os.path.isdir(self.vhci):
            os.system("modprobe vhci-hcd >/dev/null 2>&1")
            if not os.path.isdir(self.vhci):
                log("this machine's system has no vhci-hcd driver")
                return "waiting"
        target = self._target()
        if not target:
            return "waiting"
        server, busid = target
        try:
            got = borrow(server, busid, self.vhci)
        except (OSError, EOFError, struct.error) as e:
            log("%s did not hand over key %s (%s); asking again"
                % (server[0], busid, e))
            return "waiting"
        if got == "attached":
            self.source, self.hello_at = server, 0.0
            log("the %s key (%s at %s) is attached; the game finds it on its "
                "next rescan" % (self.game or "security", busid, server[0]))
            return "attached"
        log({"busy": "key %s at %s is in use; waiting",
             "nokey": "%s at %s is not a shared key; asking again",
             "noport": "no free network USB port for key %s from %s",
             }.get(got, "%s at %s was refused; asking again")
            % (busid, server[0]))
        return "waiting"


def main(argv=None):
    global _log_file
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--server", default="",
                    help="the PC to ask directly as well: name or address, "
                         ":port only if its USB/IP is not on 3240")
    ap.add_argument("--busid", default="",
                    help="this game's key on a plain USB/IP server with "
                         "several keys and no directory")
    ap.add_argument("--game", default="",
                    help="default: GAMENAME in %s" % SETENV)
    ap.add_argument("--dir-port", type=int, default=DIR_PORT)
    ap.add_argument("--state", help="file that remembers the PC found")
    ap.add_argument("--log")
    ap.add_argument("--once", action="store_true", help="one look, then exit")
    a = ap.parse_args(argv)
    _log_file = a.log
    cl = Client(a.game or game_name(), parse_server(a.server), a.busid,
                dir_port=a.dir_port, state_file=a.state)
    log("borrowing the %s key from the network" % (cl.game or "security"))
    stop = []
    signal.signal(signal.SIGTERM, lambda *_: stop.append(1))
    try:
        while not stop:
            got = cl.step()
            if a.once:
                print(got)
                return 0 if got in ("local", "borrowed", "attached") else 1
            time.sleep(ASK_EVERY)
    except KeyboardInterrupt:
        pass
    log("stopped")
    return 0


if __name__ == "__main__":
    sys.exit(main())
