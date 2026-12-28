"""Platform-aware command execution — WSL (Windows), native (Linux), Docker (macOS).

Clonezilla extraction requires Linux tools (partclone, debugfs) that aren't
available natively on Windows or macOS.  This module provides a unified
interface to run those commands on all three platforms:

- Windows: WSL2 (existing behavior, unchanged)
- macOS: Docker Desktop with a lightweight Alpine container
- Linux: Native execution (sudo or root)
"""

import hashlib
import os
import re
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

# Docker image/container names
_DOCKER_IMAGE = "spooky-decryptor"
_DOCKER_CONTAINER = "spooky-decryptor-worker"


def _decode_output(data):
    """Decode subprocess output bytes, handling UTF-16LE from wsl.exe."""
    if not data:
        return ""
    # wsl.exe outputs UTF-16LE — detect by checking for null bytes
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


class CommandExecutor:
    """Base class for platform-specific command execution."""

    def __init__(self):
        self._current_proc = None
        self._lock = threading.Lock()

    def run(self, bash_cmd, timeout=120):
        """Run a bash command and return stdout. Raises CommandError on failure."""
        raise NotImplementedError

    def stream(self, bash_cmd, timeout=600):
        """Run a bash command and yield output lines as they arrive."""
        raise NotImplementedError

    def to_exec_path(self, host_path):
        """Convert a host filesystem path to a path visible inside the executor."""
        raise NotImplementedError

    def host_tmp_dir(self):
        """Return a host-side temp directory whose files are visible to the executor."""
        import tempfile
        return tempfile.gettempdir()

    def kill(self):
        """Kill the currently running streaming process (for cancellation)."""
        with self._lock:
            if self._current_proc:
                try:
                    self._current_proc.terminate()
                except OSError:
                    pass

    def check_available(self):
        """Check if this executor backend is available. Returns (bool, message)."""
        raise NotImplementedError

    def check_path_accessible(self, host_path):
        """Verify a host path is accessible from the executor. Returns (ok, message)."""
        return True, ""

    def run_host(self, args, timeout=60):
        """Run a command on the host OS directly. Returns (returncode, stdout, stderr)."""
        try:
            result = subprocess.run(
                args,
                capture_output=True,
                timeout=timeout,
                shell=True,
                creationflags=_CREATE_FLAGS,
            )
            stdout = _decode_output(result.stdout)
            stderr = _decode_output(result.stderr)
            return result.returncode, stdout, stderr
        except subprocess.TimeoutExpired:
            return -1, "", f"Command timed out after {timeout}s"
        except FileNotFoundError:
            return -1, "", f"Command not found: {args[0] if args else '?'}"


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
            raise CommandError(bash_cmd, -1, f"Command timed out after {timeout}s") from e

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
            raise CommandError(bash_cmd, -1, f"Command timed out after {timeout}s")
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

        e.g. C:\\Users\\david\\file.img -> /mnt/c/Users/david/file.img
        UNC network paths (\\\\server\\share\\...) are drvfs-mounted on demand.
        """
        path = host_path.replace("\\", "/")
        if len(path) >= 2 and path[1] == ":":
            drive = path[0].lower()
            return f"/mnt/{drive}{path[2:]}"
        if path.startswith("//"):
            return self._unc_exec_path(path)
        return path

    def check_path_accessible(self, host_path):
        """Verify a Windows path is accessible from WSL.

        WSL2 only automounts drives present at WSL startup.
        """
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
                f"WSL only sees drives that were connected when WSL started.  "
                f"If {letter}: is a USB or external drive that was plugged in "
                f"after booting, WSL cannot write to it.\n\n"
                f"Fix: run  wsl --shutdown  in a Windows terminal, then try "
                f"again (WSL will restart and detect the drive).\n"
                f"Alternatively, use a folder on C: or another internal drive."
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

    def _cmd_prefix(self):
        if hasattr(os, "getuid") and os.getuid() == 0:
            return ["bash", "-c"]
        if root_session.passwordless_sudo():
            return ["sudo", "bash", "-c"]
        return ["bash", "-c"]

    def run(self, bash_cmd, timeout=120):
        full_cmd = [*self._cmd_prefix(), bash_cmd]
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
            raise CommandError(bash_cmd, -1, f"Command timed out after {timeout}s") from e

        if result.returncode != 0:
            output = (result.stderr or "") + (result.stdout or "")
            raise CommandError(bash_cmd, result.returncode, output.strip())

        return result.stdout

    def stream(self, bash_cmd, timeout=600):
        full_cmd = [*self._cmd_prefix(), bash_cmd]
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
            raise CommandError(bash_cmd, -1, f"Command timed out after {timeout}s")
        finally:
            with self._lock:
                self._current_proc = None

    def to_exec_path(self, host_path):
        """No conversion needed on Linux — paths are native."""
        return host_path

    def check_available(self):
        try:
            self.run("echo ok", timeout=15)
            return True, "Native Linux available"
        except Exception:
            return False, "sudo not available. Run as root or configure sudo."


class DockerExecutor(CommandExecutor):
    """Execute commands inside a Docker container (macOS).

    Uses a privileged Alpine container with bind mounts for host paths.
    The container is started on demand and stopped during cleanup.
    """

    def __init__(self):
        super().__init__()
        self._container_running = False
        self._host_mounts = []

    def _cli(self):
        try:
            from ...webui.emulate_core import docker_cli
            return docker_cli() or "docker"
        except Exception:
            return "docker"

    def _env(self):
        try:
            from ...webui.emulate_core import docker_env
            return docker_env(cli=self._cli())
        except Exception:
            return None

    def _dockerfile_path(self):
        """Find the bundled Dockerfile."""
        # Check inside the package directory first
        pkg_dir = os.path.dirname(os.path.abspath(__file__))
        df = os.path.join(pkg_dir, "Dockerfile")
        if os.path.isfile(df):
            return df
        # Check in .app bundle Resources (macOS PyInstaller)
        resources = os.path.join(pkg_dir, "..", "Resources", "Dockerfile")
        if os.path.isfile(resources):
            return resources
        return df  # fall back — will fail with clear error

    def _cache_dir(self):
        """Return the host-side cache directory for temp files."""
        base = os.path.expanduser("~/.cache/spooky_decryptor/tmp")
        os.makedirs(base, exist_ok=True)
        return base

    def host_tmp_dir(self):
        """Return the cache dir that's bind-mounted as /tmp in the container."""
        return self._cache_dir()

    def _ensure_image(self):
        """Build the Docker image if it doesn't exist."""
        try:
            result = subprocess.run(
                [self._cli(), "image", "inspect", _DOCKER_IMAGE],
                capture_output=True, timeout=15, env=self._env(),
            )
            if result.returncode == 0:
                return  # Image exists
        except Exception:
            pass

        dockerfile = self._dockerfile_path()
        if not os.path.isfile(dockerfile):
            raise CommandError("docker build", -1,
                f"Dockerfile not found at {dockerfile}")

        build_dir = os.path.dirname(dockerfile)
        try:
            result = subprocess.run(
                [self._cli(), "build", "-t", _DOCKER_IMAGE, "-f", dockerfile, build_dir],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=300,
                env=self._env(),
            )
            if result.returncode != 0:
                raise CommandError("docker build", result.returncode,
                    result.stderr or result.stdout or "")
        except subprocess.TimeoutExpired as e:
            raise CommandError("docker build", -1,
                "Docker image build timed out") from e

    def start_container(self, host_paths=None):
        """Start the privileged Docker container with bind mounts.

        Args:
            host_paths: list of host directories/files to mount under /host/
        """
        if self._container_running:
            return

        self._ensure_image()

        # Stop any leftover container
        subprocess.run(
            [self._cli(), "rm", "-f", _DOCKER_CONTAINER],
            capture_output=True, timeout=15, env=self._env(),
        )

        mount_args = []
        cache_dir = self._cache_dir()
        mount_args.extend(["-v", f"{cache_dir}:/tmp"])

        if host_paths:
            for hp in host_paths:
                hp = os.path.abspath(hp)
                mount_args.extend(["-v", f"{hp}:/host{hp}"])
                self._host_mounts.append(hp)

        cmd = [
            self._cli(), "run", "-d",
            "--name", _DOCKER_CONTAINER,
            "--privileged",
            *mount_args,
            _DOCKER_IMAGE,
            "sleep", "infinity",
        ]

        try:
            result = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=30,
                env=self._env(),
            )
            if result.returncode != 0:
                raise CommandError("docker run", result.returncode,
                    result.stderr or result.stdout or "")
            self._container_running = True
        except subprocess.TimeoutExpired as e:
            raise CommandError("docker run", -1,
                "Container start timed out") from e

    def stop_container(self):
        """Stop and remove the Docker container."""
        if not self._container_running:
            return
        try:
            subprocess.run(
                [self._cli(), "rm", "-f", _DOCKER_CONTAINER],
                capture_output=True, timeout=30, env=self._env(),
            )
        except Exception:
            pass
        self._container_running = False
        self._host_mounts.clear()

    def run(self, bash_cmd, timeout=120):
        if not self._container_running:
            raise CommandError(bash_cmd, -1,
                "Docker container not running. Call start_container() first.")

        full_cmd = [
            self._cli(), "exec", _DOCKER_CONTAINER,
            "bash", "-c", bash_cmd,
        ]
        try:
            result = subprocess.run(
                full_cmd,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout,
                env=self._env(),
            )
        except subprocess.TimeoutExpired as e:
            raise CommandError(bash_cmd, -1, f"Command timed out after {timeout}s") from e

        if result.returncode != 0:
            output = (result.stderr or "") + (result.stdout or "")
            raise CommandError(bash_cmd, result.returncode, output.strip())

        return result.stdout

    def stream(self, bash_cmd, timeout=600):
        if not self._container_running:
            raise CommandError(bash_cmd, -1,
                "Docker container not running. Call start_container() first.")

        full_cmd = [
            self._cli(), "exec", _DOCKER_CONTAINER,
            "bash", "-c", bash_cmd,
        ]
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
            raise CommandError(bash_cmd, -1, f"Command timed out after {timeout}s")
        finally:
            with self._lock:
                self._current_proc = None

    def to_exec_path(self, host_path):
        """Convert a macOS host path to a container path.

        e.g. /Users/david/file.img -> /host/Users/david/file.img
        Cache dir files map to /tmp/ (bind-mounted in start_container).
        """
        path = os.path.abspath(host_path)
        cache = self._cache_dir()
        if path.startswith(cache + os.sep) or path == cache:
            rel = os.path.relpath(path, cache)
            return f"/tmp/{rel}" if rel != "." else "/tmp"
        return f"/host{path}"

    def check_available(self):
        cli = self._cli()
        name = "Podman" if "podman" in os.path.basename(cli).lower() else "Docker"
        desktop = ("Podman Desktop, or run 'podman machine start'"
                   if name == "Podman" else "Docker Desktop")
        try:
            result = subprocess.run(
                [cli, "info"],
                capture_output=True, timeout=15, env=self._env(),
            )
            if result.returncode == 0:
                return True, f"{name} available"
            return False, f"{name} not running. Start {desktop}."
        except FileNotFoundError:
            return False, f"{name} not installed. Install Docker Desktop or Podman."
        except Exception:
            return False, f"{name} check failed."


def create_executor():
    """Create the appropriate CommandExecutor for the current platform."""
    if sys.platform == "win32":
        return WslExecutor()
    elif sys.platform == "darwin":
        return DockerExecutor()
    else:
        # Linux and other Unix-like
        return NativeExecutor()
