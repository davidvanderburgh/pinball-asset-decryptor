"""The line between PAD and PAD in the tray, over which the pages change hands (PAD-2776).

One of the two serves the phone page, the TV pages, the alerts and the rest at any time. The other one gets, in one
step, what is in memory (core/pages_state.py) and the listening socket itself: a machine's post that arrives in between
waits in that socket, so nothing is lost.

The tray listens (on this computer only) and writes where into ``tray.json`` beside the settings, with a random key that
both sides prove they know: another user of this computer can read neither. On Windows a socket is given with
``socket.share``, elsewhere over a Unix socket.

Every message is a length and its JSON. ``id`` asks for an answer, ``re`` is one. Every wait has an end."""

import base64
import hmac
import itertools
import json
import logging
import os
import secrets
import socket
import struct
import sys
import tempfile
import threading

from . import config

log = logging.getLogger(__name__)

WINDOWS = sys.platform == "win32"                           # parity: dispatch, each system gives a socket its own way
CONNECT, ANSWER = 0.5, 4.0                                  # seconds
MOST = 64 << 20                                             # the spoken names and the photos on offer go along


class LinkError(OSError):
    pass


def folder():
    return os.path.dirname(config.SETTINGS_FILE)


def run_path():
    return os.path.join(folder(), "tray.json")


def lock_path():
    return os.path.join(folder(), "tray.lock")


# ------------------------------------------------------------------------------------------------ one tray at a time
def lock(path=None):
    """The open file that says PAD is in the tray, to be kept open; None when another one has it."""
    path = path or lock_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    f = open(path, "a+b")                                   # noqa: SIM115 - its life is the program's
    try:
        f.seek(0)
        if WINDOWS:
            import msvcrt
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        f.close()
        return None
    return f


def running():
    """Whether PAD is in the tray now."""
    if not os.path.exists(lock_path()):
        return False
    try:
        f = lock()
    except OSError:
        return False
    if f is None:
        return True
    f.close()
    return False


# ------------------------------------------------------------------------------------------------ messages
def _exactly(sock, n):
    out = bytearray()
    while len(out) < n:
        got = sock.recv(n - len(out))
        if not got:
            raise LinkError("the other side is gone")
        out += got
    return bytes(out)


def _send(sock, doc, listener=None, pid=0):
    if listener is not None:
        doc = dict(doc, socket=base64.b64encode(listener.share(pid)).decode("ascii") if WINDOWS else True)
    body = json.dumps(doc).encode("utf-8")
    sock.sendall(struct.pack(">I", len(body)) + body)
    if listener is not None and not WINDOWS:
        socket.send_fds(sock, [b"s"], [listener.fileno()])


def _recv(sock):
    size, = struct.unpack(">I", _exactly(sock, 4))
    if size > MOST:
        raise LinkError("too long")
    doc = json.loads(_exactly(sock, size).decode("utf-8"))
    if not isinstance(doc, dict):
        raise LinkError("not a message")
    given = doc.pop("socket", None)
    if given is None:
        return doc, None
    if WINDOWS:
        listener = socket.fromshare(base64.b64decode(given))
    else:
        _mark, fds, _flags, _from = socket.recv_fds(sock, 1, 1)
        if not fds:
            raise LinkError("no socket came along")
        listener = socket.socket(fileno=fds[0])
    listener.setblocking(True)
    listener.set_inheritable(False)
    return doc, listener


def _proof(token, who, a, b):
    return hmac.new(token.encode(), ("%s %s %s" % (who, a, b)).encode(), "sha256").hexdigest()


def _write_private(path, doc):
    """Only this user may read it, from its first moment on (on Windows the folder already says so)."""
    tmp = "%s.%d" % (path, os.getpid())
    with open(os.open(tmp, os.O_CREAT | os.O_WRONLY | os.O_TRUNC, 0o600), "w", encoding="utf-8") as f:
        json.dump(doc, f)
    os.replace(tmp, path)


class Link:
    """One end of the line, once both sides are who they say. *heard(link, doc, listener)* answers a message, on the
    link's own thread: a dict, ``(dict, listener)`` or None. *gone(link)* is called once when the other side left."""

    def __init__(self, sock, pid, version, heard, gone):
        self.sock, self.pid, self.version, self._heard, self._gone = sock, pid, version, heard, gone
        self._sending, self._ids, self._asked = threading.Lock(), itertools.count(1), {}
        self._over = threading.Event()

    def start(self):
        self.sock.settimeout(None)
        threading.Thread(target=self._read, daemon=True, name="pad-pages-link").start()
        return self

    @property
    def over(self):
        return self._over.is_set()

    def tell(self, listener=None, **doc):
        try:
            with self._sending:
                _send(self.sock, doc, listener, self.pid)
        except (OSError, ValueError) as e:
            raise LinkError(str(e)) from e

    def ask(self, do, listener=None, timeout=ANSWER, **doc):
        """``(answer, listener or None)``. LinkError when none came in *timeout* seconds."""
        number, wait = next(self._ids), {"event": threading.Event()}
        self._asked[number] = wait
        try:
            self.tell(listener, do=do, id=number, **doc)
            if not wait["event"].wait(timeout) or "got" not in wait:
                raise LinkError("no answer")
            return wait["got"]
        finally:
            self._asked.pop(number, None)

    def close(self):
        for end in (lambda: self.sock.shutdown(socket.SHUT_RDWR), self.sock.close):
            try:
                end()
            except OSError:
                pass

    def _read(self):
        try:
            while True:
                doc, listener = _recv(self.sock)
                if "re" in doc:
                    wait = self._asked.get(doc["re"])
                    if wait is not None:
                        wait["got"] = doc, listener
                        wait["event"].set()
                    elif listener is not None:              # too late: nobody waits for it
                        listener.close()
                    continue
                self._answer(doc, listener)
        except (OSError, ValueError, KeyError, struct.error):
            pass
        finally:
            self._over.set()
            for wait in list(self._asked.values()):
                wait["event"].set()
            self.close()
            self._gone(self)

    def _answer(self, doc, listener):
        try:
            got = self._heard(self, doc, listener)
        except Exception:                                   # noqa: BLE001 - the other side is told, the line stays
            log.exception("PAD in the tray: %s", doc.get("do"))
            got = {"error": True}
        if doc.get("id") is not None:
            answer, give = got if isinstance(got, tuple) else (got or {}, None)
            self.tell(give, re=doc["id"], **answer)


# ------------------------------------------------------------------------------------------------ the tray's side
class Listener:
    """Waits for PAD's windows. *heard* and *gone* as :class:`Link`'s."""

    def __init__(self, version, heard, gone):
        self.version, self._heard, self._gone = version, heard, gone
        self.token = secrets.token_hex(32)
        self._at = ""
        if WINDOWS:
            self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            self.sock.bind(("127.0.0.1", 0))
            where = {"port": self.sock.getsockname()[1]}
        else:
            # its path may have about 100 characters: a folder of its own, which only this user may open
            self._at = os.path.join(tempfile.mkdtemp(prefix="pad-tray-", dir="/tmp"), "s")
            self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            self.sock.bind(self._at)
            where = {"path": self._at}
        self.sock.listen(4)
        _write_private(run_path(), dict(where, pid=os.getpid(), token=self.token, version=version))
        threading.Thread(target=self._accept, daemon=True, name="pad-tray-listen").start()

    def _accept(self):
        while True:
            try:
                sock, _from = self.sock.accept()
            except OSError:
                return
            threading.Thread(target=self._meet, args=(sock,), daemon=True, name="pad-tray-meet").start()

    def _meet(self, sock):
        try:
            sock.settimeout(ANSWER)
            mine, (hello, _none) = secrets.token_hex(16), _recv(sock)
            _send(sock, {"nonce": mine, "proof": _proof(self.token, "tray", hello["nonce"], mine), "pid": os.getpid(),
                         "version": self.version})
            theirs, _none = _recv(sock)
            if not hmac.compare_digest(str(theirs["proof"]), _proof(self.token, "app", hello["nonce"], mine)):
                raise LinkError("who is this?")
            link = Link(sock, int(theirs["pid"]), str(theirs.get("version")), self._heard, self._gone)
        except (OSError, ValueError, KeyError, TypeError, struct.error):
            sock.close()
            return
        link.start()

    def close(self):
        for what in (self.sock.close, lambda: os.remove(run_path())) + (
                (lambda: os.remove(self._at), lambda: os.rmdir(os.path.dirname(self._at))) if self._at else ()):
            try:
                what()
            except OSError:
                pass


# ------------------------------------------------------------------------------------------------ the app's side
def connect(version, heard, gone):
    """A :class:`Link` to PAD in the tray, or None when it is not there."""
    if not running():                                       # asking a port nobody listens on takes Windows 2 seconds
        return None
    try:
        with open(run_path(), encoding="utf-8") as f:
            at = json.load(f)
        token, pid = str(at["token"]), int(at["pid"])
        sock = socket.socket(socket.AF_INET if WINDOWS else socket.AF_UNIX, socket.SOCK_STREAM)
    except (OSError, ValueError, KeyError, TypeError):
        return None
    try:
        sock.settimeout(CONNECT)
        sock.connect(("127.0.0.1", int(at["port"])) if WINDOWS else str(at["path"]))
        sock.settimeout(ANSWER)
        mine = secrets.token_hex(16)
        _send(sock, {"nonce": mine})
        theirs, _none = _recv(sock)
        if not hmac.compare_digest(str(theirs["proof"]), _proof(token, "tray", mine, theirs["nonce"])):
            raise LinkError("another program listens there")
        _send(sock, {"proof": _proof(token, "app", mine, theirs["nonce"]), "pid": os.getpid(), "version": version})
    except (OSError, ValueError, KeyError, TypeError, struct.error):
        sock.close()
        return None
    return Link(sock, pid, str(theirs.get("version")), heard, gone).start()
