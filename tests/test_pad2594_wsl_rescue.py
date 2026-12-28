"""PAD-2594: WSL stops answering in the middle of a run.  The app asks to
restart it and the same run carries on; a Write that goes on without it says
at the end which files never reached the card.  Nothing here runs wsl.exe."""

import os
import queue
import tempfile
import threading
import types

import pytest

from pinball_decryptor import app as app_module
from pinball_decryptor.core import (executor as core_executor, ext4_grow,
                                    not_written, prereqs, runtime,
                                    startup_watch, wsl_rescue, wsl_up)
from pinball_decryptor.plugins.bof import executor as bof
from pinball_decryptor.plugins.jjp import executor as jjp
from pinball_decryptor.plugins.jjp import pipeline as jjp_pipeline
from pinball_decryptor.plugins.spooky import executor as spooky
from pinball_decryptor.plugins.stern import engine

FAULT = "Catastrophic failure\nError code: Wsl/Service/CreateInstance/E_UNEXPECTED"
MAKERS = [core_executor, bof, jjp, spooky]
REAL_RUN = {mod: mod.WslExecutor.run for mod in MAKERS}


@pytest.fixture
def pc(monkeypatch, tmp_path):
    """A PC on its own default Linux, dead until WSL is restarted."""
    pc = types.SimpleNamespace(up=False, cured=True, answer=True, asked=[],
                               restarts=0, running=True, said=[], heals=False)

    def probe(distro=None, timeout=30):
        pc.up = pc.up or pc.heals
        return ("ok", "") if pc.up else ("broken", FAULT)

    def restart(say=None, who="", run=None):
        pc.restarts += 1
        pc.up = pc.cured
        return True

    def run(self, cmd, timeout=120):
        if not pc.up:
            raise core_executor.CommandError(cmd, 1, FAULT)
        return "ok\n"

    def ask(kind, distro, why):
        pc.asked.append((kind, distro, why))
        return pc.answer

    monkeypatch.setattr(wsl_rescue, "_MARK", str(tmp_path / "wsl-failed"))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))    # never this PC's own .wslconfig
    monkeypatch.setattr(wsl_rescue, "_asker", None)
    monkeypatch.setattr(wsl_rescue, "probe", probe)
    monkeypatch.setattr(wsl_rescue.shutil, "which", lambda name: name)
    monkeypatch.setattr(startup_watch, "restart_wsl", restart)
    monkeypatch.setattr(wsl_up, "registered_distros", lambda: {"ubuntu": "{1}"})
    monkeypatch.setattr(prereqs, "vm_platform_reason", lambda: "")
    monkeypatch.setattr(runtime, "wsl_distro", lambda runner=None: None)
    monkeypatch.setattr(runtime, "invalidate", lambda: None)
    monkeypatch.setattr(runtime, "ui_thread_check", lambda: False)
    for mod in MAKERS:
        monkeypatch.setattr(mod.WslExecutor, "run", run)
    wsl_rescue.set_asker(ask, active=lambda: pc.running, say=pc.said.append)
    wsl_rescue.new_run()
    not_written.forget()
    yield pc
    wsl_rescue.new_run()
    not_written.forget()


@pytest.mark.parametrize("mod", MAKERS, ids=lambda m: m.__name__)
def test_yes_restarts_and_the_run_carries_on(pc, mod):
    assert mod.WslExecutor().check_available()[0] is True
    assert pc.asked == [("broken", None, "Wsl/Service/CreateInstance/E_UNEXPECTED")]
    assert pc.restarts == 1 and not wsl_rescue.failed_recently()


@pytest.mark.parametrize("mod", MAKERS, ids=lambda m: m.__name__)
def test_no_is_asked_once_a_run_and_says_what_to_do(pc, mod):
    pc.answer = False
    for _ in range(3):
        ok, text = mod.WslExecutor().check_available()
        assert not ok
    assert len(pc.asked) == 1 and pc.restarts == 0
    assert "E_UNEXPECTED" in text and "Install Missing" in text
    assert "wsl -l -v" not in text and "this app installed" not in text
    assert wsl_rescue.failed_recently()
    wsl_rescue.new_run()
    mod.WslExecutor().check_available()
    assert len(pc.asked) == 2


@pytest.mark.parametrize("err,runs", [
    (FAULT, 2),                                         # Linux never started: nothing ran, so once more is safe
    ("Wsl/Service/CreateVm/HCS/E_FAIL", 2),
    ("timed out after 120 s", 1),                       # it may have done half its work
    ("e2fsck: Bad magic number", 1),
])
@pytest.mark.parametrize("mod", MAKERS, ids=lambda m: m.__name__)
def test_a_command_is_run_again_only_when_linux_never_started(pc, monkeypatch, mod, err, runs):
    ran = []

    def once(self, cmd, *a, **k):
        ran.append(cmd)
        if len(ran) == 1:
            raise mod.CommandError(cmd, 1, err)
        return "done"
    monkeypatch.setattr(mod.WslExecutor, "run", REAL_RUN[mod])
    monkeypatch.setattr(mod.WslExecutor, "_run_once", once)
    if runs == 2:
        assert mod.WslExecutor().run("e2fsck x") == "done"
    else:
        with pytest.raises(mod.CommandError):
            mod.WslExecutor().run("e2fsck x")
    assert len(ran) == runs and pc.restarts == runs - 1


def test_jjps_own_gate_asks_too(pc, monkeypatch):
    monkeypatch.setattr(jjp_pipeline, "loop_unavailable_reason", lambda *a: "")
    rows = jjp_pipeline.check_prerequisites(jjp.WslExecutor())
    assert ("WSL2", True, "Available") in rows and pc.restarts == 1


def test_a_slow_boot_is_not_asked_about(pc):
    pc.heals = True
    assert core_executor.WslExecutor().check_available()[0]
    assert pc.asked == [] and pc.restarts == 0


def test_a_restart_that_does_not_help_is_not_tried_again(pc):
    pc.cured = False
    for _ in range(2):
        assert not core_executor.WslExecutor().check_available()[0]
    assert len(pc.asked) == 1 and pc.restarts == 1
    assert "Restart Windows" in pc.said[-1]


@pytest.mark.parametrize("spoil", ["idle", "ui", "no app", "no linux", "no wsl", "feature"])
def test_not_asked_when_it_could_not_help(pc, monkeypatch, spoil):
    if spoil == "idle":
        pc.running = False
    elif spoil == "ui":
        monkeypatch.setattr(runtime, "ui_thread_check", lambda: True)
    elif spoil == "no app":
        wsl_rescue.set_asker(None)
    elif spoil == "no linux":
        monkeypatch.setattr(wsl_up, "registered_distros", lambda: {})
    elif spoil == "no wsl":
        monkeypatch.setattr(wsl_rescue.shutil, "which", lambda name: None)
    else:
        monkeypatch.setattr(prereqs, "vm_platform_reason", lambda: "switched off")
    assert not core_executor.WslExecutor().check_available()[0]
    assert pc.asked == [] and pc.restarts == 0


def test_a_pc_with_no_linux_is_told_so(pc, monkeypatch):
    monkeypatch.setattr(wsl_up, "registered_distros", lambda: {})
    text = core_executor.wsl_unavailable_text("nothing")
    assert "no Linux set up" in text and "Install Missing" in text


@pytest.mark.parametrize("mod", MAKERS, ids=lambda m: m.__name__)
def test_a_share_is_mounted_again_after_a_restart(pc, monkeypatch, mod):
    pc.up, ran = True, []
    monkeypatch.setattr(mod.WslExecutor, "_unc_mounts", {})
    monkeypatch.setattr(mod.WslExecutor, "run",
                        lambda self, cmd, timeout=0: ran.append(cmd) or "")
    ex = mod.WslExecutor()
    ex.to_exec_path("//nas/pin/a.raw")
    ex.to_exec_path("//nas/pin/b.raw")
    assert len(ran) == 1
    wsl_rescue.restart_wsl()
    ex.to_exec_path("//nas/pin/a.raw")
    assert len(ran) == 2


# --- the app's side ---------------------------------------------------------

def _app(mode="write", builds=False, overnight=False):
    run = lambda on: types.SimpleNamespace(owns_run=lambda: on, active=on)   # noqa: E731
    fake = types.SimpleNamespace(builds=run(builds), overnight=run(overnight),
                                 _active_mode=mode, _cancel_requested=False, asked=[])
    fake._ask_on_ui = lambda title, text: fake.asked.append((title, text)) or True
    fake.ask = types.MethodType(app_module.App._ask_wsl_restart, fake)
    return fake


def test_the_app_asks_and_a_cancel_wins():
    fake = _app()
    assert fake.ask("broken", None, "E_FAIL") is True
    assert fake.asked[0][0] == "Restart WSL" and "this Write carries on" in fake.asked[0][1]
    fake._cancel_requested = True
    assert fake.ask("broken", None, "E_FAIL") is False


@pytest.mark.parametrize("who", ["builds", "overnight"])
def test_a_run_nobody_watches_is_never_asked(who):
    fake = _app(**{who: True})
    assert fake.ask("stuck", None, "x") is False and fake.asked == []


def test_the_wsl_row_goes_red_so_install_missing_is_there(pc):
    pc.answer = False
    core_executor.WslExecutor().check_available()
    rows = [types.SimpleNamespace(name="ffmpeg", where="host"),
            types.SimpleNamespace(name="WSL2", where="wsl")]
    red = []
    fake = types.SimpleNamespace(
        _current_mfr=types.SimpleNamespace(prerequisites=rows), _prereq_results=None,
        window=types.SimpleNamespace(set_prereq_result=lambda *a: red.append(a)))
    app_module.App._show_dead_wsl(fake)
    app_module.App._show_dead_wsl(fake)                 # said once
    assert [r[:2] for r in red] == [("WSL2", False)]


# --- the Write that goes on without it --------------------------------------

# the user's clip, one the build re-encoded, one from its cache
JOBS = [("/spike/1.asset", os.path.abspath("/My mod/video/Intro.mp4")),
        ("/spike/2.asset", os.path.abspath("/temp/x/tmp1.mp4")),
        ("/spike/3.asset", os.path.abspath("/My mod/.write_cache/9f.mp4"))]


@pytest.mark.parametrize("err,left", [
    (ext4_grow.Ext4GrowUnavailable("no WSL"), ["Intro.mp4", "/spike/2.asset", "/spike/3.asset"]),
    (ext4_grow.Ext4GrowNoSpace("full"), ["/spike/2.asset", "/spike/3.asset"]),
])
def test_the_files_left_off_the_card_are_named(pc, monkeypatch, err, left):
    monkeypatch.setattr(tempfile, "gettempdir", lambda: os.path.abspath("/temp"))
    err.grown = 1

    def grow(*a, **k):
        raise err
    monkeypatch.setattr(ext4_grow, "grow_files", grow)
    engine._grow_whole("x.raw", 0, JOBS, lambda *a: None)
    files, whys = not_written.take()
    assert files == left and whys == [str(err)]
    said = not_written.text(files, whys)
    assert all(f in said for f in left) and str(err) in said
    assert not_written.take() == ([], [])


def test_a_second_try_that_lands_clears_them(pc, monkeypatch):
    not_written.note(JOBS[:1], "no WSL")
    monkeypatch.setattr(ext4_grow, "grow_files", lambda *a, **k: 3)
    engine._grow_whole("x.raw", 0, JOBS, lambda *a: None)
    assert not_written.take() == ([], [])


def test_a_boot_screen_left_off_is_named(pc, monkeypatch):
    def grow(*a, **k):
        raise ext4_grow.Ext4GrowUnavailable("no WSL")
    monkeypatch.setattr(ext4_grow, "grow_files", grow)
    engine._grow_boot_screen("x.raw", {"boot": {"offset": 0, "jobs": [("/boot.png", os.path.abspath("/My mod/images/boot.png"))]}},
                             lambda *a: None)
    assert not_written.take() == (["boot.png"], ["no WSL"])


def test_two_workers_share_one_question(pc):
    got = queue.Queue()
    ts = [threading.Thread(target=lambda: got.put(core_executor.WslExecutor().check_available()[0]))
          for _ in range(4)]
    [t.start() for t in ts]
    [t.join(20) for t in ts]
    assert [got.get_nowait() for _ in ts] == [True] * 4 and len(pc.asked) == 1
