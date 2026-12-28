"""PAD-2594: Windows has no memory in one piece for WSL's VM
(ERROR_NO_SYSTEM_RESOURCES).  A restart asks for the same memory again, so WSL
is given fewer processor cores in .wslconfig, with the user's Yes.  Nothing
here runs wsl.exe or touches this PC's own .wslconfig."""

import types

import pytest

from pinball_decryptor import app as app_module
from pinball_decryptor.core import (executor as core_executor, ext4_grow,
                                    prereq_launch, prereqs, runtime,
                                    startup_watch, wsl_rescue, wsl_up,
                                    wslconfig)

CODE = "ERROR_NO_SYSTEM_RESOURCES"
NO_ROOM = ("Insufficient system resources exist to complete the requested service.\n"
           "Error code: Wsl/Service/CreateInstance/CreateVm/HCS/" + CODE)
OTHER = "Catastrophic failure\nError code: Wsl/Service/CreateInstance/E_UNEXPECTED"
MINE = (b"# my notes\r\n[wsl2]\r\nmemory=8GB\r\n  Processors = 12\r\n\r\n"
        b"[experimental]\r\nprocessors=99\r\nsparseVhd=true")


@pytest.fixture
def pc(monkeypatch, tmp_path):
    """A 16-core PC with room for a WSL of at most ``fits`` cores.  A change
    of .wslconfig counts only once WSL was restarted, as on Windows."""
    pc = types.SimpleNamespace(fits=4, err=NO_ROOM, answers=[], asked=[], said=[], tried=[],
                               file=tmp_path / ".wslconfig", restarts=True, distro=None, after=None)
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    monkeypatch.setattr(wslconfig.os, "cpu_count", lambda: 16)

    def probe(distro=None, timeout=30):
        if pc.tried and pc.tried[-1] <= pc.fits:
            return "ok", ""
        return ("stuck" if wsl_rescue.is_stuck(pc.err) else "broken"), pc.err

    def restart(say=None, who="", run=None):
        pc.tried.append(wslconfig.processors(wslconfig.read()))
        pc.err = pc.after or pc.err
        return pc.restarts

    def ask(kind, distro, why):
        pc.asked.append(prereq_launch.run_restart_text(kind == "stuck", distro, why))
        return pc.answers.pop(0) if pc.answers else True

    def run(self, cmd, timeout=120):
        state, err = probe()
        if state != "ok":
            raise core_executor.CommandError(cmd, 1, err)
        return "ok\n"

    monkeypatch.setattr(wsl_rescue, "_MARK", str(tmp_path / "wsl-failed"))
    monkeypatch.setattr(wsl_rescue, "_asker", None)
    monkeypatch.setattr(wsl_rescue, "_fewer_failed", False)
    monkeypatch.setattr(wsl_rescue, "probe", probe)
    monkeypatch.setattr(wsl_rescue.shutil, "which", lambda name: name)
    monkeypatch.setattr(startup_watch, "restart_wsl", restart)
    monkeypatch.setattr(wsl_rescue, "_restart_service_elevated",
                        lambda run: types.SimpleNamespace(returncode=1))
    monkeypatch.setattr(wsl_up, "registered_distros", lambda: {"ubuntu": "{1}"})
    monkeypatch.setattr(prereqs, "vm_platform_reason", lambda: "")
    monkeypatch.setattr(runtime, "wsl_distro", lambda runner=None: pc.distro)
    monkeypatch.setattr(runtime, "invalidate", lambda: None)
    monkeypatch.setattr(runtime, "ui_thread_check", lambda: False)
    monkeypatch.setattr(core_executor.WslExecutor, "run", run)
    wsl_rescue.set_asker(ask, say=pc.said.append)
    wsl_rescue.new_run()
    yield pc
    wsl_rescue.new_run()


def _check():
    return core_executor.WslExecutor().check_available()


@pytest.mark.parametrize("err,mark", [(NO_ROOM, CODE), ("failed: 0x800705AA", "0x800705aa"),
                                      ("\x00".join(NO_ROOM), CODE)])
def test_the_code_is_windows_having_no_room(err, mark):
    assert wsl_rescue.no_room(err) and wsl_rescue.stuck_reason(err) == mark
    assert not wsl_rescue.no_room(OTHER) and not wsl_rescue.no_room("Timed out after 30 s")


@pytest.mark.parametrize("fits,tried", [(4, [4]), (2, [4, 2]), (1, [4, 2, 1])])
def test_yes_lowers_the_cores_until_wsl_starts_and_they_stay(pc, fits, tried):
    pc.fits = fits
    assert _check()[0] is True
    assert pc.tried == tried and len(pc.asked) == 1
    assert wslconfig.processors(pc.file.read_bytes()) == fits
    assert any(str(pc.file) in line and "set to %d" % fits in line for line in pc.said)
    assert "Carrying on" in pc.said[-1]


def test_the_question_says_what_yes_changes(pc):
    _check()
    text = pc.asked[0]
    assert "fewer processor cores" in text and "sets it to 4" in text and str(pc.file) in text
    assert CODE in text and "everything you run in WSL" in text and "Nothing needs reinstalling" in text


@pytest.mark.parametrize("before", [None, MINE])
def test_no_leaves_the_file_alone(pc, before):
    if before:
        pc.file.write_bytes(before)
    pc.answers = [False]
    ok, text = _check()
    assert not ok and pc.tried == []
    assert "Install Missing" in text and "fewer processor cores" in text and "reinstall it" not in text
    assert (pc.file.read_bytes() if pc.file.exists() else None) == before


@pytest.mark.parametrize("before", [None, MINE, b"", b"\xff\xfe" + "[wsl2]\nprocessors=6\n".encode("utf-16-le")])
def test_the_file_is_put_back_when_fewer_cores_do_not_help(pc, before):
    if before is not None:
        pc.file.write_bytes(before)
    pc.fits = 0
    ok, text = _check()
    assert not ok and pc.tried == [4, 2, 1] and len(pc.asked) == 1
    assert (pc.file.read_bytes() if pc.file.exists() else None) == before
    # what is left is a Windows restart, not the same button again
    assert "Restart Windows" in text and "Install Missing" not in text
    assert "Restart Windows" in wsl_rescue.failed_in_run
    assert sorted(p.name for p in pc.file.parent.iterdir()) == sorted(
        ["wsl-failed"] + ([".wslconfig"] if before is not None else []))


def test_a_pc_on_one_core_gets_a_plain_restart(pc):
    pc.file.write_bytes(b"[wsl2]\nprocessors=1\n")
    pc.fits = 0
    ok, text = _check()
    assert not ok and pc.tried == [1] and "fewer" not in pc.asked[0] and "Install Missing" not in text
    assert pc.file.read_bytes() == b"[wsl2]\nprocessors=1\n"


def test_a_file_that_cannot_be_written_gets_a_plain_restart(pc, monkeypatch):
    def refuse(raw):
        raise PermissionError("denied")
    monkeypatch.setattr(wslconfig, "write", refuse)
    assert _check()[0] is False
    assert pc.tried == [16] and any("could not be changed" in line for line in pc.said)


def test_wsl_that_does_not_restart_is_not_tried_three_times(pc):
    pc.fits, pc.restarts = 0, False
    _check()
    assert pc.tried == [4] and not pc.file.exists()


@pytest.mark.parametrize("second", [True, False])
def test_a_yes_to_a_restart_is_not_a_yes_to_fewer_cores(pc, second):
    pc.err, pc.after, pc.answers = OTHER, NO_ROOM, [True, second]
    assert _check()[0] is second
    assert len(pc.asked) == 2 and "fewer" not in pc.asked[0] and "fewer processor cores" in pc.asked[1]
    assert pc.tried == ([16, 4] if second else [16]) and pc.file.exists() is second


def test_another_fault_never_touches_the_file(pc):
    pc.err, pc.fits = OTHER, 0
    _check()
    assert pc.tried == [16] and not pc.file.exists()


# --- .wslconfig itself -------------------------------------------------------

NOTE = b"# Set by Pinball Asset Decryptor so WSL can start."


@pytest.mark.parametrize("before,after", [
    (MINE, MINE.replace(b"  Processors = 12\r\n", b"# Processors = 12\r\n" + NOTE + b" It was the line above.\r\nprocessors=4\r\n")),
    (b"[WSL2]", b"[WSL2]\n" + NOTE + b"\nprocessors=4\n"),
    (b"[boot]\nx=1", b"[boot]\nx=1\n[wsl2]\n" + NOTE + b"\nprocessors=4\n"),
    (b"[boot]\r\nx=\xe9\r\n", b"[boot]\r\nx=\xe9\r\n[wsl2]\r\n" + NOTE + b"\r\nprocessors=4\r\n"),
    (b"\xef\xbb\xbf[wsl2]\nswap=0\n", b"\xef\xbb\xbf[wsl2]\n" + NOTE + b"\nprocessors=4\nswap=0\n"),
    (b"[wsl2]\n#processors=2\n", b"[wsl2]\n" + NOTE + b"\nprocessors=4\n#processors=2\n"),
    (b"[wsl2]\nprocessors=8", b"[wsl2]\n# processors=8\n" + NOTE + b" It was the line above.\nprocessors=4"),
    (None, b"[wsl2]\r\n" + NOTE + b"\r\nprocessors=4\r\n"),
])
def test_only_the_cores_change(monkeypatch, before, after):
    monkeypatch.setattr(wslconfig.os, "cpu_count", lambda: 16)
    assert wslconfig.with_processors(before, 4) == after
    assert wslconfig.processors(after) == 4 and wslconfig.fewer(after) == [2, 1]


@pytest.mark.parametrize("raw,have", [
    (None, 16), (b"", 16), (MINE, 12), (b"[wsl2]\nprocessors=64\n", 16), (b"[wsl2]\nprocessors=\n", 16),
    (b"[experimental]\nprocessors=2\n", 16), (b"\xff\xfe[", 16),
    (b"\xff\xfe" + "[wsl2]\r\nprocessors=3\r\n".encode("utf-16-le"), 3),
])
def test_the_cores_wsl_gets_now(monkeypatch, raw, have):
    monkeypatch.setattr(wslconfig.os, "cpu_count", lambda: 16)
    assert wslconfig.processors(raw) == have


# --- the other places that say it --------------------------------------------

def test_the_wsl_row_says_what_windows_said(pc):
    pc.distro = "PAD-Runtime"
    msg, hint = prereqs._diagnose_wsl_stuck(NO_ROOM)
    assert "no room in memory" in msg and CODE in msg and "stuck" not in msg
    assert "fewer processor cores" in hint and "Install Missing" in hint


def _app(pc):
    fake = types.SimpleNamespace(posted=[], reinstall=[], rechecked=[], offered=[])
    fake.msg_queue = types.SimpleNamespace(put=fake.posted.append)
    fake._install_runtime_from_prereqs = lambda repair=False: fake.reinstall.append(repair)
    fake._recheck_prereqs = lambda: fake.rechecked.append(1)
    fake._offer_install_route_win = lambda *a: fake.offered.append(a)

    def go(kind, why):
        app_module.App._restart_wsl_from_prereqs(fake, kind, pc.distro, why)
        for m in fake.posted:
            if isinstance(m, app_module.UiCallMsg):
                m.fn()
    fake.go = go
    return fake


@pytest.mark.parametrize("fits", [2, 0])
def test_install_missing_lowers_the_cores_and_never_reinstalls(pc, fits):
    pc.distro, pc.fits = "PAD-Runtime", fits
    fake = _app(pc)
    fake.go("stuck", CODE)
    assert fake.reinstall == [] and fake.offered == [] and fake.rechecked == [1]
    assert pc.file.exists() is bool(fits)


def test_install_missing_asks_before_fewer_cores(pc):
    pc.distro, pc.err, pc.after = "PAD-Runtime", OTHER, NO_ROOM
    fake = _app(pc)
    fake.go("broken", "E_UNEXPECTED")
    assert fake._install_restart == ("stuck", "PAD-Runtime", CODE) and len(fake.offered) == 1
    assert fake.reinstall == [] and not pc.file.exists()


# --- the Write the reporter ran (a Spike 3 card's encrypted volume) ----------

@pytest.mark.parametrize("answer", [True, False])
def test_a_spike3_grow_carries_on_after_yes(pc, monkeypatch, tmp_path, answer):
    """Up to the copy itself: the first thing the grow does is ask for WSL."""
    pc.answers = [answer]
    monkeypatch.setattr(ext4_grow, "create_executor", core_executor.WslExecutor, raising=False)
    monkeypatch.setattr(core_executor, "create_executor", core_executor.WslExecutor)
    monkeypatch.setattr(ext4_grow, "luks_userspace", lambda *a: False)     # as on Windows
    monkeypatch.setattr(ext4_grow, "uses_debugfs", lambda *a: False)
    img, src = tmp_path / "card.raw", tmp_path / "a.asset"
    img.write_bytes(b"\0" * 4096)
    src.write_bytes(b"x" * 100)
    with pytest.raises(Exception) as e:
        ext4_grow.grow_files(str(img), 0, [("/a", str(src))], log=lambda *a: None,
                             luks={"key": b"\0" * 32, "part_offset": 0})
    if answer:
        assert pc.tried == [4] and "WSL2 not available" not in str(e.value)
    else:
        assert isinstance(e.value, ext4_grow.Ext4GrowUnavailable) and CODE in str(e.value)
