"""Per-manufacturer runtime-prerequisite checking.

Each plugin declares a list of :class:`Prerequisite` it needs at runtime
(``gpg`` on the Windows host, ``partclone`` inside WSL, etc.).  The GUI
calls :func:`check_prerequisites` on a worker thread when the user picks
that manufacturer and renders an indicator next to each name.

Probes are cheap shell tests (e.g. ``gpg --version``).  They run with a
short timeout and capture nothing — the only thing that matters is the
exit code.
"""

import json
import os
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass
from typing import Callable, List, Optional, Tuple

from . import runtime, wsl_rescue
from .pkgnames import localize_hint

# Prevent console flashes when launched via pythonw.exe on Windows.
_CREATE_FLAGS = (subprocess.CREATE_NO_WINDOW
                 if sys.platform == "win32" else 0)

PROBE_TIMEOUT = 8

# How long to indulge a WSL utility VM that is still booting before calling
# the probe failed.  A distro's very first start — the one that happens
# seconds after `wsl --install` finishes — unpacks the rootfs and registers
# the user before it answers anything, routinely blowing far past
# PROBE_TIMEOUT.  Only ever waited on when a distro is REGISTERED (see
# _probe_wsl), so a machine with no WSL still fails fast.
WSL_BOOT_TIMEOUT = 90

# Latch: True after a boot-wait retry has itself timed out (VM hung — in
# practice a pending post-install reboot).  While set, further probes skip
# the WSL_BOOT_TIMEOUT wait so a 5-probe manufacturer doesn't spend 90 s
# per probe on a VM that isn't coming up; any successful probe clears it.
_wsl_boot_wait_failed = False

# Latch: the (message, hint) said when wsl.exe itself did not answer - not
# even `wsl -l -q`, which needs no VM (PAD-490).  While set, a later probe
# that times out says the same at once instead of asking a stuck wsl.exe two
# more questions; any successful probe clears it.
_wsl_silent: Optional[Tuple[str, str]] = None


@dataclass(frozen=True)
class Prerequisite:
    """A single runtime dependency of a manufacturer plugin.

    Attributes:
        name: Short label shown in the GUI indicator (e.g. ``"gpg"``).
        where: ``"host"`` to probe on the Windows/macOS/Linux host;
            ``"wsl"`` to probe inside WSL on Windows (a no-op everywhere
            else, since JJP/Spooky use Docker on macOS instead); or
            ``"native"`` to probe wherever the plugin's own executor runs,
            which is WSL on Windows and the host itself on macOS/Linux.
            Barrels of Fun is the ``native`` case: its gpg and tar run in
            WSL on Windows and straight on the Mac, so a Mac without gpg
            used to pass the check as "n/a" and then fail the extract with
            a "corrupted file" hint (PAD-220).
        probe: Shell command string whose exit-zero == "available".
        reason: Human-readable explanation for the tooltip / install hint.
        install_hint: Optional text shown to the user if missing
            (e.g. ``"Run Install Prerequisites from the Start Menu"``).
        mac_pkg: The Homebrew formula (MacPorts port of the same name unless
            :mod:`.mac_install` spells it differently) that supplies the
            tool on a Mac, so Install Missing can install it there itself
            instead of sending the user to a terminal.  Empty when the tool
            is not a host tool on macOS.
    """
    name: str
    where: str  # "host", "wsl" or "native"
    probe: str
    reason: str
    install_hint: str = ""
    mac_pkg: str = ""


@dataclass(frozen=True)
class PrerequisiteResult:
    name: str
    ok: bool
    message: str
    reason: str = ""
    install_hint: str = ""


def check_prerequisite(prereq: Prerequisite) -> PrerequisiteResult:
    """Run a single probe and return a result.

    Never raises — any unexpected error is reported as ``ok=False`` with
    the exception text in :attr:`PrerequisiteResult.message`.

    Probe formats:
        * ``"python:<module>"`` -- import-checks ``<module>`` in the
          current Python process.  Use this for pip-installed deps
          (e.g. ``"python:faster_whisper"``).  Works regardless of
          whether the app runs from source or a PyInstaller bundle --
          the import always resolves against the running interpreter.
        * ``"music-fingerprint"`` -- check for a usable Chromaprint backend.
        * any other string -- shell command; exit-zero means OK.
          Runs on the host shell when ``where == "host"`` or inside
          WSL when ``where == "wsl"``.

    A failed WSL probe may swap the prerequisite's static install hint
    for a state-specific one (see :func:`_diagnose_wsl_unusable`) — the
    result's :attr:`install_hint` is what the GUI must show, not the
    :class:`Prerequisite`'s.
    """
    hint_override = ""
    try:
        if prereq.probe.startswith("python:"):
            module = prereq.probe.split(":", 1)[1]
            ok, msg = _probe_python_import(module)
            if ok and module in CPP_RUNTIME_PROBES and not cpp_runtime_found():
                ok, msg, hint_override = False, CPP_RUNTIME_MISSING, CPP_RUNTIME_HINT
        elif prereq.probe == "music-fingerprint":
            from .musicid import find_fingerprint_backend
            backend = find_fingerprint_backend()
            ok = backend is not None
            msg = (f"{backend[0]} provides Chromaprint" if ok
                   else "No Chromaprint fingerprinting tool found.")
        elif prereq.where == "host":
            ok, msg = _probe_host(prereq.probe)
        elif prereq.where == "wsl":
            ok, msg, hint_override = _probe_wsl(prereq.probe)
        elif prereq.where == "native":
            if _native_location() == "wsl":
                ok, msg, hint_override = _probe_wsl(prereq.probe)
            else:
                ok, msg = _probe_host(prereq.probe)
        else:
            ok, msg = False, f"unknown probe location: {prereq.where!r}"
    except Exception as e:
        ok, msg = False, f"{type(e).__name__}: {e}"

    hint = hint_override or prereq.install_hint

    # AND NOT APT'S ADVICE AT ALL WHEN THE LINUX IS OURS.  These probes run in
    # the app's own runtime when it is installed, and that image is built with
    # every one of these tools in it - so a red row here is not a machine
    # missing a package, it is OUR image missing one, and "apt-get install
    # partclone" would have the user modifying a distro he did not build to
    # work around a bug he cannot see.  Say what it actually is.
    #
    # ONLY WHEN THAT LINUX ANSWERED.  A Linux that did not start at all has
    # its own hint already (a stuck WSL, a dead distro), and this one used to
    # replace it on every row, sending a stuck WSL to a reinstall through a
    # Fix setup button that only the Stern Emulate tab has (PAD-1966).
    if (not ok and not hint_override and probes_wsl(prereq)
            and runtime.wsl_distro()):
        hint = (
            "This is one of the tools the app's own Linux (%s) is built with, "
            "so a missing one is a fault in the app, not something missing "
            "from your machine. Please report it with this log."
            % runtime.DISTRO)

    # SPELLED FOR THIS LINUX.  Every plugin's hint says "apt-get install X
    # (in WSL)", written when Windows was the only desktop: on a Linux desktop
    # the "(in WSL)" is wrong on every distro, and on Arch the name is too -
    # a user on Omarchy translated them by hand (2026-09-06).  Done here, the
    # one place both the tooltip and the log line read from, and a no-op off
    # Linux and for a hint that names no apt package.
    return PrerequisiteResult(
        name=prereq.name, ok=ok, message=msg,
        reason=prereq.reason,
        install_hint=localize_hint(hint),
    )


#: Modules a ``python:`` probe really imports: native extensions that load
#: a library at import, where "installed" is not yet "loads" (a wheel for
#: another CPU, a missing runtime).  Everything else is answered from the
#: file system (PAD-797).
IMPORT_PROBES = frozenset({"unicorn", "capstone"})


#: Modules answered from the file system whose native code needs the Visual
#: C++ runtime on Windows (ctranslate2 under faster_whisper imports
#: MSVCP140.dll).  Installed is not "loads" without it: a clean PC read
#: faster-whisper green, then Auto-name died loading ctranslate2.dll
#: (PAD-821).  Checked by file, not by import, for PAD-797's speed.
CPP_RUNTIME_PROBES = frozenset({"faster_whisper"})

CPP_RUNTIME_MISSING = ("installed, but the Visual C++ runtime it needs "
                       "(MSVCP140.dll) is missing")
CPP_RUNTIME_HINT = ("Reinstall Pinball Asset Decryptor (its installer ships "
                    "the Visual C++ runtime), or install Microsoft's Visual "
                    "C++ 2015-2022 Redistributable (x64).")


def cpp_runtime_found() -> bool:
    """True when MSVCP140.dll is where a native extension's load looks for
    it: beside the running python.exe (the app's own bundle ships it) or in
    System32 (the Visual C++ Redistributable).  Always True off Windows."""
    if sys.platform != "win32":
        return True
    system32 = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"),
                            "System32")
    return any(os.path.isfile(os.path.join(d, "msvcp140.dll"))
               for d in (os.path.dirname(sys.executable), system32))


def _probe_python_import(module_name: str, really_import=None) -> Tuple[bool, str]:
    """Is *module_name* installed for the current process?

    No subprocess (and no PATH lookup) -- always uses ``sys.executable``'s
    site-packages, which is exactly what the app will use at runtime.

    The module is NOT imported unless it is in :data:`IMPORT_PROBES`
    (PAD-797): the probes run for every manufacturer switch, and importing
    faster_whisper to see whether it exists cost 150 ms warm, a second or
    more cold.  ``find_spec`` answers from the file system, and the version
    comes from the distribution's metadata, or from a module already
    imported, or reads "available".
    """
    if really_import is None:
        really_import = module_name in IMPORT_PROBES
    if really_import:
        import importlib
        try:
            mod = importlib.import_module(module_name)
        except ImportError as e:
            return False, str(e)
        version = getattr(mod, "__version__", None) or _module_version(module_name)
        return True, f"{module_name} {version}"
    import importlib.util
    try:
        spec = importlib.util.find_spec(module_name)
    except (ImportError, ValueError) as e:
        return False, str(e)
    if spec is None:
        return False, f"No module named '{module_name}'"
    return True, f"{module_name} {_module_version(module_name)}"


def _module_version(module_name: str) -> str:
    """A module's version without importing it: the distribution's
    metadata (the top-level package's name, dashes and underscores alike),
    else ``__version__`` of a module that is already imported, else
    "available"."""
    from importlib import metadata
    top = module_name.split(".", 1)[0]
    for dist in (top, top.replace("_", "-")):
        try:
            return metadata.version(dist)
        except metadata.PackageNotFoundError:
            continue
        except Exception:                                 # noqa: BLE001
            break
    mod = sys.modules.get(module_name)
    version = getattr(mod, "__version__", None) if mod is not None else None
    return str(version) if version else "available"


def check_prerequisites(prereqs) -> List[PrerequisiteResult]:
    """Run every probe in *prereqs* sequentially.  Caller can offload
    to a worker thread; each probe is bounded by :data:`PROBE_TIMEOUT`."""
    return [check_prerequisite(p) for p in prereqs]


def _native_location() -> str:
    """Where a ``where="native"`` prerequisite is probed: ``"wsl"`` on
    Windows, ``"host"`` on macOS and Linux - the same split the plugins'
    executors make (bof/executor.py's ``create_executor``)."""
    return "wsl" if sys.platform == "win32" else "host"


def probes_wsl(prereq: Prerequisite) -> bool:
    """True when *prereq* is answered by WSL on this machine - a ``"wsl"``
    prerequisite anywhere, or a ``"native"`` one on Windows.  What the
    "which Linux was that" log line and the our-own-Linux hint key on."""
    return (prereq.where == "wsl"
            or (prereq.where == "native" and _native_location() == "wsl"))


# The host gpg finder and Mac tool folders live in a stdlib-only leaf module
# the Multi-boot container can stage (PAD-2033); re-exported from here.
from .host_gpg import (MAC_TOOL_DIRS, _host_path, _windows_saved_path,  # noqa: F401
                       find_host_gpg)


# ---------------------------------------------------------------------------
# Host-side probe — uses the OS's default shell.
# ---------------------------------------------------------------------------

# Shell features that make a probe more than a plain "is this binary present?"
# check.  When any appear we must actually run the command — PATH presence of
# the leading token can't stand in for the whole pipeline's exit code.
_SHELL_METACHARS = set("|&;<>()$`\n*?[]{}")


def _probe_presence_exe(cmd: str) -> Optional[str]:
    """The executable *cmd* is a presence probe FOR (``ffmpeg -version``,
    ``gpg --version``, ``command -v ffmpeg``), else None for compound shell
    commands where we can't substitute a PATH lookup for running it.

    ``command -v X`` is named here because it is what an in-guest probe is
    spelled as now (PAD-114: ``which`` is a package, and one Debian has been
    shedding).  Without this, the leading word would be "command" - a shell
    builtin, never on PATH - so the fast path would miss and the probe would
    be run through a shell that on Windows is cmd.exe, where it means nothing.
    """
    if not cmd or any(c in _SHELL_METACHARS for c in cmd):
        return None
    parts = cmd.split()
    if len(parts) == 3 and parts[0] == "command" and parts[1] in ("-v", "-V"):
        return parts[2]
    return parts[0] if parts else None


def _probe_host(cmd: str) -> Tuple[bool, str]:
    if cmd == "gpg --version":
        gpg = find_host_gpg()
        if gpg:
            return True, f"gpg found at {gpg}"
        return False, "gpg executable not found"

    # Fast, load-proof path for binary-presence probes: shutil.which is a pure
    # PATH scan (no subprocess), so an installed tool resolves instantly even
    # while a big extract + disk churn hammer the machine.  Actually executing
    # `ffmpeg -version` under that load can blow past PROBE_TIMEOUT or fail to
    # spawn, wrongly flipping a green prereq to red mid-extract — a tester saw
    # ffmpeg flagged missing during a Led Zeppelin extract, then a re-check when
    # idle said OK.  Only fall through to running the command when the tool
    # ISN'T on PATH (a genuine "not installed") or the probe is compound.
    exe = _probe_presence_exe(cmd)
    path = _host_path()
    found = shutil.which(exe, path=path) if (exe and path) else (
        shutil.which(exe) if exe else None)
    if found:
        return True, f"{exe} on PATH"
    env = None
    if path:
        env = dict(os.environ)
        env["PATH"] = path
    try:
        result = subprocess.run(
            cmd,
            shell=True,
            capture_output=True,
            text=True,
            timeout=PROBE_TIMEOUT,
            creationflags=_CREATE_FLAGS,
            env=env,
        )
    except subprocess.TimeoutExpired:
        return False, f"timed out after {PROBE_TIMEOUT}s"
    except OSError as e:
        return False, str(e)

    if result.returncode == 0:
        # Show the first non-empty line of output as a message hint
        out = (result.stdout or "").strip().splitlines()
        return True, out[0] if out else "available"
    err = (result.stderr or result.stdout or "").strip().splitlines()
    return False, (err[0] if err else f"exit code {result.returncode}")


# ---------------------------------------------------------------------------
# WSL probe — Windows only.  On macOS/Linux returns a friendly skip
# (Docker / native execution is used by those platforms instead).
# ---------------------------------------------------------------------------

def _probe_wsl(cmd: str) -> Tuple[bool, str, str]:
    """Run *cmd* inside WSL.  Returns ``(ok, message, hint_override)``;
    the override is ``""`` whenever the prerequisite's static install
    hint still applies.

    A failing probe hides very different machine states behind the same
    red X, and the static hint (``wsl --install`` + reboot) is only right
    for one of them.  A user who HAD restarted Windows — leaving WSL
    enabled but distro-less, because the distro install is the step that
    runs after the restart — was told to install-and-reboot again, an
    endless loop (PAD-17; the pre-restart half of it was PAD-16).  When
    no registered distro can explain the failure, we diagnose which step
    is actually missing and say that instead.

    The same is true one state further along: a distro that ANSWERS but
    can't hand out a loop device is a working WSL install, and leading
    with ``wsl --install`` there sent a user off to reinstall WSL while
    the prerequisite installer told him it was already there — neither
    half of the app naming the thing that was actually wrong (PAD-73).
    See :func:`_diagnose_wsl_loop_failure`.

    And one state before any of those: a wsl.exe that answers NOTHING.  A
    timeout is not a "no", but it used to be read as one all the way down -
    the registration list timed out, ``wsl --status`` timed out, and a user
    whose WSL had wedged after a hang was told it was not installed while
    Task Manager showed it running (PAD-490).  See :func:`_diagnose_wsl_silent`.
    """
    global _wsl_boot_wait_failed, _wsl_silent
    if sys.platform != "win32":
        return True, "n/a (non-Windows)", ""

    if shutil.which("wsl") is None:
        msg, hint = _diagnose_wsl_unusable()
        return False, msg, hint

    remembered = _remembered_pass(cmd)
    if remembered is not None:
        return True, remembered, ""

    try:
        result = _run_in_wsl(cmd, PROBE_TIMEOUT)
    except subprocess.TimeoutExpired:
        # A cold utility VM — above all a distro's FIRST boot, seconds after
        # `wsl --install` — takes longer than PROBE_TIMEOUT to answer, and
        # the timed-out attempt is itself what kicks the boot off.  Reporting
        # "missing" here handed a tester a you-don't-have-WSL banner on the
        # Re-check right after installing WSL; restarting the app minutes
        # later (VM up by then) said OK.  Distinguish cold from absent via
        # the registration list, then wait the boot out.
        if _wsl_silent is not None:
            return False, _wsl_silent[0], _wsl_silent[1]
        if _wsl_boot_wait_failed:
            return False, f"timed out after {PROBE_TIMEOUT}s", ""
        registered = _wsl_distro_registered()
        if registered is None:
            # Not even the list answered, and it needs no VM: this is not a
            # booting distro to wait for, it is wsl.exe itself stuck.
            _wsl_silent = _diagnose_wsl_silent()
            return False, _wsl_silent[0], _wsl_silent[1]
        if not registered:
            msg, hint = _diagnose_wsl_unusable()
            return False, msg, hint
        try:
            result = _run_in_wsl(cmd, WSL_BOOT_TIMEOUT)
        except subprocess.TimeoutExpired:
            _wsl_boot_wait_failed = True
            if runtime.wsl_distro():
                # the app's own Linux, installed and set up long ago, not
                # starting in 90 s is a stuck WSL, not a fresh install
                # (PAD-1966)
                return (False,) + _diagnose_wsl_stuck(
                    f"Timed out after {WSL_BOOT_TIMEOUT}s")
            return False, (
                f"WSL is installed but didn't answer within "
                f"{WSL_BOOT_TIMEOUT}s. If it was just installed, reboot "
                f"Windows to finish setup, then hit Re-check."), ""

    if result.returncode == 0:
        _wsl_boot_wait_failed = False
        _wsl_silent = None
        out = (result.stdout or "").strip().splitlines()
        said = out[0] if out else "available"
        _remember_pass(cmd, said)
        return True, said, ""

    # Non-zero exit with a registered distro: the distro answered and the
    # tool inside it is missing/broken — the static hint (an apt install)
    # is the right advice.  Without one, the "error" is just wsl.exe
    # saying there is nothing to run the command in.
    registered = _wsl_distro_registered()
    if registered is None:
        _wsl_silent = _diagnose_wsl_silent()
        return False, _wsl_silent[0], _wsl_silent[1]
    if not registered:
        msg, hint = _diagnose_wsl_unusable()
        return False, msg, hint
    full_err = (result.stderr or "") + (result.stdout or "")
    lines = (result.stderr or result.stdout or "").strip().splitlines()
    err = lines[0] if lines else f"exit {result.returncode}"
    if wsl_rescue.is_stuck(full_err):
        # Windows said the VM never answered the start: nothing about the
        # distro or the tool can be read from that (PAD-1966)
        msg, hint = _diagnose_wsl_stuck(full_err)
        return False, msg, hint
    # ...but "the distro answered" is an ASSUMPTION, and it is wrong for a
    # whole class of machine: a distro that is registered and does not start.
    # wsl.exe fails the same way for every command in that state, so every
    # diagnosis below reads the symptom of the package/loop-device it asked
    # about and describes a fault the machine does not have (PAD-113 was told
    # its distro "answered, but could not hand out a loop device" while
    # nothing at all ran in it).  Ask the one question that separates them.
    if _wsl_distro_runs_commands() is False:
        # A distro that does not start because WINDOWS will not start any:
        # firmware, or the Virtual Machine Platform feature (PAD-1564 was
        # sent to reinstall Ubuntu over the latter).
        if _virtualization_disabled():
            msg, hint = _diagnose_virtualization_off()
        elif _hypervisor_off():
            # wsl.exe's own error for this one blames the feature or the BIOS
            msg, hint = _diagnose_hypervisor_off()
        elif vm_platform_error(err) or _vm_platform_off():
            msg, hint = _diagnose_vm_platform_off()
        elif wsl_rescue.is_stuck(full_err):
            # WSL itself did not start the distro in time: a restart, not a
            # repair (PAD-1966)
            msg, hint = _diagnose_wsl_stuck(full_err)
        else:
            msg, hint = _diagnose_wsl_dead_distro(err)
        return False, msg, hint
    # ...and the loop-device probe, whose failure is a property of the
    # DISTRO (WSL 1 owns no loop devices), not of a package apt can fix.
    if "losetup" in cmd:
        msg, hint = _diagnose_wsl_loop_failure(err)
        return False, msg, hint
    return False, err, ""


# -- passes remembered while WSL sleeps (PAD-1457) --------------------------
#
# Every probe above runs inside the distro, and wsl.exe boots it to do so: the
# strip, checked at app start and on every manufacturer switch, kept WSL from
# ever stopping while the app was open.  A tool that was there is still there
# (the distro only changes when someone changes it), so a PASS is remembered
# against the distro's registry GUID - new on every re-install - and answers
# while that distro is not running.  A failure is never remembered: the red
# one is always checked for real, and so is anything once a month.

PASS_TTL = 30 * 24 * 3600


def _probe_distro_guid():
    from . import wsl_up
    reg = wsl_up.registered_distros()
    if not reg:
        return None, None
    name = runtime.wsl_distro() or wsl_up.default_distro()
    if not name:
        return None, None
    return name, reg.get(name.casefold())


def _pass_file():
    from . import config
    return os.path.join(config._settings_root(), "wsl_probe_passes.json")


def _load_passes():
    try:
        with open(_pass_file(), encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _remembered_pass(cmd):
    """The remembered pass for *cmd* while its distro is not running (so the
    probe would boot it), else None (probe for real).  The distro, not the
    VM: the VM lingers for a minute after its last distro stops."""
    try:
        from . import wsl_up
        names = wsl_up.running_distros()
        if names is None:
            return None                 # WSL could not say: probe
        name, guid = _probe_distro_guid()
        if not guid or name.casefold() in names:
            return None
        rec = (_load_passes().get(guid) or {}).get(cmd)
        if not rec or time.time() - float(rec.get("t", 0)) > PASS_TTL:
            return None
        return str(rec.get("said") or "available")
    except Exception:                                   # noqa: BLE001
        return None


def _remember_pass(cmd, said):
    try:
        name, guid = _probe_distro_guid()
        if not guid:
            return
        data = _load_passes()
        data = {guid: data.get(guid) or {}}       # only the live install's
        data[guid][cmd] = {"said": said, "t": time.time()}
        path = _pass_file()
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f)
        os.replace(tmp, path)
    except Exception:                                   # noqa: BLE001
        pass


def _run_in_wsl(cmd: str, timeout: float) -> subprocess.CompletedProcess:
    # IN THE DISTRO THE APP ACTUALLY USES, which is the whole point of this
    # line.  Every probe here used to go to the machine's DEFAULT distro while
    # the pipelines and the rigs ran in ours - so a user with the runtime
    # installed and a thin default distro (or none at all) was shown a column
    # of red beside an app that worked perfectly, and told to apt-get install
    # tools he already had.  A strip that reports on a Linux nothing runs in
    # is worse than no strip: it sends people to fix a machine that is fine.
    #
    # WSL_UTF8=1: wsl.exe's own diagnostics ("no installed distributions",
    # the 0x80370102 virtualization error, ...) default to UTF-16LE, which
    # text=True renders as NUL-riddled mojibake in the tooltip and log.
    return subprocess.run(
        runtime.wsl_head(root=True) + ["--", "bash", "-c", cmd],
        capture_output=True,
        # ...and read back AS UTF-8: text=True alone decodes with the
        # Windows code page, which turned PAD-1564's French "n'est pas
        # activée" into "nâ€™est pas activÃ©e" in the log.
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        env=dict(os.environ, WSL_UTF8="1"),
        creationflags=_CREATE_FLAGS,
    )


def _wsl_distro_registered() -> Optional[bool]:
    """True when WSL has at least one registered distro; None when wsl.exe
    did not answer at all.

    ``wsl -l -q`` is answered by wslservice straight from the registry —
    fast, and no VM boot — and exits non-zero both when the WSL feature is
    absent and when no distro is installed yet.  Output is ignored on
    purpose: wsl.exe prints UTF-16LE (``text=True`` would mangle it) and
    only the exit code matters here.

    A timeout is None, never False: a list that needs no VM and still does
    not come back in PROBE_TIMEOUT is WSL stuck, and reading it as "no
    distro" is what told PAD-490 his WSL was not installed."""
    try:
        return subprocess.run(
            ["wsl", "-l", "-q"],
            capture_output=True,
            timeout=PROBE_TIMEOUT,
            creationflags=_CREATE_FLAGS,
        ).returncode == 0
    except subprocess.TimeoutExpired:
        return None
    except OSError:
        return False


def _wsl_default_distro(want: Optional[str] = None) -> Tuple[str, Optional[int]]:
    """``(name, version)`` of the distro every probe runs in, or ``("", None)``
    when it can't be read.

    *want* names a distro to look up instead of the default — which is what
    the app passes once its own runtime is installed, because the probes go
    there and a log line naming the DEFAULT would be describing a Linux
    nothing ran in.

    ``wsl -l -v`` marks the default with ``*`` and puts the version last::

          NAME      STATE      VERSION
        * Ubuntu    Running    2

    Nothing here reads the header: it is localized, and on a non-English
    Windows the column titles are translated.  The ``*`` line is split
    from the RIGHT instead (state, then version), so a distro name with
    spaces in it — ``wsl --import`` allows them — survives intact.

    Decoding is deliberately belt-and-braces: ``WSL_UTF8=1`` asks wsl.exe
    for UTF-8, but builds older than 0.64 ignore it and emit UTF-16LE,
    which decodes to NUL-interleaved ASCII.  Stripping NULs reads both
    (the same trick install_prerequisites.ps1 uses on `wsl --help`).
    """
    try:
        result = subprocess.run(
            ["wsl", "-l", "-v"],
            capture_output=True,
            timeout=PROBE_TIMEOUT,
            env=dict(os.environ, WSL_UTF8="1"),
            creationflags=_CREATE_FLAGS,
        )
    except (subprocess.TimeoutExpired, OSError):
        return "", None
    if result.returncode != 0:
        return "", None
    out = result.stdout or ""
    if isinstance(out, bytes):
        out = out.decode("utf-8", "replace")
    for line in out.replace("\x00", "").splitlines():
        line = line.strip()
        # The default is the starred row; a named one is any row, starred or
        # not, so the marker is stripped before the name is compared.
        if want is None and not line.startswith("*"):
            continue
        parts = line.lstrip("*").strip().rsplit(None, 2)
        if len(parts) != 3 or not parts[2].isdigit():
            continue
        name = parts[0].strip()
        if want is not None and name != want:
            continue
        return name, int(parts[2])
    return "", None


#: Where to send someone who needs a distro that works.  An LTS, and the one
#: the emulator rig is developed against, so it is a recommendation with
#: evidence behind it rather than "try something newer".  Lives here rather
#: than in the Emulate tab (which re-exports it) because the WSL diagnoses on
#: this page hand out the same name, and two spellings of "the distro we know
#: about" is how the app ends up naming different Ubuntus in one session.
KNOWN_GOOD_DISTRO = "Ubuntu-24.04"

#: The oldest Ubuntu this is known to work on, as (major, minor).
#:
#: A FLOOR, NOT A REQUIREMENT, and the difference is the whole design.  PAD
#: runs on whatever apt distro WSL calls the default: 22.04 and 24.04 both
#: work (PAD-114 fixed the four places that had one of them baked in), and
#: whatever comes next has to work on the day it ships rather than on the day
#: this app is next updated.  So nothing here fails a check on a version
#: number - a machine that can do the work is a machine that passes, which is
#: what the probes already ask.  What this floor buys is a NAMED suspicion:
#: below it the release is older than anything the app has been run against,
#: and saying so beats a user chasing a fault that is really their distro's
#: age.  Ubuntu only: Debian, Arch and the rest number their releases their
#: own way, and judging them by this would be a guess dressed as a fact.
OLDEST_TESTED_RELEASE = (22, 4)

#: wsl_release()'s cache: [(id, version, pretty), read].
_WSL_RELEASE: list = [("", "", ""), False]


def wsl_release() -> Tuple[str, str, str]:
    """``(id, version, pretty)`` of the default distro, from its own
    /etc/os-release: ``("ubuntu", "24.04", "Ubuntu 24.04.4 LTS")``.

    ``("", "", "")`` when it cannot be read, which is deliberately the same
    answer for "no WSL", "distro will not start" and "not an os-release
    distro" - every caller here treats it as "say nothing", never as "old".

    NEVER FIRST.  This is a diagnostic, and the first wsl.exe after a Windows
    reboot boots the whole VM; it is asked once, after a prerequisite run has
    already been through that door, so it never adds a cold boot of its own.
    """
    if _WSL_RELEASE[1]:
        return _WSL_RELEASE[0]
    _WSL_RELEASE[1] = True
    if sys.platform != "win32" or shutil.which("wsl") is None:
        return _WSL_RELEASE[0]
    try:
        result = _run_in_wsl("cat /etc/os-release", PROBE_TIMEOUT)
    except (subprocess.TimeoutExpired, OSError):
        return _WSL_RELEASE[0]
    if result.returncode != 0:
        return _WSL_RELEASE[0]
    fields = {}
    for line in (result.stdout or "").replace("\x00", "").splitlines():
        key, sep, val = line.strip().partition("=")
        if sep:
            fields[key] = val.strip().strip('"')
    _WSL_RELEASE[0] = (fields.get("ID", ""), fields.get("VERSION_ID", ""),
                       fields.get("PRETTY_NAME", ""))
    return _WSL_RELEASE[0]


def _release_tuple(version: str) -> Optional[Tuple[int, int]]:
    """``"24.04"`` -> ``(24, 4)``; None for anything that is not two numbers,
    because a rolling release ("", "n/a", a date) is not a version to compare
    and must not be read as a small one."""
    parts = version.split(".")
    if len(parts) != 2 or not all(p.isdigit() for p in parts):
        return None
    return int(parts[0]), int(parts[1])


def wsl_release_lines() -> List[str]:
    """What a prerequisite run says about the distro it just probed: one line
    naming it, and a second only when it is below :data:`OLDEST_TESTED_RELEASE`.

    THE FIRST LINE IS THE POINT.  Every WSL fault this project has triaged -
    PAD-73, PAD-112, PAD-113, PAD-114 - was reported with a log that said
    which STEP failed and never which Linux it failed on, so the first reply
    was always a request for `wsl -l -v`.  It is one line, it costs a command
    on a VM that is already up, and it turns that round trip into a fact the
    log already carries.

    Nothing when the probes just found wsl.exe silent: two more questions it
    will not answer cost 16 s and say nothing (PAD-490).
    """
    if _wsl_silent is not None:
        return []
    ours = runtime.wsl_distro()
    name, wsl_ver = _wsl_default_distro(want=ours)
    distro_id, version, pretty = wsl_release()
    if not name and not pretty:
        return []
    said = pretty or version or "release unknown"
    where = "%s (%s%s)" % (name or ours or "the default distro", said,
                           ", WSL %d" % wsl_ver if wsl_ver else "")
    lines = ["WSL: " + where]
    rel = _release_tuple(version)
    # THE AGE WARNING IS ABOUT THE USER'S DISTRO, never about ours.  Our own
    # runtime is pinned to a release we build and test against, so telling
    # someone to install a newer Ubuntu alongside it would be advice about a
    # machine detail he does not control and we already decided.
    if not ours and distro_id == "ubuntu" and rel and rel < OLDEST_TESTED_RELEASE:
        lines.append(
            "That release is older than the %d.%02d PAD is tested against. "
            "It is not refused and it may well be fine - but if something "
            "fails here in a way that makes no sense, this is the first "
            "thing to rule out. A newer distro can sit alongside it: "
            "'wsl --install -d %s' then 'wsl --set-default %s'."
            % (OLDEST_TESTED_RELEASE[0], OLDEST_TESTED_RELEASE[1],
               KNOWN_GOOD_DISTRO, KNOWN_GOOD_DISTRO))
    return lines


#: The cheapest thing a Linux can be asked to do.  Run through the same
#: ``wsl -u root -- bash -c`` door as every probe and every pipeline command,
#: because the question is not "is the VM up" but "can WHAT WE DO run here".
WSL_CANARY = "exit 0"


def _wsl_distro_runs_commands() -> Optional[bool]:
    """Can the default distro run anything at all?  ``None`` = don't know.

    A distro that is registered but does not start fails EVERY command with
    the same wsl.exe error, so the failure of any one probe says nothing
    about the package it asked for.  This asks the question that does
    separate them, and it is only ever asked once a probe has already
    failed — a healthy machine never pays for it.

    A timeout or an OSError answers ``None``, never ``False``: a slow VM is
    not a broken one, and "your distro does not start" is far too big an
    accusation to make on a call that merely ran out of patience (the cold-VM
    boot wait above is where slowness is handled).
    """
    try:
        return _run_in_wsl(WSL_CANARY, PROBE_TIMEOUT).returncode == 0
    except (subprocess.TimeoutExpired, OSError):
        return None


def _diagnose_wsl_stuck(err: str) -> Tuple[str, str]:
    """(message, hint) for a Linux that WSL did not start in time: Windows'
    HCS_E_CONNECTION_TIMEOUT, or no answer at all (PAD-1966).  The distro is
    fine; WSL needs a restart, which Install Missing does."""
    name = runtime.wsl_distro() or _wsl_default_distro()[0] or "WSL's Linux"
    if wsl_rescue.no_room(err):
        return (f"{name} did not start ({wsl_rescue.short_reason(err)}).",
                wsl_rescue.stuck_text(None, err))
    return (f"WSL is stuck: {name} did not start "
            f"({wsl_rescue.stuck_reason(err)}).",
            f"{wsl_rescue.INSTALL_MISSING} to restart WSL. {name} does not "
            f"need reinstalling.")


def _diagnose_wsl_dead_distro(err: str) -> Tuple[str, str]:
    """(message, hint) for a REGISTERED distro that runs nothing at all.

    The state PAD-113 arrived in: Ubuntu-22.04 upgraded in place to the next
    LTS, after which it stopped starting.  Everything the app knew still said
    the distro was there — ``wsl -l -q`` lists it, ``wsl -l -v`` reports
    VERSION 2 — so the probe failure was read as the fault of whatever that
    probe had asked for, and the app told him a loop device could not be
    handed out by a distro that "answered".  It had not answered; nothing had.

    Neither an apt package, nor a WSL 1 conversion, nor another
    ``wsl --install`` can touch this, so the hint carries the two things that
    can: restart the WSL service, and (when the distro's own filesystem is
    what broke) a second distro ALONGSIDE the broken one — never a repair of
    it, and never a delete, because the user's files are still in there.
    """
    name, _version = _wsl_default_distro()
    named = name or "the default distro"
    return (f"WSL is installed and {named} is registered, but nothing can "
            f"run inside it — even '{WSL_CANARY}' failed ({err}). This is "
            f"not a missing package and not a missing install: the distro "
            f"itself is not starting.",
            f"Run 'wsl --shutdown' in PowerShell, wait ten seconds, then "
            f"'wsl -d {name or '<name>'} -- echo ok'. If that still fails, "
            f"'wsl --update' (a distro upgraded in place often needs a newer "
            f"WSL). If it fails after that, the distro's own filesystem is "
            f"the problem — install a second one alongside it and make that "
            f"the default, which is the distro PAD uses. Any current Ubuntu "
            f"works; this is the one PAD is tested on:\n"
            f"wsl --install -d {KNOWN_GOOD_DISTRO}\n"
            f"wsl --set-default {KNOWN_GOOD_DISTRO}\n"
            f"The broken one is left where it is; 'wsl --export "
            f"{name or '<name>'} backup.tar' gets its files out.")


def _diagnose_wsl_loop_failure(err: str) -> Tuple[str, str]:
    """(message, hint) for a LOOP-DEVICE probe that failed inside a
    registered, answering distro.

    Every state here has WSL installed, so every one of them is a state
    where "install WSL2 + Ubuntu" is the wrong instruction — and it was
    the first line of the static hint.  A user hit exactly that: the app
    told him WSL2 was missing, the prerequisite installer told him it was
    already installed, and neither said the word that mattered (PAD-73).

    A WSL 1 distro owns no loop devices at all, so no install and no apt
    package can help — only ``wsl --set-version <name> 2``, which we can
    now name with the user's REAL distro name instead of a placeholder.
    A WSL 2 distro that still can't get a loop device is something else
    (usually a VM that wants a restart), so say the error out loud and
    keep the user away from a reinstall either way.  When the version
    can't be read, fall back to the static hint — it carries both routes.

    "Answering" is CHECKED before this is called (:func:`_probe_wsl` asks
    :func:`_wsl_distro_runs_commands` first), so the WSL 2 branch's claim
    that the distro answered is a fact rather than an assumption.  It used
    to be an assumption, and on a distro that had stopped starting it was
    the sentence that sent PAD-113 hunting a loop-device fault.
    """
    name, version = _wsl_default_distro()
    if version == 1:
        return (f"WSL is installed, but its default distro "
                f"({name or 'the default distro'}) is WSL 1, which has no "
                f"loop devices — so the card image cannot be mounted. "
                f"Installing WSL again will not change that: the distro "
                f"has to be converted.",
                f"Convert the distro to WSL 2 in PowerShell, then click "
                f"'Re-check' above the tabs:\n"
                f"wsl --set-version {name or '<name>'} 2\n"
                f"(it runs for a few minutes; close anything using WSL "
                f"first). 'Install Missing' now offers to do this for you.")
    if version == 2:
        return (f"WSL 2 is installed and {name or 'the default distro'} "
                f"answered, but it could not hand out a loop device: {err}",
                "WSL2 itself is installed — do not install it again. Run "
                "'wsl --shutdown' in PowerShell, wait ten seconds, then "
                "click 'Re-check' above the tabs. If it still fails, send "
                "the log: this is not a missing install.")
    return err, ""


# ---------------------------------------------------------------------------
# "Why can't WSL run anything?" diagnosis — feeds the state-specific
# install hints (PAD-17).
# ---------------------------------------------------------------------------

# The prerequisite installer records which boot session ran `wsl --install`
# here, keyed on LastBootUpTime (see installer/install_prerequisites.ps1,
# PAD-16).  While the first line still equals the CURRENT boot session's
# id, the Windows restart that finishes WSL2 setup hasn't happened yet.
_RESTART_MARKER = os.path.join(
    os.environ.get("ProgramData", r"C:\ProgramData"),
    "Pinball Asset Decryptor", "wsl_restart_pending.txt")

# LastBootUpTime can't change while this process lives (a reboot takes the
# app down with it), so one PowerShell spawn per session is enough.
_boot_session_id_cache: Optional[str] = None


def _current_boot_session_id() -> str:
    """This boot session's id, computed exactly like the installer writes
    it (WMI LastBootUpTime as FILETIME) so the strings compare equal.
    Empty string when it can't be determined."""
    global _boot_session_id_cache
    if _boot_session_id_cache is None:
        try:
            result = subprocess.run(
                ["powershell", "-NoProfile", "-NonInteractive", "-Command",
                 "(Get-CimInstance Win32_OperatingSystem)"
                 ".LastBootUpTime.ToFileTime()"],
                capture_output=True,
                text=True,
                timeout=PROBE_TIMEOUT,
                creationflags=_CREATE_FLAGS,
            )
            _boot_session_id_cache = ((result.stdout or "").strip()
                                      if result.returncode == 0 else "")
        except (subprocess.TimeoutExpired, OSError):
            _boot_session_id_cache = ""
    return _boot_session_id_cache


def _wsl_restart_pending() -> bool:
    """True when the installer ran `wsl --install` in THIS boot session,
    i.e. the restart that finishes WSL2 setup hasn't happened yet.  (The
    installer clears the marker once WSL2 answers; a marker from a
    PREVIOUS session just means the user restarted and never re-ran it.)"""
    try:
        with open(_RESTART_MARKER, encoding="utf-8-sig") as f:
            marker = f.readline().strip()
    except OSError:
        return False
    if not marker:
        return False
    boot_id = _current_boot_session_id()
    return bool(boot_id) and marker == boot_id


def _wsl_restart_done_for() -> str:
    """What the installer set up before the LAST Windows restart: the marker's
    second line ("features", "features-direct", "hypervisor"), "features" for
    the one-line marker of older releases.  "" when there is no marker, the
    restart is still due, or this boot is not known.  Whoever asks has just
    found the thing still off, so the restart did not help (PAD-2316)."""
    try:
        with open(_RESTART_MARKER, encoding="utf-8-sig") as f:
            marker = f.readline().strip()
            what = f.readline().strip()
    except OSError:
        return ""
    boot_id = _current_boot_session_id()
    if not marker or not boot_id or marker == boot_id:
        return ""
    return what or "features"


def _wsl_status_ok() -> Optional[bool]:
    """True when the WSL framework itself is installed and answering
    (``wsl --status`` exits 0 even with zero distros registered); None when
    it did not answer in time, which says nothing about whether it is
    installed (PAD-490)."""
    try:
        return subprocess.run(
            ["wsl", "--status"],
            capture_output=True,
            timeout=PROBE_TIMEOUT,
            creationflags=_CREATE_FLAGS,
        ).returncode == 0
    except subprocess.TimeoutExpired:
        return None
    except OSError:
        return False


# Firmware can't change while Windows is running (flipping it takes a trip
# through the BIOS/UEFI setup screen and a reboot), so one PowerShell spawn
# per session is enough — _diagnose_wsl_unusable runs once per failing probe
# and a 5-probe manufacturer would otherwise pay ~1 s each.
_virt_facts_cache: Optional[List[str]] = None


def _virt_facts() -> List[str]:
    """["false", "true"] = no hypervisor running, virtualization on in the
    firmware.  [] when Windows would not say."""
    global _virt_facts_cache
    if _virt_facts_cache is None:
        try:
            result = subprocess.run(
                ["powershell", "-NoProfile", "-NonInteractive", "-Command",
                 "(Get-CimInstance Win32_ComputerSystem).HypervisorPresent;"
                 "@(Get-CimInstance Win32_Processor)[0]"
                 ".VirtualizationFirmwareEnabled"],
                capture_output=True,
                text=True,
                timeout=PROBE_TIMEOUT,
                creationflags=_CREATE_FLAGS,
            )
            _virt_facts_cache = ([ln.strip().lower()
                                  for ln in (result.stdout or "").splitlines()
                                  if ln.strip()]
                                 if result.returncode == 0 else [])
        except (subprocess.TimeoutExpired, OSError):
            _virt_facts_cache = []
    return _virt_facts_cache


def _virtualization_disabled() -> bool:
    """True only when this machine EXPLICITLY reports hardware
    virtualization switched off in its BIOS/UEFI firmware.

    Two WMI facts, checked in order: ``HypervisorPresent`` True means a
    hypervisor is already running, so virtualization is fine — Windows
    reports the firmware flag as False in that state, which is why the
    flag alone can't be trusted.  Only with no hypervisor running AND
    ``VirtualizationFirmwareEnabled`` explicitly False is the firmware
    the problem.  Any query failure means "don't know", never "disabled"
    — a wrong "enable it in your BIOS" on a healthy machine would be
    worse than the generic hint."""
    return _virt_facts() == ["false", "false"]


def _hypervisor_off() -> bool:
    """True when virtualization is on in the firmware and the Virtual Machine
    Platform is on, yet Windows runs without its hypervisor (PAD-2316).

    That is a Windows start-up setting, which guides for other virtual machine
    apps, Android emulators and games have people switch off.  Every other
    check then reads as fine, so "restart" and "install" were offered for
    ever.  Anything Windows would not say is "don't know", never "off"."""
    if sys.platform != "win32":
        return False
    return _virt_facts() == ["false", "true"] and not _vm_platform_off()


#: wsl.exe's own words for "Windows' Virtual Machine Platform is off".  The
#: sentence around them is translated (PAD-1564 arrived in French), the
#: error names and the command it recommends are not.
_VM_PLATFORM_MARKS = ("HCS_E_SERVICE_NOT_AVAILABLE",
                      "HCS_E_HYPERV_NOT_INSTALLED",
                      "0x80370102",
                      "--no-distribution",
                      "VirtualMachinePlatform",
                      "Virtual Machine Platform")

#: sc.exe's exit code for a service that does not exist.
_ERROR_SERVICE_DOES_NOT_EXIST = 1060

_vm_platform_off_cache: Optional[bool] = None


def vm_platform_error(text: str) -> bool:
    """True when a wsl.exe error is the Virtual Machine Platform one."""
    low = (text or "").lower()
    return any(m.lower() in low for m in _VM_PLATFORM_MARKS)


def _vm_platform_off() -> bool:
    """True only when Windows has no Host Compute Service at all, or says
    outright that the feature is off.

    WSL 2 starts every Linux through ``vmcompute``, the service the Virtual
    Machine Platform feature (or Hyper-V) installs.  With the feature off the
    Store's WSL still installs, ``wsl --status`` still exits 0 and a distro
    still registers, so every check that asked wsl.exe read the machine as
    "WSL2 set up": PAD-1564 was told his Ubuntu itself was broken, and
    Install Missing downloaded a 414 MB runtime that could not import.  The
    service's absence is the one fact that does not depend on wsl.exe or on
    the Windows language (sc.exe exits 1060 for it), and querying it needs
    no administrator.  Anything else - a stopped service, a failed query -
    is "don't know", never "off".

    Hyper-V brings the same service while the feature WSL 2 asks for is still
    off, so with the service there Windows is asked for the feature itself
    (InstallState 2 = off, 3 = not there; readable without administrator).
    """
    global _vm_platform_off_cache
    if sys.platform != "win32":
        return False
    if _vm_platform_off_cache is None:
        try:
            _vm_platform_off_cache = subprocess.run(
                ["sc", "query", "vmcompute"],
                capture_output=True,
                timeout=PROBE_TIMEOUT,
                creationflags=_CREATE_FLAGS,
            ).returncode == _ERROR_SERVICE_DOES_NOT_EXIST
            if not _vm_platform_off_cache:
                _vm_platform_off_cache = (subprocess.run(
                    ["powershell", "-NoProfile", "-NonInteractive",
                     "-Command",
                     "(Get-CimInstance Win32_OptionalFeature -Filter "
                     "\"Name='VirtualMachinePlatform'\").InstallState"],
                    capture_output=True,
                    text=True,
                    timeout=PROBE_TIMEOUT,
                    creationflags=_CREATE_FLAGS,
                ).stdout or "").strip() in ("2", "3")
        except (subprocess.TimeoutExpired, OSError):
            _vm_platform_off_cache = False
    return _vm_platform_off_cache


def vm_platform_reason() -> str:
    """One paragraph for a WSL that cannot start any Linux because the
    firmware or the Virtual Machine Platform says no; "" when neither is
    known to.  For the places that only have a sentence to give (the
    pipelines' own prerequisite gates)."""
    if _virtualization_disabled():
        msg, hint = _diagnose_virtualization_off()
    elif _vm_platform_off():
        msg, hint = _diagnose_vm_platform_off()
    elif _hypervisor_off():
        msg, hint = _diagnose_hypervisor_off()
    else:
        return ""
    return "%s %s" % (msg, hint)


def _diagnose_virtualization_off() -> Tuple[str, str]:
    return ("WSL2 cannot start: hardware virtualization is disabled "
            "in this computer's BIOS/UEFI firmware, so installing "
            "WSL/Ubuntu again will not help.",
            "Reboot into the BIOS/UEFI setup screen and enable "
            "virtualization — the option is named Intel VT-x, AMD-V, "
            "SVM Mode, or Virtualization Technology, usually under "
            "Advanced or CPU settings. Then click 'Install Missing' "
            "above the tabs. If the firmware has no such option, this "
            "machine cannot run WSL2.")


def _diagnose_vm_platform_off() -> Tuple[str, str]:
    """(message, hint) for WSL installed on a Windows whose Virtual Machine
    Platform feature is off (PAD-1564).  No distro, package or runtime can
    help; switching the feature on and restarting does."""
    if _wsl_restart_pending():
        return ("Windows' Virtual Machine Platform feature was switched on, "
                "but Windows has not been restarted since, so WSL 2 cannot "
                "start any Linux yet.",
                "Restart Windows (use Restart; with Fast Startup, Shut down "
                "is not a restart), then click 'Install Missing' above the "
                "tabs to finish.")
    if _wsl_restart_done_for().startswith("features"):
        return ("WSL2 was set up and Windows has restarted, but Windows' "
                "Virtual Machine Platform feature, which WSL2 runs on, is "
                "still switched off.",
                "Finish every update in Settings > Windows Update and restart "
                "Windows, then click 'Install Missing' above the tabs: it "
                "switches the feature on another way and says what is wrong "
                "if Windows will not keep it on.")
    return ("WSL is installed, but Windows' Virtual Machine Platform feature "
            "is switched off, so WSL 2 cannot start any Linux at all. "
            "Nothing is wrong with the distro or with any package.",
            "Click 'Install Missing' above the tabs: it switches the feature "
            "on (Windows asks for administrator permission) and then needs "
            "one Windows restart. By hand it is the same step: "
            "'wsl --install --no-distribution' in an administrator "
            "PowerShell window, then restart.")


def _diagnose_hypervisor_off() -> Tuple[str, str]:
    """(message, hint) for _hypervisor_off (PAD-2316)."""
    if _wsl_restart_pending():
        return ("Windows is set to start its hypervisor, which WSL2 runs on, "
                "but has not been restarted since.",
                "Restart Windows (use Restart; with Fast Startup, Shut down "
                "is not a restart), then click 'Install Missing' above the "
                "tabs to finish.")
    if _wsl_restart_done_for() == "hypervisor":
        return ("WSL2 cannot start: Windows' hypervisor, which WSL2 runs on, "
                "still did not start after it was switched on and Windows "
                "was restarted. Something else on this PC is stopping it.",
                "Update the BIOS and check that virtualization is still on "
                "there, and update or remove other virtual machine apps and "
                "Android emulators. Then restart Windows. 'Install Missing' "
                "above the tabs shows the reason Windows recorded.")
    return ("WSL2 cannot start: Windows' hypervisor, which WSL2 runs on, is "
            "switched off. Virtualization is on in the BIOS, so nothing "
            "needs changing there.",
            "Click 'Install Missing' above the tabs: it switches the "
            "hypervisor on (Windows asks for administrator permission) and "
            "then needs one Windows restart.")


def _diagnose_wsl_unusable() -> Tuple[str, str]:
    """(message, install_hint) when WSL can't run our probe at all — no
    registered distro, or no WSL.  Four machine states hide behind that
    one symptom and each has a different next step; naming the wrong one
    (the static install-and-reboot hint) looped a user through pointless
    restarts (PAD-17).

    The firmware check comes first: with virtualization disabled in the
    BIOS/UEFI, no install, restart, or Install Missing click can ever
    succeed — wsl.exe does say so, but its plain-color error scrolled
    past a user unnoticed through three whole support round-trips while
    every other state's hint kept him retrying the install (PAD-21)."""
    if _virtualization_disabled():
        return _diagnose_virtualization_off()
    if _wsl_restart_pending():
        return ("WSL2 was installed, but Windows has not been restarted "
                "since — the restart is what finishes WSL2 setup.",
                "Restart Windows (use Restart; with Fast Startup, Shut "
                "down is not a restart), then click 'Install Missing' "
                "above the tabs to finish.")
    status = _wsl_status_ok()
    if status is None:
        return _diagnose_wsl_silent()
    # wsl --status answers 0 with the feature WSL 2 runs on switched off
    # (PAD-1564), so "WSL is enabled" needs the service that feature brings.
    if status and _vm_platform_off():
        return _diagnose_vm_platform_off()
    if status and _hypervisor_off():
        return _diagnose_hypervisor_off()
    if not status and _wsl_restart_done_for() and _vm_platform_off():
        return _diagnose_vm_platform_off()
    # PAD-1103: where this build carries the app's own Linux, Install Missing
    # installs THAT (core.prereq_launch.pick_route), not an Ubuntu of one
    # exact release with the tools apt-installed into it - so the hint says
    # what the button does now.  available() reads a constant: no wsl.exe.
    if runtime.available() and sys.platform == "win32":
        if status:
            return ("WSL is enabled, but no Linux distro is installed yet — "
                    "normal right after the post-install restart; one step "
                    "remains.",
                    "Click 'Install Missing' above the tabs — it installs "
                    "the app's own Linux, with every tool already in it (no "
                    "Ubuntu needed). No restart is needed this time.")
        return ("WSL is not installed on this machine.",
                "Click 'Install Missing' above the tabs — it sets up WSL2 "
                "and asks for one Windows restart. After the restart, click "
                "it again to install the app's own Linux.")
    if status:
        return ("WSL is enabled, but no Linux distro is installed yet — "
                "normal right after the post-install restart; one step "
                "remains.",
                "Click 'Install Missing' above the tabs — it installs "
                "Ubuntu and the Linux-side tools. No restart is needed "
                "this time.")
    return ("WSL is not installed on this machine.",
            "Click 'Install Missing' above the tabs — it installs WSL2 + "
            "Ubuntu and asks for one Windows restart.")


def _diagnose_wsl_silent() -> Tuple[str, str]:
    """(message, hint) when wsl.exe itself did not answer in PROBE_TIMEOUT.

    PAD-490: after a hang, every wsl.exe call on a user's PC timed out - the
    probe, ``wsl -l -q``, ``wsl --status`` - and each timeout was read as
    "no", so the check walked all the way down to "WSL is not installed on
    this machine" while Task Manager showed WSL running.  Silence is not an
    answer.  The registry is: it lists every registered distro and reading
    it never waits on WSL, so when it names one the message can say WSL IS
    installed.  When it names none the honest answer is "could not tell",
    and the hint still puts un-sticking WSL ahead of an install that would
    not help.

    ENDING THE WAITING wsl.exe IS NOT THE CURE.  His Task Manager held a
    dozen wsl.exe, each a call waiting on WSL; ending them all made the
    error vanish - and it came back minutes later, because WSL itself was
    still stuck underneath.  So the message counts them (tasklist never
    touches WSL), but the fix restarts WSL itself.

    AND IT SAYS HOW FULL THE DRIVE UNDER WSL IS.  A distro's ext4.vhdx grows
    on a Windows drive as Linux writes, while df inside Linux reports the
    virtual disk's room (up to 1 TB), so nothing in Linux sees that drive
    filling - and WSL freezes when it does.  The registry names each disk's
    folder, so the free space is one disk_usage away, still without WSL."""
    from . import wsl_disk
    distros = wsl_disk.registered_distros() or []
    names = [name for name, _path in distros]
    waiting = _wsl_exe_count()
    stuck = (f", and {waiting} wsl.exe "
             f"{'process is' if waiting == 1 else 'processes are'} stuck "
             f"waiting on it" if waiting else "")
    space = _wsl_host_space(distros)
    low = space is not None and space[1] < WSL_HOST_LOW_FREE
    cure = ("Run 'wsl --shutdown' in PowerShell (if that hangs too, restart "
            "Windows: use Restart, not Shut down), then click 'Re-check' "
            "above the tabs. Ending the stuck wsl.exe in Task Manager only "
            "clears them for a while; WSL itself stays stuck until it "
            "restarts.")
    if low:
        drive, free = space
        why = (f" {drive} has only {free / 1024 ** 3:.1f} GB free, and WSL's "
               f"disk grows on it: WSL freezes when that drive fills up, so "
               f"that is the likely cause, not a missing install.")
        cure = (f"Free some space on {drive} first: WSL's disk cannot grow "
                f"without it. Then: " + cure + " Once WSL answers again, "
                f"Settings > Manage disk space > Move to another drive puts "
                f"its disks on a roomier drive.")
    else:
        why = (" That is WSL stuck, which usually follows a hang or a crash, "
               "not a missing install.")
        if space is not None:
            why += (f" WSL's disk is on {space[0]}, which has "
                    f"{space[1] / 1024 ** 3:.1f} GB free.")
    if names:
        listed = ", ".join(names)
        return (f"WSL is installed ({listed} "
                f"{'is' if len(names) == 1 else 'are'} registered), but it "
                f"is not answering: wsl.exe gave no reply within "
                f"{PROBE_TIMEOUT}s{stuck}." + why,
                "WSL is installed, so do not install it again. " + cure)
    return (f"WSL did not answer: wsl.exe gave no reply within "
            f"{PROBE_TIMEOUT}s{stuck}, so this check could not tell whether "
            f"WSL is installed. A stuck WSL does that (often after a hang or "
            f"a crash), and so can a PC too busy to start it.",
            cure + " 'Install Missing' is only the fix once the check says "
            "WSL is not installed.")


#: Below this much free space on a drive that holds a WSL disk, a silent WSL
#: is most likely that drive filling up: the .vhdx grows on it as Linux
#: writes (a card copied into the emulator's cache is gigabytes), and WSL
#: freezes when it cannot (PAD-490).
WSL_HOST_LOW_FREE = 5 * 1024 ** 3


def _wsl_host_space(distros) -> Optional[Tuple[str, int]]:
    """``(drive, free_bytes)`` for the fullest Windows drive holding one of
    *distros*' disks (``[(name, base_path)]``); None when none can be read.

    ntpath, not os.path: the registry's paths are Windows paths whatever the
    tests run on.  disk_usage never asks WSL anything."""
    import ntpath
    best = None
    seen = set()
    for _name, path in distros:
        drive = ntpath.splitdrive(path or "")[0].upper()
        if not drive or drive in seen:
            continue
        seen.add(drive)
        free = None
        for where in (path, drive + "\\"):
            try:
                free = shutil.disk_usage(where).free
                break
            except OSError:
                continue
        if free is not None and (best is None or free < best[1]):
            best = (drive, free)
    return best


def _wsl_exe_count() -> int:
    """How many wsl.exe processes are running, read from ``tasklist`` - which
    never asks WSL anything, so it answers while WSL is stuck.  0 when it
    can't be read.  The rows are CSV with the image name first, which no
    Windows language translates."""
    try:
        out = subprocess.run(
            ["tasklist", "/FI", "IMAGENAME eq wsl.exe", "/FO", "CSV", "/NH"],
            capture_output=True,
            text=True,
            timeout=PROBE_TIMEOUT,
            creationflags=_CREATE_FLAGS,
        ).stdout or ""
    except (subprocess.TimeoutExpired, OSError):
        return 0
    return sum(1 for line in out.splitlines()
               if line.strip().lower().startswith('"wsl.exe"'))
