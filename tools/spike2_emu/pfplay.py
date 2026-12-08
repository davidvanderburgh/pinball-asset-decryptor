#!/usr/bin/env python3
"""The playfield page's PLAY & FILM section, the server's half (PAD-1978, stage 4 of the ball work).

Shared by Spike 2's playfield.py (a Windows process; its auto-player is balldrive.py's `auto` step,
run in WSL as an AutoProc) and JJP's jjppf.py (in WSL; it runs autoplay.AutoPlayer on its own ball
table).

Record film: the page films its own playfield (the picture, the lights and the balls, composited on
a canvas) with the browser's MediaRecorder and sends it here a second at a time (Film.chunk). The
film is saved in the user's Videos folder, "PAD films", as an MP4 where the browser records one and
as a WebM otherwise (made an MP4 when an ffmpeg is at hand: PAD_FFMPEG or the PATH).
"""
import base64
import os
import re
import shutil
import subprocess
import sys
import threading
import time

FILMS_SUB = "PAD films"
_NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0


def _in_wsl():
    try:
        with open("/proc/version") as f:
            return "microsoft" in f.read().lower()
    except OSError:
        return False


def _windows_home_from_wsl():
    """The Windows user's profile folder, as a WSL path ("" when interop is off)."""
    try:
        r = subprocess.run(["cmd.exe", "/c", "echo %USERPROFILE%"], capture_output=True,
                           text=True, timeout=10, cwd="/")
        win = (r.stdout or "").strip().splitlines()[-1].strip() if r.stdout else ""
        if not win or "%" in win:
            return ""
        r = subprocess.run(["wslpath", "-u", win], capture_output=True, text=True, timeout=10)
        return (r.stdout or "").strip()
    except (OSError, subprocess.SubprocessError, IndexError):
        return ""


def films_dir():
    """Where films go: PAD_FILMS, else <Videos>/PAD films (the Windows user's, from WSL too)."""
    d = os.environ.get("PAD_FILMS")
    if d:
        return d
    home = ""
    if sys.platform == "win32":
        home = os.environ.get("USERPROFILE") or os.path.expanduser("~")
    elif _in_wsl():
        home = _windows_home_from_wsl()
    if not home:
        home = os.path.expanduser("~")
    return os.path.join(home, "Videos", FILMS_SUB)


def film_name(title, ext, t=None):
    t = time.time() if t is None else t
    safe = re.sub(r'[<>:"/\\|?*\x00-\x1f\s]+', " ", title or "Playfield").strip() or "Playfield"
    return "%s %s.%s" % (safe[:60], time.strftime("%Y-%m-%d %H.%M.%S", time.localtime(t)), ext)


def find_ffmpeg():
    return os.environ.get("PAD_FFMPEG") or shutil.which("ffmpeg")


class Film:
    """One film being received from the page, a chunk at a time, in order."""

    def __init__(self, title, folder=None, log=None):
        self.title = title
        self.folder = folder
        self.log = log or (lambda _m: None)
        self.f = None
        self.part = None
        self.path = None             # the film being made, then the one last saved
        self.seq = 0
        self.bytes = 0
        self.t0 = None

    @property
    def on(self):
        return self.f is not None

    def begin(self, mime=""):
        if self.on:
            self.cancel()
        folder = self.folder or films_dir()
        os.makedirs(folder, exist_ok=True)
        ext = "mp4" if "mp4" in (mime or "") else "webm"
        self.path = os.path.join(folder, film_name(self.title, ext))
        self.part = self.path + ".part"
        self.f = open(self.part, "wb")
        self.seq, self.bytes, self.t0 = 0, 0, time.time()
        self.log("film: recording to %s" % self.path)
        return os.path.basename(self.path)

    def chunk(self, seq, b64):
        """Chunk number seq (0, 1, ...): False when it is not the next one or nothing is on."""
        if not self.on or int(seq) != self.seq:
            return False
        data = base64.b64decode(b64 or "")
        self.f.write(data)
        self.seq += 1
        self.bytes += len(data)
        return True

    def end(self):
        """Close it; the saved film's path (None when nothing was being recorded)."""
        if not self.on:
            return None
        self.f.close()
        self.f = None
        if self.bytes == 0:
            os.remove(self.part)
            self.log("film: nothing was recorded")
            return None
        os.replace(self.part, self.path)
        if self.path.endswith(".webm"):
            self.path = self._to_mp4(self.path)
        self.log("film: saved %s (%.1f MB, %.0f s)" % (self.path, self.bytes / 1e6, time.time() - self.t0))
        return self.path

    def cancel(self):
        if self.f is not None:
            self.f.close()
            self.f = None
            try:
                os.remove(self.part)
            except OSError:
                pass

    def _to_mp4(self, src):
        ff = find_ffmpeg()
        if not ff:
            return src
        dst = src[:-5] + ".mp4"
        try:
            r = subprocess.run([ff, "-hide_banner", "-loglevel", "error", "-y", "-i", src,
                                "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "23",
                                "-movflags", "+faststart", "-an", dst],
                               capture_output=True, timeout=600, creationflags=_NO_WINDOW)
        except (OSError, subprocess.SubprocessError):
            return src
        if r.returncode == 0 and os.path.exists(dst) and os.path.getsize(dst) > 0:
            os.remove(src)
            return dst
        try:
            os.remove(dst)
        except OSError:
            pass
        return src


def reveal(path):
    """Show a saved film in Explorer (or the folder, on Linux).  True when something opened."""
    if not path:
        return False
    try:
        if sys.platform == "win32":
            subprocess.Popen(["explorer", "/select,", os.path.normpath(path)])
            return True
        if _in_wsl():
            r = subprocess.run(["wslpath", "-w", path], capture_output=True, text=True, timeout=10)
            win = (r.stdout or "").strip()
            if win:
                subprocess.Popen(["explorer.exe", "/select,", win], cwd="/")
                return True
        opener = shutil.which("xdg-open")
        if opener:
            subprocess.Popen([opener, os.path.dirname(path)])
            return True
    except (OSError, subprocess.SubprocessError):
        pass
    return False


# ------------------------------------------------------------------------- the auto-player
def caption(line):
    """A driver's log line as the page's one-line status, or None for a line it does not show."""
    s = line.strip()
    m = re.match(r"(?:[\d.]+ )?auto: (.*)$", s)
    if not m:
        return None
    s = m.group(1)
    if s == "plunge":
        return "Plunged the ball"
    if s == "stopped":
        return "Stopped"
    if s == "starting a game":
        return "Starting a game"
    if s.startswith("pressed Action"):
        return "Pressed Action: waiting for the next ball"
    if s.startswith("waiting"):
        return "Waiting for a ball: start a game"
    m = re.match(r"shot (\d+): (\S+)", s)
    if m:
        return "Shot %s: %s" % (m.group(1), m.group(2).replace("_", " "))
    m = re.match(r"ball \d+ missed", s)
    if m:
        return "Missed: the ball drained"
    m = re.match(r"(\d+) shots, (\d+) missed", s)
    if m:
        return "Done: %s shots, %s missed" % (m.group(1), m.group(2))
    return None


class AutoProc:
    """The auto-player as a process of its own (Spike 2: balldrive.py's auto step in WSL).  Its
    output lines go to on_line; on_end(rc) when it has gone.  stop() asks it to finish through its
    stop file, and kills it if it has not within `grace` seconds."""

    def __init__(self, cmd, stop_file, on_line=None, on_end=None, grace=15.0):
        self.cmd, self.stop_file = cmd, stop_file
        self.on_line = on_line or (lambda _l: None)
        self.on_end = on_end or (lambda _rc: None)
        self.grace = grace
        self.p = None

    def running(self):
        return self.p is not None and self.p.poll() is None

    def start(self):
        try:
            os.remove(self.stop_file)
        except OSError:
            pass
        self.p = subprocess.Popen(self.cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                  stdin=subprocess.DEVNULL, creationflags=_NO_WINDOW)
        threading.Thread(target=self._read, daemon=True, name="pfplay-auto").start()

    def _read(self):
        p = self.p
        for raw in iter(p.stdout.readline, b""):
            try:
                self.on_line(raw.decode("utf-8", "replace").rstrip())
            except Exception:                               # noqa: BLE001
                pass
        rc = p.wait()
        try:
            self.on_end(rc)
        except Exception:                                   # noqa: BLE001
            pass

    def stop(self):
        if not self.running():
            return False
        try:
            with open(self.stop_file, "w") as f:
                f.write("stop\n")
        except OSError:
            self.p.kill()
            return True
        p = self.p

        def later():
            try:
                p.wait(self.grace)
            except subprocess.TimeoutExpired:
                p.kill()
        threading.Thread(target=later, daemon=True).start()
        return True
