"""Emulate tab for Jersey Jack Pinball — run a JJP game on this PC.

A SIBLING OF ``emulate_tab``, NOT AN EXTENSION OF IT.  That module is 3,446
lines welded to the Stern Spike 2 rig in a dozen places that are not cosmetic:
its rig directory, its ``qemu-user-static`` / ``gcc-arm-linux-gnueabihf``
prerequisite vocabulary, its state words, its Stern SD-card filename regex, its
``PAD_CARD=`` launch environment.  Threading a second rig through all of that
would carry two prerequisite vocabularies and two state vocabularies in one
file, against three existing test files, for no user-visible gain.  What the
two genuinely share — how a Windows path is spelled for WSL, how a rig script
is invoked, how ``key=value`` status is parsed — lives in :mod:`.rig`, so
there is still exactly one definition of each.

WHAT MAKES JJP DIFFERENT FROM SPIKE 2
-------------------------------------
Simpler in the big ways: the game is a native x86-64 Linux binary, so there is
no ``qemu-user``; it draws through GLX so there is no GL bridge; it decodes its
own WebM with libavcodec so there is no video bridge.  Those are the three
largest subsystems of the Spike 2 rig and none of them exist here.

Harder in one way that has no Spike 2 analogue: **the purple Sentinel USB key
is mandatory and cannot be faked.**  The game binary is Sentinel LDK Envelope
protected — 7,086 of its 8,566 functions are ciphertext at rest — and the
dongle supplies the AES key that decrypts them.  There is no branch to patch.
Without it the game prints ``Sentinel key not found (H0007)`` and exits 1,
which is exactly what a real machine shows, so this panel reports it as a
first-class state rather than as a crash.

The key is also per-title: a key for another JJP game will H0007 on this one.

WHY THE PANEL IS THIN
---------------------
Every step of the launch — mount, jail, dongle, audio, boards, display, game —
lives in ``tools/jjp_emu/watch.sh``, in the one order that works.  This panel
starts it, stops it, and says truthfully what it is doing.  Putting the
sequence here instead would be a second definition of it, and the order is
exactly the part that was learned the hard way.

THIS MODULE is the Tk-free half of the old Tk panel (``gui/jjp_emulate_tab.py``
until the web UI cut-over): every module-level function and constant it had,
unchanged, and the panel's poll periods and launch-ladder table, which were
class attributes of ``JJPEmulatePanel``.  The web JJP Emulate tab
(``webui/tabs/emulate_jjp.py``) is the panel now.
"""

import os
import pathlib
import re
import time
import subprocess
import sys

from pinball_decryptor.core import rigslot
from pinball_decryptor.webui import rig as _rig
# The Volume / Mute knob is the other Emulate tabs' own: one control file for
# every rig, so the level is the same whichever tab starts a game (item 118).
from .emulate_core import (  # noqa: F401  (re-exported)
    AUDIO_CTL_FILE, _load_audio_ctl, _write_audio_ctl)
from ..core import wsl_up as _wsl_up

#: The rig ships in the repo next to this package, so it survives a reboot and
#: there is exactly one copy of it.  Resolved from this file so a checkout
#: anywhere works.  ``PAD_JJP_EMU_DIR`` moves it.
DEFAULT_RIG_DIR = str(
    pathlib.Path(__file__).resolve().parents[2] / "tools" / "jjp_emu"
)


def rig_dir():
    return os.environ.get("PAD_JJP_EMU_DIR") or DEFAULT_RIG_DIR


def platform_ok():
    """Windows only.  A function, so tests stub it rather than faking
    ``sys.platform``."""
    # parity: the game is locked to the purple USB security key, which a Mac's container engine can't
    # reach, and its lock watches the program in a way an Intel program on Apple silicon doesn't get
    return sys.platform == "win32"


NOT_HERE_STATE = "Not on this computer"
NOT_HERE = ("The JJP emulator runs on Windows only. The game needs its purple USB "
            "security key, and an emulator on a Mac or a Linux computer can't "
            "read it.")


def can_run():
    return rig_available() and platform_ok()


def rig_available():
    """Is the rig actually present?  Checked by script, not by directory:
    a half-copied tools tree is the failure this catches."""
    d = rig_dir()
    return all(os.path.isfile(os.path.join(d, s))
               for s in ("watch.sh", "stop.sh", "status.sh"))


def _rig_kw(kw):
    """*kw* for webui/rig.py: the rig slot this app drives first in the env
    (``rigslot.rig_env``: empty on an ordinary install)."""
    kw["env"] = rigslot.rig_env() + list(kw.get("env") or ())
    return kw


def rig_cmd(*args, **kw):
    return _rig.rig_cmd(rig_dir(), *args, **_rig_kw(kw))


def rig_cmd_root(*args, **kw):
    return _rig.rig_cmd_root(rig_dir(), *args, **_rig_kw(kw))


#: usbipd lives here on a default install; found on PATH first.
USBIPD_FALLBACK = r"C:\Program Files\usbipd-win\usbipd.exe"

#: The Sentinel HL key.  Aladdin/SafeNet vendor id, and the same for every JJP
#: title — it is the LICENCE on the key that is per-title, not the hardware.
HASP_VID_PID = "0529:0001"


def usbipd_path():
    from shutil import which
    return which("usbipd") or (USBIPD_FALLBACK
                               if os.path.isfile(USBIPD_FALLBACK) else None)


def rdp_client_running():
    """Is WSLg's window layer connected - an ``msrdc.exe`` on this desktop?

    WSLg shows every Linux window through one RDP client process.  With it
    gone the rig runs perfectly and NOTHING appears: the game draws into
    Xephyr, Xephyr draws into an X server nobody is looking at, and the CPU
    climbs while the desktop stays empty (David, 2026-09-13: "i don't see any
    of the display windows ... i just hear my cpu go crazy" - the client had
    been killed hours earlier to close a ghost window, and PulseAudio's RDP
    sink went with it).  ``wsl --shutdown`` (the Fix stuck state button)
    brings it back.  None when the question cannot be asked (not Windows,
    no tasklist)."""
    if sys.platform != "win32":
        return None
    try:
        out = subprocess.run(["tasklist.exe", "/FI", "IMAGENAME eq msrdc.exe", "/NH"],
                             stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                             timeout=20, creationflags=_rig.CREATE_FLAGS)
    except Exception:                                      # noqa: BLE001
        return None
    return b"msrdc.exe" in out.stdout.lower()


#: The titles the JJP rig's own windows carry on the Windows desktop: the
#: nested display (display.sh: "JJP <Title> - emulated") and the switch matrix
#: (jjpsw.py), each with the distro name WSLg appends ("... (Ubuntu)").
_RIG_WINDOW_RE = re.compile(r"^JJP (?:.+ - emulated|switch matrix)(?: \(.*\))?$")


def rig_ghosts(windows):
    """The rig's windows WSLg is still showing, from ``[(hwnd, title, exe,
    visible)]``: VISIBLE, one of the rig's titles, and owned by msrdc.exe.
    Only asked right after a Stop that reported no display and no matrix
    running, so nothing named here has a live program behind it."""
    return [h for h, title, exe, visible in windows
            if visible and (exe or "").lower() == "msrdc.exe"
            and _RIG_WINDOW_RE.match(title or "")]


def stop_left_nothing(text):
    """Did stop.sh report the display AND the matrix gone?  Its last line reads
    ``game=0 matrix=0 xephyr=0 cuse=0``; anything else leaves windows alone."""
    return bool(re.search(r"\bmatrix=0\b", text or "")
                and re.search(r"\bxephyr=0\b", text or ""))


def _desktop_windows():
    """``[(hwnd, title, exe, visible)]`` for every top-level window (Windows)."""
    import ctypes
    from ctypes import wintypes
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.QueryFullProcessImageNameW.argtypes = [
        wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
    user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.IsWindowVisible.argtypes = [wintypes.HWND]
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    exe_of = {}

    def exe(pid):
        if pid not in exe_of:
            name = ""
            h = kernel32.OpenProcess(0x1000, False, pid)   # QUERY_LIMITED_INFORMATION
            if h:
                buf = ctypes.create_unicode_buffer(1024)
                size = wintypes.DWORD(1024)
                if kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
                    name = os.path.basename(buf.value)
                kernel32.CloseHandle(h)
            exe_of[pid] = name
        return exe_of[pid]

    found = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def each(hwnd, _lparam):
        n = user32.GetWindowTextLengthW(hwnd)
        if n > 0:
            buf = ctypes.create_unicode_buffer(n + 1)
            user32.GetWindowTextW(hwnd, buf, n + 1)
            pid = wintypes.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            found.append((int(hwnd), buf.value, exe(pid.value),
                          bool(user32.IsWindowVisible(hwnd))))
        return True

    user32.EnumWindows(each, 0)
    return found


def hide_rig_ghosts(windows=None, hide=None):
    """Hide the windows a stopped rig left on the desktop; how many.

    WSLg sometimes keeps the frame of a Linux window whose program has exited:
    the game display and the switch matrix stayed on David's desktop after a
    Stop with nothing running behind them (2026-09-13: "the windows are hanging
    forever").  A close request does nothing to such a frame - measured, both
    ignored WM_CLOSE - and ending msrdc.exe, the process that holds it, takes
    every Linux window and PulseAudio down with it.  Hiding is the one safe
    thing; the frames go for good at the next WSL restart."""
    if sys.platform != "win32":
        return 0
    try:
        hwnds = rig_ghosts(_desktop_windows() if windows is None else windows)
        if hide is None:
            import ctypes
            user32 = ctypes.WinDLL("user32")

            def hide(h):
                user32.ShowWindowAsync(ctypes.c_void_p(h), 0)   # SW_HIDE
        for h in hwnds:
            hide(h)
        return len(hwnds)
    except Exception:                                      # noqa: BLE001
        return 0


def attach_dongle_cmd():
    """Hand the Sentinel key to WSL.

    ``usbipd`` needs a WSL session ALREADY RUNNING or it fails with "There is
    no WSL 2 distribution running" — which is why the panel pokes WSL awake
    first rather than trusting that something else has.
    """
    exe = usbipd_path()
    if not exe:
        return None
    return [exe, "attach", "--wsl", "--hardware-id", HASP_VID_PID]


def detach_dongle_cmd():
    """Give the key plugged into this PC back to Windows (PAD-1960): with a
    network key set, a local key left in WSL could be the one the game
    opens.  A key attached over the network is not usbipd-win's and stays."""
    exe = usbipd_path()
    if not exe:
        return None
    return [exe, "detach", "--hardware-id", HASP_VID_PID]


def attach_verdict(text):
    """What ``usbipd attach`` said, as one word.

    "nokey"     - no device with the key's id is plugged in
    "notshared" - the key is plugged in, but into a USB port usbipd has not
                  been allowed to share (``bind``) yet.  A binding belongs to
                  the PORT, not the key, so moving the key to another socket -
                  which the panel's own "unplug and replug it" advice invites -
                  lands here, and only an administrator can bind (PAD-1573:
                  the tab ran a plain ``usbipd bind``, Windows refused it
                  without a word, and every retry met the same refusal)
    "admin"     - usbipd wants administrator rights for what was asked
    "already"   - the key is attached already (not a failure)
    ""          - anything else, including success
    """
    low = (text or "").lower()
    if "no devices found" in low or "no device" in low:
        return "nokey"
    if "not shared" in low:
        return "notshared"
    if "administrator" in low or "access denied" in low:
        return "admin"
    if "already attached" in low:
        return "already"
    return ""


def bind_dongle_elevated_cmd():
    """Share the key's USB port with usbipd, as administrator (one Windows
    permission prompt).  The PowerShell exits with usbipd's own exit code, and
    non-zero with Windows' words when the prompt is declined.  None without
    usbipd."""
    exe = usbipd_path()
    if not exe:
        return None
    ps = ("$p = Start-Process -FilePath '%s' -ArgumentList "
          "'bind','--hardware-id','%s' -Verb RunAs -WindowStyle Hidden "
          "-Wait -PassThru; exit $p.ExitCode"
          % (exe.replace("'", "''"), HASP_VID_PID))
    return ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", ps]


def key_on_pc():
    """Is the Sentinel key plugged into the PC, whatever WSL can see?

    ``status.sh``'s ``dongle_present`` is a WSL question - it reads sysfs
    INSIDE the distro - so a key sitting in the machine but not passed through
    by usbipd reads as absent, and the panel said "No security key" at a user
    looking straight at the key.  Those are different faults: one needs a key,
    the other needs an attach, and the panel already knows how to do the second.

    Returns True / False, or None when usbipd cannot be asked at all.
    """
    exe = usbipd_path()
    if not exe:
        return None
    try:
        out = subprocess.run([exe, "list"], stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT, timeout=20,
                             creationflags=_rig.CREATE_FLAGS)
    except Exception:                                      # noqa: BLE001
        return None
    return HASP_VID_PID in out.stdout.decode("utf-8", "replace").lower()


#: The WSL head the network key's commands last ran under (PAD-1970).
_REMOTE_HEAD = {"head": None}


def _fresh_remote_head():
    """The app's distro (core/runtime.py), asked honestly: a cold status
    cache answers "the machine's default" on an interface thread, and a
    release sent there is a release in another Linux than the attach."""
    from ..core import runtime
    if runtime.known_state() is None:
        runtime.status(refresh=True)
    return runtime.wsl_head(root=True)


def remote_head():
    """``wsl.exe -d X -u root`` for the network key's commands: the one the
    attach ran under, kept for its probes and its release, so all of them go
    to the same Linux (PAD-1970).  Before the first, the app's distro."""
    return list(_REMOTE_HEAD["head"] or _fresh_remote_head())


def remote_run(cmd, timeout=90):
    """Run a bash command as root in the app's WSL, as the extract does
    (core/runtime.py's distro), and return what it printed.

    Every call goes to the distro the last one that answered used, so the
    attach, the probes and the release run in the same Linux.  Only when
    that distro does not answer (it would not start: PAD-1970 saw
    PAD-Runtime time out while Ubuntu ran) is the app's distro asked again;
    the script finds the attachment from either, through the kernel's own
    state."""
    def run(head):
        try:
            out = subprocess.run(head + ["--", "bash", "-c", cmd],
                                 stdout=subprocess.PIPE,
                                 stderr=subprocess.STDOUT, timeout=timeout,
                                 creationflags=_rig.CREATE_FLAGS)
        except subprocess.TimeoutExpired as exc:
            return (exc.output or b"").decode("utf-8", "replace")
        return out.stdout.decode("utf-8", "replace")

    head = remote_head()
    out = run(head)
    if "RESULT " not in out and _REMOTE_HEAD["head"] is not None:
        from ..core import runtime
        runtime.invalidate()
        fresh = _fresh_remote_head()
        if fresh != head:
            head, out = fresh, run(fresh)
    if "RESULT " in out:
        _REMOTE_HEAD["head"] = head
    return out


#: (headline, hint) for what the key server said about a key this rig cannot
#: see yet; %s is "bus 1-4 on 192.168.1.20".
REMOTE_STATES = {
    "offered": ("Key ready on the key server",
                "The key (%s) is free. Start attaches it over the network "
                "and Stop hands it back."),
    "attached": ("Key attached from the key server",
                 "The key (%s) is attached over the network."),
    "unreachable": ("Key server not answering",
                    "Nothing answers for %s. Check that the PC with the key "
                    "is on, that usbipd runs there, and that its TCP port "
                    "(3240 unless you gave another) is open to this PC."),
    "notexported": ("Key not offered by the server",
                    "The key server answers but does not offer %s: it is in "
                    "use by another PC, not shared (usbipd bind), or on "
                    "another bus ID."),
    "nokey": ("Key not offered by the server",
              "%s answers but offers no security key: on a JJP machine with "
              "key sharing, is the key in it? On a PC, is it shared there "
              "(usbipd bind)?"),
    "several": ("Several keys on the key server",
                "%s offers more than one security key. Type the bus ID of "
                "this game's key."),
    "inuse": ("Key in use by another PC",
              "The key server has %s, but another PC is using it. Start "
              "can borrow it once that PC hands it back."),
    "nodirectory": ("Key server is on",
                    "%s answers, but cannot say whether the key is free. It "
                    "runs an older PAD, or only usbipd. Start checks the key "
                    "when it wakes WSL."),
    "noclient": ("No USB/IP client",
                 "A key on another PC (%s) needs the usbip client that "
                 "usbipd-win installs. Install usbipd-win on this PC."),
}


def key_badge(info, verdict=None):
    """(tone, text) for the picture on the Security key card (PAD-1956).

    tone is "ok" (green check), "wait" (amber), "bad" (red cross) or "" while
    the first poll has not answered.  ``verdict`` is the (label, hint) of a
    run that just failed on its key, which outranks a key that is present.
    """
    if verdict:
        return "bad", "%s." % verdict[0]
    remote = info.get("key_remote")
    where = info.get("key_remote_where") or "the key server"
    game = info.get("key_remote_game")
    for_game = " It is the key for %s." % game if game else ""
    if remote == "attached":
        return "ok", "Key attached: %s.%s" % (where, for_game)
    if info.get("dongle_present") == "1" and not remote:
        if info.get("key_title"):
            # PAD-2216: Find the key's game has tried it on the images
            return "ok", "Key found. It opens %s." % info["key_title"]
        return "ok", "Key found. The game can read it."
    if remote == "offered":
        return "ok", "Key ready: %s is free.%s Start borrows it." % (
            where, for_game)
    if remote == "inuse":
        return "bad", "Key in use: %s has it.%s" % (
            info.get("key_remote_user") or "another PC", for_game)
    if remote == "nodirectory":
        return "wait", ("The key server is on, but cannot say if the key is "
                        "free. Start checks the key.")
    if remote:
        return "bad", "%s." % remote_state(remote, where)[0]
    if info.get(_wsl_up.ASLEEP_KEY):
        # PAD-1965: WSL is asleep, so nothing in it was asked.  What Windows
        # itself can see of a key in this PC, never "Looking..." for good.
        if info.get("key_on_pc") == "1":
            return "ok", "Key found in this PC. Start hands it to the game."
        if info.get("key_on_pc") == "0":
            return "bad", "No key found in this PC. Plug in the purple JJP key."
        return "", "WSL is asleep. Start checks the key."
    if info.get("key_on_pc") == "1":
        return "wait", "Key found in this PC. Handing it to the game…"
    if info.get("dongle_present") == "0":
        return "bad", "No key found. Plug in the purple JJP key."
    return "", "Looking for the key…"


def directory_kind(reply, busid="", port_open=False):
    """(kind, game, user) for the network key from the key server's own
    list of keys (``keyserver.core.ask_list``), which Windows asks over UDP
    with no WSL (PAD-1965).  ``kind`` is one of REMOTE_STATES' keys, ``game``
    the key's game in words or "", ``user`` who has it or "".

    ``reply`` None: the server did not answer the question.  ``port_open``
    then says whether its USB/IP port answers, i.e. the PC is on but runs an
    older PAD or only usbipd ("nodirectory"), or nothing is there
    ("unreachable")."""
    from ..keyserver import core as keyserver
    if not isinstance(reply, dict):
        return ("nodirectory" if port_open else "unreachable"), "", ""
    keys = [k for k in reply.get("keys") or [] if isinstance(k, dict)]
    if not keys:
        return "nokey", "", ""
    if busid:
        keys = [k for k in keys if k.get("busid") == busid]
        if not keys:
            return "notexported", "", ""
    if len(keys) > 1:
        return "several", "", ""
    key = keys[0]
    game = keyserver.display(key.get("game")) if key.get("game") else ""
    state = key.get("state")
    if state in ("free", "yours"):
        # "yours": the server still lists this PC, whose WSL is down, so
        # nothing holds it; Start attaches it again
        return "offered", game, ""
    if state == "used":
        return "inuse", game, key.get("user") or ""
    if state == "unshared":
        return "notexported", game, ""
    return "nodirectory", game, ""


def remote_run_would_boot():
    """Would :func:`remote_run` start WSL or its distro?  Then the network
    key is asked about from Windows instead (PAD-1965)."""
    from ..core import runtime
    try:
        # the pinned head when there is one; asking the runtime honestly
        # here could itself wake WSL, which is what this question avoids
        head = _REMOTE_HEAD["head"] or runtime.wsl_head(root=True)
        return _wsl_up.cmd_would_boot(list(head) + ["--", "true"])
    except Exception:                                      # noqa: BLE001
        return False


def remote_state(kind, where):
    label, hint = REMOTE_STATES.get(kind, ("Key server: no answer",
                                           "Could not ask about %s."))
    return label, hint % (where or "the key")


#: why ``watch.sh`` ended, by its exit code (a key verdict has its own words)
EXIT_TEXT = {
    2: "The emulator needs to run as root inside WSL.",
    3: "The game could not be read from this ISO.",
    4: "The machine's file system could not be set up. Press Fix stuck state, then Start.",
    5: "The security key or a needed file is missing. The log says which.",
    8: "The game closed right after it started. The log says why.",
    9: "The emulator's display did not come up. Press Fix stuck state, then Start.",
    75: "The emulator is in use by another run. Try again when it has ended.",
}


def key_failure(line):
    """(headline, hint) if this rig line is a key verdict, else None.

    H0007 — "Sentinel key not found" — covers TWO faults with opposite fixes,
    and the panel used to report only the first.  On 2026-08-20 that cost an
    hour: it said "wrong key, plug in the GunsNRoses key" while the truth was
    that the licence daemon could see NO key at all, so every title failed the
    same way, including the one whose key WAS plugged in.  ``run_game.sh`` now
    distinguishes them and this reads its verdict rather than guessing one.
    """
    if line.startswith("NO KEY:"):
        return ("No security key",
                "No Sentinel key is visible inside WSL — the passthrough is "
                "not up, or it dropped. Plug the key in and press Start; the "
                "panel re-attaches it for you.")
    if line.startswith("KEY NOT ACCEPTED:"):
        return ("Key not accepted",
                "The key is visible in WSL but the game could not open it. "
                "Either it is another JJP title's key — they are per-title — "
                "or the license daemon never picked it up, which no key swap "
                "fixes. The log line below says how to tell the two apart. "
                "Find the key's game tries this key on your other JJP "
                "images and picks the one it opens.")
    # The pre-2026-08-20 wording, still understood so an older rig script in a
    # half-updated checkout does not silently stop being reported.
    if "WRONG KEY" in line:
        return ("Wrong key for this game",
                "The plugged-in key runs a different JJP title. JJP keys are "
                "per-title — plug in this game's own key.")
    return None


def state_text(info):
    """(label, hint) for the panel's headline, from status.sh's key=value.

    The order of these tests is the order a user hits them, so the FIRST thing
    that is wrong is what they are told about — a run with no key is not
    "stopped", it is "no security key", and saying "stopped" would send them
    looking in the wrong place.
    """
    if not platform_ok() and (info or {}).get("wsl") != "1":
        return NOT_HERE_STATE, NOT_HERE
    if not info:
        return "Checking…", ""
    if info.get(_wsl_up.ASLEEP_KEY):
        return _wsl_up.ASLEEP_STATE
    if info.get("wsl") != "1":
        return "WSL not answering", "The rig is a Linux program and runs inside WSL."
    procs = int(info.get("game_procs") or 0)
    if procs:
        bits = []
        rss = int(info.get("game_rss_kb") or 0)
        if rss:
            bits.append("%.1f GB" % (rss / 1024.0 / 1024.0))
        up = int(info.get("game_uptime_s") or 0)
        if up:
            bits.append("%d:%02d" % (up // 60, up % 60))
        if info.get("frames_in", "0") != "0":
            bits.append("%s frames in" % info["frames_in"])
        if info.get("board_nodes", "0") == "0":
            bits.append("NO BOARDS — no switches or LEDs")
        return "Running", "  ·  ".join(bits)
    if info.get("dongle_present") != "1" and info.get("key_remote"):
        # The key lives in another PC (PAD-529): what the server says about
        # it, not "plug it in" - there is nothing to plug in here.
        return remote_state(info["key_remote"], info.get("key_remote_where",
                                                          ""))
    if info.get("dongle_present") != "1":
        # The key can be IN the PC and still invisible to the rig: usbipd has
        # to hand it to WSL first.  Saying "no security key" to someone looking
        # at the key in the port is how this presented.
        if info.get("key_on_pc") == "1":
            return ("Key not passed through yet",
                    "The key is in this PC but WSL cannot see it yet — it has "
                    "to be handed over by usbipd. Doing that now; it takes a "
                    "few seconds.")
        return ("No security key",
                "Plug in the purple JJP USB key. The game's code is encrypted "
                "with it — this is not a check that can be skipped.")
    if info.get("image_mounted") != "1":
        return "No image mounted", "Pick a JJP ISO and press Start."
    return "Stopped", ""


# ----------------------------------------------------------------------
# The panel's numbers and tables (class attributes of the Tk JJPEmulatePanel).

#: Status poll period while something is running.  Each poll is one
#: ``wsl.exe`` round trip.
POLL_MS = 2000

#: Poll period when the rig is idle.  A machine with no emulator on it is
#: not worth a WSL spawn every two seconds for as long as the app is open —
#: that is 1,800 round trips an hour to be told "off", and after a Windows
#: reboot the first of them boots the whole WSL VM.  This is the same guard
#: the Spike 2 panel carries, and a second polling tab in the same app
#: doubles the exposure it exists for.
POLL_IDLE_MS = 10000

#: Fast retry until the FIRST answer, so a freshly opened tab settles
#: quickly instead of showing "Checking…" for ten seconds.
POLL_FIRST_MS = 700

#: The launch's section headers (watch.sh prints one per step) -> the
#: footer ladder's slot, as MainWindow.set_emulate_progress names them:
#: copy = the first chip (Restore image), boot = the second, techalerts =
#: the third (Game: the game, or the multi-boot menu before it), run =
#: Ready.  Item 118, David 2026-09-13: the JJP tab showed Stern's ladder
#: and never moved it.
FOOTER_STEPS = (("== tools ==", "copy", 0, "Checking the emulator's tools…"),
                ("== mount image ==", "copy", 0, "Restoring the image…"),
                ("== jail ==", "boot", None, "Booting: the jail…"),
                ("== dongle ==", "boot", None, "Booting: the security key…"),
                ("== audio ==", "boot", None, "Booting: audio…"),
                ("== boards ==", "boot", None, "Booting: the boards…"),
                ("== display ==", "boot", None, "Booting: the display…"),
                ("== game", "techalerts", None, "Starting the game…"))
#: mount.sh's restore progress: "  sda3: 40%".
RESTORE_PCT = re.compile(r"^\s*(sda\d+): (\d+)%$")


# ---------------------------------------------------------------------------
# PAD-2216: which game does this key open?
#
# A JJP key says nothing about its title over USB (every one is 0529:0001),
# so the only test is the one the machine makes: start the game and see if
# it gets past H0007.  ``watch.sh`` with JJP_PROBE=1 does exactly that, on a
# private display with no sound, and prints one PROBE: line with the answer.
# The helpers below read that line and choose which images to try.
# ---------------------------------------------------------------------------

_PROBE_RE = re.compile(
    r"^PROBE: (accepted|refused|nokey|failed)(?: ([^ ]+))?(?: (.*))?$")


def parse_probe(line):
    """(kind, title, why) from a rig ``PROBE:`` line, else None."""
    m = _PROBE_RE.match((line or "").strip())
    if not m:
        return None
    return m.group(1), m.group(2) or "", m.group(3) or ""


# Every JJP key has the same USB IDs, but the licence daemon knows each key
# by an ID of its own; dongle.sh prints it as "KEYID: <id>" once the daemon
# is up.  The app remembers which game each ID opened (settings
# ``jjp_key_ids``: {id: {"title", "iso", "when"}}), wherever the key is
# plugged in next time.
_KEYID_RE = re.compile(r"^KEYID: (\d{1,20})$")


def parse_key_id(line):
    """The key ID from a rig ``KEYID:`` line, else None."""
    m = _KEYID_RE.match((line or "").strip())
    return m.group(1) if m else None


def remember_key(store, key_id, title, iso, now=None):
    """*store* (the ``jjp_key_ids`` setting, or None) with *key_id* noted as
    opening *title* from *iso*.  Returns the new dict."""
    out = dict(store) if isinstance(store, dict) else {}
    if key_id and title:
        out[str(key_id)] = {"title": title, "iso": iso or "",
                            "when": int(now if now is not None
                                        else time.time())}
    return out


def known_key(store, key_id):
    """(title, iso) remembered for *key_id*, else ("", "")."""
    entry = (store or {}).get(str(key_id or "")) \
        if isinstance(store, dict) else None
    if not isinstance(entry, dict) or not entry.get("title"):
        return "", ""
    return str(entry["title"]), str(entry.get("iso") or "")


def put_first(todo, title, iso=""):
    """*todo* (probe_candidates' list) with *title*'s image moved to the
    front; *iso* is added for it when the list has no image of that game."""
    key = title_of(title)[0]
    first = [t for t in todo if key is not None and t[0] == key]
    rest = [t for t in todo if t not in first]
    if not first and iso and os.path.isfile(iso):
        k, display = title_of(iso)
        first = [(k, display or title, iso)]
    return first + rest


def known_key_hint(title):
    """The Key not accepted hint when the app knows the key's game."""
    return ("This key opens %s. Pick that game's image and press Start, or "
            "plug in this game's own key." % title)


def _norm(text):
    return re.sub(r"[^a-z0-9]", "", (text or "").lower())


def title_of(text):
    """(game_key, display) for a file name, rig title or game name in
    words ("GunsNRoses-v03.03.iso", "Guns N' Roses"), else (None, None)."""
    from ..plugins.jjp.games import GAME_DB
    name = _norm(os.path.basename(text or ""))
    if not name:
        return None, None
    for key, info in GAME_DB.items():
        if name == _norm(key) or name == _norm(info["display"]):
            return key, info["display"]
    for key, info in GAME_DB.items():
        for prefix in info["filename_prefixes"]:
            if _norm(prefix) in name:
                return key, info["display"]
    return None, None


def _iso_mtime(path):
    try:
        return os.path.getmtime(path)
    except OSError:
        return 0.0


def probe_candidates(current, history=(), guesses=(), scan_dirs=True):
    """The JJP images to try a key on, best guess first.

    Returns ``[(game_key or None, display, path)]``: existing ``.iso`` files
    only, one per game.  The picked image comes first, then the image
    history, then the other JJP images in the same folders (newest first),
    so the version the user picked is the one tried for its game.  An image
    whose name says no game is kept only when the user chose it.
    ``guesses`` are game keys likely to be the answer (the key server's
    name for the key, the game it opened last time); they go to the front.
    """
    chosen = []
    for p in [current] + list(history or ()):
        p = (p or "").strip()
        if p and p not in chosen:
            chosen.append(p)
    found = []
    seen_paths = set()

    def add(path, picked):
        if not path.lower().endswith(".iso") or not os.path.isfile(path):
            return
        k = os.path.normcase(os.path.abspath(path))
        if k in seen_paths:
            return
        seen_paths.add(k)
        key, display = title_of(path)
        if key is None and not picked:
            return
        if key is not None and any(f[0] == key for f in found):
            return
        found.append((key, display or os.path.basename(path), path))

    for p in chosen:
        add(p, True)
    if scan_dirs:
        dirs = []
        for p in chosen:
            d = os.path.dirname(p)
            if d and d not in dirs and os.path.isdir(d):
                dirs.append(d)
        for d in dirs:
            try:
                names = [os.path.join(d, n) for n in os.listdir(d)]
            except OSError:
                continue
            names.sort(key=_iso_mtime, reverse=True)
            for p in names:
                add(p, False)
    first = title_of(current)[0] if current else None
    order = [g for g in guesses if g] + ([first] if first else [])

    def rank(item):
        return order.index(item[0]) if item[0] in order else len(order)
    return sorted(found, key=rank)    # stable: the rest keep their order


# ---------------------------------------------------------------------------
# The search itself (PAD-2216), shared by the Emulate tab's Find the key's
# game and the key server's button for each key (PAD-2219).  The callers
# bring how to run the rig and where to say what is happening.
# ---------------------------------------------------------------------------

def probe_cmd(iso):
    """The rig command that tries the key on *iso* (watch.sh, JJP_PROBE=1:
    a private display, no sound)."""
    return rig_cmd_root("watch.sh", iso,
                        env=["JJP_PROBE=1"] + rigslot.board_env()
                        + rigslot.quiet_env())


def probe_image(iso, run, on_line=None):
    """Start *iso*'s game just long enough to see if the key opens it.

    ``run(cmd, timeout, on_line)`` runs the rig command, feeding each line
    printed, and returns its exit code.  Returns ``(kind, why, key_ids)``:
    kind is "accepted", "refused", "nokey" or "failed" (the game could not
    be tried; *why* says why); key_ids are the KEYID: lines seen."""
    got = {}
    ids = []

    def line(text):
        if on_line is not None:
            on_line(text)
        kid = parse_key_id(text)
        if kid and kid not in ids:
            ids.append(kid)
        seen = parse_probe(text)
        if seen and "kind" not in got:
            got["kind"], got["why"] = seen[0], seen[2]

    rc = run(probe_cmd(iso), 1800, line)
    if "kind" in got:
        return got["kind"], got["why"], ids
    if rc == 75:
        return "failed", "another session is using the JJP rig", ids
    if rc == 5:
        return "nokey", "", ids
    return "failed", "the rig stopped (exit %s)" % rc, ids


def known_first(todo, tried, known, log=None):
    """The images still to try, the key's remembered game first.  *known*
    is ``(title, iso)`` from known_key."""
    title, iso = known or ("", "")
    if not title or title in tried:
        return todo
    out = put_first(todo, title, iso)
    if log is not None and out and out[0][1] == title \
            and (not todo or todo[0] != out[0]):
        log("JJP: this key opened %s before: trying it next." % title)
    return out


NO_KEY_SEEN = ("No security key is visible to the game, so no image can open "
               "it. Plug the key in and try again.")


def search_key(todo, probe, say, log, stopped, known=None):
    """Try the key on each image in *todo* (probe_candidates' list) until
    one opens.

    ``probe(iso, display)`` -> ``(kind, why, key_ids)`` (probe_image);
    ``say(msg, bad=False)`` shows progress; ``log(line)`` logs;
    ``stopped()`` is True once the user pressed Stop; ``known(key_id)`` ->
    ``(title, iso)`` remembered for a key ID.  Returns a dict: kind
    ("found", "nokey", "stopped" or "none"), display and iso of the game
    found, tried (the games tried) and key_id (the key seen in the last
    run, when there was exactly one).  Says everything but the find."""
    todo = list(todo)
    tried = []
    out = {"kind": "none", "display": "", "iso": "", "tried": tried,
           "key_id": None}
    i = 0
    while i < len(todo):
        _key, display, iso = todo[i]
        i += 1
        if stopped():
            say("Search stopped. Tried %s." % ", ".join(tried) if tried
                else "Search stopped.")
            log("JJP: finding the key's game: stopped.")
            out["kind"] = "stopped"
            return out
        say("Trying %s (%d of %d)…" % (display, i, len(todo)))
        log("JJP: trying the key on %s (%s)." % (display, iso))
        kind, why, ids = probe(iso, display)
        out["key_id"] = ids[0] if len(ids) == 1 else None
        tried.append(display)
        if kind == "accepted":
            out.update(kind="found", display=display, iso=iso)
            return out
        if kind == "nokey":
            say(NO_KEY_SEEN, True)
            out["kind"] = "nokey"
            return out
        if kind == "refused":
            log("JJP: %s does not open with this key." % display)
            if known is not None:
                todo[i:] = known_first(todo[i:], tried, known(out["key_id"]),
                                       log)
        else:
            log("JJP: %s could not be tried%s." % (
                display, ": " + why if why else ""))
    say("None of your %d JJP image(s) opens this key. Add the image for its "
        "game and try again." % len(tried), True)
    log("JJP: no image opened the key. Tried: %s." % ", ".join(tried))
    return out


def stream_run(cmd, timeout, on_line=None):
    """Run a rig command with no window, feeding each non-empty line to
    *on_line* as it is printed; killed after *timeout* seconds.  Returns the
    exit code, or None when it could not start."""
    import threading
    try:
        proc = subprocess.Popen(
            cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL, bufsize=1, universal_newlines=True,
            encoding="utf-8", errors="replace",
            creationflags=_rig.CREATE_FLAGS)
    except Exception:                                      # noqa: BLE001
        return None
    killer = threading.Timer(timeout, proc.kill)
    killer.daemon = True
    killer.start()
    try:
        for line in proc.stdout:
            line = line.rstrip()
            if line and on_line is not None:
                try:
                    on_line(line)
                except Exception:                          # noqa: BLE001
                    pass
    finally:
        killer.cancel()
        proc.stdout.close()
        proc.wait()
    return proc.returncode


def attach_busid_cmd(busid):
    """Hand the key in USB port *busid* to WSL (the key server knows each
    key by its port; usbipd's hardware-id attach picks any key)."""
    exe = usbipd_path()
    return [exe, "attach", "--wsl", "--busid", str(busid)] if exe else None


def detach_busid_cmd(busid):
    exe = usbipd_path()
    return [exe, "detach", "--busid", str(busid)] if exe else None


def pad_settings():
    """PAD's saved settings, read only ({} when there are none).  For the
    key server, a process of its own: it never writes them, as PAD rewrites
    the whole file from what it holds."""
    import json
    from ..core import config
    try:
        with open(config.SETTINGS_FILE, encoding="utf-8") as f:
            st = json.load(f)
    except (OSError, ValueError):
        return {}
    return st if isinstance(st, dict) else {}


def image_history(settings):
    """The JJP images PAD opened before: the Emulate tab's, then Extract's."""
    hist = ((settings or {}).get("path_history") or {}).get("jjp") or {}
    return list(hist.get("jjp_emulate_iso") or []) \
        + list(hist.get("extract_input") or [])


def key_in_wsl():
    """Does WSL see a JJP key now?  (usbipd's attach is asynchronous.)"""
    try:
        out = subprocess.run(
            ["wsl.exe", "-e", "bash", "-lc",
             "for d in /sys/bus/usb/devices/*; do "
             "[ -f $d/idVendor ] || continue; "
             "[ \"$(cat $d/idVendor)\" = 0529 ] && "
             "[ \"$(cat $d/idProduct)\" = 0001 ] && { echo yes; exit 0; }; "
             "done; echo no"],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=30,
            stdin=subprocess.DEVNULL, creationflags=_rig.CREATE_FLAGS)
        return b"yes" in out.stdout
    except Exception:                                      # noqa: BLE001
        return False
