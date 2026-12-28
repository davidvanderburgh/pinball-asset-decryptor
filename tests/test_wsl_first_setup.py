"""A new Windows PC gets from nothing to a working app without a command line
(PAD-1103).

A Pinside helper set PAD up on several PCs and on every one had to install
WSL2 and then Ubuntu-24.04 by hand: the Windows installer left its
prerequisites box unticked, and Install Missing ran a console that insists on
an Ubuntu of one exact release.  The app brings its own Linux now, so the path
is two steps: WSL2 switched on (the installer's ticked "Set up WSL2" task, or
Install Missing's -WslOnly), then the app's own Linux (Install Missing, in the
app).  These tests hold each piece of that.
"""

import os
import queue
import shutil
import subprocess
import types
from pathlib import Path

import pytest

from pinball_decryptor import app as app_module
from pinball_decryptor.core import (prereq_launch, prereqs, runtime,
                                    wsl_rescue)
from pinball_decryptor.core.messages import LogMsg, UiCallMsg

REPO = Path(__file__).resolve().parent.parent
PS1 = REPO / "installer" / "install_prerequisites.ps1"
ISS = REPO / "installer" / "pinball_decryptor.iss"

R = prereq_launch


# ---------------------------------------------------------------- the route

@pytest.mark.parametrize("rows,wsl_ok,state,pending,want", [
    # WSL off: switch it on, nothing else
    (True, False, "absent", False, R.ROUTE_WSL),
    # ...unless that is already done and only the restart is due
    (True, False, "absent", True, R.ROUTE_SCRIPT),
    # WSL on, no app Linux (or an old one): install the app's own
    (True, True, "absent", False, R.ROUTE_RUNTIME),
    (True, True, "stale", False, R.ROUTE_RUNTIME),
    # the app's Linux is here: a red row is not a missing distro
    (True, True, "ready", False, R.ROUTE_SCRIPT),
    # somebody else's distro of that name, a WSL that does not answer, a
    # build with no image, a Mac: the full installer as before
    (True, True, "foreign", False, R.ROUTE_SCRIPT),
    (True, None, "unknown", False, R.ROUTE_SCRIPT),
    (True, None, "absent", False, R.ROUTE_SCRIPT),
    (True, True, "unpublished", False, R.ROUTE_SCRIPT),
    (True, False, "unsupported", False, R.ROUTE_SCRIPT),
    # only Windows-side tools missing (ffplay): nothing for WSL to do
    (False, False, "absent", False, R.ROUTE_SCRIPT),
])
def test_pick_route(rows, wsl_ok, state, pending, want):
    assert R.pick_route(rows, wsl_ok, state, restart_pending=pending) == want


def test_installer_args_wsl_only():
    args = R.installer_args("s.ps1", "m.txt", wsl_only=True)
    assert args[-1] == "-WslOnly" and "-StartedMarker" in args
    assert "-WslOnly" not in R.installer_args("s.ps1", "m.txt")


def test_questions_name_the_rows_and_never_ask_for_ubuntu():
    wsl = R.wsl_setup_text(["WSL2", "debugfs"])
    assert "WSL2, debugfs run on it" in wsl
    assert "restart" in wsl and "Install Missing again" in wsl
    assert "do not need to install Ubuntu" in wsl
    rt = R.runtime_text(["a", "b", "c", "d", "e"], 434)
    assert "a, b, c and 2 more are missing" in rt
    assert "about 434 MB" in rt and "No:" in rt
    assert "older version" in R.runtime_text(["x"], 434, stale=True)
    assert "x is missing" in R.runtime_text(["x"], 434)


# ------------------------------------------------- Install Missing in the app

def _prereq(name, where):
    return types.SimpleNamespace(name=name, where=where, probe=name)


def _fake_app(missing=("debugfs",), host_missing=()):
    rows = [_prereq(n, "wsl") for n in missing]
    rows += [_prereq(n, "host") for n in host_missing]
    results = {p.name: types.SimpleNamespace(ok=False) for p in rows}
    results["ok-row"] = types.SimpleNamespace(ok=True)
    rows.append(_prereq("ok-row", "wsl"))
    fake = types.SimpleNamespace(
        msg_queue=queue.Queue(), _prereq_results=results,
        _current_mfr=types.SimpleNamespace(prerequisites=tuple(rows)),
        ran=[], runtime_installs=0, rechecks=0)
    fake._run_install_prereqs_win = (
        lambda script, wsl_only=False: fake.ran.append((script, wsl_only)))
    for name in ("_install_route_win", "_offer_install_route_win",
                 "_wsl_restart_needed", "_restart_wsl_from_prereqs"):
        setattr(fake, name, types.MethodType(getattr(app_module.App, name),
                                             fake))
    fake._recheck_prereqs = lambda: setattr(fake, "rechecks",
                                            fake.rechecks + 1)
    return fake


def _drain(fake):
    out = []
    while not fake.msg_queue.empty():
        out.append(fake.msg_queue.get_nowait())
    return out


@pytest.fixture(autouse=True)
def _no_remembered_wsl_failure(monkeypatch, tmp_path):
    """PAD-1966's marker file goes to the test's own folder."""
    monkeypatch.setattr(wsl_rescue, "_MARK", str(tmp_path / "wsl-failed"))


def _machine(monkeypatch, wsl_ok, state, pending=False, vm_off=False):
    monkeypatch.setattr(prereqs, "_wsl_status_ok", lambda: wsl_ok)
    monkeypatch.setattr(prereqs, "_vm_platform_off", lambda: vm_off)
    monkeypatch.setattr(prereqs, "_hypervisor_off", lambda: False)
    monkeypatch.setattr(prereqs, "_wsl_restart_done_for", lambda: "")
    monkeypatch.setattr(prereqs, "_wsl_restart_pending", lambda: pending)
    monkeypatch.setattr(runtime, "status",
                        lambda refresh=False: (state, "said"))
    # the WSL start check (PAD-1966): the Linux answers unless a test says
    monkeypatch.setattr(wsl_rescue, "probe",
                        lambda distro=None, timeout=None: ("ok", ""))
    monkeypatch.setattr(runtime, "wsl_distro", lambda runner=None: None)


def test_route_counts_only_the_missing_wsl_rows(monkeypatch):
    _machine(monkeypatch, True, "absent")
    fake = _fake_app(missing=("debugfs", "make"), host_missing=("ffplay",))
    route, rows, state = fake._install_route_win()
    assert route == R.ROUTE_RUNTIME and rows == ["debugfs", "make"]
    # nothing WSL-side missing: the full installer, and wsl.exe never asked
    monkeypatch.setattr(runtime, "status", lambda refresh=False: 1 / 0)
    fake = _fake_app(missing=(), host_missing=("ffplay",))
    assert fake._install_route_win()[0] == R.ROUTE_SCRIPT


def test_script_route_runs_the_full_installer_at_once(monkeypatch):
    _machine(monkeypatch, True, "ready")
    fake = _fake_app()
    app_module.App._install_prereqs_win_route(fake, "s.ps1")
    assert fake.ran == [("s.ps1", False)] and _drain(fake) == []


def test_a_failing_route_check_falls_back_to_the_full_installer(monkeypatch):
    fake = _fake_app()
    fake._install_route_win = lambda: 1 / 0
    app_module.App._install_prereqs_win_route(fake, "s.ps1")
    assert fake.ran == [("s.ps1", False)]


class _Threads:
    """threading.Thread that runs its target at start()."""

    def __init__(self, target=None, args=(), daemon=None):
        self.target, self.args = target, args

    def start(self):
        self.target(*self.args)


def _offer(monkeypatch, fake, route, state, answer):
    monkeypatch.setattr(app_module.threading, "Thread", _Threads)
    asked = []

    def yes_no(title, message):
        asked.append(message)
        return answer

    monkeypatch.setattr(app_module.messagebox, "askyesno", yes_no)
    monkeypatch.setattr(app_module.messagebox, "askyesnocancel", yes_no)
    fake._install_runtime_from_prereqs = lambda: setattr(
        fake, "runtime_installs", fake.runtime_installs + 1)
    app_module.App._offer_install_route_win(fake, route, ["debugfs"], state,
                                            "s.ps1")
    return asked


def test_wsl_route_runs_the_script_wsl_only(monkeypatch):
    _machine(monkeypatch, False, "absent")
    fake = _fake_app()
    app_module.App._install_prereqs_win_route(fake, "s.ps1")
    [call] = _drain(fake)
    assert isinstance(call, UiCallMsg) and fake.ran == []
    asked = []
    monkeypatch.setattr(app_module.threading, "Thread", _Threads)
    monkeypatch.setattr(app_module.messagebox, "askyesno",
                        lambda t, m: asked.append(m) or True)
    call.fn()
    assert fake.ran == [("s.ps1", True)]
    assert "WSL2 is not set up" in asked[0]


def test_feature_off_routes_to_switching_it_on(monkeypatch):
    """PAD-1564: wsl --status 0, runtime absent, Virtual Machine Platform
    off.  It used to be the 414 MB runtime, which could not import."""
    _machine(monkeypatch, True, "absent", vm_off=True)
    fake = _fake_app(missing=("WSL2", "partclone"))
    app_module.App._install_prereqs_win_route(fake, "s.ps1")
    [call] = _drain(fake)
    asked = []
    monkeypatch.setattr(app_module.threading, "Thread", _Threads)
    monkeypatch.setattr(app_module.messagebox, "askyesno",
                        lambda t, m: asked.append(m) or True)
    call.fn()
    assert fake.ran == [("s.ps1", True)] and fake.runtime_installs == 0
    assert "Virtual Machine Platform" in asked[0]


def test_wsl_route_declined_does_nothing(monkeypatch):
    fake = _fake_app()
    _offer(monkeypatch, fake, R.ROUTE_WSL, "absent", False)
    assert fake.ran == [] and fake.runtime_installs == 0


@pytest.mark.parametrize("answer,ran,installs", [
    (True, [], 1),                       # Yes: the app's own Linux
    (False, [("s.ps1", False)], 0),      # No: the full installer instead
    (None, [], 0),                       # Cancel: nothing
])
def test_runtime_route_answers(monkeypatch, answer, ran, installs):
    fake = _fake_app()
    asked = _offer(monkeypatch, fake, R.ROUTE_RUNTIME, "absent", answer)
    assert fake.ran == ran and fake.runtime_installs == installs
    assert "Install the app's own Linux now?" in asked[0]


def test_runtime_install_shows_progress_then_rechecks(monkeypatch):
    from pinball_decryptor.webui import runtime_prompt
    monkeypatch.setattr(app_module.threading, "Thread", _Threads)
    banners = []
    fake = _fake_app()
    fake.window = types.SimpleNamespace(
        set_banner=lambda bid, b: banners.append((bid, b)))

    def ensure(say, progress=None, ask=None, on_blocked=None, force=False):
        say("installing")
        for done in (0, 50, 50, 100):
            progress(done, 100)
        return "ready"

    monkeypatch.setattr(runtime_prompt, "ensure", ensure)
    monkeypatch.setattr(runtime, "invalidate", lambda: None)
    app_module.App._install_runtime_from_prereqs(fake)
    msgs = _drain(fake)
    for m in msgs:
        if isinstance(m, UiCallMsg):
            m.fn()
    shown = [b["progress"] if b else None for _bid, b in banners]
    # spinner, 0 %, 50 % once, the import's spinner, then the banner goes
    assert shown == [-1, 0, 50, -1, None]
    logs = [m.text for m in msgs if isinstance(m, LogMsg)]
    assert "[prerequisites] installing" in logs
    assert any("is installed; checking again" in t for t in logs)
    assert fake.rechecks == 1


def test_failed_runtime_install_says_so_and_rechecks(monkeypatch):
    from pinball_decryptor.webui import runtime_prompt
    monkeypatch.setattr(app_module.threading, "Thread", _Threads)
    fake = _fake_app()
    fake.window = types.SimpleNamespace()        # no banners (the Tk app)
    monkeypatch.setattr(runtime_prompt, "ensure",
                        lambda **kw: "absent")
    monkeypatch.setattr(runtime, "invalidate", lambda: None)
    app_module.App._install_runtime_from_prereqs(fake)
    msgs = _drain(fake)
    for m in msgs:
        if isinstance(m, UiCallMsg):
            m.fn()
    assert any("did not install" in m.text for m in msgs
               if isinstance(m, LogMsg))
    assert fake.rechecks == 1


def test_wsl_only_survives_the_old_launch_fallback(monkeypatch):
    fake = types.SimpleNamespace(msg_queue=queue.Queue())
    monkeypatch.setattr(prereq_launch, "ElevatedConsole",
                        lambda args, cwd=None: (_ for _ in ()).throw(
                            OSError("no shell32")))
    popen = []
    monkeypatch.setattr(subprocess, "Popen", lambda argv: popen.append(argv))
    app_module.App._run_install_prereqs_win(
        fake, os.path.join("C:" + os.sep, "PAD", "install_prerequisites.ps1"),
        True)
    assert popen and popen[0][-1].endswith(" -WslOnly'")


# ------------------------------------------------------- the strip's hints

def test_hints_point_at_the_apps_own_linux(monkeypatch):
    monkeypatch.setattr(prereqs.sys, "platform", "win32")
    monkeypatch.setattr(prereqs, "_virtualization_disabled", lambda: False)
    monkeypatch.setattr(prereqs, "_wsl_restart_pending", lambda: False)
    monkeypatch.setattr(runtime, "available", lambda: True)
    monkeypatch.setattr(prereqs, "_wsl_status_ok", lambda: True)
    msg, hint = prereqs._diagnose_wsl_unusable()
    assert "app's own Linux" in hint and "no Ubuntu needed" in hint
    assert "No restart" in hint
    monkeypatch.setattr(prereqs, "_wsl_status_ok", lambda: False)
    msg, hint = prereqs._diagnose_wsl_unusable()
    assert msg == "WSL is not installed on this machine."
    assert "sets up WSL2" in hint and "app's own Linux" in hint
    # a build with no image keeps the Ubuntu route's words
    monkeypatch.setattr(runtime, "available", lambda: False)
    msg, hint = prereqs._diagnose_wsl_unusable()
    assert "installs WSL2 + Ubuntu" in hint


# ------------------------------------------------- the Windows installer

def test_installer_offers_wsl2_ticked_and_only_without_it():
    iss = ISS.read_text(encoding="utf-8")
    [task] = [ln for ln in iss.splitlines() if ln.startswith('Name: "setupwsl"')]
    assert "Check: WslNeedsSetup" in task
    assert "unchecked" not in task, "the WSL2 task must be ticked by default"
    assert "RegKeyExists(HKLM, 'SYSTEM\\CurrentControlSet\\Services\\WslService')" in iss
    assert "LxssManager" in iss
    # the in-app updater installs silently: never a Windows feature then
    assert "not WizardSilent()" in iss
    assert "-WslOnly -Unattended" in iss
    assert "WslRestartDue := ResultCode = 3010" in iss
    assert "function NeedRestart(): Boolean;" in iss
    # Run from the script's own [Files] entry: Inno asks NeedRestart as soon
    # as the files are copied, before ssPostInstall, so a step run there was
    # never offered its restart (measured on a test build)
    [entry] = [ln for ln in iss.splitlines()
               if ln.startswith('Source: "install_prerequisites.ps1"')]
    assert entry.endswith("AfterInstall: SetUpWslIfChosen")
    assert "procedure CurStepChanged" not in iss


def test_wsl_only_runs_before_the_manufacturer_menu():
    ps1 = PS1.read_text(encoding="utf-8")
    assert "[switch]$WslOnly" in ps1 and "[switch]$Unattended" in ps1
    assert ps1.index("if ($WslOnly) {") < ps1.index('$pick = Read-Host')
    # ...and after the admin check, which it needs
    assert ps1.index("IsInRole(") < ps1.index("if ($WslOnly) {")
    body = ps1[ps1.index("function Install-WslPlatform"):
               ps1.index("if ($WslOnly) {")]
    assert "--install --no-distribution" in body
    assert "-d Ubuntu" not in body and "Ubuntu-24.04" not in body


# A harness that runs the REAL Install-WslPlatform, lifted out of the script
# by PowerShell's own parser, against stand-ins for wsl.exe, dism.exe and the
# machine facts it reads.  Nothing here touches this PC's WSL.
HARNESS = r"""
param([string]$Ps1, [string]$Spec, [string]$Marker)
$cfg = @{}
foreach ($kv in ($Spec -split ';')) { $k, $v = $kv -split '=', 2; $cfg[$k] = $v }
$ast = [System.Management.Automation.Language.Parser]::ParseFile($Ps1, [ref]$null, [ref]$null)
$want = @('Install-WslPlatform', 'Write-Step', 'Write-OK', 'Write-Installed',
          'Write-FAIL', 'Write-SKIP', 'Write-VirtualizationBanner',
          'Test-VmPlatformOn', 'Get-WslFeatureState', 'Get-WslFeaturesOff',
          'Test-HypervisorOff', 'Get-HypervisorFailure', 'Set-RestartMarker',
          'Enable-WslFeaturesDirect', 'Enable-Hypervisor',
          'Write-WindowsRepairSteps')
foreach ($f in $ast.FindAll({ param($n) $n -is [System.Management.Automation.Language.FunctionDefinitionAst] }, $true)) {
    if ($want -contains $f.Name) { . ([scriptblock]::Create($f.Extent.Text)) }
}
$script:results = @()
$script:RestartMarker = $Marker
$global:calls = @()
$global:statusAsked = 0
function Test-VirtualizationDisabled { return ($cfg['virt'] -eq '1') }
function Test-WslFeatureEnabled { return ($cfg['feature'] -eq '1') }
function Get-Service { if ($cfg['vmp'] -ne '0') { 'vmcompute' } }
function Get-BootSessionId { return 'BOOT42' }
# state = what Windows says of the features; state_install / state_dism = what
# it says once `wsl --install` / DISM has run (PAD-2316)
$global:state = $cfg['state']
function Get-WindowsOptionalFeature {
    [CmdletBinding()] param([switch]$Online, $FeatureName)
    if ($global:state) { [pscustomobject]@{ State = $global:state } }
}
function Get-CimInstance {
    [CmdletBinding()] param([Parameter(Position = 0)]$ClassName)
    [pscustomobject]@{
        HypervisorPresent = ($cfg['hyp'] -ne '0')
        VirtualizationFirmwareEnabled = $true
        LastBootUpTime = (Get-Date)
    }
}
function Get-WinEvent {
    [CmdletBinding()] param($MaxEvents, $FilterHashtable)
    [pscustomobject]@{ Message = 'Hypervisor launch failed: reason 42' }
}
function bcdedit.exe {
    $global:calls += "bcdedit $($args -join ' ')"
    $global:LASTEXITCODE = [int]$cfg['bcd']
}
function wsl {
    $a = $args -join ' '
    $global:calls += "wsl $a"
    Write-Output "wsl.exe says something about $a"
    if ($a -eq '--status') {
        $global:statusAsked++
        $global:LASTEXITCODE = [int]($(if ($global:statusAsked -eq 1) { $cfg['status'] } else { $cfg['after'] }))
    } elseif ($a -eq '--help') {
        if ($cfg['help'] -eq 'new') { Write-Output '  --install --no-distribution --web-download' }
        else { Write-Output '  --install -d --no-launch' }
        $global:LASTEXITCODE = 0
    } elseif ($a -like '--install*--web-download') {
        $global:LASTEXITCODE = [int]$cfg['web']
    } elseif ($a -like '--install*') {
        $global:LASTEXITCODE = [int]$cfg['install']
        if ($cfg['state_install']) { $global:state = $cfg['state_install'] }
    } else { $global:LASTEXITCODE = 0 }
}
function dism.exe {
    $global:calls += "dism $($args -join ' ')"
    Write-Output "dism output"
    $global:LASTEXITCODE = [int]$cfg['dism']
    if ($cfg['state_dism']) { $global:state = $cfg['state_dism'] }
}
$script:WslSetupCode = -1
Install-WslPlatform | Out-Null
"CODE=$script:WslSetupCode"
foreach ($c in $global:calls) { "CALL=$c" }
"MARKER=" + (Test-Path -LiteralPath $Marker)
if (Test-Path -LiteralPath $Marker) { "MARKERTEXT=" + (Get-Content -LiteralPath $Marker | Select-Object -First 1)
    "MARKERWHAT=" + (Get-Content -LiteralPath $Marker | Select-Object -Skip 1 -First 1) }
"""


def _powershell():
    return shutil.which("powershell") or shutil.which("pwsh")


def _run_setup(tmp_path, marker_text=None, **cfg):
    base = dict(status="1", after="1", virt="0", feature="0", vmp="1", help="new",
                install="0", web="1", dism="0", hyp="1", bcd="0", state="")
    base.update(cfg)
    harness = tmp_path / "harness.ps1"
    harness.write_text(HARNESS, encoding="utf-8")
    marker = tmp_path / "pending.txt"
    if marker_text is not None:
        marker.write_text(marker_text, encoding="utf-8")
    r = subprocess.run(
        [_powershell(), "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
         str(harness), "-Ps1", str(PS1),
         "-Spec", ";".join("%s=%s" % kv for kv in base.items()),
         "-Marker", str(marker)],
        capture_output=True, text=True, timeout=120,
        stdin=subprocess.DEVNULL)
    assert r.returncode == 0, r.stderr
    out = r.stdout.splitlines()
    code = [ln for ln in out if ln.startswith("CODE=")]
    assert code, r.stdout + r.stderr
    calls = [ln[5:] for ln in out if ln.startswith("CALL=")]
    has_marker = "MARKER=True" in out
    text = next((ln[11:] for ln in out if ln.startswith("MARKERTEXT=")), None)
    # what waits on the restart (marker line 2) and the window's text
    _run_setup.what = next((ln[11:] for ln in out
                            if ln.startswith("MARKERWHAT=")), None)
    _run_setup.said = " ".join(r.stdout.split())
    return int(code[0][5:]), calls, has_marker, text


needs_ps = pytest.mark.skipif(_powershell() is None,
                              reason="PowerShell not available")


@needs_ps
def test_setup_wsl_status_ok_but_feature_off_installs(tmp_path):
    """PAD-1564: the Store's WSL answers --status with the Virtual Machine
    Platform off.  That is not "already set up": the install runs, and with
    the service still absent after it, a restart is what is due."""
    code, calls, marker, _ = _run_setup(tmp_path, status="0", after="0",
                                        vmp="0", install="0")
    assert "wsl --install --no-distribution" in calls
    assert code == 3010 and marker


def test_setup_wsl_already_on(tmp_path):
    code, calls, marker, _ = _run_setup(tmp_path, marker_text="OLD",
                                        status="0")
    assert code == 0 and calls == ["wsl --status"] and not marker


@needs_ps
def test_setup_wsl_firmware_off_installs_nothing(tmp_path):
    code, calls, marker, _ = _run_setup(tmp_path, virt="1")
    assert code == 2 and calls == ["wsl --status"] and not marker


@needs_ps
def test_setup_wsl_waiting_on_this_boots_restart(tmp_path):
    code, calls, marker, _ = _run_setup(tmp_path, marker_text="BOOT42",
                                        feature="1")
    assert code == 3010 and calls == ["wsl --status"] and marker


@needs_ps
def test_setup_wsl_installs_with_no_distro_and_asks_for_restart(tmp_path):
    code, calls, marker, text = _run_setup(tmp_path)
    assert code == 3010
    assert "wsl --install --no-distribution" in calls
    assert not any("dism" in c for c in calls)
    assert not any("-d " in c for c in calls), "no distro is installed"
    assert marker and text == "BOOT42"


@needs_ps
def test_setup_wsl_ready_without_a_restart(tmp_path):
    code, calls, marker, _ = _run_setup(tmp_path, marker_text="OLD",
                                        after="0")
    assert code == 0 and not marker


@needs_ps
def test_setup_wsl_store_blocked_retries_web_download(tmp_path):
    code, calls, marker, _ = _run_setup(tmp_path, install="1", web="0")
    assert code == 3010
    assert "wsl --install --no-distribution --web-download" in calls
    assert not any("dism" in c for c in calls)


@needs_ps
def test_setup_wsl_old_wsl_exe_switches_the_features_on(tmp_path):
    code, calls, marker, _ = _run_setup(tmp_path, help="old", dism="3010")
    assert code == 3010
    assert not any(c.startswith("wsl --install") for c in calls)
    dism = [c for c in calls if c.startswith("dism")]
    assert len(dism) == 2
    assert "Microsoft-Windows-Subsystem-Linux" in dism[0]
    assert "VirtualMachinePlatform" in dism[1]
    assert "wsl --update" in calls


@needs_ps
def test_setup_wsl_failure_leaves_no_restart_marker(tmp_path):
    code, calls, marker, _ = _run_setup(tmp_path, marker_text="OLD",
                                        install="1", web="1", dism="5")
    assert code == 1 and not marker


# --- PAD-2316: "successful, restart", and after the restart still off --------

def _dism(calls):
    return [c for c in calls if c.startswith("dism")]


def _launch(calls):
    return [c for c in calls if c.startswith("bcdedit")]


@needs_ps
def test_success_that_left_the_feature_off_goes_on_to_dism(tmp_path):
    code, calls, marker, _ = _run_setup(
        tmp_path, vmp="0", state="Disabled", dism="3010",
        state_dism="EnablePending")
    assert "wsl --install --no-distribution" in calls
    assert len(_dism(calls)) == 2
    assert code == 3010 and marker and _run_setup.what == "features"


@needs_ps
def test_a_feature_that_stays_off_is_not_called_installed(tmp_path):
    code, calls, marker, _ = _run_setup(tmp_path, vmp="0", state="Disabled")
    assert _dism(calls)
    assert code == 1 and not marker
    assert "VirtualMachinePlatform" in _run_setup.said


@needs_ps
@pytest.mark.parametrize("mark", ["BOOT41", "BOOT41\nfeatures\n"])
def test_a_restart_that_undid_the_feature_is_not_repeated(tmp_path, mark):
    code, calls, marker, text = _run_setup(
        tmp_path, marker_text=mark, vmp="0", state="Disabled", dism="3010",
        state_install="EnablePending", state_dism="EnablePending")
    assert not any(c.startswith("wsl --install") for c in calls)
    assert len(_dism(calls)) == 2
    assert code == 3010 and text == "BOOT42"
    assert _run_setup.what == "features-direct"


@needs_ps
def test_undone_twice_stops_with_the_repair_steps(tmp_path):
    code, calls, marker, _ = _run_setup(
        tmp_path, marker_text="BOOT41\nfeatures-direct\n", vmp="0",
        state="Disabled", dism="3010", state_dism="EnablePending")
    assert code == 1 and not marker
    assert not _dism(calls) and "/restorehealth" in _run_setup.said


@needs_ps
def test_still_pending_after_a_restart_waits_on_windows_update(tmp_path):
    code, calls, marker, text = _run_setup(
        tmp_path, marker_text="BOOT41", vmp="0", state="EnablePending")
    assert code == 3010 and text == "BOOT42"
    assert calls == ["wsl --status"]
    assert "Windows Update" in _run_setup.said


@needs_ps
def test_hyper_v_on_with_the_platform_off_is_not_already_set_up(tmp_path):
    """Hyper-V brings the same vmcompute service."""
    code, calls, marker, _ = _run_setup(
        tmp_path, status="0", after="0", state="Disabled",
        state_install="EnablePending")
    assert "wsl --install --no-distribution" in calls
    assert code == 3010 and marker


@needs_ps
def test_hypervisor_off_is_switched_on_with_one_restart(tmp_path):
    code, calls, marker, text = _run_setup(
        tmp_path, status="0", state="Enabled", feature="1", hyp="0")
    assert _launch(calls) == ["bcdedit /set hypervisorlaunchtype auto"]
    assert not any("--install" in c for c in calls) and not _dism(calls)
    assert code == 3010 and text == "BOOT42"
    assert _run_setup.what == "hypervisor"


@needs_ps
def test_hypervisor_waiting_on_this_boots_restart_is_left_alone(tmp_path):
    code, calls, marker, _ = _run_setup(
        tmp_path, marker_text="BOOT42\nhypervisor\n", status="0",
        state="Enabled", feature="1", hyp="0")
    assert code == 3010 and calls == ["wsl --status"] and marker


@needs_ps
def test_hypervisor_still_off_after_the_restart_says_why(tmp_path):
    code, calls, marker, text = _run_setup(
        tmp_path, marker_text="BOOT41\nhypervisor\n", status="0",
        state="Enabled", feature="1", hyp="0")
    assert code == 1
    assert "Hypervisor launch failed: reason 42" in _run_setup.said
    # kept: the app goes on naming the real reason
    assert text == "BOOT41" and _run_setup.what == "hypervisor"


@needs_ps
def test_a_refused_hypervisor_change_is_a_failure(tmp_path):
    code, calls, marker, _ = _run_setup(
        tmp_path, status="0", state="Enabled", feature="1", hyp="0", bcd="1")
    assert code == 1 and not marker


@needs_ps
def test_enabled_but_dead_after_a_restart_asks_for_no_other(tmp_path):
    code, calls, marker, _ = _run_setup(
        tmp_path, marker_text="BOOT41", state="Enabled", feature="1")
    assert code == 1 and not marker
    assert calls.count("wsl --status") == 3      # the last one is shown
    assert "still cannot start" in _run_setup.said


def test_routes_and_texts_for_a_hypervisor_that_is_off(monkeypatch):
    for state in ("absent", "ready"):
        _machine(monkeypatch, True, state)
        monkeypatch.setattr(prereqs, "_hypervisor_off", lambda: True)
        fake = _fake_app(missing=("debugfs",))
        assert fake._install_route_win()[0] == R.ROUTE_WSL
    args = (["debugfs"], "absent", True)
    assert R.pick_route(*args, hypervisor_off=True,
                        restart_pending=True) != R.ROUTE_WSL
    off = R.wsl_setup_text(["debugfs"], hypervisor_off=True)
    assert "Switch it on now?" in off and "one restart" in off
    assert "installs the app's own Linux" in off
    assert "Nothing has to be installed again" in R.wsl_setup_text(
        ["debugfs"], hypervisor_off=True, has_linux=True)
    tried = R.wsl_setup_text(["debugfs"], hypervisor_off=True, tried=True)
    assert "still did not start" in tried and "one restart" not in tried
    # Stern: the one missing row is WSL2 itself
    alone = R.wsl_setup_text(["WSL2"], hypervisor_off=True)
    assert "is switched off.\n" in alone and "and WSL2" not in alone


# --- PAD-1966: a stuck WSL is restarted, not reinstalled ---------------------

def _stuck_machine(monkeypatch, kinds, ours=True):
    """WSL set up; each wsl_rescue.probe answers the next of *kinds*."""
    _machine(monkeypatch, True, "ready")
    answers = list(kinds)
    probed = []

    def probe(distro=None, timeout=None):
        probed.append((distro, timeout))
        return answers.pop(0), "HCS_E_CONNECTION_TIMEOUT"

    monkeypatch.setattr(wsl_rescue, "probe", probe)
    monkeypatch.setattr(runtime, "wsl_distro",
                        lambda runner=None: "PAD-Runtime" if ours else None)
    return probed


def test_a_stuck_wsl_routes_to_a_restart(monkeypatch):
    probed = _stuck_machine(monkeypatch, ["stuck"])
    fake = _fake_app(missing=("Docker", "7z"))
    route, rows, _ = fake._install_route_win()
    assert route == R.ROUTE_RESTART and rows == ["Docker", "7z"]
    assert fake._install_restart == ("stuck", "PAD-Runtime",
                                     "HCS_E_CONNECTION_TIMEOUT")
    assert probed[0][0] == "PAD-Runtime"


def test_an_extract_failure_checks_wsl_with_a_green_list(monkeypatch):
    """The list's passes are remembered, so it can be all green while the
    Extract just failed on a stuck WSL: Install Missing still checks."""
    _stuck_machine(monkeypatch, ["stuck"])
    fake = _fake_app(missing=())
    assert fake._install_route_win()[0] == R.ROUTE_SCRIPT     # not asked
    wsl_rescue.remember_failure()
    assert fake._install_route_win()[0] == R.ROUTE_RESTART
    # ...and once WSL answers again, the remembered failure is dropped
    _stuck_machine(monkeypatch, ["ok"])
    wsl_rescue.remember_failure()
    assert fake._install_route_win()[0] == R.ROUTE_SCRIPT
    assert wsl_rescue.failed_recently() is False


def test_wsl_status_with_no_answer_still_checks_the_start(monkeypatch):
    """wsl --status timing out is not "no WSL": it is likely the stuck
    WSL itself."""
    _stuck_machine(monkeypatch, ["stuck"])
    monkeypatch.setattr(prereqs, "_wsl_status_ok", lambda: None)
    fake = _fake_app(missing=("Docker",))
    assert fake._install_route_win()[0] == R.ROUTE_RESTART


def test_the_users_own_linux_failing_is_a_restart_too(monkeypatch):
    """PAD-2594: a PC on its own distro gets the restart as well, unless
    there is no Linux to start: that goes to the installer."""
    _stuck_machine(monkeypatch, ["broken", "broken"], ours=False)
    fake = _fake_app(missing=("Docker",))
    monkeypatch.setattr(wsl_rescue, "restart_can_help", lambda err="": True)
    assert fake._install_route_win()[0] == R.ROUTE_RESTART
    monkeypatch.setattr(wsl_rescue, "restart_can_help", lambda err="": False)
    assert fake._install_route_win()[0] == R.ROUTE_SCRIPT


def test_restart_question_for_the_users_own_linux_offers_no_reinstall():
    text = R.restart_text(["WSL2"], False, None, "Wsl/E_FAIL")
    assert text.startswith("This PC's own Linux in WSL did not start (Wsl/E_FAIL).")
    assert "this app installed" not in text and "reinstall" not in text


def test_the_question_in_a_run_says_what_each_answer_does():
    write = R.run_restart_text(False, None, "Wsl/E_FAIL")
    assert "Everything running in WSL stops, including the emulators" in write
    assert "this Write carries on" in write and "off the card" in write
    ours = R.run_restart_text(False, "PAD-Runtime", "x", extract=True)
    assert "the Extract cannot finish" in ours and "reinstall" not in ours


def test_restart_question_never_says_reinstall_when_stuck():
    text = R.restart_text(["Docker"], True, "PAD-Runtime", "no answer in 30 s")
    assert "Restart WSL now?" in text and "does not need reinstalling" in text
    assert "offers to reinstall" not in text
    assert "Docker shows as missing only because it did not start." in text
    broken = R.restart_text(["Docker", "7z"], False, "PAD-Runtime", "bad")
    assert "offers to reinstall" in broken and "show as missing" in broken
    # only an Extract failed: no rows to name
    bare = R.restart_text([], True, None, "HCS_E_CONNECTION_TIMEOUT")
    assert bare.startswith("WSL is stuck: WSL's Linux did not start "
                           "(HCS_E_CONNECTION_TIMEOUT). WSL's Linux does not")
    assert "missing" not in bare


def _restart_run(monkeypatch, kinds, restarted=True, answer=True):
    probed = _stuck_machine(monkeypatch, kinds)
    fake = _fake_app(missing=("Docker",))
    fake._install_route_win()
    monkeypatch.setattr(app_module.threading, "Thread", _Threads)
    asked = []
    monkeypatch.setattr(app_module.messagebox, "askyesno",
                        lambda t, m: asked.append(m) or answer)
    restarts = []
    monkeypatch.setattr(wsl_rescue, "restart_wsl",
                        lambda say, who="": restarts.append(1) or restarted)
    monkeypatch.setattr(runtime, "invalidate", lambda: None)
    repairs = []
    fake._install_runtime_from_prereqs = lambda repair=False: repairs.append(
        repair)
    monkeypatch.setattr(prereqs, "_wsl_silent", ("x", "y"))
    monkeypatch.setattr(prereqs, "_wsl_boot_wait_failed", True)
    app_module.App._offer_install_route_win(
        fake, R.ROUTE_RESTART, ["Docker"], "", "s.ps1")
    out = _drain(fake)
    for m in out:                       # run the queued UI calls
        if isinstance(m, UiCallMsg):
            m.fn()
    logs = [m.text for m in out if isinstance(m, LogMsg)]
    return fake, asked, restarts, repairs, logs, probed


def test_restart_then_ok_rechecks(monkeypatch):
    fake, asked, restarts, repairs, logs, probed = _restart_run(
        monkeypatch, ["stuck", "ok"])
    assert restarts == [1] and repairs == [] and fake.rechecks == 1
    assert probed[-1][1] == wsl_rescue.AFTER_RESTART_TIMEOUT
    assert prereqs._wsl_silent is None
    assert any("starts again" in t for t in logs)


def test_restart_declined_does_nothing(monkeypatch):
    fake, asked, restarts, repairs, logs, _ = _restart_run(
        monkeypatch, ["stuck"], answer=False)
    assert asked and restarts == [] and fake.rechecks == 0


def test_still_stuck_after_restart_says_restart_windows(monkeypatch):
    fake, _, _, repairs, logs, _ = _restart_run(monkeypatch,
                                                ["stuck", "stuck"])
    assert repairs == [] and fake.rechecks == 1
    assert any("Restart Windows" in t for t in logs)


def test_still_broken_after_restart_offers_the_reinstall(monkeypatch):
    fake, _, _, repairs, logs, _ = _restart_run(monkeypatch,
                                                ["broken", "broken"])
    assert repairs == [True]


def test_forced_ensure_asks_then_replaces(monkeypatch):
    from pinball_decryptor.webui import runtime_prompt
    monkeypatch.setattr(runtime, "status",
                        lambda refresh=False: ("ready", "fine"))
    installs = []
    monkeypatch.setattr(runtime, "install",
                        lambda **kw: installs.append(kw.get("replace")))
    said = []
    assert runtime_prompt.ensure(said.append, ask=lambda: False,
                                 force=True) == "ready"
    assert installs == []
    assert runtime_prompt.ensure(said.append, ask=lambda: True,
                                 force=True) == "ready"
    assert installs == [True]
    # without force a ready runtime is left alone, as before
    assert runtime_prompt.ensure(said.append, ask=lambda: True) == "ready"
    assert installs == [True]
