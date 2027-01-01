"""Which of the running game's files a line of the Sound and video log is (PAD-2754), for ../ap_emu/playtail.py.

The newer Jersey Jack games read and decrypt their files at power up and play them from memory, so the listener in the
game (jjpplaylog.c) can only say how long the file is and a hash of its first 4096 bytes: "/mem:<size>:<hash>". The file
is looked up in the game's own folders here. On the disk it is a little longer, by the padding in front of it, so its
length leaves only a few to decrypt the start of. The name holds whatever the user changed in the project, and for a
card that was built by PAD too.
"""
import os
import sys

REPO = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
GEN = "/jjpe/gen1"
HEAD = 4096
PAD = 1024                                      # the most padding a file has at one end
KINDS = (".wav", ".ogg", ".mp3", ".flac", ".webm", ".mp4", ".ogv", ".mkv")


def fnv(data):
    h = 14695981039346656037
    for b in data:
        h = (h ^ b) * 1099511628211 & 0xFFFFFFFFFFFFFFFF
    return h


class Plays:
    """*root* is the running game's own /: a path, or a call that gives it."""

    def __init__(self, root):
        self._root = root
        self._files = None
        self._got = {}

    def files(self):
        """``(length on the disk, path in the game)`` of every sound and clip."""
        if self._files is None:
            out, root = [], self._root() if callable(self._root) else self._root
            top = root + GEN
            try:
                titles = [d for d in sorted(os.listdir(top)) if os.path.isdir(os.path.join(top, d))]
            except OSError:
                return []
            for d in titles:
                for at, _dirs, names in os.walk(os.path.join(top, d)):
                    for n in names:
                        if n.lower().endswith(KINDS):
                            p = os.path.join(at, n)
                            try:
                                out.append((os.path.getsize(p), p[len(root):].replace(os.sep, "/"), p))
                            except OSError:
                                continue
            if not out:
                return []                       # the game's folders are not there yet: looked at again
            self._files = out
        return self._files

    def name(self, text):
        """The game's path for a "/mem:<size>:<hash>", or "" when it is none of its files (or can't be told)."""
        if text not in self._got:
            try:
                _mem, size, want = text.split(":")
                size, want = int(size), int(want, 16)
            except ValueError:
                return ""
            if not self.files():
                return ""
            self._got[text] = next((rel for disk, rel, p in self._files
                                    if 0 <= disk - size <= 2 * PAD + 16 and self._is(p, rel, disk, size, want)), "")
        return self._got[text]

    @staticmethod
    def _is(path, rel, disk, size, want):
        if REPO not in sys.path:
            sys.path.insert(0, REPO)
        from pinball_decryptor.plugins.jjp import crypto, crypto_v3
        n = min(size, HEAD)
        try:
            with open(path, "rb") as f:
                data = f.read(PAD + HEAD + 16)
        except OSError:
            return False
        # all the padding in front; a .wav's own length can be one less than the file's
        for lead in (disk - size, disk - size - 1):
            if 0 <= lead <= PAD:
                try:
                    plain = crypto.decrypt_file(data, lead, rel)
                except UnicodeEncodeError:      # a name only the newer games' files can have
                    break
                if plain and fnv(plain[:n]) == want:
                    return True
        parts = rel.split("/")                  # /jjpe/gen1/<game>/edata/...; Sonic and later pad both ends
        lead = crypto_v3.detect_filler_size(data, rel, parts[3] if len(parts) > 4 else "")
        return lead >= 0 and fnv(crypto_v3.decrypt_file(data, lead, rel, parts[3], trim=False)[:n]) == want


def running_root(slot):
    """The / the game of rig *slot* sees: a multi-boot menu puts the picked game's folder over the first one's, for the
    game alone."""
    at = "/var/tmp/jjp_slot%d/" % slot if slot else "/var/tmp/"
    try:
        with open(os.environ.get("JJP_PID_FILE") or at + "jjp_game.pid") as f:
            own = "/proc/%d/root" % int(f.read().split()[0])
        if os.path.isdir(own + GEN):
            return own
    except (OSError, ValueError, IndexError):
        pass
    return at + "run" if slot else os.environ.get("JJP_JAIL") or at + "jjp_run"


def line(plays, ev):
    """One line of the list, with the file's name put in. What plays as a long stream is a song only from the music
    folder."""
    f = str(ev.get("f") or "")
    if f.startswith("/mem:"):
        f = plays.name(f)
        if f:
            ev["f"] = f
        else:
            del ev["f"]
    if ev.get("k") in ("music", "sound") and f:
        ev["k"] = "music" if "/music/" in f.lower() else "sound"
    return ev
