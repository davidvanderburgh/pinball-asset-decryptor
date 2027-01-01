"""Platform-aware command execution — WSL (Windows), native (Linux), or macOS."""

import hashlib
import os
import re
import shutil
import subprocess
import sys
import threading
from collections import deque

from ...core import root_session, runtime, wsl_rescue

# Prevent console windows from flashing when launched via pythonw.exe on Windows
_CREATE_FLAGS = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0

# Ensure common tool locations are on PATH (PyInstaller bundles get a minimal PATH)
if sys.platform == "darwin":
    _extra = ["/usr/local/bin", "/opt/homebrew/bin", "/opt/homebrew/sbin"]
    _path = os.environ.get("PATH", "")
    _missing = [p for p in _extra if p not in _path.split(os.pathsep)]
    if _missing:
        os.environ["PATH"] = os.pathsep.join([_path] + _missing)


def _decode_output(data):
    """Decode subprocess output bytes, handling UTF-16LE from wsl.exe."""
    if not data:
        return ""
    if b"\x00" in data[:64]:
        try:
            return data.decode("utf-16-le").strip()
        except UnicodeDecodeError:
            pass
    return data.decode("utf-8", errors="replace").strip()


class CommandError(Exception):
    """Raised when a command execution fails."""
    def __init__(self, cmd, returncode, output):
        self.cmd = cmd
        self.returncode = returncode
        self.output = output
        super().__init__(f"Command failed (exit {returncode}): {cmd}\n{output}")


def _readable(path):
    """*path* when its end can be read from here, else None."""
    try:
        with open(path, "rb") as f:
            f.seek(-12, os.SEEK_END)
            return path if len(f.read(12)) == 12 else None
    except OSError:
        return None


class CommandExecutor:
    """Base class for platform-specific command execution."""

    def __init__(self):
        self._current_proc = None
        self._lock = threading.Lock()

    def run(self, bash_cmd, timeout=120):
        raise NotImplementedError

    def stream(self, bash_cmd, timeout=600):
        raise NotImplementedError

    def to_exec_path(self, host_path):
        raise NotImplementedError

    def local_view(self, exec_path):
        """Where this app itself can open *exec_path*, a file the commands
        made, or None (PAD-2730)."""
        return _readable(exec_path)

    def kill(self):
        with self._lock:
            if self._current_proc:
                try:
                    self._current_proc.terminate()
                except OSError:
                    pass

    def check_available(self):
        raise NotImplementedError

    def check_path_accessible(self, host_path):
        return True, ""

    def run_host(self, args, timeout=60):
        """Run a command on the host OS. Returns (returncode, stdout, stderr)."""
        try:
            result = subprocess.run(
                args,
                capture_output=True,
                timeout=timeout,
                shell=True,
                creationflags=_CREATE_FLAGS,
            )
            return (result.returncode,
                    _decode_output(result.stdout),
                    _decode_output(result.stderr))
        except subprocess.TimeoutExpired:
            return -1, "", f"Command timed out after {timeout}s"
        except FileNotFoundError:
            return -1, "", f"Command not found"


class WslExecutor(CommandExecutor):
    """Execute commands in WSL2 via subprocess (Windows)."""

    #: IN THE DISTRO THE APP USES, which since it started shipping its own
    #: Linux is not necessarily the machine's default.  This plugin carries
    #: its own executor - lifted from the standalone decryptor it came from -
    #: so routing core/executor.py did NOT route this one, and the result was
    #: the exact split the runtime exists to end: the prerequisite strip
    #: reporting on our distro while this manufacturer's extract and write ran
    #: in the user's.  Every launcher below goes through here.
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
                full_cmd,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout,
                creationflags=_CREATE_FLAGS,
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
            full_cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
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
        key = (wsl_rescue.restarts, server.lower(), share.lower())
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
        """Convert a Windows path to a WSL path.

        UNC network paths (\\\\server\\share\\...) are drvfs-mounted on demand.
        """
        path = host_path.replace("\\", "/")
        if len(path) >= 2 and path[1] == ":":
            drive = path[0].lower()
            return f"/mnt/{drive}{path[2:]}"
        if path.startswith("//"):
            return self._unc_exec_path(path)
        return path

    def local_view(self, exec_path):
        r"""``\\wsl.localhost\<distro>\...``, in the distro the commands run
        in."""
        distro = runtime.wsl_distro()
        if not distro:                     # the machine's default: its name
            try:
                distro = self.run("printenv WSL_DISTRO_NAME",
                                  timeout=30).strip()
            except CommandError:
                return None
        if not distro or not exec_path.startswith("/"):
            return None
        tail = exec_path.replace("/", "\\")
        return (_readable("\\\\wsl.localhost\\" + distro + tail)
                or _readable("\\\\wsl$\\" + distro + tail))

    def check_path_accessible(self, host_path):
        path = host_path.replace("\\", "/")
        if path.startswith("//"):
            try:
                self._unc_exec_path(path)
            except CommandError as e:
                return False, e.output
            return True, ""
        if len(path) < 2 or path[1] != ":":
            return True, ""
        drive = path[0].lower()
        mount_point = f"/mnt/{drive}"
        try:
            out = self.run(
                f"findmnt -n -o FSTYPE '{mount_point}' 2>/dev/null",
                timeout=10,
            ).strip()
        except CommandError:
            out = ""
        if not out:
            letter = drive.upper()
            return False, (
                f"Drive {letter}: is not accessible from WSL.\n\n"
                f"If {letter}: is an external drive plugged in after WSL started, "
                f"run  wsl --shutdown  in a Windows terminal, then try again."
            )
        return True, ""

    def check_available(self):
        from ...core.executor import wsl_start_error, wsl_unavailable_text
        err = wsl_start_error(self)
        if err is None:
            return True, "WSL2 available"
        return False, wsl_unavailable_text(err)


class NativeExecutor(CommandExecutor):
    """Native Linux.  Root when the app is root or sudo asks no password, and
    otherwise the USER's own shell (with /usr/sbin on PATH): nothing these
    commands do needs root (partclone and debugfs on the user's own files,
    gpg, tar), and ``sudo bash -c`` from a desktop launcher has no terminal to
    ask a password on, so every command failed (PAD-1173; the Stern
    executor's PAD-314)."""

    def _prefix(self):
        if hasattr(os, "getuid") and os.getuid() == 0:
            return ["bash", "-c"]
        if root_session.passwordless_sudo():
            return ["sudo", "bash", "-c"]
        return ["bash", "-c"]

    def run(self, bash_cmd, timeout=120):
        full_cmd = [*self._prefix(), bash_cmd]
        try:
            result = subprocess.run(
                full_cmd,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout,
                env=root_session.user_env(),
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
            full_cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            env=root_session.user_env(),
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

    def to_exec_path(self, host_path):
        return host_path

    def check_available(self):
        return True, "Native Linux"


class MacExecutor(CommandExecutor):
    """Execute commands natively on macOS (no sudo needed for file operations)."""

    # Homebrew (Apple Silicon + Intel) and MacPorts paths — ensures tools like
    # gpg are found even when the login shell is zsh and bash -l doesn't pick
    # up the user's PATH additions.
    _EXTRA_PATH = "/opt/homebrew/bin:/usr/local/bin:/opt/local/bin:/usr/local/MacGPG2/bin"

    def _wrap(self, bash_cmd):
        """Prepend Homebrew/MacPorts paths to PATH inside the shell command."""
        return f'export PATH="{self._EXTRA_PATH}:$PATH" && {bash_cmd}'

    def run(self, bash_cmd, timeout=120):
        full_cmd = ["bash", "-c", self._wrap(bash_cmd)]
        env = self._env()
        try:
            result = subprocess.run(
                full_cmd,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout,
                env=env,
            )
        except subprocess.TimeoutExpired as e:
            raise CommandError(bash_cmd, -1, f"Timed out after {timeout}s") from e
        if result.returncode != 0:
            output = (result.stderr or "") + (result.stdout or "")
            raise CommandError(bash_cmd, result.returncode, output.strip())
        return result.stdout

    def _env(self):
        env = os.environ.copy()
        env["PATH"] = self._EXTRA_PATH + os.pathsep + env.get("PATH", "")
        return env

    def stream(self, bash_cmd, timeout=600):
        full_cmd = ["bash", "-c", self._wrap(bash_cmd)]
        proc = subprocess.Popen(
            full_cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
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

    def to_exec_path(self, host_path):
        return host_path

    def check_available(self):
        return True, "macOS native"


def create_executor():
    """Return the appropriate executor for the current platform."""
    if sys.platform == "win32":
        return WslExecutor()
    elif sys.platform == "darwin":
        return MacExecutor()
    return NativeExecutor()
