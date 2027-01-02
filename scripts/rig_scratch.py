"""PAD-1706: the private scratch folder of a proof run, gone when the run ends.

A rig proof (``scripts/proof_pad<N>_rig.py``) serves the app on a scratch folder of its own and points the app's
TEMP inside it, so a Try it run there builds its override set (``spike2_mode_tryit``, a grown 1.5-1.8 GB image.bin)
in the scratch. Before this, nothing removed the folder: on 2026-11-29 %TEMP% held 16 of them, 55 GB in a day,
each with its own copy of the same card cache entry too.

Now::

    scratch = rig_scratch.make("pad1706rig-")      # instead of tempfile.mkdtemp(prefix=...)

* removes the folder when the run ends - normally, on an exception, on Ctrl+C or a console close (atexit, after
  stopping any app server :mod:`webui_shot` started, which would hold its files open);
* first SWEEPS the temp dir: any scratch whose owning process is gone (a run killed outright, which no finally can
  catch) is removed, as is a folder of the old ``pad<N>rig-``/``pad<N>app-`` shape with no owner file once it is
  :data:`OWNERLESS_GRACE` old (from a branch made before this helper);
* never holds a card cache of its own: :func:`webui_shot.start_server` hands the app the host's one shared card
  cache (``PAD_CARD_CACHE_DIR``, keyed by the card's hash) whenever a run moves its TEMP.

``PAD_KEEP_SCRATCH=1`` keeps a run's folder to look at afterwards (the next run's sweep then removes it).

    python scripts/rig_scratch.py sweep        # remove every dead run's folder now
    python scripts/rig_scratch.py list         # what is there, whose, and how big
"""
from __future__ import annotations

import atexit
import json
import os
import re
import shutil
import signal
import stat
import sys
import tempfile
import time

#: the file in a scratch folder naming the process that owns it
OWNER = ".pad_scratch_owner.json"
KEEP_ENV = "PAD_KEEP_SCRATCH"
#: a folder of the old shape with no owner file is left alone this long (a run on an older branch may still use it)
OWNERLESS_GRACE = 6 * 3600
OLD_NAME = re.compile(r"^pad\d+(rig|app)-[A-Za-z0-9_]{8}$")

_MINE = []          # folders this process made, removed at exit
_HOOKED = []


def host_temp():
    return tempfile.gettempdir()


# ---- is a process still there --------------------------------------------------------------------------------------
def process_start(pid):
    """An identity for the running process ``pid`` (its start time), or None when there is none."""
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return None
    if pid <= 0:
        return None
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.OpenProcess.restype = wintypes.HANDLE
        h = k32.OpenProcess(0x1000, False, pid)         # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return None
        try:
            code = wintypes.DWORD()
            if not k32.GetExitCodeProcess(h, ctypes.byref(code)) or code.value != 259:      # STILL_ACTIVE
                return None
            t = [wintypes.FILETIME() for _ in range(4)]
            if not k32.GetProcessTimes(h, *[ctypes.byref(x) for x in t]):
                return 0
            return (t[0].dwHighDateTime << 32) | t[0].dwLowDateTime
        finally:
            k32.CloseHandle(h)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return None
    except PermissionError:
        pass
    try:
        with open("/proc/%d/stat" % pid, encoding="utf-8", errors="replace") as f:
            return int(f.read().rsplit(")", 1)[1].split()[19])
    except (OSError, ValueError, IndexError):
        return 0


def read_owner(path):
    try:
        with open(os.path.join(path, OWNER), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def owner_alive(owner):
    now = process_start(owner.get("pid"))
    return now is not None and (not owner.get("start") or not now or now == owner["start"])


# ---- removing ------------------------------------------------------------------------------------------------------
def _onerror(func, path, _exc):
    try:
        os.chmod(path, stat.S_IWRITE)
        func(path)
    except OSError:
        pass


def remove(path):
    """Remove ``path`` and all in it; True when it is gone. Files still held open stay for the next sweep."""
    for _ in range(3):
        shutil.rmtree(path, onerror=_onerror)
        if not os.path.exists(path):
            return True
        time.sleep(1)
    return False


def _age(path, now, cap=200000):
    """Seconds since anything in ``path`` changed: the whole tree, so a run writing only deep inside it (a set
    being built under tmp/) still reads as in use."""
    try:
        newest, seen = os.path.getmtime(path), 0
    except OSError:                                       # its run took it away while we looked
        return 0
    for root, dirs, files in os.walk(path):
        for n in dirs + files:
            try:
                newest = max(newest, os.lstat(os.path.join(root, n)).st_mtime)
            except OSError:
                pass
            seen += 1
            if seen > cap:
                return now - newest
    return now - newest


def stale(path, now=None, procs=None):
    """Why the folder ``path`` is a dead run's (a sentence), or "" when it is not, or may still be in use.
    ``procs`` (:func:`_processes`) lets an old-shape folder whose app server outlived its run count as dead (the
    server keeps touching its files, so it never ages)."""
    name = os.path.basename(path)
    owner = read_owner(path)
    if owner is not None:
        if owner_alive(owner):
            return ""
        return "its run (pid %s, %s) is gone" % (owner.get("pid"), owner.get("prefix") or name)
    if OLD_NAME.match(name):
        held = _holders(path, procs or [])
        if held:
            if all(_orphan(pid, ppid) for pid, ppid, _ in held):
                return "no owner; only an app server left running by its gone run (pid %s)" % (
                    ", ".join(str(h[0]) for h in held))
            return ""
        age = _age(path, time.time() if now is None else now)
        if age > OWNERLESS_GRACE:
            return "no owner and untouched for %.1f h" % (age / 3600)
    return ""


def candidates(base=None):
    base = base or host_temp()
    try:
        names = os.listdir(base)
    except OSError:
        return []
    out = []
    for n in names:
        p = os.path.join(base, n)
        if n.startswith("pad") and os.path.isdir(p) and not os.path.islink(p) \
                and (OLD_NAME.match(n) or os.path.isfile(os.path.join(p, OWNER))):
            out.append(p)
    return sorted(out)


def _processes():
    """``[(pid, parent pid, command line)]`` of every process there is."""
    out = []
    if os.name == "nt":
        import subprocess
        try:
            r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command",
                                "Get-CimInstance Win32_Process | ForEach-Object "
                                "{ \"$($_.ProcessId)`t$($_.ParentProcessId)`t$($_.CommandLine)\" }"],
                               capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except (OSError, subprocess.SubprocessError):
            return out
        for ln in r.stdout.splitlines():
            pid, ppid, cmd = (ln.split("\t", 2) + ["", ""])[:3]
            if pid.strip().isdigit() and ppid.strip().isdigit() and cmd:
                out.append((int(pid), int(ppid), cmd))
        return out
    for d in os.listdir("/proc") if os.path.isdir("/proc") else ():
        if d.isdigit():
            try:
                with open("/proc/%s/cmdline" % d, "rb") as f:
                    cmd = f.read().replace(b"\0", b" ").decode("utf-8", "replace")
                with open("/proc/%s/stat" % d, encoding="utf-8", errors="replace") as f:
                    ppid = int(f.read().rsplit(")", 1)[1].split()[1])
                out.append((int(d), ppid, cmd))
            except (OSError, ValueError, IndexError):
                pass
    return out


def _holders(path, procs):
    """The processes in ``procs`` running a program from inside ``path``."""
    key = os.path.normcase(os.path.abspath(path)) + os.sep
    return [(pid, ppid, cmd) for pid, ppid, cmd in procs if key in os.path.normcase(cmd) and pid != os.getpid()]


def _orphan(pid, ppid):
    """True when the run that started ``pid`` (its parent) is gone: no parent, or a newer process with its id."""
    mine, parent = process_start(pid), process_start(ppid)
    return parent is None or bool(mine and parent and parent > mine)


def _end_holders(paths, procs, log=None):
    """End every process running a program from inside one of ``paths`` (a dead run's app server, left running
    by a run killed before PAD-1706 tied the server to its run): it holds the folder's files open."""
    ended = []
    for pid, _ppid, cmd in [h for p in paths for h in _holders(p, procs)]:
        try:
            if os.name == "nt":
                import subprocess
                subprocess.run(["taskkill", "/T", "/F", "/PID", str(pid)], capture_output=True, timeout=60)
            else:
                os.kill(pid, signal.SIGKILL)
            ended.append(pid)
            if log:
                log("rig_scratch: ended pid %d, left running from a dead run's folder: %s" % (pid, cmd[:160]))
        except (OSError, Exception):        # noqa: BLE001
            pass
    if ended:
        time.sleep(2)
    return ended


def sweep(base=None, log=None, now=None):
    """Remove every dead run's folder in ``base`` (the temp dir), first ending any process still running from one.
    Returns the paths removed."""
    gone = []
    found = candidates(base)
    procs = _processes() if found else []
    dead = [(p, why) for p in found for why in [stale(p, now, procs)] if why]
    _end_holders([p for p, _ in dead], procs, log)
    for p, why in dead:
        if remove(p):
            gone.append(p)
            if log:
                log("rig_scratch: removed %s (%s)" % (p, why))
        elif log:
            log("rig_scratch: could not remove all of %s yet (%s); the next run tries again" % (p, why))
    return gone


# ---- making ----------------------------------------------------------------------------------------------------------
def _stop_servers():
    ws = sys.modules.get("webui_shot")
    if ws is not None and hasattr(ws, "stop_all"):
        ws.stop_all()


def cleanup():
    """Remove this process's folders now (atexit calls it too)."""
    if os.environ.get(KEEP_ENV) == "1":
        return
    if _MINE:
        _stop_servers()
    while _MINE:
        remove(_MINE.pop())


def _on_signal(signum, _frame):
    raise SystemExit(128 + signum)          # unwinds the finally blocks, then atexit runs cleanup()


def _hook():
    if _HOOKED:
        return
    _HOOKED.append(True)
    atexit.register(cleanup)
    for name in ("SIGTERM", "SIGBREAK", "SIGHUP"):
        sig = getattr(signal, name, None)
        if sig is None:
            continue
        try:
            if signal.getsignal(sig) in (signal.SIG_DFL, None):
                signal.signal(sig, _on_signal)
        except (ValueError, OSError):       # not the main thread
            pass


def make(prefix, base=None, log=print):
    """A new private scratch folder named ``<prefix><random>`` in ``base`` (default: the temp dir), after sweeping
    away dead runs' folders there; removed when this process ends."""
    base = base or host_temp()
    os.makedirs(base, exist_ok=True)
    sweep(base, log=log)
    path = tempfile.mkdtemp(prefix=prefix, dir=base)
    with open(os.path.join(path, OWNER), "w", encoding="utf-8") as f:
        json.dump({"pid": os.getpid(), "start": process_start(os.getpid()), "prefix": prefix,
                   "argv": sys.argv[:6], "made": time.strftime("%Y-%m-%d %H:%M:%S")}, f)
    _MINE.append(path)
    _hook()
    return path


def _size(path):
    total = 0
    for root, _dirs, files in os.walk(path):
        for n in files:
            try:
                total += os.lstat(os.path.join(root, n)).st_size
            except OSError:
                pass
    return total


def main(argv):
    cmd = argv[1] if len(argv) > 1 else "list"
    if cmd == "sweep":
        gone = sweep(log=print)
        print("%d removed" % len(gone))
        return 0
    if cmd == "list":
        for p in candidates():
            o = read_owner(p) or {}
            print("%6.2f GB  %-40s %s" % (_size(p) / 1e9, os.path.basename(p),
                                          stale(p) or ("in use by pid %s" % o.get("pid") if o else "recent, no owner")))
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
