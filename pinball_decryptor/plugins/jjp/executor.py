"""Platform-aware command execution — WSL (Windows), native (Linux), Docker (macOS)."""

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
_DOCKER_IMAGE = "jjp-decryptor"
_DOCKER_CONTAINER = "jjp-decryptor-worker"
#: The container's /var/tmp (PAD-2452).  It outlives the container, with the unpacked games in it.
_GAMES_VOLUME = "jjp-decryptor-games"
#: Leaves the kept games (a folder with jjpstore.py's sidecar) used in the last 30 days, as
#: core/space_keeper.UNUSED_SECS has it on Windows.
_SWEEP = r"""cd /var/tmp && for f in * .[!.]*; do
  [ -e "$f" ] || [ -L "$f" ] || continue
  if [ -f "$f/sda3.id" ] && [ -f "$f/sda3.raw" ] && [ -n "$(find "$f" -maxdepth 1 -mtime -30 | head -n 1)" ]
  then rm -rf "$f"/*.part.*; continue; fi
  umount -l "$f" 2>/dev/null; mountpoint -q "$f" || rm -rf --one-file-system -- "$f"
done; true"""
#: PAD-2438: the one-shot container that puts custom modes into the image the worker unpacked
_TOOLBOX_CONTAINER = "jjp-decryptor-toolbox"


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


# Backward compatibility
WslError = CommandError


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
        """Return a host-side temp directory whose files are visible to the executor.

        For WSL/native executors this is just tempfile.gettempdir().
        For Docker, it returns the cache dir that's bind-mounted as /tmp.
        """
        import tempfile
        return tempfile.gettempdir()

    #: True where a file in :meth:`host_tmp_dir` is the same file on both
    #: sides, bytes and all, so nothing has to travel as base64 text.
    shares_host_tmp = False

    def kill(self):
        """Kill the currently running streaming process (for cancellation)."""
        with self._lock:
            if self._current_proc:
                try:
                    self._current_proc.terminate()
                except OSError:
                    pass

    def check_available(self):
        """Check if this executor backend is available.

        Returns (bool, message).
        """
        raise NotImplementedError

    def check_path_accessible(self, host_path):
        """Verify a host path is accessible from the executor.

        Returns (ok, message).  Base implementation always succeeds.
        """
        return True, ""

    def run_host(self, args, timeout=60):
        """Run a command on the host OS directly. Returns (returncode, stdout, stderr).

        On Windows this runs a Windows command; on other platforms it runs natively.
        """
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

    # Backward compatibility alias
    run_win = run_host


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

        WSL2 only automounts drives present at WSL startup.  If a drive
        (e.g. a USB stick) is connected later, /mnt/<drive> exists only
        as a plain Linux directory — writes there silently go into WSL's
        virtual filesystem instead of the real Windows drive.

        Returns (ok, message).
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


class RigExecutor(WslExecutor):
    """The Linux the JJP emulator runs in (webui/rig.py ``rig_cmd_root``): the computer's own default one, which is
    not always the one the app builds in.  Its kept games and its laid-over files are there (PAD-2785)."""

    def _head(self):
        return ["wsl.exe", "-u", "root", "--", "bash", "-c"]


class NativeExecutor(CommandExecutor):
    """Native Linux, every command as ROOT: a JJP run loop-mounts the .iso and
    the game image and chroots into it, so nothing here works as the user.

    Root came from ``sudo bash -c`` per command, which a desktop launcher
    cannot give a password to - every mount, cp and umount failed (PAD-1173).
    Now (:func:`core.root_session.route`): root or password-free sudo keep
    the per-command prefix, a terminal keeps sudo asking there, and a desktop
    gets ONE root shell through pkexec for the whole run - one password
    dialog, ended by :meth:`close_root` when the run is done."""

    def __init__(self):
        super().__init__()
        self._root = None

    def _cmd_prefix(self):
        """The argv head for a per-command root, or None when commands go to
        the run's root session (pkexec) or root cannot be had at all."""
        r = root_session.route()
        if r == "root":
            return ["bash", "-c"]
        if r in ("sudo", "sudo-tty"):
            return ["sudo", "bash", "-c"]
        return None

    def _session(self, bash_cmd):
        if root_session.route() is None:
            raise CommandError(bash_cmd, 1, root_session.NO_ROOT)
        if self._root is None:
            self._root = root_session.RootSession()
        return self._root

    def close_root(self):
        """End the run's root shell, if it has one (the next root command of a
        new run asks again)."""
        s, self._root = self._root, None
        if s is not None:
            s.close()

    def kill(self):
        super().kill()
        if self._root is not None:
            self._root.kill_streams()

    def run_user(self, bash_cmd, timeout=30):
        """*bash_cmd* as the USER, for what needs no root (a tool probe): a
        prerequisite check must not ask for a password."""
        try:
            r = subprocess.run(["bash", "-c", bash_cmd], capture_output=True,
                               text=True, encoding="utf-8", errors="replace",
                               timeout=timeout, env=root_session.user_env())
        except subprocess.TimeoutExpired as e:
            raise CommandError(bash_cmd, -1,
                               f"Command timed out after {timeout}s") from e
        if r.returncode != 0:
            raise CommandError(bash_cmd, r.returncode,
                               ((r.stderr or "") + (r.stdout or "")).strip())
        return r.stdout

    def _session_run(self, bash_cmd, timeout):
        try:
            rc, out, err = self._session(bash_cmd).run(bash_cmd, timeout=timeout)
        except root_session.RootTimeout as e:
            raise CommandError(bash_cmd, -1,
                               f"Command timed out after {timeout}s") from e
        except root_session.RootError as e:
            raise CommandError(bash_cmd, e.rc, str(e)) from e
        if rc != 0:
            raise CommandError(bash_cmd, rc, ((err or "") + (out or "")).strip())
        return out

    def _session_stream(self, bash_cmd, timeout):
        tail = deque(maxlen=50)
        try:
            gen = self._session(bash_cmd).stream(bash_cmd, timeout=timeout)
            while True:
                try:
                    line = next(gen)
                except StopIteration as stop:
                    rc = stop.value
                    break
                if line:
                    tail.append(line[-1000:])
                yield line
        except root_session.RootTimeout as e:
            raise CommandError(bash_cmd, -1,
                               f"Command timed out after {timeout}s") from e
        except root_session.RootError as e:
            raise CommandError(bash_cmd, e.rc, str(e)) from e
        if rc != 0:
            raise CommandError(bash_cmd, rc, "\n".join(tail).strip())

    def run(self, bash_cmd, timeout=120):
        prefix = self._cmd_prefix()
        if prefix is None:
            return self._session_run(bash_cmd, timeout)
        full_cmd = [*prefix, bash_cmd]
        try:
            result = subprocess.run(
                full_cmd,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout,
            )
        except subprocess.TimeoutExpired as e:
            raise CommandError(bash_cmd, -1, f"Command timed out after {timeout}s") from e

        if result.returncode != 0:
            output = (result.stderr or "") + (result.stdout or "")
            raise CommandError(bash_cmd, result.returncode, output.strip())

        return result.stdout

    def stream(self, bash_cmd, timeout=600):
        prefix = self._cmd_prefix()
        if prefix is None:
            yield from self._session_stream(bash_cmd, timeout)
            return
        full_cmd = [*prefix, bash_cmd]
        proc = subprocess.Popen(
            full_cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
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
        """How root will be had, WITHOUT asking for it: a prerequisite check
        that ran ``sudo echo ok`` failed on every desktop launch, and through
        pkexec it would pop a password dialog just to list the tools."""
        r = root_session.route()
        if r == "sudo-tty":
            try:
                self.run("echo ok", timeout=60)
            except Exception:
                return False, ("sudo did not run a command. "
                               + root_session.NO_ROOT)
        return r is not None, root_session.describe(r)


class DockerExecutor(CommandExecutor):
    """Execute commands inside a Docker container (macOS).

    Uses a privileged Alpine container with bind mounts for host paths.
    The container is started on demand and stopped during cleanup.
    """

    shares_host_tmp = True

    def __init__(self):
        super().__init__()
        self._container_running = False
        self._host_mounts = []  # list of host paths to bind-mount
        self._toolbox = ""      # what the toolbox is doing: "", "image" or "run"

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
        base = os.path.expanduser("~/.cache/jjp_decryptor/tmp")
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
            host_paths: list of host directories to mount under /host/
        """
        if self._container_running:
            return

        self._ensure_image()

        # Stop any leftover container
        # (-v: with its /var/tmp volume, or every build would leave a game image behind)
        for name in (_TOOLBOX_CONTAINER, _DOCKER_CONTAINER):
            subprocess.run(
                [self._cli(), "rm", "-f", "-v", name],
                capture_output=True, timeout=60, env=self._env(),
            )

        mount_args = []
        cache_dir = self._cache_dir()
        mount_args.extend(["-v", f"{cache_dir}:/tmp"])
        # PAD-2438: a volume of its own for the unpacked game image, so toolbox() can reach it too.
        # PAD-2452: a named one, which "rm -v" leaves alone: the unpacked games in it stay for the
        # next run (tools/jjp_emu/jjpstore.py); _sweep_volume() takes everything else.
        mount_args.extend(["-v", f"{_GAMES_VOLUME}:/var/tmp"])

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
        self._sweep_volume()

    def _sweep_volume(self):
        """Empty the container's /var/tmp but for the kept games (PAD-2452): what a run left there
        is as big as the game.  Only this executor's containers use the volume, and a start or a stop
        finds no other of them running."""
        try:
            self.run(_SWEEP, timeout=300)
        except Exception:                               # noqa: BLE001 - only room is lost, the next start tries again
            pass

    def kept_games_bytes(self):
        """What the kept games take, in bytes; None when there are none.  CommandError when Docker does not answer."""
        if not self._docker("volume", "ls", "-q", "--filter", f"name=^{_GAMES_VOLUME}$").strip():
            return None
        self._ensure_image()
        out = self._docker("run", "--rm", "-v", f"{_GAMES_VOLUME}:/games:ro", _DOCKER_IMAGE,
                           "du", "-s", "-k", "/games", timeout=120)
        size = int(out.split()[0]) * 1024
        return size if size > 1024 * 1024 else None     # an empty volume

    def delete_kept_games(self):
        """Give the kept games' room back.  Not while a run is on: its container goes too."""
        for name in (_TOOLBOX_CONTAINER, _DOCKER_CONTAINER):
            subprocess.run([self._cli(), "rm", "-f", "-v", name],
                           capture_output=True, timeout=60, env=self._env())
        self._docker("volume", "rm", "-f", _GAMES_VOLUME, timeout=120)

    def _docker(self, *args, timeout=30):
        try:
            r = subprocess.run([self._cli(), *args], capture_output=True, text=True, encoding="utf-8",
                               errors="replace", timeout=timeout, env=self._env())
        except (OSError, subprocess.TimeoutExpired) as e:
            raise CommandError("docker " + args[0], -1, str(e)) from e
        if r.returncode != 0:
            raise CommandError("docker " + args[0], r.returncode, (r.stderr or r.stdout or "").strip())
        return r.stdout

    def stop_container(self):
        """Stop and remove the Docker container."""
        if not self._container_running:
            return
        self._sweep_volume()
        try:
            subprocess.run(
                [self._cli(), "rm", "-f", "-v", _DOCKER_CONTAINER],
                capture_output=True, timeout=60, env=self._env(),
            )
        except Exception:
            pass
        self._container_running = False
        self._host_mounts.clear()

    def kill(self):
        super().kill()
        doing = self._toolbox
        if doing == "image":
            from ...webui import multiboot_docker
            multiboot_docker.cancel_build()
        elif doing == "run":
            # off the caller's thread: the stager gets time to unmount the game image
            threading.Thread(target=self._stop_toolbox, daemon=True).start()

    def _stop_toolbox(self):
        try:
            subprocess.run([self._cli(), "stop", "-t", "20", _TOOLBOX_CONTAINER],
                           capture_output=True, timeout=60, env=self._env())
        except Exception:                               # noqa: BLE001 - its run() ends with an rm -f
            pass

    def toolbox_ready(self, repo, log=None):
        """PAD-2438: the Modes tab's Linux toolbox image (a compiler, which the worker's image has not) and a copy of
        *repo*'s tools where a container can see it. RuntimeError with the reason when there is none."""
        from ...webui import multiboot_docker as MD
        why = MD.unavailable_reason()
        if why:
            raise RuntimeError(why)
        self._toolbox = "image"
        try:
            MD.ensure_image(log)
        finally:
            self._toolbox = ""
        MD.stage_rig(repo)

    def toolbox(self, argv, timeout=600):
        """Run *argv* from the staged tools in the toolbox image, beside the worker and with its files (/tmp, /host
        and the /var/tmp the game image is unpacked in), yielding its output lines. After :meth:`toolbox_ready`."""
        if not self._container_running:
            raise CommandError(" ".join(argv), -1, "Docker container not running. Call start_container() first.")
        from ...webui import multiboot_docker as MD
        cmd = [self._cli(), "run", "--rm", "--name", _TOOLBOX_CONTAINER, "--privileged", "--platform", MD.PLATFORM,
               "--volumes-from", _DOCKER_CONTAINER, "-v", "%s:/padrepo:ro" % MD.staged_repo(), "-w", "/padrepo",
               "-e", "PYTHONDONTWRITEBYTECODE=1", MD.IMAGE] + list(argv)
        self._toolbox = "run"
        try:
            yield from self._stream_argv(cmd, " ".join(argv), timeout)
        finally:
            self._toolbox = ""
            try:
                subprocess.run([self._cli(), "rm", "-f", _TOOLBOX_CONTAINER],
                               capture_output=True, timeout=60, env=self._env())
            except Exception:                           # noqa: BLE001 - --rm has normally done it
                pass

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

        yield from self._stream_argv([self._cli(), "exec", _DOCKER_CONTAINER, "bash", "-c", bash_cmd],
                                     bash_cmd, timeout)

    def _stream_argv(self, full_cmd, bash_cmd, timeout):
        """*full_cmd*'s output lines as they come; CommandError, naming *bash_cmd*, when it fails."""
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


# Standard install locations for usbipd-win (Windows only)
_USBIPD_PATHS = [
    r"C:\Program Files\usbipd-win\usbipd.exe",
    "usbipd",  # fallback to PATH
]


def find_usbipd():
    """Find the usbipd executable, checking standard install locations."""
    for path in _USBIPD_PATHS:
        if os.path.isfile(path):
            return path
    return "usbipd"  # let it fail at runtime with a clear error


def create_executor():
    """Create the appropriate CommandExecutor for the current platform."""
    if sys.platform == "win32":
        return WslExecutor()
    elif sys.platform == "darwin":
        return DockerExecutor()
    else:
        # Linux and other Unix-like
        return NativeExecutor()


# ------------------------------------------------------------------
# Device detection for Direct SSD mode
# ------------------------------------------------------------------

class DiskInfo:
    """Information about a detected disk device."""
    def __init__(self, device_id, model, size_bytes, size_display,
                 bus_type="Unknown"):
        self.device_id = device_id      # e.g. \\.\PHYSICALDRIVE2 or /dev/sdb
        self.model = model              # e.g. "Samsung SSD 860"
        self.size_bytes = size_bytes     # raw size in bytes
        self.size_display = size_display  # e.g. "120 GB"
        self.bus_type = bus_type         # e.g. "USB", "Thunderbolt"

    def __str__(self):
        return f"{self.model} ({self.size_display}, {self.bus_type}) — {self.device_id}"


def _format_size(size_bytes):
    """Format byte count as human-readable string."""
    if size_bytes >= 1024**4:
        return f"{size_bytes / 1024**4:.1f} TB"
    if size_bytes >= 1024**3:
        return f"{size_bytes / 1024**3:.1f} GB"
    if size_bytes >= 1024**2:
        return f"{size_bytes / 1024**2:.0f} MB"
    return f"{size_bytes / 1024:.0f} KB"


def list_disk_devices():
    """Detect available disk devices on the current platform.

    Returns a list of DiskInfo objects for non-system physical disks.
    Filters out the Windows boot disk and very small devices.
    """
    if sys.platform == "win32":
        return _list_disks_windows()
    elif sys.platform == "darwin":
        return _list_disks_macos()
    else:
        return _list_disks_linux()


def _list_disks_windows():
    """List USB/external physical disks on Windows via PowerShell WMI."""
    disks = []
    try:
        ps_cmd = (
            'Get-CimInstance -Query "SELECT DeviceID, Model, Size, Index, '
            'InterfaceType, MediaType FROM Win32_DiskDrive" | '
            'ForEach-Object { "$($_.DeviceID)|$($_.Model)|$($_.Size)'
            '|$($_.Index)|$($_.InterfaceType)|$($_.MediaType)" }'
        )
        result = subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps_cmd],
            capture_output=True, text=True, timeout=15,
            creationflags=_CREATE_FLAGS,
        )
        if result.returncode != 0:
            return disks

        # Find the boot disk index so we can exclude it
        boot_cmd = (
            'Get-CimInstance -Query "SELECT DiskIndex FROM Win32_DiskPartition '
            'WHERE BootPartition = TRUE" | '
            'ForEach-Object { $_.DiskIndex }'
        )
        boot_result = subprocess.run(
            ["powershell", "-NoProfile", "-Command", boot_cmd],
            capture_output=True, text=True, timeout=10,
            creationflags=_CREATE_FLAGS,
        )
        boot_indexes = set()
        if boot_result.returncode == 0:
            for line in boot_result.stdout.strip().splitlines():
                line = line.strip()
                if line.isdigit():
                    boot_indexes.add(int(line))

        for line in result.stdout.strip().splitlines():
            line = line.strip()
            if not line or "|" not in line:
                continue
            parts = line.split("|")
            if len(parts) < 6:
                continue
            device_id = parts[0].strip()
            model = parts[1].strip()
            size_str = parts[2].strip()
            index_str = parts[3].strip()
            interface_type = parts[4].strip()   # "USB", "IDE", "SCSI"
            media_type = parts[5].strip()       # "External hard disk media", etc.
            try:
                size = int(size_str)
                index = int(index_str)
            except (ValueError, TypeError):
                continue

            # Skip boot disk and very small devices (< 1 GB)
            if index in boot_indexes:
                continue
            if size < 1024**3:
                continue

            # SAFETY: only show USB / external drives
            is_usb = interface_type.upper() == "USB"
            is_external = ("external" in media_type.lower()
                           or "removable" in media_type.lower())
            if not (is_usb or is_external):
                continue

            bus_type = ("USB" if is_usb
                       else "External" if is_external
                       else interface_type)

            disks.append(DiskInfo(
                device_id=device_id,
                model=model,
                size_bytes=size,
                size_display=_format_size(size),
                bus_type=bus_type,
            ))
    except (subprocess.TimeoutExpired, FileNotFoundError, OSError):
        pass
    return disks


def _list_disks_macos():
    """List physical disks on macOS via diskutil."""
    disks = []
    try:
        result = subprocess.run(
            ["diskutil", "list", "-plist", "physical"],
            capture_output=True, timeout=10,
        )
        if result.returncode != 0:
            return disks

        # Parse plist output to get disk identifiers
        import plistlib
        plist = plistlib.loads(result.stdout)
        all_disks = plist.get("AllDisksAndPartitions", [])

        for disk_entry in all_disks:
            disk_id = disk_entry.get("DeviceIdentifier", "")
            if not disk_id:
                continue
            device_path = f"/dev/{disk_id}"
            size = disk_entry.get("Size", 0)

            # Get model info
            info_result = subprocess.run(
                ["diskutil", "info", "-plist", disk_id],
                capture_output=True, timeout=10,
            )
            model = "Unknown"
            bus_type = "Unknown"
            if info_result.returncode == 0:
                info = plistlib.loads(info_result.stdout)
                model = info.get("MediaName", "Unknown")
                if not size:
                    size = info.get("TotalSize", 0)
                # Skip internal/boot disk
                if info.get("Internal", False):
                    continue
                bus_type = info.get("DeviceProtocol",
                                    info.get("Protocol", "External"))

            if size < 1024**3:
                continue

            disks.append(DiskInfo(
                device_id=device_path,
                model=model,
                size_bytes=size,
                size_display=_format_size(size),
                bus_type=bus_type,
            ))
    except (subprocess.TimeoutExpired, FileNotFoundError, OSError):
        pass
    return disks


def _list_disks_linux():
    """List USB/removable physical disks on Linux via lsblk."""
    disks = []
    try:
        result = subprocess.run(
            ["lsblk", "-d", "-b", "-n", "-o", "NAME,SIZE,MODEL,RM,TYPE,TRAN"],
            capture_output=True, text=True, timeout=10,
        )
        if result.returncode != 0:
            return disks

        for line in result.stdout.strip().splitlines():
            parts = line.split(None, 5)
            if len(parts) < 5:
                continue
            name = parts[0]
            try:
                size = int(parts[1])
            except ValueError:
                continue
            model = parts[2] if len(parts) > 2 else "Unknown"
            removable = parts[3] if len(parts) > 3 else "0"
            dev_type = parts[4].strip() if len(parts) > 4 else "disk"
            transport = parts[5].strip().lower() if len(parts) > 5 else ""

            # Only show disks (not partitions), skip very small
            if dev_type != "disk":
                continue
            if size < 1024**3:
                continue

            # SAFETY: only show USB / removable drives
            is_usb = transport == "usb"
            is_removable = removable == "1"
            if not (is_usb or is_removable):
                continue

            bus_type = (transport.upper() if transport
                        else ("Removable" if is_removable else "Unknown"))
            device_path = f"/dev/{name}"

            disks.append(DiskInfo(
                device_id=device_path,
                model=model.strip(),
                size_bytes=size,
                size_display=_format_size(size),
                bus_type=bus_type,
            ))
    except (subprocess.TimeoutExpired, FileNotFoundError, OSError):
        pass
    return disks
