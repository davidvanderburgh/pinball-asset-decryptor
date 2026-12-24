"""PAD-2330: what this computer last sent to each machine, so the next Send knows what is on its card without reading it.

A Send to a machine that has been switched off since the last one read gigabytes off its card before the first byte
went: every game file the image has at the same size (the machine's own record, ``HashCache``, can't vouch for them
across a power-off), and the 64 KB pieces of every file to change (which nothing remembered).  This is the PC's copy
of both, taken when a Send has checked them on the machine.

It is a HINT, as the record of written cards is (``rawdevice.CardRecord``): it only says where to look.  A file is
looked up only while its size, mtime, inode and ctime are what they were, and since a card patched on a computer keeps
all four, whatever is decided from it is checked on the machine before the Send ends: a file to change is hashed whole
once written, one that needn't change is read while the rest is sent (``remote_send._Unread``).  A wrong record costs
time, never a wrong card.

One file per machine, named for a hash of its host key: no address, name or key is in it."""

import contextlib
import hashlib
import json
import os
import sys

from . import send_pieces

#: machines remembered (the newest first).  A record is about 5 MB for 16 GB of game files
KEEP = 6
SUFFIX = ".machine"
_SHA1 = 20


def full_compare():
    """True when ``PAD_SEND_FULL_COMPARE=1``: a Send reads the machine's files as if it had never sent to it."""
    return os.environ.get("PAD_SEND_FULL_COMPARE", "").strip() not in ("", "0")


def folder():
    """Where the records are: ``PAD_MACHINE_RECORD`` if set, else this computer's own app data."""
    p = os.environ.get("PAD_MACHINE_RECORD", "").strip()
    if p:
        return p
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    elif sys.platform == "darwin":
        base = os.path.expanduser("~/Library/Application Support")
    else:
        base = os.environ.get("XDG_STATE_HOME") or os.path.expanduser("~/.local/state")
    return os.path.join(base, "pinball_decryptor", "machine_sends")


def pieces_in(size):
    return (size + send_pieces.PIECE - 1) // send_pieces.PIECE


class MachineRecord:
    """One machine's game files as the last Send left them: ``files`` = ``{path: ((size, mtime, inode, ctime), sha1
    hex, the sha1s of its 64 KB pieces as bytes)}``."""

    def __init__(self, identity, mounts):
        """*identity*: the machine's host key, ``(kind, base64)``.  *mounts*: its partitions (``boot_info``); a
        record of others (a multi-boot card's other game) isn't used."""
        name = hashlib.sha256(" ".join(identity).encode("utf-8")).hexdigest()[:40]
        self.path = os.path.join(folder(), name + SUFFIX)
        self.mounts = dict(mounts)
        self.files = {}
        try:
            self.files = self._read()
        except (OSError, ValueError, TypeError, KeyError, AttributeError):
            pass                                        # none, or not one PAD can read: nothing remembered

    def _read(self):
        with open(self.path, "rb") as f:
            head = json.loads(f.readline().decode("utf-8"))
            blob = f.read()
        if head["v"] != 1 or head["mounts"] != self.mounts:
            return {}
        out, at = {}, 0
        for path, size, mtime, ino, ctime, sha1 in head["files"]:
            n = pieces_in(size) * _SHA1
            out[path] = ((size, mtime, ino, ctime), str(sha1), blob[at:at + n])
            at += n
        if at != len(blob):
            raise ValueError("cut short")
        return out

    def get(self, path, ids):
        """``(sha1, pieces)`` of *path* when the machine's file still has the *ids* it was recorded with."""
        e = self.files.get(path)
        return e[1:] if e is not None and ids is not None and e[0] == tuple(ids) else None

    def drop(self, path):
        self.files.pop(path, None)

    def note(self, path, ids, sha1, pieces):
        if len(pieces) == pieces_in(ids[0]) * _SHA1:
            self.files[path] = (tuple(ids), sha1, bytes(pieces))
        else:
            self.drop(path)

    def save(self):
        """Write it, whole or not at all, and forget the machines past :data:`KEEP`.  Never stops a Send."""
        tmp = "%s.%d.tmp" % (self.path, os.getpid())
        try:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            items = sorted(self.files.items())
            head = {"v": 1, "mounts": self.mounts, "files": [[p, *ids, sha1] for p, (ids, sha1, _b) in items]}
            with open(tmp, "wb") as f:
                f.write(json.dumps(head, separators=(",", ":")).encode("utf-8") + b"\n")
                for _p, (_ids, _sha1, pieces) in items:
                    f.write(pieces)
            os.replace(tmp, self.path)
            self._prune()
        except OSError:
            with contextlib.suppress(OSError):
                os.remove(tmp)

    def _prune(self):
        d = os.path.dirname(self.path)
        found = []
        for name in os.listdir(d):
            if name.endswith(SUFFIX):
                p = os.path.join(d, name)
                with contextlib.suppress(OSError):
                    found.append((os.path.getmtime(p), p))
        for _t, p in sorted(found, reverse=True)[KEEP:]:
            if p != self.path:
                with contextlib.suppress(OSError):
                    os.remove(p)
