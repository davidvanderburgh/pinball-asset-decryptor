"""PAD-2602 "Record a clip" on the Replace Video tab: film with a webcam, or record the screen.

FFmpeg does it, from Python rather than in the page, so it is one path for the app's window, a browser and all three
systems.  One FFmpeg reads the camera or screen; it gives small JPEGs for the window's live picture (:class:`Feed`)
and, while recording, the film as well.  The microphone is ``core.voice_record``.  Nothing leaves this computer.

The film runs through the countdown: opening a camera again takes a moment, and a film started on "1" would miss the
beginning.  The countdown is cut off without encoding again, at a picture that is made to be a whole one there.
"""

import math
import os
import re
import subprocess
import sys
import threading
import time

from .audio import _CREATE_FLAGS, _imageio_ffmpeg_exe, find_ffmpeg
from .checksums import RECORDED_CLIPS_DIR

COUNT = 3                       # seconds of countdown
LONGEST = 120                   # seconds of film
SHORTEST = 0.5
RATE = 30
_WIDE, _HIGH = 1920, 1080       # what a camera is asked for, at the most
_LOOK_RATE, _LOOK_WIDE = 15, 640
_FIRST = 10.0                   # seconds a camera gets to show its first picture
MIC_LONGEST = LONGEST + COUNT + 30


class RecordError(RuntimeError):
    """Nothing was recorded; the text is a sentence for the user."""


def offered(mfr):
    """Whether *mfr* has the Video tab's "Record a clip"."""
    return mfr is not None and bool(mfr.capabilities.replace_video)


# ------------------------------------------------------------------------------------------------ which FFmpeg
_found = {}


def _reader(kind):
    """The FFmpeg input that reads a *kind* ("camera" or "screen") on this system."""
    if sys.platform == "win32":
        return "dshow" if kind == "camera" else "gdigrab"
    if sys.platform == "darwin":
        return "avfoundation"
    return "v4l2" if kind == "camera" else "x11grab"


def _ask(exe, *args, timeout=15):
    """What *exe* says, as text; '' when it says nothing in time."""
    try:
        r = subprocess.run([exe, "-hide_banner", "-nostdin", *args], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                           stderr=subprocess.STDOUT, timeout=timeout, creationflags=_CREATE_FLAGS)
        return r.stdout.decode("utf-8", "replace")
    except (OSError, subprocess.SubprocessError):
        return ""


def _can_read(devices, reader):
    return any(len(p) > 1 and p[0].startswith("D") and reader in p[1].split(",")
               for p in (line.split() for line in devices.splitlines()))


def ffmpeg_for(kind):
    """An FFmpeg that can read a *kind*.  The one on the PATH may be a build without it; ours has them all."""
    reader = _reader(kind)
    if reader not in _found:
        for exe in dict.fromkeys(e for e in (find_ffmpeg(), _imageio_ffmpeg_exe()) if e):
            if _can_read(_ask(exe, "-devices"), reader):
                _found[reader] = exe
                break
        else:
            raise RecordError("Recording needs FFmpeg, and the one on this computer cannot read %s."
                              % ("a camera" if kind == "camera" else "the screen"))
    return _found[reader]


# ------------------------------------------------------------------------------------------------ cameras
def parse_dshow(text):
    """``[(name, id)]`` of the video devices in FFmpeg's DirectShow list."""
    out, name = [], None
    for line in text.splitlines():
        m = re.match(r'\[[^\]]*\]\s+"(.*)" \(([^)]*)\)\s*$', line)
        if m:
            name = m.group(1) if "video" in m.group(2) else None
            if name is not None:
                out.append((name, name))
            continue
        m = re.match(r'\[[^\]]*\]\s+Alternative name "(.*)"\s*$', line)
        if m and name is not None:
            out[-1] = (name, m.group(1))
            name = None
    return out


def parse_avfoundation(text):
    """``[(name, index)]`` of the video devices in FFmpeg's macOS list, screens among them."""
    out, on = [], False
    for line in text.splitlines():
        if "AVFoundation video devices" in line:
            on = True
        elif "AVFoundation audio devices" in line:
            on = False
        elif on:
            m = re.match(r"\[[^\]]*\]\s+\[(\d+)\]\s+(.+?)\s*$", line)
            if m:
                out.append((m.group(2), m.group(1)))
    return out


def _is_screen(name):
    return re.match(r"Capture screen \d+$", name) is not None


def _v4l2(root="/sys/class/video4linux"):
    """``[(name, device)]``; a camera's second node, which gives no pictures, is left out."""
    out = []
    try:
        nodes = sorted(os.listdir(root), key=lambda n: (len(n), n))
    except OSError:
        return out
    for node in nodes:
        def text(what, node=node):
            try:
                with open(os.path.join(root, node, what), encoding="utf-8", errors="replace") as f:
                    return f.read().strip()
            except OSError:
                return ""
        if node.startswith("video") and text("index") in ("", "0"):
            out.append((text("name") or node, "/dev/" + node))
    return out


def _numbered(found):
    """``[{"id", "name", "input"}]``.  Two cameras of one name are told apart by a number."""
    out, seen = [], {}
    for name, where in found:
        seen[name] = seen.get(name, 0) + 1
        shown = name if seen[name] == 1 else "%s (%d)" % (name, seen[name])
        # the macOS number of a camera changes when another is plugged in; its name does not
        out.append({"id": shown if where.isdigit() else where, "name": shown, "input": where})
    return out


def cameras():
    """The cameras to pick from: ``[{"id", "name", "input"}]``."""
    # parity: each system lists its cameras its own way
    if sys.platform == "win32":
        return _numbered(parse_dshow(_ask(ffmpeg_for("camera"), "-list_devices", "true", "-f", "dshow", "-i", "dummy")))
    if sys.platform == "darwin":
        got = parse_avfoundation(_ask(ffmpeg_for("camera"), "-f", "avfoundation", "-list_devices", "true", "-i", ""))
        return _numbered([g for g in got if not _is_screen(g[0])])
    return _numbered(_v4l2())


def _windows_says_no():
    """Whether Windows' camera privacy switches are off for desktop apps."""
    # parity: the Windows registry
    if sys.platform != "win32":
        return False
    import winreg
    base = r"Software\Microsoft\Windows\CurrentVersion\CapabilityAccessManager\ConsentStore\webcam"
    for root, key in ((winreg.HKEY_LOCAL_MACHINE, base), (winreg.HKEY_CURRENT_USER, base),
                      (winreg.HKEY_CURRENT_USER, base + r"\NonPackaged")):
        try:
            with winreg.OpenKey(root, key) as k:
                if winreg.QueryValueEx(k, "Value")[0] == "Deny":
                    return True
        except OSError:
            pass
    return False


_PRIVACY_WIN = "Windows does not let desktop apps use the camera. Turn it on in Settings > Privacy & security > Camera."


def why_no_camera():
    """What to do about there being no camera to pick."""
    if _windows_says_no():
        return _PRIVACY_WIN
    return "Plug a webcam in, then press Look again. You can also record the screen."


def _wont_open(said):
    """The sentence for a camera that did not open; *said* is FFmpeg's log."""
    if _windows_says_no():
        return _PRIVACY_WIN
    if sys.platform == "darwin":
        return ("The camera could not be opened. Check that no other program is using it, and that System Settings > "
                "Privacy & Security > Camera allows this app.")
    if "Permission denied" in said:
        return "Linux does not let you use the camera. Add your user to the video group, then log in again."
    return "The camera could not be opened. Close any other program that is using it, then try again."


# ------------------------------------------------------------------------------------------------ camera modes
def parse_dshow_modes(text):
    """``[(width, height, most pictures a second)]``."""
    return [(int(w), int(h), float(r)) for w, h, r in
            re.findall(r"max s=(\d+)x(\d+) fps=([\d.]+)", text)]


def parse_avfoundation_modes(text):
    return [(int(w), int(h), max(float(x) for x in re.findall(r"[\d.]+", rates)))
            for w, h, rates in re.findall(r"(\d+)x(\d+)@\[([\d. ]+)\]fps", text)]


def parse_v4l2_modes(text):
    """``[(format, width, height)]`` of a camera on Linux, the squeezed ones first."""
    out = []
    for line in text.splitlines():
        m = re.match(r"\[[^\]]*\]\s+(Raw|Compressed)\s*:\s*(\S+)\s*:.*?:((?:\s+\d+x\d+)+)\s*$", line)
        if m:
            out += [(m.group(1) == "Raw", m.group(2), int(w), int(h)) for w, h in re.findall(r"(\d+)x(\d+)", m.group(3))]
    return [m[1:] for m in sorted(out, key=lambda m: m[0])]


def best_mode(modes):
    """The largest picture of *modes* that is no larger than full HD and moves smoothly, or None."""
    fit = [m for m in modes if m[0] <= _WIDE and m[1] <= _HIGH and m[0] and m[1]]
    smooth = [m for m in fit if m[2] >= 24]
    if smooth:
        w, h, r = max(smooth, key=lambda m: (m[0] * m[1], m[2]))
    elif fit:
        w, h, r = max(fit, key=lambda m: (m[2], m[0] * m[1]))
    else:
        return None
    return w, h, min(float(RATE), r)


def _rate(r):
    return "%g" % round(r, 3)


def camera_ways(cam):
    """The FFmpeg input arguments to open *cam* with, best first.  The last asks for nothing in particular."""
    where = cam["input"]
    # parity: each system opens a camera its own way
    if sys.platform == "win32":
        head, tail = ["-f", "dshow", "-rtbufsize", "256M"], ["-i", "video=" + where]
        mode = best_mode(parse_dshow_modes(_ask(ffmpeg_for("camera"), "-list_options", "true", "-f", "dshow", *tail)))
        ways = [["-video_size", "%dx%d" % mode[:2], "-framerate", _rate(mode[2])], ["-video_size", "%dx%d" % mode[:2]]] if mode else []
    elif sys.platform == "darwin":
        head, tail = ["-f", "avfoundation"], ["-i", where + ":none"]
        # refusing a size that cannot be is how it tells which there are
        mode = best_mode(parse_avfoundation_modes(_ask(ffmpeg_for("camera"), *head, "-video_size", "1x1", *tail)))
        ways = [["-video_size", "%dx%d" % mode[:2], "-framerate", _rate(mode[2])]] if mode else []
        ways.append(["-framerate", str(RATE)])
    else:
        head, tail = ["-f", "v4l2"], ["-i", where]
        modes = parse_v4l2_modes(_ask(ffmpeg_for("camera"), "-f", "v4l2", "-list_formats", "all", *tail))
        fit = [m for m in modes if m[1] <= _WIDE and m[2] <= _HIGH]
        packed = [m for m in fit if m[0] in ("mjpeg", "h264")]
        # a raw picture larger than this comes a few times a second over USB
        raw = [m for m in fit if m not in packed and m[1] <= 640]
        ways = [["-input_format", m[0], "-video_size", "%dx%d" % m[1:], "-framerate", str(RATE)]
                for m in (max(some, key=lambda m: m[1] * m[2]) for some in (packed, raw) if some)]
    return [head + w + tail for w in ways + [[]]]


# ------------------------------------------------------------------------------------------------ screens
def _windows_monitors():
    """``[(x, y, width, height)]`` in real pixels, the main one first."""
    import ctypes
    from ctypes import wintypes
    user = ctypes.WinDLL("user32")
    old = None
    try:                                    # real pixels, whatever each monitor is scaled to; from Windows 10 on
        user.SetThreadDpiAwarenessContext.restype = ctypes.c_void_p
        user.SetThreadDpiAwarenessContext.argtypes = [ctypes.c_void_p]
        old = user.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))
    except AttributeError:
        pass
    found = []
    proc = ctypes.WINFUNCTYPE(wintypes.BOOL, ctypes.c_void_p, ctypes.c_void_p, ctypes.POINTER(wintypes.RECT), ctypes.c_void_p)

    def see(_m, _dc, r, _p):
        r = r.contents
        found.append((r.left, r.top, r.right - r.left, r.bottom - r.top))
        return True
    try:
        user.EnumDisplayMonitors.argtypes = [ctypes.c_void_p, ctypes.c_void_p, proc, ctypes.c_void_p]
        user.EnumDisplayMonitors(None, None, proc(see), None)
    finally:
        if old:
            user.SetThreadDpiAwarenessContext(old)
    return sorted(found, key=lambda r: ((r[0], r[1]) != (0, 0), r[0], r[1]))


def parse_xrandr(text):
    """``[(x, y, width, height)]`` of ``xrandr --listmonitors``, the main one first."""
    got = [("*" in flags, (int(x), int(y), int(w), int(h))) for flags, w, h, x, y in
           re.findall(r"^\s*\d+:\s+(\S+)\s+(\d+)/\d+x(\d+)/\d+\+(\d+)\+(\d+)", text, re.M)]
    return [r for _main, r in sorted(got, key=lambda g: not g[0])]


def _x11_monitors():
    try:
        r = subprocess.run(["xrandr", "--listmonitors"], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                           stderr=subprocess.DEVNULL, timeout=10)
        return parse_xrandr(r.stdout.decode("utf-8", "replace"))
    except (OSError, subprocess.SubprocessError):
        return []


def why_no_screen():
    """Why this desktop's screen cannot be recorded, or ''."""
    if sys.platform.startswith("linux"):
        if os.environ.get("XDG_SESSION_TYPE") == "wayland" or (os.environ.get("WAYLAND_DISPLAY") and not os.environ.get("DISPLAY")):
            return ("This Linux desktop (Wayland) does not let apps record the screen. Log in with an X11 session, or "
                    "record with the webcam.")
        if not os.environ.get("DISPLAY"):
            return "There is no screen here to record."
    return ""


def screens():
    """The monitors to pick from: ``[{"id", "name", "ways"}]``."""
    if why_no_screen():
        return []
    rate = ["-framerate", str(RATE)]
    # parity: each system lists and records its monitors its own way
    if sys.platform == "darwin":
        got = parse_avfoundation(_ask(ffmpeg_for("screen"), "-f", "avfoundation", "-list_devices", "true", "-i", ""))
        found = [("", ["-f", "avfoundation", "-capture_cursor", "1", *rate, "-i", where + ":none"])
                 for name, where in got if _is_screen(name)]
    elif sys.platform == "win32":
        found = [("%d × %d" % (w, h), ["-f", "gdigrab", *rate, "-offset_x", str(x), "-offset_y", str(y),
                                       "-video_size", "%dx%d" % (w, h), "-i", "desktop"])
                 for x, y, w, h in _windows_monitors()]
    else:
        at = os.environ["DISPLAY"]
        found = [("%d × %d" % (w, h), ["-f", "x11grab", *rate, "-video_size", "%dx%d" % (w, h), "-i", "%s+%d,%d" % (at, x, y)])
                 for x, y, w, h in _x11_monitors()] or [("", ["-f", "x11grab", *rate, "-i", at])]
    return [{"id": str(n), "name": ("Screen %d" % n if len(found) > 1 else "The screen") + (" (%s)" % size if size else ""),
             "ways": [args]} for n, (size, args) in enumerate(found, 1)]


def _mac_may_see_screen():
    """Whether macOS lets this app see other apps' windows; asks the user when it has not yet.  Without that a film of
    the screen shows only the wallpaper."""
    import ctypes
    try:
        cg = ctypes.CDLL("/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics")
        for name in ("CGPreflightScreenCaptureAccess", "CGRequestScreenCaptureAccess"):
            getattr(cg, name).restype = ctypes.c_bool
        return cg.CGPreflightScreenCaptureAccess() or cg.CGRequestScreenCaptureAccess()
    except (OSError, AttributeError):           # before macOS 10.15 there is nothing to ask
        return True


def open_ways(kind, which):
    """``(ffmpeg, [input arguments], id)`` for the camera or screen *which* ('' the first)."""
    if kind == "camera":
        got = cameras()
        if not got:
            raise RecordError("No camera found. " + why_no_camera())
    else:
        got = screens()
        if not got:
            raise RecordError(why_no_screen() or "No screen was found to record.")
        # parity: only macOS asks the user about this
        if sys.platform == "darwin" and not _mac_may_see_screen():
            raise RecordError("macOS does not let this app record the screen yet. Turn it on in System Settings > Privacy "
                              "& Security > Screen Recording, then start the app again.")
    pick = next((g for g in got if g["id"] == which), got[0])
    return ffmpeg_for(kind), pick["ways"] if kind == "screen" else camera_ways(pick), pick["id"]


# ------------------------------------------------------------------------------------------------ filming
class Feed:
    """The live picture: the newest JPEG, handed to whoever waits for it (the page server's ``/camera``)."""

    def __init__(self):
        self._cond = threading.Condition()
        self._seq, self._jpeg, self._over = 0, None, False

    def put(self, jpeg):
        with self._cond:
            self._seq += 1
            self._jpeg = jpeg
            self._cond.notify_all()

    def end(self):
        with self._cond:
            self._over = True
            self._cond.notify_all()

    def frame(self, seq, timeout):
        """``(number, jpeg)`` newer than *seq*, ``(seq, None)`` when none came in *timeout* seconds, None at the end."""
        with self._cond:
            self._cond.wait_for(lambda: self._over or self._seq != seq, timeout)
            if self._over:
                return None
            return (self._seq, self._jpeg) if self._seq != seq else (seq, None)


# No side longer than full HD's, an even number of pixels, and the colours of HD video said so in the file.
_FILM = ("fps=%d,scale=w='trunc(iw*min(1,min(1920/iw,1920/ih))/2)*2':h='trunc(ih*min(1,min(1920/iw,1920/ih))/2)*2'"
         ":flags=bicubic:out_color_matrix=bt709:out_range=tv,format=yuv420p,setsar=1" % RATE)
_LOOK = "fps=%d,scale=w='min(%d,iw)':h=-2" % (_LOOK_RATE, _LOOK_WIDE)
_BT709 = ["-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709", "-color_range", "tv"]


def film_seconds(length=None):
    """Where the film ends, countdown and all, for *length* seconds of clip (None: the longest).  A thousandth early,
    so that no rounding lets a picture too many in; a length between two pictures gets both."""
    pictures = math.ceil(min(length or LONGEST, LONGEST) * RATE - 0.01)
    return COUNT + pictures / RATE - 0.001


def film_args(path, length=None):
    """How the film is written.  A whole picture lies at the end of the countdown, where the film is cut."""
    return ["-c:v", "libx264", "-preset", "veryfast", "-crf", "14", "-bf", "0", "-g", str(RATE), "-force_key_frames", str(COUNT),
            *_BT709, "-t", "%.4f" % film_seconds(length), "-f", "nut", path]


class Capture:
    """One FFmpeg reading a camera or screen.  *source* is its input arguments; its live picture goes to *feed*.  With
    *film* it also writes the film there, *length* seconds after the countdown at the most.  *on_first* runs at the first picture and *on_end* if it ends by itself, both
    on another thread."""

    def __init__(self, exe, source, feed, film="", on_first=None, on_end=None, length=None):
        self._feed, self._first, self._on_end = feed, on_first, on_end
        self._closing = False
        self.film, self.began = film, None              # began: time.monotonic() of the first picture
        self._shown, self._full = 0, math.ceil(film_seconds(length) * _LOOK_RATE) + 1
        self._said = []
        self._seen = threading.Event()                  # a picture came, or it ended without one
        split = ("[0:v:0]split=2[a][b];[a]%s[film];[b]%s[look]" % (_FILM, _LOOK)) if film else "[0:v:0]%s[look]" % _LOOK
        args = [exe, "-hide_banner", "-loglevel", "warning", "-nostats", "-y", "-thread_queue_size", "64", *source,
                "-filter_complex", split]
        if film:
            args += ["-map", "[film]", *film_args(film, length)]
        args += ["-map", "[look]", "-c:v", "mjpeg", "-q:v", "5", "-flush_packets", "1", "-f", "image2pipe", "pipe:1"]
        self._proc = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                      creationflags=_CREATE_FLAGS)
        self._threads = [threading.Thread(target=t, daemon=True, name="pad-video-record") for t in (self._look, self._listen)]
        for t in self._threads:
            t.start()

    def _look(self):
        held, out = b"", self._proc.stdout
        while True:
            got = out.read1(1 << 16)
            if not got:
                break
            held += got
            while True:
                end = held.find(b"\xff\xd9")            # only ever the end of a JPEG: inside one FF is followed by 00
                if end < 0:
                    break
                jpeg, held = held[:end + 2], held[end + 2:]
                if self._closing:
                    continue
                if self.began is None:
                    self.began = time.monotonic()
                    self._seen.set()
                    if self._first:
                        self._first()
                self._shown += 1
                self._feed.put(jpeg)
        self._proc.wait()
        self._seen.set()
        if self.began is not None and not self._closing and self._on_end:
            self._threads[1].join(2)
            self._on_end()

    def _listen(self):
        for line in self._proc.stderr:
            self._said = self._said[-40:] + [line.decode("utf-8", "replace").rstrip()]

    @property
    def said(self):
        return "\n".join(self._said)

    def wait_first(self, timeout=_FIRST):
        """Whether it shows a picture."""
        self._seen.wait(timeout)
        return self.began is not None

    def wait_full(self, given_up=lambda: False, timeout=3.0):
        """Wait until every picture of the film has been read.  The live picture and the film are two copies of the same
        pictures, so one live picture from after the film's end says so, however far behind a busy PC is."""
        end = time.monotonic() + timeout
        while self._shown < self._full and self._proc.poll() is None and time.monotonic() < end and not given_up():
            time.sleep(0.02)

    def stop(self, wait=5.0):
        """End it, with the film finished properly when there is one."""
        self._closing = True
        p = self._proc
        for end in ((lambda: (p.stdin.write(b"q"), p.stdin.flush())), p.terminate, p.kill):
            if p.poll() is not None:
                break
            try:
                end()
            except OSError:
                pass
            try:
                p.wait(wait)
            except subprocess.TimeoutExpired:
                pass
        for t in self._threads:
            if t is not threading.current_thread():
                t.join(3)
        for f in (p.stdin, p.stdout, p.stderr):
            try:
                f.close()
            except OSError:
                pass


def start(kind, which, feed, film="", on_first=None, on_end=None, given_up=lambda: False, again=None,
          length=None):
    """A :class:`Capture` of the camera or screen *which*, with a picture already there: ``(capture, id)``.  *again* is
    the ``opened`` of one that worked a moment ago: that is tried first, without looking everything up.
    *length* is the seconds of film to keep, without the countdown."""
    for known in (True, False) if again else (False,):
        exe, ways, which = again if known else open_ways(kind, which)
        cap, said = _first_that_opens(exe, ways, feed, film, on_first, on_end, given_up, length)
        if cap is not None:
            cap.opened = (exe, [cap.way], which)
            return cap, which
        if given_up():
            break
    raise RecordError(_wont_open(said) if kind == "camera" else "The screen could not be recorded.")


def _first_that_opens(exe, ways, feed, film, on_first, on_end, given_up, length=None):
    said = ""
    for way in ways:
        if given_up():
            break
        cap = Capture(exe, way, feed, film, on_first, on_end, length)
        end = time.monotonic() + _FIRST
        while not cap.wait_first(0.1) and not cap._seen.is_set() and time.monotonic() < end and not given_up():
            pass
        if cap.began is not None and not given_up():
            cap.way = way
            return cap, said
        cap.stop(wait=1.0)
        said = cap.said
        if _disk_full(said):
            raise RecordError("The disk is full. Free some space, then record again.")
    return None, said


def _disk_full(said):
    return "No space left on device" in said


def ended_why(cap, kind):
    """The sentence for a :class:`Capture` that ended by itself."""
    if _disk_full(cap.said):
        return "The disk is full, so the recording stopped."
    return "The camera stopped sending pictures. Check its cable." if kind == "camera" else "The screen stopped being recorded."


def _claim(folder):
    """A new, empty file in *folder*: its path.  No recording that is there already is touched."""
    os.makedirs(folder, exist_ok=True)
    n = 1
    while True:
        path = os.path.join(folder, "Recording%s.mp4" % ("" if n == 1 else " %d" % n))
        try:
            os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
            return path
        except FileExistsError:
            n += 1


def finish(film, project, sound="", sound_at=0.0):
    """The film without its countdown, as a new clip of *project*: its path.  *sound* is a WAV whose second *sound_at*
    belongs to the first picture kept."""
    try:
        path = _claim(os.path.join(project, RECORDED_CLIPS_DIR))
    except OSError as exc:
        raise RecordError("The recording could not be saved in the project folder: %s" % (exc.strerror or exc)) from exc
    args = ["-v", "error", "-y", "-ss", str(COUNT), "-i", film]
    if sound:
        args += ["-ss", "%.3f" % max(0.0, sound_at), "-i", sound]
    args += ["-map", "0:v:0", "-c:v", "copy"]
    if sound:
        # silence where the microphone came on late or ended early, so the picture is never cut to the sound
        late = "adelay=%d:all=1," % round(-1000 * sound_at) if sound_at < 0 else ""
        args += ["-map", "1:a:0", "-af", late + "apad", "-c:a", "aac", "-b:a", "192k", "-shortest"]
    said, worked = "", False
    try:
        r = subprocess.run([ffmpeg_for("camera"), "-hide_banner", "-nostdin", *args, "-movflags", "+faststart", path],
                           stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=300,
                           creationflags=_CREATE_FLAGS)
        said = r.stdout.decode("utf-8", "replace")
        worked = r.returncode == 0 and os.path.getsize(path) > 0
    except (OSError, subprocess.SubprocessError) as exc:
        said = str(exc)
    if not worked:
        try:
            os.remove(path)
        except OSError:
            pass
        raise RecordError("The disk is full. Free some space, then record again." if _disk_full(said)
                          else "The recording could not be saved.")
    return path
