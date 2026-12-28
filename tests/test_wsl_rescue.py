"""PAD-1966: a stuck WSL is told apart from a broken Linux, and every message
points at Install Missing (on every manufacturer), never at the Stern
Emulate tab's Fix setup button.  Nothing here runs wsl.exe."""

import subprocess
import types

import pytest

from pinball_decryptor.core import executor as core_executor
from pinball_decryptor.core import (prereqs, runtime, startup_watch,
                                    wsl_rescue, wsl_up)
from pinball_decryptor.plugins.jjp import pipeline as jjp_pipeline

HCS = ("The operation timed out because a response was not received from the "
       "virtual machine or container.\nError code: Wsl/Service/"
       "CreateInstance/HCS_E_CONNECTION_TIMEOUT\n")


@pytest.fixture(autouse=True)
def _no_remembered_failure(monkeypatch, tmp_path):
    monkeypatch.setattr(wsl_rescue, "_MARK", str(tmp_path / "wsl-failed"))


# --- telling stuck from broken ----------------------------------------------

@pytest.mark.parametrize("err,reason", [
    (HCS, "HCS_E_CONNECTION_TIMEOUT"),
    ("H\x00C\x00S\x00_E_CONNECTION_TIMEOUT", "HCS_E_CONNECTION_TIMEOUT"),
    ("Command timed out after 30s", "no answer in 30 s"),
    ("The distribution failed to start.\nError code: Wsl/E_FAIL", ""),
    ("", ""),
])
def test_stuck_reason(err, reason):
    assert wsl_rescue.stuck_reason(err) == reason
    assert wsl_rescue.is_stuck(err) is bool(reason)


def test_stuck_text_never_says_reinstall_and_names_install_missing():
    text = wsl_rescue.stuck_text("PAD-Runtime", HCS)
    assert "WSL itself is stuck" in text
    assert "does not need reinstalling" in text
    assert "Install Missing" in text and "Fix setup" not in text


def test_broken_text_offers_the_reinstall_only_after_a_restart():
    text = wsl_rescue.broken_text(
        "PAD-Runtime", "Error code: Wsl/Service/E_FAIL")
    assert "PAD-Runtime" in text and "Install Missing" in text
    assert "restarts WSL" in text and "Fix setup" not in text
    assert "Wsl/Service/E_FAIL" in text


def _ran(code=0, out="", err=""):
    return subprocess.CompletedProcess([], code, stdout=out, stderr=err)


@pytest.mark.parametrize("result,kind", [
    (_ran(0, "ok\n"), "ok"),
    (_ran(1, "", HCS), "stuck"),
    (_ran(1, "", "Error code: Wsl/E_FAIL"), "broken"),
    (subprocess.TimeoutExpired("wsl.exe", 30), "stuck"),
    (OSError("no wsl.exe"), "broken"),
])
def test_probe(monkeypatch, result, kind):
    argv = []

    def run(a, **kw):
        argv.append(a)
        if isinstance(result, BaseException):
            raise result
        return result

    monkeypatch.setattr(wsl_rescue.subprocess, "run", run)
    assert wsl_rescue.probe("PAD-Runtime")[0] == kind
    assert argv[0][:3] == ["wsl.exe", "-d", "PAD-Runtime"]


def test_restart_uses_the_ladder_then_the_elevated_service(monkeypatch):
    said = []
    monkeypatch.setattr(startup_watch, "restart_wsl",
                        lambda run=None, say=None, who="": False)
    calls = []
    monkeypatch.setattr(wsl_rescue, "_restart_service_elevated",
                        lambda run: calls.append(1) or _ran(0))
    assert wsl_rescue.restart_wsl(said.append) is True
    assert calls == [1] and said[-1] == "Install Missing: WSL's service restarted."
    monkeypatch.setattr(startup_watch, "restart_wsl",
                        lambda run=None, say=None, who="": True)
    calls.clear()
    assert wsl_rescue.restart_wsl(said.append) is True and calls == []


def test_startup_watch_lines_name_who_restarted():
    said = []

    def run(argv, timeout):
        return _ran(0)

    assert startup_watch.restart_wsl(run, said.append, who="Install Missing")
    assert said and all(s.startswith("Install Missing: ") for s in said)


# --- the Extract message (every plugin funnels into this) -------------------

@pytest.fixture
def no_vm_fault(monkeypatch):
    monkeypatch.setattr(prereqs, "vm_platform_reason", lambda: "")


def test_extract_message_for_a_stuck_wsl(monkeypatch, no_vm_fault):
    monkeypatch.setattr(runtime, "wsl_distro", lambda runner=None: "PAD-Runtime")
    exc = types.SimpleNamespace(output=HCS)
    text = core_executor.wsl_unavailable_text(exc)
    assert "WSL itself is stuck" in text and "Install Missing" in text
    assert "Fix setup" not in text and "reinstalls" not in text
    assert wsl_rescue.failed_recently()           # Install Missing checks


def test_the_remembered_failure_is_dropped_and_ages_out(monkeypatch):
    wsl_rescue.remember_failure()
    assert wsl_rescue.failed_recently()
    monkeypatch.setattr(wsl_rescue, "_MARK_AGE", -1)
    assert not wsl_rescue.failed_recently()
    wsl_rescue.remember_failure(False)
    monkeypatch.setattr(wsl_rescue, "_MARK_AGE", 3600)
    assert not wsl_rescue.failed_recently()


def test_extract_message_for_a_broken_runtime(monkeypatch, no_vm_fault):
    # a PC with WSL and a Linux in it, wherever the test runs (PAD-2594 asks)
    monkeypatch.setattr(wsl_rescue.shutil, "which", lambda name: name)
    monkeypatch.setattr(wsl_up, "registered_distros",
                        lambda: {"pad-runtime": "{1}"})
    monkeypatch.setattr(runtime, "wsl_distro", lambda runner=None: "PAD-Runtime")
    text = core_executor.wsl_unavailable_text(
        RuntimeError("Error code: Wsl/E_FAIL"))
    assert "PAD-Runtime" in text and "Install Missing" in text
    assert "Fix setup" not in text


# --- the prerequisite rows ---------------------------------------------------

def test_a_stuck_runtime_row_says_restart_not_reinstall(monkeypatch):
    monkeypatch.setattr(runtime, "wsl_distro", lambda runner=None: "PAD-Runtime")
    msg, hint = prereqs._diagnose_wsl_stuck(HCS)
    assert msg.startswith("WSL is stuck: PAD-Runtime did not start")
    assert "Install Missing" in hint and "does not need reinstalling" in hint


# --- JJP: one line, not a NOT FOUND per tool -----------------------------

def test_install_missing_tail_is_left_out_when_every_row_says_it():
    assert jjp_pipeline._install_missing_tail(
        [("WSL2", "WSL is stuck... Click 'Install Missing' above the tabs")]) == ""
    tail = jjp_pipeline._install_missing_tail([("7z", "not found")])
    assert "Install Missing" in tail and "main screen" not in tail


def test_jjp_diagnostics_say_once_the_linux_did_not_start(monkeypatch):
    from pinball_decryptor.plugins.jjp.executor import WslExecutor
    monkeypatch.setattr(runtime, "wsl_distro", lambda runner=None: "PAD-Runtime")
    ex = WslExecutor.__new__(WslExecutor)

    def run(cmd, timeout=None, **kw):
        e = RuntimeError("Command failed")
        e.output = HCS
        raise e

    ex.run = run
    logged = []
    fake = types.SimpleNamespace(executor=ex,
                                 log=lambda m, tag="info": logged.append(m))
    assert jjp_pipeline.DecryptionPipeline._diag_linux_started(fake) is False
    assert logged == ["  Tools: not checked, PAD-Runtime did not start "
                      "(WSL is stuck: HCS_E_CONNECTION_TIMEOUT)."]


# ---------------------------------------------------------------------------
# PAD-1966: the message names Install Missing, which sits in the Prerequisites
# strip; the strip only shows while a row is red.  A failed Extract turns its
# missing rows red, so the button is there when the message points at it.
# ---------------------------------------------------------------------------
def _strip_app(rows, results=None):
    import types
    from pinball_decryptor.app import App
    store = {"prereqs": [{"name": n, "state": "ok", "message": "", "hint": ""}
                         for n in rows]}
    calls = []

    def set_prereq_result(name, ok, message, hint=None):
        calls.append((name, ok, message, hint))
        for r in store["prereqs"]:
            if r["name"] == name:
                r["state"] = "ok" if ok else "missing"

    window = types.SimpleNamespace(
        ctx=types.SimpleNamespace(store=types.SimpleNamespace(
            get=lambda ns, key: store[key])),
        set_prereq_result=set_prereq_result)
    fake = types.SimpleNamespace(window=window)
    if results is not None:
        fake._prereq_results = results
    return App._show_failed_prereqs.__get__(fake), fake, store, calls


def test_failed_extract_turns_its_missing_rows_red():
    from pinball_decryptor.core.prereqs import PrerequisiteResult
    old = PrerequisiteResult("WSL2", True, "WSL2 available", "why",
                             "Install WSL")
    show, fake, store, calls = _strip_app(
        ["WSL2", "Docker"], {"WSL2": old})
    summary = ("[Extract] Missing prerequisites: WSL2\n"
               "  WSL2: WSL2 not available: WSL itself is stuck (x). "
               "Click 'Install Missing' above the tabs to restart WSL.")
    assert show(summary) == ["WSL2"]
    assert [r["state"] for r in store["prereqs"]] == ["missing", "ok"]
    name, ok, message, hint = calls[0]
    assert not ok and message.startswith("WSL2 not available: WSL itself")
    assert hint == "Install WSL"
    # Install Missing reads the same results: the row now reads failed
    assert fake._prereq_results["WSL2"].ok is False
    assert fake._prereq_results["WSL2"].reason == "why"


def test_other_failures_and_unknown_rows_leave_the_strip_alone():
    show, _fake, store, calls = _strip_app(["WSL2"])
    assert show("Extract failed: the image is not a JJP card") == []
    assert show("Missing prerequisites: foo\n  foo: not here") == []
    assert calls == [] and store["prereqs"][0]["state"] == "ok"
