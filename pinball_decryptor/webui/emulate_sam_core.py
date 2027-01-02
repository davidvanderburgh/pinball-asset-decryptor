"""Emulate tab for Stern SAM (PAD-2512) - the page-free half.

SAM games run in PinMAME, straight from the game's code file.  The game itself plays in
a process of its own (``plugins/pinmame_classic/sam_play.py``, started as ``--sam-play``);
:class:`Player` starts it, keeps its newest display frame and switch states, and stops it.
The tab is ``webui/tabs/emulate_sam.py``.
"""

import base64
import collections
import io
import json
import os
import pathlib
import subprocess
import sys
import threading

from ..core import rigslot

#: the footer's row
PHASES = ("Prepare", "Game", "Ready")

#: a player that was asked to quit saves the machine's settings first (PinMAME's stop has 4 s)
STOP_WAIT = 6.0

_FLAGS = 0x08000000 if sys.platform == "win32" else 0       # CREATE_NO_WINDOW


def platform_ok():
    """PinMAME runs on all three."""
    return sys.platform in ("win32", "darwin") or sys.platform.startswith("linux")


def supported_file(path):
    """Is *path* a SAM code file, or a Whitestar, Sega or Data East ROM zip, PinMAME can run?"""
    from ..plugins.pinmame_classic import sam_play
    try:
        game = sam_play.open_game(path)
    except OSError:
        return False
    return game is not None and not game.why


def is_sam_name(path):
    return (path or "").lower().endswith((".bin", ".ebi", ".zip"))


def has_pinmame():
    from ..plugins.williams import pinmame_capture
    return pinmame_capture.has_libpinmame()


def missing_text():
    """What to do when PinMAME isn't on this computer."""
    how = {
        "win32": "Download libpinmame from github.com/vpinball/pinmame/releases and put its .dll "
                 "in a folder named pinmame in your user folder.",
        "darwin": "In Terminal, run: brew tap missionpinball/homebrew-pinmame, then: brew install libpinmame.",
    }.get(sys.platform, "Build libpinmame from github.com/vpinball/pinmame and install it.")
    return "These games run in PinMAME, which isn't on this computer. %s Then restart the app." % how


def play_dir():
    """The folder with the machine's saved settings and scores.  Not the one a capture uses, so
    playing never changes what a capture sees."""
    own = os.environ.get("PAD_SAM_PLAY_DIR")
    if own:
        return own
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~\\AppData\\Local")
    elif sys.platform == "darwin":
        base = os.path.expanduser("~/Library/Application Support")
    else:
        base = os.path.expanduser("~/.cache")
    return os.path.join(base, "pinball_decryptor", "pinmame_play")


def player_cmd(path, *, muted=False, play_log=False):
    """``(command, folder to run it in)`` for the game file *path*."""
    from . import emulate_core
    args = ["--sam-play", path, "--dir", play_dir(), "--ctl", emulate_core.AUDIO_CTL_FILE]
    if muted:
        args.append("--muted")
    if play_log:
        args.append("--play-log")
    if getattr(sys, "frozen", False):
        return [sys.executable] + args, None
    exe = sys.executable
    if sys.platform == "win32":
        exe = emulate_core.windows_python(console=True) or exe
    root = str(pathlib.Path(__file__).resolve().parents[2])
    return [exe, "-m", "pinball_decryptor"] + args, root


def _palette():
    """16 shades of the machine's orange dots."""
    out = []
    for i in range(16):
        k = (i / 15.0) ** 0.8
        out += [int(12 + 243 * k), int(6 + 120 * k), int(2 + 18 * k)]
    return out


def png(w, h, dots):
    """The display as a PNG data address, one pixel a dot."""
    from PIL import Image
    im = Image.frombytes("P", (w, h), bytes(min(15, d) for d in dots))
    im.putpalette(_palette())
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")


class Player:
    """The running game.  *event(self, kind, message)* is called from the reader's thread:
    ``ready``, ``waiting`` (Start was pressed and the game hasn't answered yet, or it has),
    ``say``, ``error``, ``play`` (a line of the Sound and video log) and, last and once, ``ended``."""

    def __init__(self, path, event, *, muted=None, play_log=False):
        self.path, self._event = path, event
        self.info, self.state, self.level = {}, {"closed": [], "balls": {}, "waiting": False}, {}
        self.error = ""
        self.fired = collections.deque(maxlen=64)       # the coils a controller hasn't been told of yet
        self._frame, self._sig, self._png = None, 0, (0, "")
        self._lock = threading.Lock()
        cmd, cwd = player_cmd(path, muted=rigslot.muted() if muted is None else muted, play_log=play_log)
        env = dict(os.environ)
        if cwd:
            env["PYTHONPATH"] = os.pathsep.join([cwd] + [p for p in (env.get("PYTHONPATH"),) if p])
        self.proc = subprocess.Popen(cmd, cwd=cwd, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=subprocess.DEVNULL, creationflags=_FLAGS)
        threading.Thread(target=self._read, daemon=True, name="pad-sam-play").start()

    def _read(self):
        waiting = False
        for line in self.proc.stdout:
            try:
                d = json.loads(line)
            except ValueError:
                continue
            kind = d.get("t")
            if kind == "frame":
                self._frame = (d["w"], d["h"], d["dots"])
                self._sig += 1
            elif kind == "state":
                self.state = d
                if bool(d.get("waiting")) != waiting:
                    waiting = not waiting
                    self._event(self, "waiting", {"waiting": waiting})
            elif kind == "coil":
                self.fired.append(d["n"])
            elif kind == "level":
                self.level = d
            elif kind in ("ready", "say", "error", "play"):
                if kind == "ready":
                    self.info = d
                elif kind == "error":
                    self.error = d.get("text", "")
                self._event(self, kind, d)
        self.proc.wait()
        self._event(self, "ended", {"code": self.proc.returncode})

    def view(self, since=0):
        """What the page draws: the switch states, and the display when it changed after *since*."""
        s = self.state
        out = {"sig": self._sig, "closed": s.get("closed") or [], "balls": s.get("balls") or {}}
        if self._frame and self._sig != since:
            with self._lock:
                w, h, dots = self._frame
                if self._png[0] != dots:
                    self._png = (dots, png(w, h, base64.b64decode(dots)))
                out.update(w=w, h=h, png=self._png[1])
        return out

    def send(self, **d):
        with self._lock:
            try:
                self.proc.stdin.write(json.dumps(d).encode("ascii") + b"\n")
                self.proc.stdin.flush()
                return True
            except (OSError, ValueError):           # it has ended
                return False

    def stop(self):
        """Ask it to quit, wait, and end it if it doesn't.  Blocks."""
        self.send(do="quit")
        try:
            self.proc.stdin.close()
        except OSError:
            pass
        try:
            self.proc.wait(STOP_WAIT)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            try:
                self.proc.wait(3)
            except subprocess.TimeoutExpired:
                pass
