"""Prerequisite-probe robustness (no real binaries, no subprocess).

The host probe must not cry "missing" when the tool is actually installed:
A tester saw ffmpeg flagged missing DURING a big extract (disk + CPU churn),
then a re-check when idle said OK.  Root cause: `ffmpeg -version` was executed
with an 8 s timeout, and under load the spawn/exec blew past it.  Fix: for a
simple presence probe, resolve via shutil.which (a pure PATH scan, no
subprocess) first, and only execute when the tool isn't on PATH.
"""
import os
import shutil
import subprocess
import types

import pytest

from pinball_decryptor.core import host_gpg, prereqs, wsl_disk
from pinball_decryptor.core.prereqs import Prerequisite, check_prerequisite


def test_presence_exe_simple_vs_compound():
    assert prereqs._probe_presence_exe("ffmpeg -version") == "ffmpeg"
    assert prereqs._probe_presence_exe("gpg --version") == "gpg"
    # Compound / shell-feature probes: can't shortcut to a PATH lookup.
    assert prereqs._probe_presence_exe("ffmpeg -version | grep foo") is None
    assert prereqs._probe_presence_exe("a && b") is None
    assert prereqs._probe_presence_exe("") is None


def test_host_probe_uses_which_and_never_execs(monkeypatch):
    """An installed tool resolves via which with NO subprocess — the path that
    stays reliable while an extract is thrashing the machine."""
    monkeypatch.setattr(prereqs.shutil, "which",
                        lambda name, path=None: r"C:\ffmpeg\ffmpeg.exe")

    def _boom(*a, **k):
        raise AssertionError("subprocess.run must not be called when the "
                             "binary is already on PATH")
    monkeypatch.setattr(prereqs.subprocess, "run", _boom)

    ok, msg = prereqs._probe_host("ffmpeg -version")
    assert ok is True
    assert "ffmpeg" in msg


def test_host_probe_timeout_under_load_when_not_on_path(monkeypatch):
    """When the tool genuinely isn't on PATH, a slow/timed-out exec still
    reports missing (no false green)."""
    monkeypatch.setattr(prereqs.shutil, "which", lambda name, path=None: None)

    def _timeout(*a, **k):
        raise subprocess.TimeoutExpired(cmd="ffmpeg -version",
                                        timeout=prereqs.PROBE_TIMEOUT)
    monkeypatch.setattr(prereqs.subprocess, "run", _timeout)

    ok, msg = prereqs._probe_host("ffmpeg -version")
    assert ok is False
    assert "timed out" in msg


def test_check_prerequisite_ffmpeg_present(monkeypatch):
    monkeypatch.setattr(prereqs.shutil, "which",
                        lambda name, path=None: "/usr/bin/ffmpeg")
    p = Prerequisite(name="ffmpeg", where="host", probe="ffmpeg -version",
                     reason="x")
    res = check_prerequisite(p)
    assert res.ok is True
    assert res.name == "ffmpeg"


def test_gpg_probe_prefers_native_install_to_path(monkeypatch, tmp_path):
    from pinball_decryptor.plugins.spooky import gpg

    monkeypatch.setattr(prereqs.sys, "platform", "win32")
    monkeypatch.setenv("ProgramFiles(x86)", str(tmp_path))
    native = tmp_path / "GnuPG" / "bin" / "gpg.exe"
    native.parent.mkdir(parents=True)
    native.touch()
    monkeypatch.setattr(prereqs.shutil, "which",
                        lambda *a, **k: r"C:\Git\usr\bin\gpg.exe")

    assert gpg._find_gpg() == str(native)
    assert prereqs._probe_host("gpg --version") == (True, f"gpg found at {native}")


def test_gpg_probe_uses_saved_windows_path_when_process_path_is_stale(
        monkeypatch, tmp_path):
    monkeypatch.setattr(prereqs.sys, "platform", "win32")
    for folder in ("ProgramFiles(x86)", "ProgramW6432", "ProgramFiles", "LOCALAPPDATA"):
        monkeypatch.setenv(folder, str(tmp_path))
    tools_dir = tmp_path / "custom"
    native = str(tools_dir / "gpg.exe")
    monkeypatch.setenv("PATH", "")
    monkeypatch.setattr(host_gpg, "_windows_saved_path", lambda: str(tools_dir))
    monkeypatch.setattr(prereqs.shutil, "which",
                        lambda name, path=None: native if path == str(tools_dir) else None)

    probe = Prerequisite(name="gpg", where="host", probe="gpg --version",
                         reason="Spooky packages")
    assert check_prerequisite(probe).message == f"gpg found at {native}"
    assert not os.environ["PATH"]

    monkeypatch.setattr(host_gpg, "_windows_saved_path", lambda: "")
    assert not check_prerequisite(probe).ok


# ---------------------------------------------------------------------------
# WSL probe vs a cold / freshly-installed VM (PAD-12).
#
# A distro's very first boot — seconds after `wsl --install` — answers slower
# than PROBE_TIMEOUT, and the timed-out probe is itself what starts the boot.
# The probe used to report "missing", so a tester's Re-check right after
# installing WSL brought the you-don't-have-WSL banner back; restarting the
# app minutes later (VM up by then) said OK.  Now a timeout with a REGISTERED
# distro waits the boot out instead of crying missing.
# ---------------------------------------------------------------------------

def _wsl_env(monkeypatch):
    """Pretend we're on Windows with wsl.exe on PATH, latch reset.

    Firmware virtualization defaults to fine — the real probe would spawn
    powershell, which the scripted subprocess fakes (rightly) reject.
    Virtualization-specific tests override this.  The registry lists no
    distro unless a test says so - never the developer's own."""
    monkeypatch.setattr(prereqs.sys, "platform", "win32")
    monkeypatch.setattr(prereqs.shutil, "which",
                        lambda name, path=None: r"C:\Windows\System32\wsl.exe")
    monkeypatch.setattr(prereqs, "_wsl_boot_wait_failed", False)
    monkeypatch.setattr(prereqs, "_wsl_silent", None)
    monkeypatch.setattr(prereqs, "_virtualization_disabled", lambda: False)
    # ...and the Virtual Machine Platform on (sc.exe, also rejected by the
    # fakes); the PAD-1564 tests switch it off.
    monkeypatch.setattr(prereqs, "_vm_platform_off", lambda: False)
    # ...and the hypervisor running (PAD-2316)
    monkeypatch.setattr(prereqs, "_hypervisor_off", lambda: False)
    monkeypatch.setattr(prereqs, "_wsl_restart_done_for", lambda: "")
    monkeypatch.setattr(wsl_disk, "registered_distros", lambda: [])
    monkeypatch.setattr(prereqs, "_wsl_exe_count", lambda: 0)
    monkeypatch.setattr(prereqs, "_wsl_host_space", lambda distros: None)


def _scripted_run(monkeypatch, *, registered, probe_outcomes, calls):
    """Fake subprocess.run for wsl invocations only.

    ``wsl -l -q`` exits 0 iff *registered*.  Each in-VM probe consumes the
    next entry of *probe_outcomes*: "timeout" raises, an int returns that
    exit code (stdout "ok").  Every call is appended to *calls* as
    (kind, timeout)."""
    outcomes = list(probe_outcomes)

    def _run(cmd, *a, **kw):
        assert cmd[0] in ("wsl", "wsl.exe")
        if "-l" in cmd:
            calls.append(("list", kw.get("timeout")))
            return subprocess.CompletedProcess(
                cmd, 0 if registered else 1)
        calls.append(("probe", kw.get("timeout")))
        outcome = outcomes.pop(0)
        if outcome == "timeout":
            raise subprocess.TimeoutExpired(cmd=cmd,
                                            timeout=kw.get("timeout"))
        return subprocess.CompletedProcess(cmd, outcome,
                                           stdout="ok\n", stderr="")

    monkeypatch.setattr(prereqs.subprocess, "run", _run)


def test_wsl_cold_boot_timeout_retries_and_succeeds(monkeypatch):
    """Timeout + registered distro == a booting VM: wait it out and pass."""
    _wsl_env(monkeypatch)
    calls = []
    _scripted_run(monkeypatch, registered=True,
                  probe_outcomes=["timeout", 0], calls=calls)
    ok, msg, hint = prereqs._probe_wsl("echo ok")
    assert ok is True
    assert calls == [("probe", prereqs.PROBE_TIMEOUT),
                     ("list", prereqs.PROBE_TIMEOUT),
                     ("probe", prereqs.WSL_BOOT_TIMEOUT)]


def test_wsl_timeout_without_distro_still_reports_missing(monkeypatch):
    """No registered distro: the timeout is a genuine missing — no 90 s
    wait burned on a machine that plainly doesn't have WSL set up."""
    _wsl_env(monkeypatch)
    monkeypatch.setattr(prereqs, "_wsl_restart_pending", lambda: False)
    monkeypatch.setattr(prereqs, "_wsl_status_ok", lambda: False)
    calls = []
    _scripted_run(monkeypatch, registered=False,
                  probe_outcomes=["timeout"], calls=calls)
    ok, msg, hint = prereqs._probe_wsl("echo ok")
    assert ok is False
    assert "WSL is not installed" in msg
    assert "Install Missing" in hint
    assert ("probe", prereqs.WSL_BOOT_TIMEOUT) not in calls


def test_wsl_hung_vm_says_installed_and_latches(monkeypatch):
    """Retry also times out (reboot pending): the message must say WSL IS
    installed — not the misleading not-installed reason — and the latch
    keeps the NEXT probe from burning another boot wait."""
    _wsl_env(monkeypatch)
    calls = []
    _scripted_run(monkeypatch, registered=True,
                  probe_outcomes=["timeout", "timeout", "timeout"],
                  calls=calls)
    ok, msg, hint = prereqs._probe_wsl("echo ok")
    assert ok is False
    assert "WSL is installed" in msg and "reboot" in msg
    assert prereqs._wsl_boot_wait_failed is True

    ok2, _, _ = prereqs._probe_wsl("echo ok")   # e.g. next prereq in the row
    assert ok2 is False
    # Fast fail: one more short probe, no second registration check and no
    # second boot wait.
    assert calls == [("probe", prereqs.PROBE_TIMEOUT),
                     ("list", prereqs.PROBE_TIMEOUT),
                     ("probe", prereqs.WSL_BOOT_TIMEOUT),
                     ("probe", prereqs.PROBE_TIMEOUT)]


def test_wsl_success_clears_boot_latch(monkeypatch):
    """Once the VM finally answers (say the user rebooted), the latch resets
    so a later cold start gets the boot-wait treatment again."""
    _wsl_env(monkeypatch)
    monkeypatch.setattr(prereqs, "_wsl_boot_wait_failed", True)
    calls = []
    _scripted_run(monkeypatch, registered=True,
                  probe_outcomes=[0], calls=calls)
    ok, msg, hint = prereqs._probe_wsl("echo ok")
    assert ok is True
    assert prereqs._wsl_boot_wait_failed is False


# ---------------------------------------------------------------------------
# A wsl.exe that answers NOTHING (PAD-490).
#
# After a hang, every wsl.exe call on a user's PC timed out: the probe, then
# `wsl -l -q`, then `wsl --status`.  Each timeout was read as "no", so the
# check walked down to "WSL is not installed on this machine" while Task
# Manager showed WSL running.  The timings in his log (60 s, then 52 s on
# Re-check) are exactly those calls' timeouts added up.
# ---------------------------------------------------------------------------

def _silent_wsl(monkeypatch, calls, answers_after=None):
    """Every wsl.exe call times out; after *answers_after* calls, every
    in-VM probe answers 0 instead (WSL restarted and answering again)."""
    def _run(cmd, *a, **kw):
        assert cmd[0] in ("wsl", "wsl.exe"), cmd
        kind = ("list" if "-l" in cmd else
                "status" if "--status" in cmd else "probe")
        calls.append((kind, kw.get("timeout")))
        if answers_after is not None and len(calls) > answers_after \
                and kind == "probe":
            return subprocess.CompletedProcess(cmd, 0, stdout="ok\n",
                                               stderr="")
        raise subprocess.TimeoutExpired(cmd=cmd, timeout=kw.get("timeout"))

    monkeypatch.setattr(prereqs.subprocess, "run", _run)


def _registered(monkeypatch, *names, path=""):
    monkeypatch.setattr(wsl_disk, "registered_distros",
                        lambda: [(n, path) for n in names])


def test_a_stuck_wsl_is_not_called_missing(monkeypatch):
    """The reporter's PC: the registry lists his distro, wsl.exe answers
    nothing.  Say WSL is installed and stuck, send him to restart WSL itself,
    and never to an install - and do not burn the 90 s boot wait on a
    wsl.exe that could not even list its distros."""
    _wsl_env(monkeypatch)
    _registered(monkeypatch, "Ubuntu")
    calls = []
    _silent_wsl(monkeypatch, calls)
    ok, msg, hint = prereqs._probe_wsl("echo ok")
    assert ok is False
    assert "WSL is installed (Ubuntu is registered)" in msg
    assert "not answering" in msg
    assert "not installed" not in msg.replace("not a missing install", "")
    assert "do not install it again" in hint
    assert "wsl --shutdown" in hint and "Re-check" in hint
    assert "Install Missing" not in hint
    assert calls == [("probe", prereqs.PROBE_TIMEOUT),
                     ("list", prereqs.PROBE_TIMEOUT)]


def test_a_silent_wsl_with_nothing_registered_is_unknown_not_absent(
        monkeypatch):
    """No distro in the registry and no answer from wsl.exe: the check can
    not tell, so it says so - and the un-sticking comes before any install."""
    _wsl_env(monkeypatch)
    calls = []
    _silent_wsl(monkeypatch, calls)
    ok, msg, hint = prereqs._probe_wsl("echo ok")
    assert ok is False
    assert "could not tell whether WSL is installed" in msg
    assert "WSL is not installed" not in msg
    assert hint.index("wsl --shutdown") < hint.index("Install Missing")


def test_a_silent_status_is_not_a_missing_install(monkeypatch):
    """`wsl -l -q` answered "none", `wsl --status` then said nothing: that
    is still not "not installed"."""
    _wsl_env(monkeypatch)
    monkeypatch.setattr(prereqs, "_wsl_restart_pending", lambda: False)
    monkeypatch.setattr(prereqs, "_wsl_status_ok", lambda: None)
    _registered(monkeypatch, "Ubuntu-24.04", "PAD-Runtime")
    msg, hint = prereqs._diagnose_wsl_unusable()
    assert "Ubuntu-24.04, PAD-Runtime are registered" in msg
    assert "WSL is not installed" not in msg


def test_list_and_status_time_out_as_unknown_not_no(monkeypatch):
    def _timeout(cmd, *a, **kw):
        raise subprocess.TimeoutExpired(cmd=cmd, timeout=kw.get("timeout"))

    monkeypatch.setattr(prereqs.subprocess, "run", _timeout)
    assert prereqs._wsl_distro_registered() is None
    assert prereqs._wsl_status_ok() is None

    def _absent(cmd, *a, **kw):
        raise FileNotFoundError(cmd[0])

    monkeypatch.setattr(prereqs.subprocess, "run", _absent)
    assert prereqs._wsl_distro_registered() is False
    assert prereqs._wsl_status_ok() is False


def test_a_silent_wsl_is_asked_once_per_row_then_clears(monkeypatch):
    """The next probe in the row (JJP has five) takes its one short try and
    says the same thing, without asking for the list again.  Once WSL
    answers - say after `wsl --shutdown` and Re-check - the latch is gone."""
    _wsl_env(monkeypatch)
    _registered(monkeypatch, "Ubuntu")
    calls = []
    _silent_wsl(monkeypatch, calls, answers_after=3)
    _ok, first, first_hint = prereqs._probe_wsl("echo ok")
    ok2, second, second_hint = prereqs._probe_wsl("command -v pigz")
    assert ok2 is False
    assert (second, second_hint) == (first, first_hint)
    assert calls == [("probe", prereqs.PROBE_TIMEOUT),
                     ("list", prereqs.PROBE_TIMEOUT),
                     ("probe", prereqs.PROBE_TIMEOUT)]
    ok3, _msg, _hint = prereqs._probe_wsl("echo ok")
    assert ok3 is True
    assert prereqs._wsl_silent is None


def test_a_silent_wsl_is_not_asked_which_linux_it_is(monkeypatch):
    """The "WSL: Ubuntu (24.04, WSL 2)" log line costs two more wsl.exe
    calls; on a wsl.exe that just answered nothing that is 16 s of waiting
    for an empty line."""
    _release(monkeypatch, NOBLE)
    monkeypatch.setattr(prereqs, "_wsl_silent", ("stuck", "shutdown"))
    assert prereqs.wsl_release_lines() == []
    monkeypatch.setattr(prereqs, "_wsl_silent", None)
    assert prereqs.wsl_release_lines() == [
        "WSL: Ubuntu (Ubuntu 24.04.4 LTS, WSL 2)"]


def test_the_stuck_wsl_exe_are_counted_but_ending_them_is_not_the_cure(
        monkeypatch):
    """He had a dozen wsl.exe in Task Manager.  Ending them all made the
    error vanish, and it came back minutes later: WSL itself was still stuck.
    The message counts them; the fix restarts WSL and says ending them only
    clears them for a while."""
    _wsl_env(monkeypatch)
    _registered(monkeypatch, "Ubuntu")
    monkeypatch.setattr(prereqs, "_wsl_exe_count", lambda: 12)
    _silent_wsl(monkeypatch, [])
    _ok, msg, hint = prereqs._probe_wsl("echo ok")
    assert "12 wsl.exe processes are stuck waiting on it" in msg
    assert hint.index("wsl --shutdown") < hint.index("restart")
    assert "Restart, not Shut down" in hint
    assert "only clears them for a while" in hint

    monkeypatch.setattr(prereqs, "_wsl_silent", None)
    monkeypatch.setattr(prereqs, "_wsl_exe_count", lambda: 1)
    _ok, msg, _hint = prereqs._probe_wsl("echo ok")
    assert "1 wsl.exe process is stuck" in msg

    monkeypatch.setattr(prereqs, "_wsl_silent", None)
    monkeypatch.setattr(prereqs, "_wsl_exe_count", lambda: 0)
    _ok, msg, _hint = prereqs._probe_wsl("echo ok")
    assert "stuck waiting" not in msg


def test_a_nearly_full_drive_under_wsl_is_named_as_the_cause(monkeypatch):
    """WSL's disk grows on a Windows drive while df inside Linux sees the
    virtual disk's room, so nothing in Linux notices that drive filling - and
    WSL freezes when it does.  Under WSL_HOST_LOW_FREE the message names the
    drive as the likely cause and the fix frees space first."""
    _wsl_env(monkeypatch)
    _registered(monkeypatch, "Ubuntu")
    monkeypatch.setattr(prereqs, "_wsl_host_space",
                        lambda distros: ("C:", int(1.2 * 1024 ** 3)))
    _silent_wsl(monkeypatch, [])
    _ok, msg, hint = prereqs._probe_wsl("echo ok")
    assert "C: has only 1.2 GB free" in msg
    assert "likely cause" in msg
    assert "hang or a crash" not in msg
    assert hint.index("Free some space on C:") < hint.index("wsl --shutdown")
    assert hint.startswith("WSL is installed, so do not install it again.")


def test_a_roomy_drive_is_still_stated_as_a_fact(monkeypatch):
    """Not the cause, but the next log a user pastes says it, so the first
    reply does not have to ask."""
    _wsl_env(monkeypatch)
    _registered(monkeypatch, "Ubuntu")
    monkeypatch.setattr(prereqs, "_wsl_host_space",
                        lambda distros: ("D:", 41 * 1024 ** 3))
    _silent_wsl(monkeypatch, [])
    _ok, msg, hint = prereqs._probe_wsl("echo ok")
    assert "WSL's disk is on D:, which has 41.0 GB free." in msg
    assert "hang or a crash" in msg
    assert "Free some space" not in hint


def test_host_space_is_the_fullest_drive_holding_a_wsl_disk(monkeypatch):
    """One disk_usage per drive (never WSL), the drive root when the folder
    itself can't be read, and the fullest drive wins - that is the one that
    can freeze WSL."""
    asked = []
    free = {"C:\\": 3 * 1024 ** 3, "D:\\": 90 * 1024 ** 3}

    def _usage(where):
        asked.append(where)
        if where.upper() not in free:
            raise FileNotFoundError(where)
        return types.SimpleNamespace(free=free[where.upper()])

    monkeypatch.setattr(prereqs.shutil, "disk_usage", _usage)
    got = prereqs._wsl_host_space([
        ("Ubuntu", r"C:\Users\x\AppData\Local\wsl\{guid}"),
        ("PAD-Runtime", r"c:\Users\x\AppData\Local\pinball_decryptor"),
        ("Data", r"D:\wsl\data"),
        ("Odd", ""),
    ])
    assert got == ("C:", 3 * 1024 ** 3)
    assert asked == [r"C:\Users\x\AppData\Local\wsl\{guid}", "C:\\",
                     r"D:\wsl\data", "D:\\"]
    assert prereqs._wsl_host_space([]) is None
    assert prereqs._wsl_host_space([("Odd", "")]) is None


class _FakeWinreg:
    """Just enough of winreg for wsl_disk.registered_distros."""
    HKEY_CURRENT_USER = "HKCU"

    def __init__(self, keys):
        self.keys = keys            # {guid: {value: data}}

    class _Key:
        def __init__(self, data):
            self.data = data

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    def OpenKey(self, parent, sub):
        if parent == "HKCU":
            return self._Key(None)
        if sub not in self.keys:
            raise OSError(sub)
        return self._Key(self.keys[sub])

    def EnumKey(self, key, i):
        guids = list(self.keys)
        if i >= len(guids):
            raise OSError("no more")
        return guids[i]

    def QueryValueEx(self, key, name):
        if name not in key.data:
            raise OSError(name)
        return key.data[name], 1


def test_registered_distros_read_name_and_disk_folder(monkeypatch):
    """Names as WSL spells them, the disk folder without its \\\\?\\ prefix,
    "" for a key with no BasePath, and a key with no name skipped."""
    import sys as _sys
    fake = _FakeWinreg({
        "{a}": {"DistributionName": "Ubuntu",
                "BasePath": "\\\\?\\C:\\Users\\x\\AppData\\Local\\wsl\\{a}"},
        "{b}": {"DistributionName": "PAD-Runtime"},
        "{c}": {"BasePath": "C:\\nameless"},
    })
    monkeypatch.setitem(_sys.modules, "winreg", fake)
    assert wsl_disk.registered_distros() == [
        ("Ubuntu", "C:\\Users\\x\\AppData\\Local\\wsl\\{a}"),
        ("PAD-Runtime", ""),
    ]
    assert wsl_disk.registered_distro_names() == ["Ubuntu", "PAD-Runtime"]
    assert wsl_disk._lxss_names() == {"ubuntu", "pad-runtime"}


def test_wsl_exe_count_reads_tasklist_never_wsl(monkeypatch):
    """tasklist answers while WSL is stuck; its CSV rows lead with the image
    name in every Windows language.  No rows, or no answer, is 0."""
    seen = []

    def _run(cmd, *a, **kw):
        seen.append(cmd[0])
        return subprocess.CompletedProcess(
            cmd, 0, stdout='"wsl.exe","35532","Console","1","2,140 K"\n'
                           '"wsl.exe","36064","Console","1","2,992 K"\n')

    monkeypatch.setattr(prereqs.subprocess, "run", _run)
    assert prereqs._wsl_exe_count() == 2
    assert seen == ["tasklist"]

    monkeypatch.setattr(
        prereqs.subprocess, "run",
        lambda cmd, *a, **kw: subprocess.CompletedProcess(
            cmd, 0, stdout="INFO: No tasks are running which match the "
                           "specified criteria.\n"))
    assert prereqs._wsl_exe_count() == 0

    def _timeout(cmd, *a, **kw):
        raise subprocess.TimeoutExpired(cmd=cmd, timeout=kw.get("timeout"))

    monkeypatch.setattr(prereqs.subprocess, "run", _timeout)
    assert prereqs._wsl_exe_count() == 0


def test_the_registry_names_keep_their_case_and_the_set_folds_it(
        monkeypatch):
    monkeypatch.setattr(wsl_disk, "registered_distros",
                        lambda: [("Ubuntu-24.04", ""), ("PAD-Runtime", "")])
    assert wsl_disk._lxss_names() == {"ubuntu-24.04", "pad-runtime"}
    monkeypatch.setattr(wsl_disk, "registered_distros", lambda: None)
    assert wsl_disk._lxss_names() is None


# ---------------------------------------------------------------------------
# State-aware install hints when WSL can't run anything (PAD-17).
#
# `wsl --install`, restart, app still says "WSL2 missing": the restart is
# the step that ENABLES the framework, the distro install only happens on
# the post-restart installer re-run — but the static hint told the user to
# install-and-reboot again, an endless loop.  A failing probe with no
# registered distro now names the step that is actually missing.
# ---------------------------------------------------------------------------

def test_wsl_no_distro_post_restart_says_install_missing_no_reboot(
        monkeypatch):
    """The PAD-17 reporter's state: restart done (wsl --status answers),
    no distro yet.  The hint must send them to Install Missing and must
    NOT ask for another restart."""
    _wsl_env(monkeypatch)
    monkeypatch.setattr(prereqs, "_wsl_restart_pending", lambda: False)
    monkeypatch.setattr(prereqs, "_wsl_status_ok", lambda: True)
    calls = []
    _scripted_run(monkeypatch, registered=False,
                  probe_outcomes=[1], calls=calls)
    ok, msg, hint = prereqs._probe_wsl("echo ok")
    assert ok is False
    assert "no Linux distro" in msg
    assert "Install Missing" in hint and "No restart" in hint


def test_wsl_restart_pending_says_restart_windows(monkeypatch):
    """Marker matches this boot session: the missing step is the restart
    itself, not another install."""
    _wsl_env(monkeypatch)
    monkeypatch.setattr(prereqs, "_wsl_restart_pending", lambda: True)
    calls = []
    _scripted_run(monkeypatch, registered=False,
                  probe_outcomes=[1], calls=calls)
    ok, msg, hint = prereqs._probe_wsl("echo ok")
    assert ok is False
    assert "has not been restarted" in msg
    assert "Restart Windows" in hint


def test_wsl_fastfail_with_registered_distro_keeps_static_hint(monkeypatch):
    """A registered distro whose probe fails on a TOOL (an apt package that
    isn't installed) keeps the real error line and the static hint, which
    names the apt install.

    The distro answers everything EXCEPT the probe — which is what "an apt
    package is missing" actually looks like, and what tells this machine
    apart from one whose distro no longer starts (PAD-113)."""
    _wsl_env(monkeypatch)

    def _run(cmd, *a, **kw):
        if "-l" in cmd:
            return subprocess.CompletedProcess(cmd, 0)
        if cmd[-1] == prereqs.WSL_CANARY:
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")
        return subprocess.CompletedProcess(
            cmd, 1, stdout="",
            stderr="bash: partclone.ext4: command not found\n")

    monkeypatch.setattr(prereqs.subprocess, "run", _run)
    ok, msg, hint = prereqs._probe_wsl("which partclone.ext4")
    assert ok is False
    assert "partclone" in msg
    assert hint == ""


# ---------------------------------------------------------------------------
# A WSL that IS installed but can't hand out a loop device (PAD-73).
#
# The app said "Missing prerequisite(s): WSL2" and led with `wsl --install`;
# the prerequisite installer, which only checked that wsl.exe answers and
# that losetup exists, said everything was already installed.  Neither named
# the actual state — a registered distro running under WSL 1, which owns no
# loop devices — so the user bounced between the two.  A loop-probe failure
# inside an answering distro now reads the VERSION column and says which of
# the two it is, and never asks for a reinstall.
# ---------------------------------------------------------------------------

_WSL_LIST_HEADER = "  NAME      STATE           VERSION\n"


def _loop_probe_run(monkeypatch, *, version_line, calls=None,
                    version_rc=0, canary_rc=0, dead_err=""):
    """wsl fake for a loop probe: registration OK, the in-VM probe fails
    with a losetup error, and `wsl -l -v` answers *version_line*.

    The distro answers the canary by default: these are machines whose Linux
    RUNS, and whose loop devices are the thing missing.  *canary_rc* /
    *dead_err* model the other machine — a registered distro that no longer
    starts, where every command fails with wsl.exe's own error (PAD-113)."""
    def _run(cmd, *a, **kw):
        assert cmd[0] in ("wsl", "wsl.exe")
        if list(cmd[1:3]) == ["-l", "-v"]:
            if calls is not None:
                calls.append("version")
            return subprocess.CompletedProcess(
                cmd, version_rc,
                stdout=_WSL_LIST_HEADER + version_line, stderr="")
        if "-l" in cmd:
            if calls is not None:
                calls.append("list")
            return subprocess.CompletedProcess(cmd, 0)
        if cmd[-1] == prereqs.WSL_CANARY:
            if calls is not None:
                calls.append("canary")
            return subprocess.CompletedProcess(
                cmd, canary_rc, stdout="", stderr=dead_err)
        if calls is not None:
            calls.append("probe")
        if canary_rc:
            # A distro that runs nothing fails the loop probe the same way
            # it fails everything else — with wsl.exe's error, not losetup's.
            return subprocess.CompletedProcess(cmd, 1, stdout="",
                                               stderr=dead_err)
        return subprocess.CompletedProcess(
            cmd, 1, stdout="",
            stderr="losetup: cannot find an unused loop device\n")

    monkeypatch.setattr(prereqs.subprocess, "run", _run)


def test_wsl1_loop_failure_names_the_distro_and_the_conversion(monkeypatch):
    """The reported machine: WSL installed, distro answers, no loop device.
    Say WSL is installed, name the real distro, and give the conversion —
    never `wsl --install`, which is what sent the user round the loop."""
    _wsl_env(monkeypatch)
    _loop_probe_run(monkeypatch, version_line="* Ubuntu    Running   1\n")
    ok, msg, hint = prereqs._probe_wsl(prereqs_loop_probe())
    assert ok is False
    assert "WSL is installed" in msg and "WSL 1" in msg and "Ubuntu" in msg
    assert "wsl --set-version Ubuntu 2" in hint
    assert "wsl --install" not in hint


def test_wsl2_loop_failure_says_installed_and_shows_the_error(monkeypatch):
    """Same symptom on a WSL 2 distro is NOT a version problem: keep the
    losetup error visible and still keep the user away from a reinstall."""
    _wsl_env(monkeypatch)
    _loop_probe_run(monkeypatch, version_line="* Ubuntu    Running   2\n")
    ok, msg, hint = prereqs._probe_wsl(prereqs_loop_probe())
    assert ok is False
    assert "WSL 2 is installed" in msg
    assert "cannot find an unused loop device" in msg
    assert "wsl --shutdown" in hint
    assert "wsl --install" not in hint


def test_unreadable_version_falls_back_to_the_static_hint(monkeypatch):
    """`wsl -l -v` didn't answer: don't guess which state it is — the
    static hint carries both routes."""
    _wsl_env(monkeypatch)
    _loop_probe_run(monkeypatch, version_line="", version_rc=1)
    ok, msg, hint = prereqs._probe_wsl(prereqs_loop_probe())
    assert ok is False
    assert "losetup" in msg
    assert hint == ""


def test_non_loop_probe_never_reads_the_wsl_version(monkeypatch):
    """A missing apt package is not a WSL-version story; don't pay for the
    extra wsl.exe call or offer a conversion for it."""
    _wsl_env(monkeypatch)
    calls = []

    def _run(cmd, *a, **kw):
        if list(cmd[1:3]) == ["-l", "-v"]:
            calls.append("version")
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")
        if "-l" in cmd:
            return subprocess.CompletedProcess(cmd, 0)
        if cmd[-1] == prereqs.WSL_CANARY:
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")
        return subprocess.CompletedProcess(cmd, 1, stdout="",
                                           stderr="which: no debugfs\n")

    monkeypatch.setattr(prereqs.subprocess, "run", _run)
    ok, msg, hint = prereqs._probe_wsl("which debugfs")
    assert ok is False and hint == ""
    assert calls == []


def test_default_distro_parsing(monkeypatch):
    """The * line, read without touching the localized header."""
    def _answer(stdout, rc=0):
        monkeypatch.setattr(
            prereqs.subprocess, "run",
            lambda cmd, *a, **kw: subprocess.CompletedProcess(
                cmd, rc, stdout=stdout, stderr=""))

    _answer(_WSL_LIST_HEADER
            + "* Ubuntu            Running   2\n"
            + "  Ubuntu-18.04      Stopped   1\n")
    assert prereqs._wsl_default_distro() == ("Ubuntu", 2)

    # Not the first row, and a name with spaces (wsl --import allows them).
    _answer(_WSL_LIST_HEADER
            + "  Ubuntu            Stopped   2\n"
            + "* My Old Distro     Running   1\n")
    assert prereqs._wsl_default_distro() == ("My Old Distro", 1)

    # A wsl.exe that ignores WSL_UTF8 answers in UTF-16LE, which arrives as
    # NUL-interleaved bytes; stripping NULs has to read the same thing.
    _answer(("* Ubuntu   Running   1\n").encode("utf-16-le"))
    assert prereqs._wsl_default_distro() == ("Ubuntu", 1)

    # Nothing to go on: never guess a version.
    _answer(_WSL_LIST_HEADER + "  Ubuntu   Running   2\n")   # no default row
    assert prereqs._wsl_default_distro() == ("", None)
    _answer("", rc=1)
    assert prereqs._wsl_default_distro() == ("", None)


def prereqs_loop_probe():
    """The real loop probe string the Stern/JJP plugins register, so these
    tests can't drift from what the strip actually runs."""
    from pinball_decryptor.core.ext4_grow import LOOP_PROBE
    return LOOP_PROBE


# ---------------------------------------------------------------------------
# A REGISTERED distro that no longer starts (PAD-113).
#
# Ubuntu-22.04 upgraded in place to the next LTS, and afterwards nothing ran
# in it.  Every fact the app had still said the distro was there — `wsl -l -q`
# lists it, `wsl -l -v` says VERSION 2 — so the loop probe's failure was read
# as a loop-device fault and the user was told his distro "answered, but could
# not hand out a loop device".  It had not answered; nothing had.  He went
# looking for the named fault instead: `wsl -l -v` (2), `wsl --set-version
# Ubuntu-22.04 2` ("already the requested version"), then a whole-distro
# upgrade.  One canary command separates this machine from the others.
# ---------------------------------------------------------------------------

_WSL_TERMINATED = ("The Windows Subsystem for Linux instance has "
                   "terminated.\n")


def test_dead_distro_is_not_reported_as_a_loop_device_fault(monkeypatch):
    """The reporter's machine.  Say the distro does not start, name it, and
    do not claim it answered or that a loop device is what is missing."""
    _wsl_env(monkeypatch)
    _loop_probe_run(monkeypatch, version_line="* Ubuntu-22.04  Running  2\n",
                    canary_rc=1, dead_err=_WSL_TERMINATED)
    ok, msg, hint = prereqs._probe_wsl(prereqs_loop_probe())
    assert ok is False
    assert "Ubuntu-22.04" in msg
    assert "nothing can run inside it" in msg
    assert "not starting" in msg
    assert "answered" not in msg
    assert "loop device" not in msg
    # Neither of the two routes that cannot work here.
    assert "--set-version" not in hint
    assert "apt-get" not in hint
    # ...and the two that can: restart the service, or a SECOND distro made
    # the default (never a repair or a delete of the one holding his files).
    assert "wsl --shutdown" in hint
    assert "wsl --set-default %s" % prereqs.KNOWN_GOOD_DISTRO in hint
    assert "wsl --export Ubuntu-22.04" in hint


def test_dead_distro_beats_the_package_hint(monkeypatch):
    """A package probe on the same machine must not be answered with an apt
    install: nothing in there can be installed, or run, until it starts."""
    _wsl_env(monkeypatch)

    def _run(cmd, *a, **kw):
        if list(cmd[1:3]) == ["-l", "-v"]:
            return subprocess.CompletedProcess(
                cmd, 0, stdout=_WSL_LIST_HEADER + "* Ubuntu  Running  2\n")
        if "-l" in cmd:
            return subprocess.CompletedProcess(cmd, 0)
        return subprocess.CompletedProcess(cmd, 1, stdout="",
                                           stderr=_WSL_TERMINATED)

    monkeypatch.setattr(prereqs.subprocess, "run", _run)
    ok, msg, hint = prereqs._probe_wsl("which partclone.ext4")
    assert ok is False
    assert "nothing can run inside it" in msg
    assert hint and "apt-get" not in hint

    # The result's hint is what the GUI shows, so the override has to reach it
    # past the prerequisite's static "apt-get install partclone".
    p = Prerequisite(name="partclone", where="wsl",
                     probe="which partclone.ext4", reason="x",
                     install_hint="apt-get install partclone (in WSL)")
    assert "apt-get" not in check_prerequisite(p).install_hint


def test_a_slow_canary_accuses_nobody(monkeypatch):
    """Unknown is not dead.  A canary that times out leaves the diagnosis
    exactly where it was — "your distro does not start" is far too big a
    thing to say because one call ran out of patience."""
    _wsl_env(monkeypatch)

    def _run(cmd, *a, **kw):
        if list(cmd[1:3]) == ["-l", "-v"]:
            return subprocess.CompletedProcess(
                cmd, 0, stdout=_WSL_LIST_HEADER + "* Ubuntu  Running  1\n")
        if "-l" in cmd:
            return subprocess.CompletedProcess(cmd, 0)
        if cmd[-1] == prereqs.WSL_CANARY:
            raise subprocess.TimeoutExpired(cmd=cmd, timeout=1)
        return subprocess.CompletedProcess(
            cmd, 1, stdout="",
            stderr="losetup: cannot find an unused loop device\n")

    monkeypatch.setattr(prereqs.subprocess, "run", _run)
    assert prereqs._wsl_distro_runs_commands() is None
    ok, msg, hint = prereqs._probe_wsl(prereqs_loop_probe())
    assert ok is False
    assert "WSL 1" in msg                      # the PAD-73 diagnosis, intact
    assert "wsl --set-version Ubuntu 2" in hint


def test_a_healthy_machine_never_pays_for_the_canary(monkeypatch):
    """It runs only after something has already failed."""
    _wsl_env(monkeypatch)
    calls = []
    _scripted_run(monkeypatch, registered=True, probe_outcomes=[0],
                  calls=calls)
    ok, _msg, _hint = prereqs._probe_wsl("echo ok")
    assert ok is True
    assert calls == [("probe", prereqs.PROBE_TIMEOUT)]


def test_check_prerequisite_wsl_hint_override_reaches_result(monkeypatch):
    """The dynamic hint must land in PrerequisiteResult.install_hint (the
    GUI's log line and tooltip read the RESULT's hint)."""
    monkeypatch.setattr(prereqs, "_probe_wsl",
                        lambda cmd: (False, "no distro", "dynamic hint"))
    p = Prerequisite(name="WSL2", where="wsl", probe="losetup -f",
                     reason="x", install_hint="static hint")
    res = check_prerequisite(p)
    assert res.install_hint == "dynamic hint"

    monkeypatch.setattr(prereqs, "_probe_wsl",
                        lambda cmd: (False, "tool missing", ""))
    res = check_prerequisite(p)
    assert res.install_hint == "static hint"


# ---------------------------------------------------------------------------
# Virtualization disabled in the BIOS/UEFI firmware (PAD-21).
#
# A laptop with virtualization switched off retried the WSL/Ubuntu install
# across three releases: wsl.exe's own "virtualization is not enabled" text
# scrolled past uncolored, and every diagnosis hint ("Install Missing", one
# more restart) named a step that cannot succeed in that state.  The
# firmware check now runs before the other diagnoses.
# ---------------------------------------------------------------------------

def test_wsl_virtualization_disabled_wins_diagnosis(monkeypatch):
    """Firmware off: say so, and do NOT send the user to Install Missing
    or another restart — neither can ever work.  Wins even over a pending
    restart, which also can't fix firmware."""
    _wsl_env(monkeypatch)
    monkeypatch.setattr(prereqs, "_virtualization_disabled", lambda: True)
    monkeypatch.setattr(prereqs, "_wsl_restart_pending", lambda: True)
    monkeypatch.setattr(prereqs, "_wsl_status_ok", lambda: True)
    calls = []
    _scripted_run(monkeypatch, registered=False,
                  probe_outcomes=[1], calls=calls)
    ok, msg, hint = prereqs._probe_wsl("echo ok")
    assert ok is False
    assert "virtualization is disabled" in msg
    assert "BIOS" in hint
    assert "Install Missing" not in msg


def _cim_run(monkeypatch, stdout, returncode=0):
    """Fake the one powershell CIM query behind _virtualization_disabled,
    cache cleared so each scenario re-probes."""
    def _run(cmd, *a, **kw):
        assert cmd[0] == "powershell" and "HypervisorPresent" in " ".join(cmd)
        return subprocess.CompletedProcess(cmd, returncode,
                                           stdout=stdout, stderr="")
    monkeypatch.setattr(prereqs.subprocess, "run", _run)
    monkeypatch.setattr(prereqs, "_virt_facts_cache", None)


def test_virtualization_disabled_needs_explicit_double_false(monkeypatch):
    _cim_run(monkeypatch, "False\nFalse\n")
    assert prereqs._virtualization_disabled() is True
    # Hypervisor already running: Windows reports the firmware flag False
    # in that state, so the flag alone must not read as "disabled".
    _cim_run(monkeypatch, "True\nFalse\n")
    assert prereqs._virtualization_disabled() is False
    _cim_run(monkeypatch, "False\nTrue\n")
    assert prereqs._virtualization_disabled() is False
    # Query failure / no answer: "don't know" is never "disabled" — a
    # wrong go-fix-your-BIOS on a healthy machine beats the user up.
    _cim_run(monkeypatch, "")
    assert prereqs._virtualization_disabled() is False
    _cim_run(monkeypatch, "False\nFalse\n", returncode=1)
    assert prereqs._virtualization_disabled() is False


def test_virtualization_probe_runs_once_per_session(monkeypatch):
    """Firmware can't change without a reboot; a 5-probe manufacturer must
    not pay the ~1 s powershell spawn five times."""
    calls = []

    def _run(cmd, *a, **kw):
        calls.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, stdout="False\nFalse\n",
                                           stderr="")

    monkeypatch.setattr(prereqs.subprocess, "run", _run)
    monkeypatch.setattr(prereqs, "_virt_facts_cache", None)
    assert prereqs._virtualization_disabled() is True
    assert prereqs._virtualization_disabled() is True
    assert len(calls) == 1


def test_restart_pending_marker_compares_boot_session(monkeypatch, tmp_path):
    marker = tmp_path / "wsl_restart_pending.txt"
    monkeypatch.setattr(prereqs, "_RESTART_MARKER", str(marker))
    monkeypatch.setattr(prereqs, "_current_boot_session_id", lambda: "123")

    assert prereqs._wsl_restart_pending() is False   # no marker file
    marker.write_text("123\n", encoding="utf-8")
    assert prereqs._wsl_restart_pending() is True    # same boot session
    marker.write_text("99\n", encoding="utf-8")
    assert prereqs._wsl_restart_pending() is False   # restart happened

    # Boot id unknown: never claim a restart is pending on guesswork.
    monkeypatch.setattr(prereqs, "_current_boot_session_id", lambda: "")
    marker.write_text("123\n", encoding="utf-8")
    assert prereqs._wsl_restart_pending() is False


def test_run_in_wsl_asks_for_utf8_errors(monkeypatch):
    """wsl.exe must be told to emit UTF-8 — its default UTF-16LE turns
    every error line into NUL-riddled mojibake under text=True."""
    seen = {}

    def _run(cmd, *a, **kw):
        seen.update(kw)
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    monkeypatch.setattr(prereqs.subprocess, "run", _run)
    prereqs._run_in_wsl("echo ok", 5)
    assert seen["env"]["WSL_UTF8"] == "1"


def test_no_plugin_probes_a_tool_with_which():
    """PAD-114.  Every one of these runs INSIDE the distro, and `which` is a
    program from a package - debianutils has been shedding it, and Debian's
    own trixie no longer installs it as a matter of course - while
    `command -v` is a shell builtin that is on every release there will ever
    be.  A prerequisite probe that needs its own package installed is one
    that can report a tool missing on a machine that has it, which is the
    loop PAD-73 and PAD-113 were both stuck in.
    """
    import pathlib
    root = pathlib.Path(__file__).resolve().parent.parent / "pinball_decryptor"
    offenders = []
    for py in root.rglob("*.py"):
        text = py.read_text(encoding="utf-8", errors="replace")
        for i, line in enumerate(text.splitlines(), 1):
            if 'probe="which ' in line or "probe='which " in line:
                offenders.append("%s:%d" % (py.name, i))
            # ...and the runtime checks that ask the same question.
            if 'run(f"which ' in line or 'run("which ' in line:
                offenders.append("%s:%d" % (py.name, i))
    assert not offenders, (
        "use `command -v`, not `which`, for an in-guest probe: %s"
        % ", ".join(offenders))


def test_the_probe_machinery_takes_command_v():
    """...and the load-proof fast path has to know the new spelling, or it
    would look for an executable called `command` (a shell builtin, never on
    PATH), miss every time, and run the probe through a shell - which on
    Windows is cmd.exe, where `command -v ffmpeg` means nothing at all."""
    assert prereqs._probe_presence_exe("ffmpeg -version") == "ffmpeg"
    assert prereqs._probe_presence_exe("command -v ffmpeg") == "ffmpeg"
    assert prereqs._probe_presence_exe("command -v partclone.ext4") == \
        "partclone.ext4"
    # Still nothing to shortcut for a compound probe.
    assert prereqs._probe_presence_exe("command -v a && command -v b") is None


# ---- PAD-114: which Linux was that? ----------------------------------------
def _release(monkeypatch, osrelease, distro=("Ubuntu", 2)):
    monkeypatch.setattr(prereqs, "_WSL_RELEASE", [("", "", ""), False])
    monkeypatch.setattr(prereqs.sys, "platform", "win32")
    monkeypatch.setattr(prereqs.shutil, "which", lambda n: "/wsl.exe")
    monkeypatch.setattr(prereqs, "_wsl_default_distro", lambda want=None: distro)
    monkeypatch.setattr(
        prereqs, "_run_in_wsl",
        lambda cmd, t: subprocess.CompletedProcess(cmd, 0, stdout=osrelease,
                                                   stderr=""))


NOBLE = ('NAME="Ubuntu"\nVERSION_ID="24.04"\n'
         'PRETTY_NAME="Ubuntu 24.04.4 LTS"\nID=ubuntu\n')
JAMMY = ('NAME="Ubuntu"\nVERSION_ID="22.04"\n'
         'PRETTY_NAME="Ubuntu 22.04.5 LTS"\nID=ubuntu\n')
FOCAL = ('NAME="Ubuntu"\nVERSION_ID="20.04"\n'
         'PRETTY_NAME="Ubuntu 20.04.6 LTS"\nID=ubuntu\n')
ARCH = 'NAME="Arch Linux"\nID=arch\nBUILD_ID=rolling\n'


def test_a_prerequisite_run_says_which_linux_it_probed(monkeypatch):
    """One line, in the log the user pastes.  Every WSL ticket here has
    arrived without it and the first reply has been a request for
    `wsl -l -v` (PAD-73, still unanswered four tickets later)."""
    _release(monkeypatch, NOBLE)
    lines = prereqs.wsl_release_lines()
    assert lines == ["WSL: Ubuntu (Ubuntu 24.04.4 LTS, WSL 2)"]
    _release(monkeypatch, JAMMY)
    assert prereqs.wsl_release_lines() == \
        ["WSL: Ubuntu (Ubuntu 22.04.5 LTS, WSL 2)"], "22.04 is supported"


def test_a_release_below_the_floor_is_named_but_never_refused(monkeypatch):
    """A FLOOR, NOT A GATE.  The app runs on whatever apt distro is the
    default, and a version number is not what decides whether the work can
    be done - the probes are.  What the floor buys is a named suspicion."""
    _release(monkeypatch, FOCAL)
    lines = prereqs.wsl_release_lines()
    assert len(lines) == 2 and "20.04" in lines[0]
    assert "older than the 22.04" in lines[1]
    assert prereqs.KNOWN_GOOD_DISTRO in lines[1]
    assert "alongside" in lines[1], "the old distro is never replaced"
    # ...and it says in as many words that nothing is being refused.  The
    # prerequisites are decided by the probes, which ask what the machine can
    # DO; this line is a suspicion to rule out, and the wording is the only
    # thing standing between the two.
    assert "not refused" in lines[1]
    for verdict in ("unsupported", "must be", "required", "not supported"):
        assert verdict not in lines[1].lower(), verdict


def test_a_distro_that_numbers_itself_differently_is_not_judged(monkeypatch):
    """Arch has no x.y release and Debian's is not Ubuntu's.  Comparing them
    to an Ubuntu floor is a guess dressed as a fact, so it is not made."""
    _release(monkeypatch, ARCH, distro=("Arch", 2))
    assert len(prereqs.wsl_release_lines()) == 1
    assert prereqs._release_tuple("rolling") is None
    assert prereqs._release_tuple("") is None
    assert prereqs._release_tuple("24.04") == (24, 4)


def test_no_release_read_says_nothing_at_all(monkeypatch):
    """"Could not read it" must never come out as "old"."""
    monkeypatch.setattr(prereqs, "_WSL_RELEASE", [("", "", ""), False])
    monkeypatch.setattr(prereqs.sys, "platform", "win32")
    monkeypatch.setattr(prereqs.shutil, "which", lambda n: "/wsl.exe")
    monkeypatch.setattr(prereqs, "_wsl_default_distro", lambda want=None: ("", None))
    monkeypatch.setattr(
        prereqs, "_run_in_wsl",
        lambda cmd, t: subprocess.CompletedProcess(cmd, 1, stdout="", stderr=""))
    assert prereqs.wsl_release_lines() == []


# ------------------------------------- which Linux the strip reports about --
#
# THE STRIP MUST ASK THE MACHINE THE APP USES.  Once the app installs its own
# WSL distro, every rig and every pipeline runs in there - and these probes
# went to the machine's DEFAULT distro, which on a PC whose default is thin
# (or absent) meant a column of red beside an app that worked perfectly, and
# an instruction to apt-get install tools the user already had.

def _using_our_runtime(monkeypatch, distro="PAD-Runtime"):
    monkeypatch.setattr(prereqs.runtime, "wsl_distro", lambda runner=None: distro)
    monkeypatch.setattr(prereqs.runtime, "wsl_head",
                        lambda root=False, runner=None:
                        ["wsl.exe", "-d", distro] + (["-u", "root"] if root else []))


def test_the_probe_runs_in_the_distro_the_app_uses(monkeypatch):
    _wsl_env(monkeypatch)
    _using_our_runtime(monkeypatch)
    seen = []

    def _run(cmd, *a, **kw):
        seen.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, stdout="ok\n", stderr="")

    monkeypatch.setattr(prereqs.subprocess, "run", _run)
    ok, _msg, _hint = prereqs._probe_wsl("command -v partclone.ext4")
    assert ok is True
    assert seen[0][:5] == ["wsl.exe", "-d", "PAD-Runtime", "-u", "root"], seen[0]


def test_without_our_runtime_the_probe_is_the_bare_wsl_it_always_was(monkeypatch):
    _wsl_env(monkeypatch)
    monkeypatch.setattr(prereqs.runtime, "wsl_distro", lambda runner=None: None)
    monkeypatch.setattr(prereqs.runtime, "wsl_head",
                        lambda root=False, runner=None:
                        ["wsl.exe"] + (["-u", "root"] if root else []))
    seen = []
    monkeypatch.setattr(
        prereqs.subprocess, "run",
        lambda cmd, *a, **kw: (seen.append(cmd),
                               subprocess.CompletedProcess(cmd, 0, stdout="ok\n",
                                                           stderr=""))[1])
    prereqs._probe_wsl("command -v gpg")
    assert "-d" not in seen[0]


def test_a_missing_tool_in_our_own_linux_is_not_blamed_on_the_user(monkeypatch):
    """apt-get advice is wrong there and it is worse than wrong: the tools are
    baked into the image, so a red row means OUR image is short one, and
    telling the user to install it has him patching a distro he did not build
    to work around a bug he cannot see."""
    _wsl_env(monkeypatch)
    _using_our_runtime(monkeypatch)
    monkeypatch.setattr(
        prereqs, "_probe_wsl",
        lambda cmd: (False, "not found", ""))
    p = Prerequisite(name="partclone", where="wsl",
                     probe="command -v partclone.ext4", reason="r",
                     install_hint="apt-get install partclone (in WSL)")
    res = check_prerequisite(p)
    assert res.ok is False
    assert "apt-get" not in res.install_hint
    assert "PAD-Runtime" in res.install_hint
    assert "Fix setup" not in res.install_hint   # PAD-1966: JJP has none
    assert "report it" in res.install_hint


def test_a_missing_tool_in_the_users_own_linux_still_names_the_package(monkeypatch):
    _wsl_env(monkeypatch)
    monkeypatch.setattr(prereqs.runtime, "wsl_distro", lambda runner=None: None)
    monkeypatch.setattr(prereqs, "_probe_wsl", lambda cmd: (False, "not found", ""))
    p = Prerequisite(name="partclone", where="wsl",
                     probe="command -v partclone.ext4", reason="r",
                     install_hint="apt-get install partclone (in WSL)")
    assert "apt-get install partclone" in check_prerequisite(p).install_hint


def test_the_log_line_names_our_distro_and_drops_the_age_advice(monkeypatch):
    """The "your Ubuntu is older than we test against" line is advice about a
    machine detail the user chose.  Ours is a release WE chose and pinned, so
    the same sentence there would be the app complaining about itself."""
    _wsl_env(monkeypatch)
    _using_our_runtime(monkeypatch)
    monkeypatch.setattr(prereqs, "_wsl_default_distro",
                        lambda want=None: (want or "Ubuntu", 2))
    monkeypatch.setattr(prereqs, "wsl_release",
                        lambda: ("ubuntu", "20.04", "Ubuntu 20.04.6 LTS"))
    lines = prereqs.wsl_release_lines()
    assert lines == ["WSL: PAD-Runtime (Ubuntu 20.04.6 LTS, WSL 2)"]


def test_the_age_advice_survives_for_the_users_own_distro(monkeypatch):
    _wsl_env(monkeypatch)
    monkeypatch.setattr(prereqs.runtime, "wsl_distro", lambda runner=None: None)
    monkeypatch.setattr(prereqs, "_wsl_default_distro", lambda want=None: ("Ubuntu", 2))
    monkeypatch.setattr(prereqs, "wsl_release",
                        lambda: ("ubuntu", "20.04", "Ubuntu 20.04.6 LTS"))
    lines = prereqs.wsl_release_lines()
    assert len(lines) == 2 and "older than" in lines[1]


def test_a_named_distro_is_found_whether_or_not_it_is_the_default(monkeypatch):
    """`wsl -l -v` stars the default; ours may or may not be it, and the row
    has to be found either way."""
    listing = ("  NAME          STATE      VERSION\r\n"
               "* Ubuntu        Running    2\r\n"
               "  PAD-Runtime   Stopped    2\r\n")
    monkeypatch.setattr(prereqs.sys, "platform", "win32")
    monkeypatch.setattr(
        prereqs.subprocess, "run",
        lambda *a, **kw: subprocess.CompletedProcess([], 0, stdout=listing,
                                                     stderr=""))
    assert prereqs._wsl_default_distro() == ("Ubuntu", 2)
    assert prereqs._wsl_default_distro(want="PAD-Runtime") == ("PAD-Runtime", 2)
    assert prereqs._wsl_default_distro(want="Nope") == ("", None)
