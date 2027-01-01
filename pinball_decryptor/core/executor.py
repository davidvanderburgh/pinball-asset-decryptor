"""Platform-aware command execution for native-tool pipelines (Clonezilla,
GPG verification, etc.).

- Windows → WSL2 via ``wsl -u root -- bash -c``, in the app's own runtime
            distro when one is installed and in the machine's default when it
            is not (see :func:`pinball_decryptor.core.runtime.wsl_distro`)
- macOS   → native bash, with Homebrew paths prepended
- Linux   → native bash (sudo if not running as root)
"""

import hashlib
import os
import re
import shutil
import subprocess
import sys
import threading
from collections import deque

from . import runtime, wsl_rescue

#: PAD-2578: an overnight update is on, so a password prompt would stand there until morning: refuse instead
asks_nobody = False

_CREATE_FLAGS = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0


class CommandError(Exception):
    def __init__(self, cmd, returncode, output):
        self.cmd = cmd
        self.returncode = returncode
        self.output = output
        super().__init__(f"Command failed (exit {returncode}): {cmd}\n{output}")


def run_code(executor, bash_cmd, timeout=120):
    """Run *bash_cmd*; return ``(exit code, output)`` instead of raising on a
    non-zero exit.

    Use this, never ``cmd; echo $?``: on Windows ``wsl.exe -- bash -c`` hands
    the line to a shell of its own first, which expands ``$?`` before *cmd*
    has run, so that always reads 0 (PAD-2332)."""
    try:
        return 0, executor.run(bash_cmd, timeout=timeout).strip()
    except CommandError as e:
        if e.returncode < 0:       # timed out, or killed: no exit code to judge
            raise
        return e.returncode, e.output


def _passwordless_sudo():
    """1 = ``sudo`` runs a command here with no password asked (``sudo -n true``);
    0 = it would prompt, is not installed, or hangs."""
    try:
        r = subprocess.run(["sudo", "-n", "true"], capture_output=True, text=True,
                           timeout=15, stdin=subprocess.DEVNULL)
        return r.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


class CommandExecutor:
    def __init__(self):
        self._current_proc = None
        self._lock = threading.Lock()

    def run(self, bash_cmd, timeout=120):
        raise NotImplementedError

    def stream(self, bash_cmd, timeout=600):
        raise NotImplementedError

    def run_root(self, bash_cmd, timeout=120):
        """:meth:`run`, for a command that needs ROOT (a loop device).  WSL
        runs every command as root already; native Linux overrides this to
        ask for it (PAD-1172)."""
        return self.run(bash_cmd, timeout=timeout)

    def popen_binary(self, bash_cmd):
        """Start *bash_cmd* and return a Popen with a **binary** stdout pipe.

        Used to stream large data out of the executor environment (e.g.
        ``cat`` a partclone image or ``tar`` an asset tree) without staging
        it on the slow Windows drvfs mount.  Caller must read stdout to
        completion and then ``wait()``.
        """
        raise NotImplementedError

    def to_exec_path(self, host_path):
        raise NotImplementedError

    def kill(self):
        with self._lock:
            if self._current_proc:
                try:
                    self._current_proc.terminate()
                except OSError:
                    pass

    def check_available(self):
        raise NotImplementedError


class WslExecutor(CommandExecutor):
    #: EVERY COMMAND THIS CLASS SENDS INTO LINUX STARTS HERE.  There are three
    #: launchers below (run, stream, popen_binary) and they used to spell the
    #: same head out three times, which is three chances for one of them to go
    #: to a different Linux than its neighbours - and "the extract worked and
    #: the write did not" is exactly what that looks like from outside.
    #:
    #: The head names the app's own runtime when one is installed, and is the
    #: bare `wsl -u root` when it is not.  Asked per command rather than once
    #: per process on purpose: a user can install the runtime from the Emulate
    #: tab while a pipeline object is alive, and the answer is cached in
    #: core/runtime.py anyway, so this costs a dictionary lookup.
    def _head(self):
        return runtime.wsl_head(root=True) + ["--", "bash", "-c"]

    def run(self, bash_cmd, timeout=120):
        try:
            return self._run_once(bash_cmd, timeout)
        except CommandError as e:
            # the Linux never started, so the command never ran: once WSL is
            # going again it can simply be run (PAD-2594)
            if not wsl_rescue.rescue_start(e.output):
                raise
        return self._run_once(bash_cmd, timeout)

    def _run_once(self, bash_cmd, timeout):
        full_cmd = self._head() + [bash_cmd]
        try:
            result = subprocess.run(
                full_cmd, capture_output=True, text=True,
                encoding="utf-8", errors="replace",
                timeout=timeout, creationflags=_CREATE_FLAGS,
            )
        except subprocess.TimeoutExpired as e:
            raise CommandError(bash_cmd, -1, f"Timed out after {timeout}s") from e
        if result.returncode != 0:
            output = (result.stderr or "") + (result.stdout or "")
            raise CommandError(bash_cmd, result.returncode, output.strip())
        return result.stdout

    def stream(self, bash_cmd, timeout=600):
        full_cmd = self._head() + [bash_cmd]
        proc = subprocess.Popen(
            full_cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, encoding="utf-8", errors="replace", bufsize=1,
            creationflags=_CREATE_FLAGS,
        )
        with self._lock:
            self._current_proc = proc
        try:
            tail = deque(maxlen=50)
            for line in proc.stdout:
                line = line.rstrip("\n\r")
                if line:
                    tail.append(line[-1000:])
                yield line
            proc.wait(timeout=timeout)
            if proc.returncode != 0:
                # Carry the last output lines — a bare exit code loses the
                # actual error (streamed lines are gone once yielded).
                raise CommandError(bash_cmd, proc.returncode,
                                   "\n".join(tail).strip())
        except subprocess.TimeoutExpired:
            proc.kill()
            raise CommandError(bash_cmd, -1, f"Timed out after {timeout}s")
        finally:
            with self._lock:
                self._current_proc = None

    def popen_binary(self, bash_cmd):
        full_cmd = self._head() + [bash_cmd]
        return subprocess.Popen(
            full_cmd, stdout=subprocess.PIPE, creationflags=_CREATE_FLAGS)

    # UNC network shares (\\server\share\...) are never automounted by WSL —
    # they must be drvfs-mounted explicitly.  Mounted shares are tracked at
    # class level so every pipeline in the process reuses the same mounts.
    _unc_lock = threading.Lock()
    _unc_mounts = {}   # (server, share) lowercased -> WSL mount point

    @staticmethod
    def _unc_mount_name(name):
        safe = re.sub(r"[^A-Za-z0-9._-]", "_", name).lower()
        if safe != name.lower():
            # Disambiguate names that could collide after sanitization
            safe += "-" + hashlib.md5(name.lower().encode("utf-8")).hexdigest()[:6]
        return safe

    def _unc_exec_path(self, path):
        """Map //server/share/rest to an on-demand drvfs mount inside WSL."""
        parts = [p for p in path.split("/") if p]
        if len(parts) < 2:
            return path  # bare //server with no share — let callers fail loudly
        server, share = parts[0], parts[1]
        # drvfs accepts the //server/share form, which — unlike backslashes —
        # survives the extra bash parse wsl.exe applies to `wsl -- bash -c`.
        unc_src = f"//{server}/{share}"
        unc_label = f"\\\\{server}\\{share}"
        if "'" in unc_src:
            raise CommandError("mount -t drvfs", -1,
                               f"Unsupported network share name: {unc_label}")
        # KEYED BY DISTRO TOO.  These mounts live inside one Linux, and the
        # app can change which Linux it uses without restarting - installing
        # the runtime from the Emulate tab does exactly that.  Without the
        # distro in the key, a share mounted in the old one is remembered as
        # a path that simply does not exist in the new one, and the pipeline
        # fails on a file it can see in Explorer.
        key = (runtime.wsl_distro() or "", wsl_rescue.restarts,
               server.lower(), share.lower())
        with self._unc_lock:
            mount_point = self._unc_mounts.get(key)
            if mount_point is None:
                mount_point = (f"/mnt/unc/{self._unc_mount_name(server)}/"
                               f"{self._unc_mount_name(share)}")
                try:
                    self.run(
                        f"findmnt -n '{mount_point}' >/dev/null 2>&1 || "
                        f"{{ mkdir -p '{mount_point}' && "
                        f"mount -t drvfs '{unc_src}' '{mount_point}'; }}",
                        timeout=60,
                    )
                except CommandError as e:
                    raise CommandError(e.cmd, e.returncode, (
                        f"Cannot access network share {unc_label} from WSL:\n"
                        f"{e.output}\n\n"
                        f"Check that the share opens in File Explorer, or copy "
                        f"the file to a local drive and try again.")) from e
                self._unc_mounts[key] = mount_point
        rest = "/".join(parts[2:])
        return f"{mount_point}/{rest}" if rest else mount_point

    def to_exec_path(self, host_path):
        path = host_path.replace("\\", "/")
        if len(path) >= 2 and path[1] == ":":
            return f"/mnt/{path[0].lower()}{path[2:]}"
        if path.startswith("//"):
            return self._unc_exec_path(path)
        return path

    def check_available(self):
        err = wsl_start_error(self)
        if err is None:
            ours = runtime.wsl_distro()
            return True, "WSL2 available" + (" (%s)" % ours if ours else "")
        # A REGISTERED DISTRO THAT NO LONGER STARTS fails this exactly
        # like a machine with no WSL on it, and "install WSL" is the one
        # instruction that cannot help there (PAD-113): the text says what
        # failed, and names the Linux it tried.
        return False, wsl_unavailable_text(err)


def wsl_start_error(executor):
    """None when *executor*'s Linux answers, else what went wrong.  Every
    maker's WslExecutor checks here, so a Linux that does not start is
    offered a WSL restart in the middle of any run (PAD-2594)."""
    try:
        executor.run("echo ok", timeout=15)
        return None
    except Exception as e:                              # noqa: BLE001
        if wsl_rescue.rescue(getattr(e, "output", None) or str(e)):
            return None
        return e


def wsl_unavailable_text(err="") -> str:
    """What to say when not even ``echo ok`` ran in WSL.

    WINDOWS FIRST: with virtualization off in the firmware, or the Virtual
    Machine Platform feature off, no distro starts and no install of one can
    help - PAD-1564's Extract said "Install from Microsoft Store" to a PC
    that had WSL from the Store and was missing the feature under it.  Both
    are checked without wsl.exe, so they are facts, not guesses.

    *err* is what the failed command said (an exception or its text).  A WSL
    that is STUCK - Windows' HCS_E_CONNECTION_TIMEOUT, or no answer at all -
    is told apart from a Linux that is broken (PAD-1966): the first needs a
    WSL restart, never a reinstall.  Both name Install Missing, the button
    above the tabs on every manufacturer, which does the restart (and the
    reinstall when a restart does not help); this used to name a Fix setup
    button that only the Stern Emulate tab has."""
    err = getattr(err, "output", None) or str(err or "")
    from . import prereqs
    why = prereqs.vm_platform_reason()
    if why:
        return "WSL2 not available: " + why
    ours = runtime.wsl_distro()
    if not wsl_rescue.is_stuck(err) and not wsl_rescue.restart_can_help(err):
        return ("WSL2 not available: WSL has no Linux set up on this PC. %s."
                % wsl_rescue.INSTALL_MISSING)
    wsl_rescue.remember_failure()
    if wsl_rescue.is_stuck(err):
        return "WSL2 not available: " + wsl_rescue.stuck_text(ours, err)
    return "WSL2 not available: " + wsl_rescue.broken_text(ours, err)


class NativeExecutor(CommandExecutor):
    """Native Linux. Root when the process is root, or when sudo works WITHOUT a
    password (``sudo -n true``, asked once); otherwise the user's own shell. A GUI
    app has no terminal for sudo to ask on, so ``sudo bash -c`` from it fails
    before the command runs - which is how every card write on a Linux desktop
    failed at the loop-device probe (PAD-314, Ales). What needs no root (debugfs on
    the user's own image, the mode payload's installer, a compile) now runs as the
    user. What does (a card grow's ``losetup``) goes through :meth:`run_root`,
    which asks for root with the desktop's own password dialog (pkexec) when
    sudo would want a password (PAD-1172)."""
    _sudo_ok = None                     # None = not asked yet (class-wide: one ask a run)

    def _prefix(self):
        if hasattr(os, "getuid") and os.getuid() == 0:
            return ["bash", "-c"]
        if NativeExecutor._sudo_ok is None:
            NativeExecutor._sudo_ok = _passwordless_sudo()
        return ["sudo", "bash", "-c"] if NativeExecutor._sudo_ok else ["bash", "-c"]

    @staticmethod
    def _env():
        """The process environment with /usr/sbin and /sbin on the end of PATH:
        Debian keeps e2fsprogs there and leaves both off a user's PATH, so the
        user's own shell said "Missing tool: debugfs" with debugfs installed
        (PAD-571; sudo's secure_path already has them)."""
        env = os.environ.copy()
        env["PATH"] = os.pathsep.join(
            (env.get("PATH", ""), "/usr/sbin", "/sbin"))
        return env

    def run(self, bash_cmd, timeout=120):
        full_cmd = [*self._prefix(), bash_cmd]
        try:
            result = subprocess.run(
                full_cmd, capture_output=True, text=True,
                encoding="utf-8", errors="replace", timeout=timeout,
                env=self._env(),
            )
        except subprocess.TimeoutExpired as e:
            raise CommandError(bash_cmd, -1, f"Timed out after {timeout}s") from e
        if result.returncode != 0:
            output = (result.stderr or "") + (result.stdout or "")
            raise CommandError(bash_cmd, result.returncode, output.strip())
        return result.stdout

    def stream(self, bash_cmd, timeout=600):
        full_cmd = [*self._prefix(), bash_cmd]
        proc = subprocess.Popen(
            full_cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, encoding="utf-8", errors="replace", bufsize=1,
            env=self._env(),
        )
        with self._lock:
            self._current_proc = proc
        try:
            tail = deque(maxlen=50)
            for line in proc.stdout:
                line = line.rstrip("\n\r")
                if line:
                    tail.append(line[-1000:])
                yield line
            proc.wait(timeout=timeout)
            if proc.returncode != 0:
                # Carry the last output lines — a bare exit code loses the
                # actual error (streamed lines are gone once yielded).
                raise CommandError(bash_cmd, proc.returncode,
                                   "\n".join(tail).strip())
        except subprocess.TimeoutExpired:
            proc.kill()
            raise CommandError(bash_cmd, -1, f"Timed out after {timeout}s")
        finally:
            with self._lock:
                self._current_proc = None

    def popen_binary(self, bash_cmd):
        return subprocess.Popen([*self._prefix(), bash_cmd],
                                stdout=subprocess.PIPE, env=self._env())

    def to_exec_path(self, host_path):
        return host_path

    def check_available(self):
        return True, "Native Linux"

    # -- root, for the few steps that need it (PAD-1172) -----------------
    #: what :meth:`run_root` says when it has no way to become root
    NO_ROOT = ("this needs root (to attach the card image as a disk) and "
               "there is no way to ask for it here: install polkit's pkexec "
               "(package 'polkitd' / 'policykit-1' / 'polkit') so the app can "
               "show your desktop's password prompt, or start the app as root")

    def root_route(self):
        """How :meth:`run_root` becomes root: ``"root"`` (the app is),
        ``"sudo"`` (sudo asks no password), ``"pkexec"`` (the desktop's own
        password prompt, polkit), or ``None`` (no way)."""
        if hasattr(os, "getuid") and os.getuid() == 0:
            return "root"
        if NativeExecutor._sudo_ok is None:
            NativeExecutor._sudo_ok = _passwordless_sudo()
        if NativeExecutor._sudo_ok:
            return "sudo"
        return "pkexec" if shutil.which("pkexec") else None

    def run_root(self, bash_cmd, timeout=120):
        """:meth:`run` as ROOT.  A Linux desktop asks sudo for a password, and a
        GUI has no terminal to give it on, so :meth:`run` stays the user there
        (PAD-314) - and a card grow's ``losetup`` then failed with
        "Permission denied" (PAD-1172, Brombomb).  This asks through pkexec
        instead: one password dialog for the one script that needs it."""
        route = self.root_route()
        if route in ("root", "sudo"):
            return self.run(bash_cmd, timeout=timeout)
        if route is None:
            raise CommandError(bash_cmd, 1, self.NO_ROOT)
        if asks_nobody:
            raise CommandError(bash_cmd, 1, "this step asks for your password, and nobody was there to type it. "
                                            "Run the update yourself with Update to")
        from .elevated_flash import _pkexec_declined, _pkexec_explained
        # pkexec hands bash a clean root environment (its PATH has /usr/sbin);
        # no internal text agent: a GUI has no terminal for it to ask on
        proc = subprocess.Popen(
            [shutil.which("pkexec"), "--disable-internal-agent",
             "bash", "-c", bash_cmd],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            stdin=subprocess.DEVNULL, text=True, encoding="utf-8",
            errors="replace")
        with self._lock:
            self._current_proc = proc
        try:
            out, err = proc.communicate(timeout=timeout)
        except subprocess.TimeoutExpired as e:
            proc.kill()
            proc.communicate()
            raise CommandError(bash_cmd, -1,
                               f"Timed out after {timeout}s") from e
        finally:
            with self._lock:
                self._current_proc = None
        rc = proc.returncode
        if rc in (126, 127):
            text = (err or "") + (out or "")
            if _pkexec_declined(rc, text):
                raise CommandError(bash_cmd, rc,
                                   "the password prompt for root was "
                                   "canceled or refused")
            if "authentication agent" in text.lower() or "pkexec" in text.lower():
                raise CommandError(bash_cmd, rc, _pkexec_explained(text))
        if rc != 0:
            raise CommandError(bash_cmd, rc,
                               ((err or "") + (out or "")).strip())
        return out


def bundled_tool_dir(folder, tool, override):
    """The *folder* the macOS app ships *tool* in, or None when this run has
    none.  The environment variable *override* names such a folder outside a
    bundle: the macOS CI run tests the built tools through it."""
    d = os.environ.get(override)
    if d:
        return d if os.path.isfile(os.path.join(d, tool)) else None
    if not getattr(sys, "frozen", False):
        return None
    contents = os.path.dirname(os.path.dirname(os.path.abspath(sys.executable)))
    for base in (getattr(sys, "_MEIPASS", ""),
                 os.path.join(contents, "Frameworks"),
                 os.path.join(contents, "Resources")):
        d = os.path.join(base, folder)
        if base and os.path.isfile(os.path.join(d, tool)):
            return d
    return None


def bundled_e2fsprogs_dir():
    """The folder of e2fsprogs tools (debugfs, e2fsck, dumpe2fs, mke2fs) the
    macOS app ships inside itself, or None when this run has none.

    A Mac has no e2fsprogs, and "brew install e2fsprogs" left a Mac without
    Homebrew at the same "Missing tool: debugfs" pop-up after PAD-571 taught
    the app where Homebrew keeps it (PAD-573).  installer/build_mac_e2fsprogs.sh
    builds them and build_macos.sh puts them in the bundle's ``e2fsprogs``
    folder."""
    return bundled_tool_dir("e2fsprogs", "debugfs", "PAD_E2FSPROGS_DIR")


def _dq(s):
    """*s* made safe inside a bash double-quoted string."""
    return re.sub(r'(["\\$`])', r"\\\1", s)


class MacExecutor(CommandExecutor):
    _EXTRA_PATH = "/opt/homebrew/bin:/usr/local/bin:/opt/local/bin"
    # Homebrew's e2fsprogs is keg-only: debugfs, e2fsck and dumpe2fs live in
    # its own sbin, which no PATH names, so a Mac with e2fsprogs installed
    # still answered "Missing tool: debugfs" on a CGC extract (PAD-571).
    # Appended, not prepended: macOS has none of these tools of its own, and
    # the keg also ships an fsck that must not shadow the system's.
    _SBIN_PATH = ("/opt/homebrew/opt/e2fsprogs/sbin:"
                  "/usr/local/opt/e2fsprogs/sbin:/opt/local/sbin")

    def _tail_path(self):
        """What goes on the END of PATH: the app's own e2fsprogs (PAD-573)
        ahead of Homebrew's and MacPorts' copies."""
        own = bundled_e2fsprogs_dir()
        return f"{own}:{self._SBIN_PATH}" if own else self._SBIN_PATH

    def _wrap(self, bash_cmd):
        return (f'export PATH="{self._EXTRA_PATH}:$PATH:'
                f'{_dq(self._tail_path())}" && {bash_cmd}')

    def _env(self):
        env = os.environ.copy()
        env["PATH"] = os.pathsep.join(
            (self._EXTRA_PATH, env.get("PATH", ""), self._tail_path()))
        own = bundled_e2fsprogs_dir()
        if own:
            # a tool of ours run from here (mode_install.py) starts these, whatever
            # other debugfs is first on PATH (PAD-2817)
            env["PAD_E2FSPROGS_DIR"] = own
        return env

    def run(self, bash_cmd, timeout=120):
        full_cmd = ["bash", "-c", self._wrap(bash_cmd)]
        try:
            result = subprocess.run(
                full_cmd, capture_output=True, text=True,
                encoding="utf-8", errors="replace",
                timeout=timeout, env=self._env(),
            )
        except subprocess.TimeoutExpired as e:
            raise CommandError(bash_cmd, -1, f"Timed out after {timeout}s") from e
        if result.returncode != 0:
            output = (result.stderr or "") + (result.stdout or "")
            raise CommandError(bash_cmd, result.returncode, output.strip())
        return result.stdout

    def stream(self, bash_cmd, timeout=600):
        full_cmd = ["bash", "-c", self._wrap(bash_cmd)]
        proc = subprocess.Popen(
            full_cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, encoding="utf-8", errors="replace", bufsize=1,
            env=self._env(),
        )
        with self._lock:
            self._current_proc = proc
        try:
            tail = deque(maxlen=50)
            for line in proc.stdout:
                line = line.rstrip("\n\r")
                if line:
                    tail.append(line[-1000:])
                yield line
            proc.wait(timeout=timeout)
            if proc.returncode != 0:
                # Carry the last output lines — a bare exit code loses the
                # actual error (streamed lines are gone once yielded).
                raise CommandError(bash_cmd, proc.returncode,
                                   "\n".join(tail).strip())
        except subprocess.TimeoutExpired:
            proc.kill()
            raise CommandError(bash_cmd, -1, f"Timed out after {timeout}s")
        finally:
            with self._lock:
                self._current_proc = None

    def popen_binary(self, bash_cmd):
        return subprocess.Popen(["bash", "-c", self._wrap(bash_cmd)],
                                stdout=subprocess.PIPE, env=self._env())

    def to_exec_path(self, host_path):
        return host_path

    def check_available(self):
        return True, "macOS native"


def create_executor():
    if sys.platform == "win32":
        return WslExecutor()
    if sys.platform == "darwin":
        return MacExecutor()
    return NativeExecutor()
