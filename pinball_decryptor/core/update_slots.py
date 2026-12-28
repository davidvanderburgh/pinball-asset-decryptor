"""Blue-green updates on Windows: install the new version beside the running
one, then swap the two folders on Restart to update (PAD-1024).

daveyvandy: "One button push to restart the app and it quickly loads the new
version.  Background downloads / installs to speed things up."  The in-app
update ran the setup exe over the top of the install, and only once the app
had closed - so Restart waited on copying a few hundred MB of bundled Python,
repairing its permissions and compiling ~400 modules.  None of that needs
the app closed if it happens somewhere else.  So:

* **Stage** (in the background, while the user works).  The downloaded setup
  exe runs silently with ``/STAGED=2 /DIR=<app>.next``: a whole install of
  the new version in a sibling folder.  ``/STAGED`` (pinball_decryptor.iss,
  ``IsStaged``) leaves out everything that points outside that folder - the
  shortcuts, the uninstall entry, the Visual Pinball controller's
  registration - because the folder is about to be renamed.  Then what the
  user's install has that a fresh one lacks is copied in: the uninstaller
  (the staged install has none, and the one in place still lists the right
  paths) and whatever pip added to the bundled Python since
  (``install_prerequisites.ps1`` puts faster-whisper and sounddevice there,
  and a user may have added their own).  Last, the same ACL repair the
  installer runs, over the whole new Python.
* **Swap** (Restart to update).  A detached PowerShell helper waits for the
  app to exit, renames ``<app>`` to ``<app>.old`` and ``<app>.next`` to
  ``<app>`` - two renames on one volume, a fraction of a second - brings the
  uninstall entry's version up to date, registers the Visual Pinball
  controller from the new folder and starts the app through ``launcher.vbs``
  as the shortcuts do.  The shortcuts never change: they name ``<app>``.

THE STAGED FOLDER NEED NOT COME FROM THE SETUP EXE (PAD-1519).  A release
that publishes a file list is staged from the files already installed plus
the changed ones (core/update_delta.py, :func:`stage_delta_install`): a few
seconds instead of unpacking 710 MB.  Everything after the folder is filled
- the layout check, what is carried over, the ACL repair, the marker, the
swap - is the same code.

A FOLDER THAT WILL NOT RENAME IS SWAPPED ONE LEVEL DOWN (PAD-1529).  A
program whose working directory is ``<app>`` holds the folder itself open,
and Windows renames no folder that is: Explorer, started from the app by
v1.578.1's Restart Explorer button, sat in the install folder until the next
sign-in, and every update on that PC took the installer route - twice over,
since the old version came back up, fetched the setup exe and tried the same
swap again.  The helper now moves what is inside instead (every entry of
``<app>`` into ``<app>.old``, every entry of ``<app>.next`` into ``<app>``), which such a handle does
not stop, and undoes it when a file inside really is open.

ANY FAILURE FALLS BACK TO THE INSTALLER.  Staging that fails leaves Restart to
update running the downloaded setup exe the way the app always has.  A swap
that cannot rename (something still has a file open in the app's folder)
puts the folder back and runs that same installer, whose
``/FORCECLOSEAPPLICATIONS`` deals with the straggler.  The user ends up on
the new version either way; blue-green only makes it quick.
"""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading

#: the staged install's sibling folder, and the one the swap moves the
#: running version to (deleted once the new one has started)
NEXT_SUFFIX = ".next"
OLD_SUFFIX = ".old"
#: written into the staged folder once it is whole: what version it holds
MARKER = ".pad_staged.json"

#: the setup exe's switches for the background install.  ``/STAGED=2``, not
#: 1: the setup exe refuses 1, which only v1.349.0 - v1.350.0 send, so those
#: copies (whose swap helper never ran, PAD-1029) update through the plain
#: installer instead
STAGE_ARGS = ('/VERYSILENT /SUPPRESSMSGBOXES /NORESTART /NOCLOSEAPPLICATIONS '
              '/STAGED=2 /MERGETASKS="!runprereqs,!desktopicon" /DIR="%s"')
#: how long the background install may take before it is given up on
STAGE_TIMEOUT = 20 * 60

#: Inno's uninstall entry for the app's AppId (pinball_decryptor.iss)
UNINSTALL_KEY = (r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"
                 r"\{B8E2D4F6-9A3C-5E7B-CAF1-4A6B8D2E0F3C}_is1")

#: what a whole install of the app has (relative to its folder)
_LAYOUT = (os.path.join("python", "pythonw.exe"),
           os.path.join("python", "python.exe"),
           "launcher.vbs", "Pinball Asset Decryptor.pyw",
           os.path.join("pinball_decryptor", "__init__.py"))
_SITE = os.path.join("python", "Lib", "site-packages")
_VERSION_RE = re.compile(r'^__version__\s*=\s*["\']([^"\']+)["\']', re.M)


def installed_app_dir(executable=None, platform=None):
    """The installed app's folder when this process runs from one, else None.

    The bundled Python is ``<app>\\python\\pythonw.exe``, and an install made
    by the setup exe has its ``launcher.vbs`` and an Inno uninstaller beside
    it.  A source checkout, or anything else, has no business being swapped,
    so it keeps the plain over-the-top update.
    """
    if (platform or sys.platform) != "win32":
        return None
    exe = os.path.abspath(executable or sys.executable)
    app = os.path.dirname(os.path.dirname(exe))
    if os.path.basename(os.path.dirname(exe)).lower() != "python":
        return None
    if not os.path.isfile(os.path.join(app, "launcher.vbs")):
        return None
    try:
        names = os.listdir(app)
    except OSError:
        return None
    if not any(n.lower().startswith("unins") and n.lower().endswith(".exe")
               for n in names):
        return None
    return app


def next_dir(app_dir):
    return app_dir + NEXT_SUFFIX


def old_dir(app_dir):
    return app_dir + OLD_SUFFIX


def _app_tag(app_dir):
    """A short name for one install folder (two installs never share a
    staging folder or a swap lock)."""
    import hashlib
    import ntpath       # a Windows path, whatever host builds the text
    return hashlib.sha1(ntpath.normcase(ntpath.abspath(app_dir))
                        .encode("utf-8")).hexdigest()[:12]


def user_stage_dir(app_dir, local=None):
    """Where a copy of the app that runs WITHOUT Administrator gets the new
    version ready (PAD-1646), or None when it cannot.

    The app has started unelevated since PAD-1563, and ``<app>.next`` is in
    Program Files, which only an elevated program writes.  So from then on
    nothing was installed in the background at all, and every Restart to
    update ran the whole setup program: 37 s on David's PC against 6 s for
    the swap ("I'm seeing this screen for far too long").  Nothing about
    GETTING THE VERSION READY needs Administrator though - only putting it
    in place does.  So the folder is filled here, in the user's own
    ``%LOCALAPPDATA%``, and the swap helper, started elevated by the Restart
    click (one consent prompt, as the setup program had), renames it to
    ``<app>.next`` and swaps as before.

    ON THE SAME DRIVE AS THE APP, or not at all: the helper's move is then a
    rename, instant however big the folder; across drives it would be a copy
    of the whole app with the user waiting.
    """
    import ntpath
    local = local or os.environ.get("LOCALAPPDATA") or ""
    if not local or not app_dir:
        return None
    drive = ntpath.splitdrive(ntpath.abspath(app_dir))[0]
    if not drive or drive.lower() != ntpath.splitdrive(
            ntpath.abspath(local))[0].lower():
        return None
    return ntpath.join(ntpath.abspath(local), "pinball_decryptor", "update",
                       _app_tag(app_dir), "next")


def tree_version(folder):
    """The ``__version__`` an app folder holds, or None."""
    try:
        with open(os.path.join(folder, "pinball_decryptor", "__init__.py"),
                  encoding="utf-8") as f:
            m = _VERSION_RE.search(f.read())
    except OSError:
        return None
    return m.group(1) if m else None


def _layout_problem(folder, version):
    for rel in _LAYOUT:
        if not os.path.isfile(os.path.join(folder, rel)):
            return "the new install has no %s" % rel
    got = tree_version(folder)
    if got != version:
        return "the new install is v%s, not v%s" % (got, version)
    return None


def staged_version(app_dir, staged=None):
    """The version waiting in ``<app>.next`` (or in *staged*, the user's own
    staging folder), or None when there is no whole one (no marker: staging
    never finished, or never started)."""
    try:
        with open(os.path.join(staged or next_dir(app_dir), MARKER),
                  encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return None
    return data.get("version") if isinstance(data, dict) else None


def staged_install_ok(app_dir, version, staged=None):
    """True when ``<app>.next`` (or *staged*) holds a whole, finished
    install of *version*."""
    return (staged_version(app_dir, staged) == version
            and _layout_problem(staged or next_dir(app_dir), version) is None)


def _dist_name(entry):
    """The project a ``*.dist-info`` / ``*.egg-info`` folder belongs to,
    normalised (PEP 503), or None for anything else."""
    low = entry.lower()
    if not (low.endswith(".dist-info") or low.endswith(".egg-info")):
        return None
    return re.sub(r"[-_.]+", "-", entry.rsplit(".", 1)[0].split("-")[0]
                  ).lower()


def carry_over(app_dir, new_dir):
    """Copy into *new_dir* what the running install has and a fresh one does
    not.  Returns the relative paths copied.

    * The Inno uninstaller files (``unins000.exe`` / ``.dat``): the staged
      install made none, and the ones in place record this folder's paths,
      which the swap keeps.
    * site-packages entries the new bundle lacks: what pip added since.  A
      package the new bundle ships in any version is never copied over it -
      its ``*.dist-info`` is skipped by project name, and its package folder
      already exists - so an upgrade is not undone by an old copy.
    * ``python\\Scripts`` entries the new bundle lacks (pip's console
      scripts for those packages).
    """
    copied = []

    def _copy(src, dst, rel):
        if os.path.isdir(src):
            shutil.copytree(src, dst, ignore=shutil.ignore_patterns(
                "__pycache__"))
        else:
            shutil.copy2(src, dst)
        copied.append(rel)

    for name in os.listdir(app_dir):
        if name.lower().startswith("unins"):
            src = os.path.join(app_dir, name)
            dst = os.path.join(new_dir, name)
            if os.path.isfile(src) and not os.path.exists(dst):
                _copy(src, dst, name)
    for sub in (_SITE, os.path.join("python", "Scripts")):
        old_sub = os.path.join(app_dir, sub)
        new_sub = os.path.join(new_dir, sub)
        if not os.path.isdir(old_sub) or not os.path.isdir(new_sub):
            continue
        new_names = set(os.listdir(new_sub))
        new_dists = {_dist_name(n) for n in new_names} - {None}
        for name in sorted(os.listdir(old_sub)):
            if name in new_names or name == "__pycache__":
                continue
            dist = _dist_name(name)
            if dist is not None and dist in new_dists:
                continue
            _copy(os.path.join(old_sub, name), os.path.join(new_sub, name),
                  os.path.join(sub, name))
    return copied


def _repair_acls(folder, run):
    """The installer's bundled-Python ACL repair (pinball_decryptor.iss
    [Run]), over the staged copy, so what carry_over copied is readable by
    the unelevated user too.  Best effort, as it is there."""
    py = os.path.join(folder, "python")
    icacls = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"),
                          "System32", "icacls.exe")
    for args in (["/reset", "/T", "/C", "/Q"],
                 ["/grant", "*S-1-5-32-545:(OI)(CI)RX", "/T", "/C", "/Q"]):
        try:
            run([icacls, py] + args, capture_output=True, timeout=600,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except Exception:                               # noqa: BLE001
            pass


def _grant_before_fill(target, run):
    """The same permissions as :func:`_repair_acls` leaves, for a folder
    about to be filled by this process (PAD-1519): make ``<target>/python``
    empty and give it the grant, and every file then written under it
    inherits it.  ``icacls /reset /T`` then ``/grant /T`` over the finished
    tree walks 8,500 files twice - 9 of the 13 seconds a delta took - to
    arrive at what new files under a folder have anyway: nothing but
    inherited entries, and the Users read grant."""
    py = os.path.join(target, "python")
    os.makedirs(py)
    icacls = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"),
                          "System32", "icacls.exe")
    try:
        run([icacls, py, "/grant", "*S-1-5-32-545:(OI)(CI)RX", "/C", "/Q"],
            capture_output=True, timeout=120,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except Exception:                                   # noqa: BLE001
        pass


#: one background install at a time: a newer release found while one runs
#: cancels it, but its setup exe finishes its copy before the cancel is seen,
#: and the next must not clear the folder under it
_STAGE_LOCK = threading.Lock()


def stage_install(setup_path, app_dir, version, run=None, cancel_cb=None,
                  progress_cb=None):
    """See :func:`_stage_install`; serialised by :data:`_STAGE_LOCK`."""
    with _STAGE_LOCK:
        if cancel_cb and cancel_cb():
            raise InterruptedError("staging canceled")
        return _stage_install(setup_path, app_dir, version, run, cancel_cb,
                              progress_cb)


def _stage_install(setup_path, app_dir, version, run=None, cancel_cb=None,
                   progress_cb=None):
    """Install *version* from *setup_path* into ``<app>.next`` without
    touching the running app.  Returns ``(True, carried)`` or
    ``(False, reason)``, with no half-staged folder left behind on failure.

    *cancel_cb* is checked between the steps; a cancel removes the folder
    and raises InterruptedError.  *progress_cb* is told how far along it
    is, 0-100 (see :func:`_watch_progress`).
    """
    run = run or subprocess.run
    target = next_dir(app_dir)
    shutil.rmtree(target, ignore_errors=True)
    if os.path.exists(target):
        return False, "%s could not be cleared" % target
    ok, info = _stage_into(setup_path, app_dir, target, version, run,
                           cancel_cb, progress_cb or (lambda pct: None))
    if not ok:
        shutil.rmtree(target, ignore_errors=True)
    return ok, info


#: how the bar is shared out while a delta fills the folder
#: (:func:`stage_delta_install`): copying, then compiling
DELTA_COPY_SHARE = 70


def stage_delta_install(fill, app_dir, version, run=None, cancel_cb=None,
                        progress_cb=None, target=None):
    """Stage *version* into ``<app>.next`` from the running install's own
    files plus the changed ones, without the setup exe (PAD-1519).

    ``fill(target, progress)`` makes the folder (core.update_delta
    ``build_tree``; ``progress`` takes 0-100 of the copy) and returns the
    command that compiles what changed, or None.  What follows is what
    follows the setup exe in :func:`_stage_into`.  Returns ``(True,
    carried)`` or ``(False, reason)`` like :func:`stage_install`; whatever
    *fill* raises is the caller's to read (DeltaUnavailable says why the
    setup exe is needed), with the folder already removed.

    *target* is the folder to fill when it is not ``<app>.next``: the
    user's own staging folder (:func:`user_stage_dir`, PAD-1646).
    """
    run = run or subprocess.run
    progress_cb = progress_cb or (lambda pct: None)
    with _STAGE_LOCK:
        if cancel_cb and cancel_cb():
            raise InterruptedError("staging canceled")
        target = target or next_dir(app_dir)
        shutil.rmtree(target, ignore_errors=True)
        if os.path.exists(target):
            return False, "%s could not be cleared" % target
        try:
            progress_cb(0)
            os.makedirs(os.path.dirname(target), exist_ok=True)
            _grant_before_fill(target, run)
            compile_cmd = fill(target, lambda pct: progress_cb(
                min(DELTA_COPY_SHARE, int(pct * DELTA_COPY_SHARE / 100))))
            if cancel_cb and cancel_cb():
                raise InterruptedError("staging canceled")
            problem = _layout_problem(target, version)
            if problem:
                shutil.rmtree(target, ignore_errors=True)
                return False, problem
            progress_cb(DELTA_COPY_SHARE)
            if compile_cmd:
                try:
                    # best effort, as in the installer: an uncompiled
                    # module is compiled by its first import
                    run(compile_cmd, cwd=target, capture_output=True,
                        timeout=600, creationflags=getattr(
                            subprocess, "CREATE_NO_WINDOW", 0))
                except Exception:                       # noqa: BLE001
                    pass
            if cancel_cb and cancel_cb():
                raise InterruptedError("staging canceled")
            progress_cb(COPY_SHARE)
            carried = carry_over(app_dir, target)
            with open(os.path.join(target, MARKER), "w",
                      encoding="utf-8") as f:
                json.dump({"version": version, "setup": None,
                           "delta": True}, f)
            progress_cb(100)
            return True, carried
        except BaseException:
            shutil.rmtree(target, ignore_errors=True)
            raise


#: where the swap helper notes a swap it could not do and had no setup exe
#: to hand over to (PAD-1519): the version it was for.  The app then gets
#: that version's setup exe instead of staging from changed files again.
SWAP_FAILED_NOTE = "pad_update_swap_failed.txt"


def swap_failed_note_path():
    return os.path.join(tempfile.gettempdir(), SWAP_FAILED_NOTE)


def swap_failed_version(path=None):
    """The version whose swap failed with no installer to fall back on, or
    None."""
    try:
        with open(path or swap_failed_note_path(),
                  encoding="utf-8-sig") as f:
            return f.read().strip() or None
    except OSError:
        return None


def folder_bytes(folder):
    """The bytes of every file under *folder* (0 when it is not there);
    files that vanish or cannot be read mid-walk are skipped."""
    total = 0
    stack = [folder]
    while stack:
        try:
            entries = list(os.scandir(stack.pop()))
        except OSError:
            continue
        for e in entries:
            try:
                if e.is_dir(follow_symlinks=False):
                    stack.append(e.path)
                else:
                    total += e.stat(follow_symlinks=False).st_size
            except OSError:
                pass
    return total


#: how far the bar goes while the setup exe copies; carrying over and the
#: ACL repair take it the rest of the way
COPY_SHARE = 90
#: how often the copy is measured (seconds)
WATCH_EVERY = 1.0


def _watch_progress(app_dir, target, progress_cb, stop):
    """While the setup exe runs: report how much of the new folder is
    written, against the size of the running install (PAD-1029, David:
    "while it's installing in the background, I want to see a progress
    circle / bar").  The silent setup exe says nothing while it works, and
    the new version is about as big as the one in place, so its folder
    filling up is the honest measure.  Never past COPY_SHARE - 1: the copy
    is not done until the setup exe says so."""
    whole = folder_bytes(app_dir) or 1
    last = -1
    while not stop.wait(WATCH_EVERY):
        pct = min(COPY_SHARE - 1,
                  int(folder_bytes(target) * COPY_SHARE / whole))
        if pct > last:
            last = pct
            progress_cb(pct)


def _stage_into(setup_path, app_dir, target, version, run, cancel_cb,
                progress_cb):
    try:
        progress_cb(0)
        stop = threading.Event()
        watcher = threading.Thread(
            target=_watch_progress, args=(app_dir, target, progress_cb, stop),
            daemon=True, name="update-stage-progress")
        watcher.start()
        try:
            r = run('"%s" %s' % (setup_path, STAGE_ARGS % target),
                    capture_output=True, timeout=STAGE_TIMEOUT,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except OSError as e:
            # 740 = ERROR_ELEVATION_REQUIRED: the setup exe asks for
            # administrator and this process is not elevated
            if getattr(e, "winerror", None) == 740:
                return False, "it needs administrator rights"
            return False, "the installer did not start (%s)" % e
        except subprocess.TimeoutExpired:
            return False, "the installer took too long"
        finally:
            stop.set()
            watcher.join()
        code = getattr(r, "returncode", 1)
        if code != 0:
            return False, "the installer stopped with code %s" % code
        if cancel_cb and cancel_cb():
            raise InterruptedError("staging canceled")
        problem = _layout_problem(target, version)
        if problem:
            return False, problem
        progress_cb(COPY_SHARE)
        carried = carry_over(app_dir, target)
        if cancel_cb and cancel_cb():
            raise InterruptedError("staging canceled")
        progress_cb(COPY_SHARE + 3)
        _repair_acls(target, run)
        with open(os.path.join(target, MARKER), "w", encoding="utf-8") as f:
            json.dump({"version": version, "setup": str(setup_path)}, f)
        progress_cb(100)
        return True, carried
    except BaseException as e:
        shutil.rmtree(target, ignore_errors=True)
        if isinstance(e, (InterruptedError, KeyboardInterrupt, SystemExit)):
            raise
        return False, "%s: %s" % (type(e).__name__, e)


#: never carried back out of the old version's folder: PAD's own leftovers
_NOT_THE_USERS = {"__pycache__", MARKER.lower()}


def keep_users_entries(old, app_dir):
    """Move into *app_dir* every top-level entry of *old* that *app_dir*
    lacks, and return ``(moved, failed)`` (names; failed as ``(name,
    error)``).

    THE USER'S OWN FILES IN THE INSTALL FOLDER (PAD-1081, a JJP Sonic
    project: "My entire project was deleted in this past update").  The app
    runs elevated, so a project folder can be made inside
    ``Program Files\\Pinball Asset Decryptor``, and the over-the-top
    installer never touched it.  The swap renames that whole folder to .old
    and deletes it, so the project went with the old version.  What the old
    folder has at the top that a fresh install does not is the user's (or a
    file an older PAD shipped, which the installer would have left in place
    too), so it goes across - a rename on the same volume, instant however
    big the project.  A name the new version has too stays the new one.
    """
    moved, failed = [], []
    try:
        names = sorted(os.listdir(old))
    except OSError:
        return moved, failed
    have = {n.lower() for n in os.listdir(app_dir)}
    for name in names:
        if name.lower() in _NOT_THE_USERS or name.lower() in have:
            continue
        try:
            shutil.move(os.path.join(old, name), os.path.join(app_dir, name))
            moved.append(name)
        except (OSError, shutil.Error) as e:
            failed.append((name, _Why(e)))
    return moved, failed


class _Why(str):
    """An error's text that keeps the error (PAD-2007: was it a refusal)."""
    def __new__(cls, err):
        why = super().__new__(cls, str(err))
        why.err = err
        return why


def clear_leftovers(app_dir, current_version):
    """Delete ``<app>.old`` (the version a swap replaced) and a staged
    ``<app>.next`` that is not newer than the running app.  Returns
    ``(deleted, failed)`` like old_versions' pruning.

    Whatever of the user's .old still holds is moved back into *app_dir*
    first (:func:`keep_users_entries`), and an .old with something that
    would not move is left alone (PAD-1081)."""
    from .old_versions import _version
    deleted, failed = [], []
    if swap_running(app_dir):
        # the helper that just started this version deletes these itself
        return deleted, failed
    targets = [old_dir(app_dir)]
    staged = staged_version(app_dir)
    if staged and _version(staged) <= _version(str(current_version)):
        targets.append(next_dir(app_dir))
    # the user's own staging folder (PAD-1646), when what it holds is not
    # newer than this version, or was never finished
    mine = user_stage_dir(app_dir)
    if mine and os.path.isdir(mine):
        staged = staged_version(app_dir, mine)
        if not staged or _version(staged) <= _version(str(current_version)):
            targets.append(mine)
    for path in targets:
        if not os.path.isdir(path):
            continue
        if path == old_dir(app_dir) and os.path.isdir(app_dir):
            _, stuck = keep_users_entries(path, app_dir)
            if stuck and not _elevated() and all(
                    _refused(getattr(why, "err", None)) for _, why in stuck):
                continue    # the next update's elevated swap moves them
            if stuck:
                failed.append((path, "kept: %d of your own file(s) in it "
                               "could not be moved back (%s)" % (
                                   len(stuck), stuck[0][1])))
                continue
        errors = []
        if sys.version_info >= (3, 12):
            shutil.rmtree(path, onexc=lambda _f, _p, e: errors.append(e))
        else:
            shutil.rmtree(path, onerror=lambda _f, _p, x: errors.append(x[1]))
        if not os.path.exists(path):
            deleted.append(path)
            continue
        first = errors[0] if errors else None
        if _refused(first) and not _elevated():
            # PAD-2007: an app without Administrator may not delete in
            # Program Files.  The next Restart to update runs elevated and
            # deletes a leftover .old before it swaps, so say nothing
            continue
        failed.append((path, _delete_reason(first)))
    return deleted, failed


def _visible_windows():
    """``[(pid, title)]`` of the windows on the desktop, minimized ones
    too."""
    import ctypes
    from ctypes import wintypes
    u32 = ctypes.WinDLL("user32")
    found = []
    proto = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def _one(hwnd, _):
        if u32.IsWindowVisible(hwnd):
            buf = ctypes.create_unicode_buffer(512)
            u32.GetWindowTextW(hwnd, buf, 512)
            if buf.value:
                pid = wintypes.DWORD()
                u32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
                found.append((pid.value, buf.value))
        return True
    u32.EnumWindows(proto(_one), 0)
    return found


#: how the windows a user has to close start: the app, and the small ones
#: its Explorer menu opens (webui/compact_window.py).  Not the playfield or
#: the Key Server, which the app closes itself on its way out
_PAD_WINDOWS = ("Pinball Asset Decryptor", "Compact card image",
                "Move card image", "Copy card image")


def other_windows(app_dir, windows=None, procs=None, me=None):
    """Titles of the OTHER PAD windows running from *app_dir* (PAD-2623).

    Each holds the bundled Python open, so the folder cannot be switched
    while one is up, and the setup program would close it with whatever is
    unsaved.  Best effort: [] when Windows will not say, and the swap itself
    then changes nothing."""
    if not app_dir or sys.platform != "win32" and windows is None:
        return []
    import ntpath
    me = os.getpid() if me is None else me
    try:
        if procs is None:
            from .disk_giveback import _win_processes
            procs = _win_processes()
        windows = _visible_windows() if windows is None else windows
    except Exception:                               # noqa: BLE001
        return []
    root = ntpath.normcase(ntpath.abspath(app_dir)).rstrip("\\") + "\\"
    ours = {p[0] for p in procs
            if p[0] != me and ntpath.normcase(p[2]).startswith(root)}
    return [title for pid, title in windows
            if pid in ours and title.startswith(_PAD_WINDOWS)]


def swap_running(app_dir):
    """True while a Restart to update helper still holds this install's swap
    lock (PAD-2007).  It starts the new version BEFORE it deletes .old, so a
    start that prunes meanwhile only races it.  An elevated helper's lock
    may refuse an unelevated open: that refusal means it is there too."""
    if sys.platform != "win32":
        return False
    try:
        import ctypes
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.OpenMutexW.restype = ctypes.c_void_p
        h = k32.OpenMutexW(0x00100000, False,      # SYNCHRONIZE
                           "Global\\PinballAssetDecryptorUpdateSwap-"
                           + _app_tag(app_dir))
        if h:
            k32.CloseHandle(ctypes.c_void_p(h))
            return True
        return ctypes.get_last_error() == 5        # ERROR_ACCESS_DENIED
    except Exception:                               # noqa: BLE001
        return False


def _elevated():
    from .admin import is_admin
    return is_admin()


def _refused(err):
    return isinstance(err, PermissionError) and getattr(
        err, "winerror", None) == 5


def _delete_reason(err):
    """Plain words for why a leftover folder would not go."""
    code = getattr(err, "winerror", None)
    if code in (32, 33):        # sharing / lock violation
        return "still in use by a running program"
    if _refused(err):
        return "Windows refused (access denied)"
    if err is None:
        return "still in use"
    return str(err)


def _psq(text):
    """A PowerShell single-quoted string literal."""
    return "'" + str(text).replace("'", "''") + "'"


#: The swap, run detached once the app has exited.  Every step that can
#: fail before the new folder is in place undoes itself and hands over to
#: the installer, so the worst case is the old, slow update.
_SWAP_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
$log = %(log)s
function Say($m) { try { Add-Content -LiteralPath $log -Value ((Get-Date -Format s) + ' ' + $m) } catch {} }
$app = %(app)s; $next = %(next)s; $old = %(old)s
# PAD-1646: started elevated by an app that runs without Administrator.
# $staged is the new version in the user's own folder, moved to $next here;
# $done is where this says how it ended, for the helper that starts the app
# again WITHOUT Administrator (anything started from here would be elevated)
$staged = %(staged)s; $done = %(done)s
function Done($what) { if ($done) { try { [System.IO.File]::WriteAllText($done, $what) } catch { Say ('could not write ' + $done + ': ' + $_) } } }
trap {
  Say ('stopped: ' + $_)
  if (%(launch)s) { try { Start-Process -FilePath 'wscript.exe' -ArgumentList ('"' + (Join-Path $app 'launcher.vbs') + '"') -WorkingDirectory $app } catch {} }
  Done 'inplace'; exit 1
}
# ONE HELPER AT A TIME (PAD-1034): a second Restart to update click starts a
# second helper, which renamed the version the first had just swapped in to
# .old - the folder the first deletes - and ran the installer on top.  Per
# install folder (PAD-1036): two helpers on different folders never swap
# the same thing, and were refusing each other
$lock = New-Object System.Threading.Mutex($false, ('Global\PinballAssetDecryptorUpdateSwap-' + %(tag_q)s))
try { $owned = $lock.WaitOne(0) } catch [System.Threading.AbandonedMutexException] { $owned = $true }
if (-not $owned) { Say 'another Restart to update is already switching versions - leaving it to that one'; Done 'none'; exit 0 }
function AppVersion {
  try { $m = Select-String -LiteralPath (Join-Path $app 'pinball_decryptor\__init__.py') -Pattern '^__version__\s*=\s*["'']([^"'']+)' | Select-Object -First 1
        if ($m) { return $m.Matches[0].Groups[1].Value } } catch {}
  return ''
}
# ONE RENAME, ALL OR NOTHING (PAD-2623).  Move-Item on a folder with a file
# in use moves what it can, file by file, and stops at the one it cannot: a
# second PAD window left half of python\ in .old, and the app started
# without python312.dll.  Windows' own rename moves a whole folder or none
function MoveOne($entry, $to) {
  if ($entry.PSIsContainer) { [System.IO.Directory]::Move($entry.FullName, $to) }
  else { [System.IO.File]::Move($entry.FullName, $to) }
}
# Undo: every one of $names back where it was, waiting out whatever has just
# opened one (an antivirus reading it), and never stopping at the first
function PutBack($names, $from, $to) {
  foreach ($n in $names) {
    for ($k = 0; $k -lt 60; $k++) {
      try { MoveOne (Get-Item -LiteralPath (Join-Path $from $n) -Force) (Join-Path $to $n); break }
      catch {
        if ($k -eq 59) { Say ('could not put ' + $n + ' back in ' + $to + ': ' + $_) }
        else { Start-Sleep -Milliseconds 250 }
      }
    }
  }
}
# Only ever an EMPTY .old: Remove-Item asks before it deletes a folder with
# something in it, and a question ends this script (PAD-2623)
function DropEmptyOld { try { [System.IO.Directory]::Delete($old, $false) } catch {} }
# THE USER'S OWN FILES (PAD-1081): what the folder being retired has at the
# top and $to lacks goes across - a project made inside the install folder
# went with the old version.  Returns how many would not move
function KeepUsers($from, $to) {
  $n = 0; $stuck = 0
  foreach ($e in @(Get-ChildItem -LiteralPath $from -Force -ErrorAction SilentlyContinue)) {
    if (@('__pycache__', %(marker)s) -contains $e.Name) { continue }
    if (Test-Path -LiteralPath (Join-Path $to $e.Name)) { continue }
    try { MoveOne $e (Join-Path $to $e.Name); $n++ }
    catch { $stuck++; Say ('could not move back ' + $e.Name + ': ' + $_) }
  }
  if ($n) { Say ('kept ' + $n + ' of your own file(s)/folder(s) from ' + $from) }
  return $stuck
}
function Fallback($why) {
  Say ('swap not done: ' + $why + ' - running the installer instead')
  if (%(setup)s -and (Test-Path -LiteralPath %(setup)s)) { Start-Process -FilePath %(setup)s -ArgumentList %(setup_args)s; Done 'installer' }
  else {
    # staged from changed files (PAD-1519): no setup exe was downloaded.
    # Note the version, so the app fetches its installer this time, and
    # bring the version in place back up - closing and never reopening is
    # the one outcome nobody can act on
    Say 'the installer is not there to run - starting the version in place again'
    try { Set-Content -LiteralPath %(failed_note)s -Value %(version_q)s -Encoding UTF8 } catch {}
    $vbs = Join-Path $app 'launcher.vbs'
    if (%(launch)s -and (Test-Path -LiteralPath $vbs)) { Start-Process -FilePath 'wscript.exe' -ArgumentList ('"' + $vbs + '"') -WorkingDirectory $app }
    Done 'inplace'
  }
  exit 1
}
# THE FOLDER ITSELF HELD OPEN (PAD-1529).  A program whose working directory
# is the app's folder keeps a handle on it for as long as it runs, and
# Windows will not rename a folder with one: Explorer, once v1.578.1's
# Restart Explorer button had started it from the app, sat there until the
# next sign-in, and every update on that PC ended in the setup program.  What
# such a handle does NOT stop is renaming what is INSIDE the folder, so the
# swap is then done one level down: every top-level entry of the app's
# folder into .old, every one of .next into the app's folder.  Still renames
# on one volume, a fraction of a second, and what follows finds the same
# three folders either way.  MoveAll undoes itself when an entry will not
# move (a file inside it really is open), leaving everything as it was
$moveWhy = ''
function MoveAll($from, $to) {
  $moved = @()
  foreach ($e in @(Get-ChildItem -LiteralPath $from -Force)) {
    try { MoveOne $e (Join-Path $to $e.Name); $moved += $e.Name }
    catch {
      $script:moveWhy = $e.Name + ': ' + $_
      PutBack $moved $to $from
      return $false
    }
  }
  return $true
}
function SwapInside {
  try { [void][System.IO.Directory]::CreateDirectory($old) } catch { $script:moveWhy = [string]$_; return $false }
  if (-not (MoveAll $app $old)) { DropEmptyOld; return $false }
  if (-not (MoveAll $next $app)) {
    PutBack @(Get-ChildItem -LiteralPath $old -Force | ForEach-Object { $_.Name }) $old $app
    DropEmptyOld
    return $false
  }
  Remove-Item -LiteralPath $next -Recurse -Force -ErrorAction SilentlyContinue
  return $true
}
Say 'waiting for the app (pid %(pid)d) to close'
$t0 = Get-Date
try { Wait-Process -Id %(pid)d -Timeout 180 -ErrorAction SilentlyContinue } catch {}
Say ('the app closed after ' + [int]((Get-Date) - $t0).TotalSeconds + ' s')
$fromUser = $false
if ($staged -and (Test-Path -LiteralPath (Join-Path $staged %(marker)s))) {
  # the version got ready in the user's own folder: a rename on one drive
  try {
    if (Test-Path -LiteralPath $next) { Remove-Item -LiteralPath $next -Recurse -Force }
    [System.IO.Directory]::Move($staged, $next)
    $fromUser = $true
  } catch { Fallback ('the new version would not move beside the app: ' + $_) }
}
if (-not (Test-Path -LiteralPath (Join-Path $next %(marker)s)) -and ((AppVersion) -eq %(version_q)s)) {
  Say 'already on v%(version)s - nothing to switch'
  Done 'none'
  exit 0
}
if (Test-Path -LiteralPath $old) {
  if ((KeepUsers $old $app) -eq 0) { Remove-Item -LiteralPath $old -Recurse -Force -ErrorAction SilentlyContinue }
}
if (Test-Path -LiteralPath $old) { Fallback ($old + ' is still there') }
if (-not (Test-Path -LiteralPath (Join-Path $next %(marker)s))) { Fallback 'the new version is not staged' }
$moved = $false; $inside = $false
for ($i = 0; $i -lt 30 -and -not $moved; $i++) {
  try { Rename-Item -LiteralPath $app -NewName (Split-Path $old -Leaf); $moved = $true }
  catch {
    # the swap one level down, at once (PAD-1646: it used to wait a
    # second first, on every restart of a PC where something sits in the
    # folder).  A straggler with a file open fails it too, and it puts
    # back what it moved: then a wait, and both again
    if (SwapInside) { $moved = $true; $inside = $true }
    else { Start-Sleep -Milliseconds 250 }
  }
}
if (-not $moved) {
  $who = @(Get-Process | Where-Object { $_.Path -and $_.Path.StartsWith($app + '\', [System.StringComparison]::OrdinalIgnoreCase) } | ForEach-Object { $_.ProcessName + ' ' + $_.Id })
  if ($who) { Say ('still running from the app folder: ' + ($who -join ', ')) }
}
if (-not $moved) { Fallback ('a file in the app folder is still in use (' + $moveWhy + ')') }
if ($inside) { Say 'another program has the app folder itself open (its working directory is there) - switched what is inside it instead' }
else { try { Rename-Item -LiteralPath $next -NewName (Split-Path $app -Leaf) }
catch {
  $why = [string]$_
  # put the running version back, however long whatever holds .old takes:
  # leaving no folder at all is the one outcome that starts nothing
  for ($i = 0; $i -lt 60 -and -not (Test-Path -LiteralPath $app); $i++) {
    try { Rename-Item -LiteralPath $old -NewName (Split-Path $app -Leaf) } catch { Start-Sleep -Milliseconds 500 }
  }
  Fallback ('the new folder would not move: ' + $why)
} }
Remove-Item -LiteralPath (Join-Path $app %(marker)s) -Force -ErrorAction SilentlyContinue
Say 'swapped in v%(version)s'
Remove-Item -LiteralPath %(failed_note)s -Force -ErrorAction SilentlyContinue
foreach ($k in @(%(keys)s)) {
  try {
    # only the entry of THIS install: Inno writes its folder as InstallLocation
    $loc = ''
    if (Test-Path -LiteralPath $k) { $loc = [string](Get-ItemProperty -LiteralPath $k).InstallLocation }
    if ($loc -and ($loc.TrimEnd('\') -eq $app.TrimEnd('\'))) {
      Set-ItemProperty -LiteralPath $k -Name DisplayVersion -Value %(version_q)s
      Set-ItemProperty -LiteralPath $k -Name DisplayName -Value %(display_q)s
    }
  } catch { Say ('uninstall entry not updated: ' + $_) }
}
# the shortcuts start launcher.vbs: never delete the old version while the
# new one has none (an antivirus may have taken it from the new folder)
$whole = Test-Path -LiteralPath (Join-Path $app 'launcher.vbs')
if (-not $whole -and (Test-Path -LiteralPath (Join-Path $old 'launcher.vbs'))) {
  try { Copy-Item -LiteralPath (Join-Path $old 'launcher.vbs') -Destination $app; $whole = $true; Say 'launcher.vbs copied over from the old version' } catch {}
}
if (-not $whole) { Say 'the new version has no launcher.vbs - the old one is kept in .old' }
# before the new version starts: it reopens the project it finds there
$stuck = KeepUsers $old $app
if (%(launch)s) {
  Start-Process -FilePath 'wscript.exe' -ArgumentList ('"' + (Join-Path $app 'launcher.vbs') + '"') -WorkingDirectory $app
  Say 'started the new version'
}
Done 'ok'
# AFTER the new version is started, never before it (PAD-1548).  Registering
# the Visual Pinball controller loads the kit, which asks WSL where the rig
# is - and the app shut WSL down on its way out, so that ask boots WSL cold:
# 4 to 12 s that every Restart to update spent with nothing on screen.
# Nothing in a start needs the registration.  Started from the temp folder
# and not waited for: a working directory inside the app's folder would
# hold it open against the next update's rename.
if (%(register)s) {
  try {
    $vpx = Join-Path $app 'tools\spike2_emu\vpx\padvpx.py'
    if (Test-Path -LiteralPath $vpx) {
      Start-Process -FilePath (Join-Path $app 'python\python.exe') -ArgumentList ('"' + $vpx + '" register') -WorkingDirectory $env:TEMP -WindowStyle Hidden
      Say 'registering the Visual Pinball controller'
    }
  } catch { Say ('Visual Pinball controller not registered: ' + $_) }
}
if ($fromUser) {
  # WHAT CAME FROM THE USER'S FOLDER STILL HAS THAT FOLDER'S PERMISSIONS: a
  # rename keeps them, so the user could write the new version's files.
  # Make them Program Files' own again - owned by Administrators, nothing
  # but inherited entries, and the installer's read grant on the bundled
  # Python.  After the new version is started, never before it: it walks
  # every file, and nothing in a start waits on it
  try {
    $icacls = Join-Path $env:SystemRoot 'System32\icacls.exe'
    & $icacls $app /setowner '*S-1-5-32-544' /T /C /Q | Out-Null
    & $icacls $app /reset /T /C /Q | Out-Null
    & $icacls (Join-Path $app 'python') /grant '*S-1-5-32-545:(OI)(CI)RX' /T /C /Q | Out-Null
    Say 'the new version''s files have the install folder''s permissions'
  } catch { Say ('permissions not set: ' + $_) }
}
if ($whole -and -not $stuck) { Remove-Item -LiteralPath $old -Recurse -Force -ErrorAction SilentlyContinue }
if (Test-Path -LiteralPath $old) { Say ($old + ' is left for the next update to delete') }
Remove-Item -LiteralPath $PSCommandPath -Force -ErrorAction SilentlyContinue
"""


#: Started WITHOUT Administrator beside an elevated swap (PAD-1646): waits
#: for the swap to say how it ended and starts the app as the user.  A swap
#: that says nothing (it never ran, it was ended) still gets the app back.
_RELAUNCH_SCRIPT = r"""
$ErrorActionPreference = 'SilentlyContinue'
$log = %(log)s; $app = %(app)s; $done = %(done)s
function Say($m) { try { Add-Content -LiteralPath $log -Value ((Get-Date -Format s) + ' ' + $m) } catch {} }
$t0 = Get-Date; $what = ''
while (((Get-Date) - $t0).TotalSeconds -lt %(timeout)d) {
  if (Test-Path -LiteralPath $done) {
    try { $what = ([System.IO.File]::ReadAllText($done)).Trim() } catch { $what = '' }
    if ($what) { break }
  }
  Start-Sleep -Milliseconds 40
}
Remove-Item -LiteralPath $done -Force
if (-not $what) { Say 'the switch never said it was done - starting the app again' }
if ($what -ne 'none' -and $what -ne 'installer' -and %(launch)s) {
  $vbs = Join-Path $app 'launcher.vbs'
  if (Test-Path -LiteralPath $vbs) {
    Start-Process -FilePath 'wscript.exe' -ArgumentList ('"' + $vbs + '"') -WorkingDirectory $app
    Say 'started the app without Administrator'
  } else { Say ('nothing to start: ' + $vbs + ' is not there') }
}
Remove-Item -LiteralPath $PSCommandPath -Force
"""

#: how long the unelevated helper waits for the swap (the swap itself gives
#: the app three minutes to close)
RELAUNCH_TIMEOUT = 300

#: start_swap's reason when the user said No to the consent prompt
NOT_ALLOWED = "Administrator permission was not given"


def relaunch_script(app_dir, done_path, log_path, launch=True,
                    timeout=RELAUNCH_TIMEOUT):
    """The PowerShell text of the unelevated helper beside an elevated
    swap."""
    return _RELAUNCH_SCRIPT % {
        "log": _psq(log_path), "app": _psq(app_dir), "done": _psq(done_path),
        "timeout": int(timeout), "launch": "$true" if launch else "$false"}


def swap_script(app_dir, version, setup_path, pid, log_path, launch=True,
                register=True, setup_args=None, failed_note=None,
                staged=None, done_path=None):
    """The PowerShell text of the swap (see module docstring).  *staged* is
    the user's own staging folder to take the new version from and
    *done_path* where to say how it ended (PAD-1646, both for a swap started
    elevated by an unelevated app)."""
    from .updater import installer_args
    keys =", ".join(_psq("HKLM:\\" + k) for k in (
        UNINSTALL_KEY,
        UNINSTALL_KEY.replace("SOFTWARE\\", "SOFTWARE\\WOW6432Node\\", 1)))
    tag = _app_tag(app_dir)
    return _SWAP_SCRIPT % {
        "staged": _psq(staged or ""), "done": _psq(done_path or ""),
        "log": _psq(log_path), "app": _psq(app_dir), "tag_q": _psq(tag),
        "next": _psq(next_dir(app_dir)), "old": _psq(old_dir(app_dir)),
        "setup": _psq(setup_path or ""),
        "failed_note": _psq(failed_note or swap_failed_note_path()),
        "setup_args": _psq(setup_args if setup_args is not None
                           else installer_args()),
        "pid": int(pid), "marker": _psq(MARKER), "version": version,
        "version_q": _psq(version),
        "display_q": _psq("Pinball Asset Decryptor v%s" % version),
        "keys": keys, "register": "$true" if register else "$false",
        "launch": "$true" if launch else "$false"}


def start_swap(app_dir, version, setup_path, pid=None, popen=None,
               launch=True, register=True, log_path=None, failed_note=None,
               staged=None, elevate=False, shell_execute=None):
    """Write the swap script to the temp folder and start it detached.
    Returns ``(True, log_path)`` or ``(False, reason)``.

    Started from the temp folder, never from inside the app's: a process
    whose working directory is in the folder holds it open, and the rename
    would fail on our own helper.

    NEVER WITH DETACHED_PROCESS (PAD-1029, David: "Pressing restart to
    update is not restarting the app").  Windows PowerShell started with no
    console at all exits 0 at once without running a line of the script -
    no log, no swap, no relaunch - so the app closed and nothing brought it
    back.  CREATE_NO_WINDOW gives it a console nobody sees, and a child
    outlives its parent on Windows anyway; the new process group keeps the
    app's Ctrl+C / Ctrl+Break from reaching it.

    ``elevate`` (PAD-1646) is for an app running WITHOUT Administrator: the
    swap is started with the "runas" verb - Windows asks the user once, the
    same prompt the setup program raised - and takes the new version from
    *staged*, the user's own staging folder.  A second helper, unelevated,
    starts the app afterwards, so the new version runs as the user and not
    as Administrator.  A No at the prompt returns ``(False, NOT_ALLOWED)``
    with nothing started and nothing changed.
    """
    popen = popen or subprocess.Popen
    tmp = tempfile.gettempdir()
    log_path = log_path or os.path.join(tmp, "pad_update_swap.log")
    pid = pid if pid is not None else os.getpid()
    flags = (getattr(subprocess, "CREATE_NO_WINDOW", 0)
             | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0))
    ps_args = ["-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
               "-WindowStyle", "Hidden", "-File"]

    def _write(prefix, text):
        fd, path = tempfile.mkstemp(prefix=prefix, suffix=".ps1", dir=tmp)
        with os.fdopen(fd, "w", encoding="utf-8-sig", newline="\r\n") as f:
            f.write(text)
        return path

    def _drop(*paths):
        for p in paths:
            try:
                os.unlink(p)
            except OSError:
                pass

    def _popen(script):
        popen(["powershell.exe"] + ps_args + [script], cwd=tmp,
              creationflags=flags, close_fds=True, stdin=subprocess.DEVNULL,
              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    if not elevate:
        script = _write("pad-swap-", swap_script(
            app_dir, version, setup_path, pid, log_path, launch=launch,
            register=register, failed_note=failed_note, staged=staged))
        try:
            _popen(script)
        except OSError as e:
            _drop(script)
            return False, str(e)
        return True, log_path

    # the swap elevated, and the app started again by an unelevated helper.
    # That helper first: it only waits, and a swap with nothing to start
    # the app after it is the one outcome nobody can act on
    import uuid
    from .updater import installer_args
    done = os.path.join(tmp, "pad-swap-done-%d-%s.txt" % (
        pid, uuid.uuid4().hex[:8]))
    script = _write("pad-swap-", swap_script(
        app_dir, version, setup_path, pid, log_path, launch=False,
        register=register, failed_note=failed_note, staged=staged,
        done_path=done,
        # the setup program, should the swap hand over to it, is started by
        # an elevated program here (PAD-1635)
        setup_args=installer_args(elevated=True)))
    relaunch = _write("pad-relaunch-", relaunch_script(
        app_dir, done, log_path, launch=launch))

    def _call_off(why):
        # tell the waiting helper there is nothing to start
        try:
            with open(done, "w", encoding="utf-8") as f:
                f.write("none")
        except OSError:
            pass
        _drop(script)
        return False, why

    try:
        _popen(relaunch)
    except OSError as e:
        _drop(script, relaunch)
        return False, str(e)
    if shell_execute is None:
        import ctypes
        shell_execute = ctypes.windll.shell32.ShellExecuteW  # noqa
    try:
        # returns once the user has answered the prompt; > 32 is started
        ret = int(shell_execute(
            None, "runas", "powershell.exe",
            subprocess.list2cmdline(ps_args + [script]), tmp, 0))
    except Exception as e:                              # noqa: BLE001
        return _call_off(str(e))
    if ret <= 32:
        # 5 = SE_ERR_ACCESSDENIED: No at the consent prompt
        return _call_off(NOT_ALLOWED if ret == 5
                         else "the helper did not start (code %d)" % ret)
    return True, log_path
