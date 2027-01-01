"""rwlink.py - Rewind in a rig's windows: the switch window, the playfield, the game's own picture (PAD-2735).

The daemon that takes a run back (rwgroup.c) is asked through a control file inside WSL. Two ways to it:

    Link    for a window on the desktop side: it keeps `rwctl.py --stream` running beside the rig's ctl.sh
    Near    for a window that runs in WSL itself: the control file, read once a frame

Both call `moved(state)` each time the game has gone back, whoever asked for it. The switches go back with the
game, so the window then sends what its player's hands do NOW once more (Hands): a flipper held down stays up,
and a button let go since does not stick.
"""
import json
import os
import subprocess
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
_CREATE_NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0

NOTHING = "Nothing to go back to yet"


def words(v):
    """What a window says when it went back: playfield.rewind_words' line."""
    secs = max(1, int(round(v.get("back_ms", 0) / 1000.0)))
    return "Back %d second%s" % (secs, "" if secs == 1 else "s")


class Hands:
    """The last thing this window asked of each switch. `balls`: switches the rig's own balls lie on - one the
    player let go of is left alone there, as a ball may rest on it again after the rewind."""

    def __init__(self, balls=()):
        self.balls = {str(n) for n in balls}
        self.last = {}

    def sent(self, line):
        w = line.split()
        if len(w) == 3 and w[0] in ("sw", "rip"):
            self.last[w[0], w[1]] = w[2]
        elif len(w) == 2 and w[0] == "pause":
            self.last["pause", ""] = w[1]

    def again(self):
        """The requests to send once more: what is let go first, then what is held."""
        rows = [(v, k) for k, v in self.last.items()
                if not (v == "0" and k[0] == "sw" and k[1] in self.balls)]
        return [" ".join(x for x in (k[0], k[1], v) if x)
                for v, k in sorted(rows, key=lambda r: (r[0] != "0", r[1]))]


def command(ctl_cmd):
    """The command of a script of the rig's (`ctl.sh --stream`) -> the one for rwctl.py, in the same place, as the same user."""
    at = next(i for i, c in enumerate(ctl_cmd) if c.endswith(".sh"))
    rig = os.path.dirname(ctl_cmd[at])
    tool = os.path.dirname(rig)
    return list(ctl_cmd[:at - 1]) + ["python3", tool + "/rewind/rwctl.py", "--stream", rig]


class Link:
    """rwctl.py --stream, kept up. changed(self) on every news; moved(state) and nothing() after a press."""

    def __init__(self, cmd, changed=None, moved=None, nothing=None):
        self.cmd = cmd
        self.changed, self.moved, self.nothing = changed, moved, nothing
        self.v, self.proc, self.stopping = None, None, False

    @property
    def run(self):
        """`run.rewind` for the page: None = no button, {"ready": False} = greyed out."""
        return {"ready": bool(self.v["ready"])} if self.v and self.v["on"] else None

    def start(self):
        threading.Thread(target=self._loop, daemon=True, name="rewind-link").start()
        return self

    def _loop(self):
        while not self.stopping:
            try:
                self.proc = subprocess.Popen(
                    self.cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=1,
                    universal_newlines=True, encoding="utf-8", errors="replace", creationflags=_CREATE_NO_WINDOW)
                for line in self.proc.stdout:
                    try:
                        self.news(json.loads(line))
                    except ValueError:
                        pass
            except (OSError, ValueError):
                pass
            if self.v:
                self.news(None)
            if not self.stopping:
                time.sleep(2.0)

    def news(self, v):
        was, self.v = self.v, v
        if self.changed:
            self.changed(self)
        if not (was and v and was["on"] and v["on"]) or was["pid"] != v["pid"]:
            return
        if v["gen"] != was["gen"] and self.moved:
            self.moved(v)
        elif v["none"] != was["none"] and self.nothing:
            self.nothing()

    def press(self):
        try:
            self.proc.stdin.write("back\n")
            self.proc.stdin.flush()
            return True
        except (AttributeError, OSError, ValueError):
            return False

    def close(self):
        self.stopping = True
        p, self.proc = self.proc, None
        if p is not None:
            try:
                p.stdin.close()
                p.wait(timeout=2)
            except Exception:                           # noqa: BLE001
                p.kill()


class Near:
    """The same for a window inside WSL: call look() once a frame."""

    def __init__(self, path, moved=None):
        sys.path.insert(0, HERE)
        import rwctl
        self.ctl, self.moved, self.was = rwctl.Ctl(path), moved, None

    def press(self):
        return self.ctl.press()

    def look(self):
        v, was = self.ctl.state(), self.was
        self.was = v
        if was and was["on"] and v["on"] and was["pid"] == v["pid"] and v["gen"] != was["gen"] and self.moved:
            self.moved(v)


class Host:
    """What a desktop window's App gains. It has `rig` (ask(line), cmd) and says with rewind_say / rewind_shown."""

    link = None

    def rewind_start(self, balls=()):
        """Once the window polls its rig; a rig without a pipe (a test's) has no Rewind."""
        if self.link is None and getattr(self.rig, "cmd", None):
            self.rig.hands = Hands(balls)
            self.link = Link(command(self.rig.cmd), lambda _l: self.rewind_shown(), self._rewound,
                             lambda: self.rewind_say(NOTHING)).start()

    def rewind_end(self):
        if self.link:
            self.link.close()

    def rewind_run(self):
        return self.link.run if self.link else None

    def rewind(self):
        run = self.rewind_run()
        if not run:
            return False
        if not run["ready"]:
            self.rewind_say(NOTHING)
            return False
        return self.link.press()

    def _rewound(self, v):
        for line in self.rig.hands.again():
            self.rig.ask(line)
        self.rewind_say(words(v))

    def rewind_say(self, text):
        """Tell the player."""

    def rewind_shown(self):
        """The button came, went, or can be pressed now."""
