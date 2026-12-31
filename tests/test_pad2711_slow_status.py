"""PAD-2711: a status check that runs out of time is no answer, not "the game ended".

Seen on a PC with four other rigs up: one check took over its 20 s, the Emulate tab took the game for gone, and Try it
dropped its link to a game that was still running. Every maker's Emulate tab keeps what it knew now."""
import subprocess
import types

import pytest

from pinball_decryptor.core import wsl_up
from pinball_decryptor.webui import emulate_jjp_common as C
from pinball_decryptor.webui import emulate_rig
from pinball_decryptor.webui.tabs import emulate as E


class Stern:
    SILENT_POLLS = E.EmulateTab.SILENT_POLLS
    _silent = 0
    _poll = E.EmulateTab._poll
    _keeps_quiet = E.EmulateTab._keeps_quiet
    _stopped = _setup_busy = _poll_busy = False
    _docker, _spike3_probed = "ok", True

    def __init__(self, answers):
        self.answers, self.applied, self._last_up = list(answers), [], True

    def _run(self, *a, **k):
        got = self.answers.pop(0)
        if got is None:
            raise subprocess.TimeoutExpired("status", 20)
        return types.SimpleNamespace(stdout=got)

    def _apply(self, info):
        self.applied.append(info.get("running"))
        self._last_up = info.get("running") == "1"

    def _thread(self, fn):
        fn()

    _post = _thread

    def _menu_up(self):
        return False

    _rig_asleep = _menu_up

    def _nothing(self, *a, **k):
        pass

    _schedule_poll = _runtime_apply = _follow_audio_ctl = _follow_restart_req = _follow_stop_req = set = _nothing


class Common(Stern):
    """The Emulate tab of every maker whose rig is not Stern's Spike 2."""
    ns, key = "x", "x"
    _busy = False

    def _read_status(self):
        return self._run_status(["status"])

    def _boot_status(self, info):
        pass

    _pad_sync = Stern._nothing

    def get(self, key):
        return ""

    def _poll_wanted(self):
        return True


def _common_class():
    c = next(v for v in vars(C).values() if isinstance(v, type) and "_poll" in vars(v) and "_run_status" in vars(v))
    for n in ("_poll", "_keeps_quiet", "_run_status", "SILENT_POLLS"):
        setattr(Common, n, vars(c)[n])
    return Common


@pytest.fixture(params=["stern", "others"])
def tab(request, monkeypatch):
    monkeypatch.setattr(E, "no_rig", lambda: False)
    monkeypatch.setattr(E, "sys", types.SimpleNamespace(platform="win32"))
    monkeypatch.setattr(emulate_rig, "rig_available", lambda: True)
    monkeypatch.setattr(E.rig, "status_cmd", lambda: ["status"])
    monkeypatch.setattr(E.runtime, "status", lambda: None)
    monkeypatch.setattr(wsl_up, "cmd_would_boot", lambda *a, **k: False)

    def make(*answers):
        if request.param == "stern":
            return Stern(answers)
        t = _common_class()(answers)
        # this module's own names only: pytest's workers need the real ones
        monkeypatch.setattr(C, "subprocess", types.SimpleNamespace(
            run=t._run, PIPE=-1, DEVNULL=-3, TimeoutExpired=subprocess.TimeoutExpired))
        monkeypatch.setattr(C, "threading", types.SimpleNamespace(
            Thread=lambda target, **k: types.SimpleNamespace(start=target)))
        monkeypatch.setattr(C.wslg_windows, "can_look", lambda: False)
        return t
    return make


UP, DOWN = b"running=1\nprocs=9\n", b"running=0\nprocs=0\n"


def polls(t):
    for _ in list(t.answers):
        t._poll()
        assert not t._poll_busy             # the next check is asked for
    assert not t.answers
    return t


def test_a_check_out_of_time_leaves_a_running_game_up(tab):
    t = polls(tab(UP, None, None, UP, None))
    assert t.applied == ["1", "1"] and t._last_up


def test_a_game_that_did_end_is_still_seen(tab):
    assert polls(tab(UP, None, DOWN)).applied == ["1", "0"]


def test_a_rig_that_never_answers_again_counts_as_gone(tab):
    t = polls(tab(*[None] * 5))
    assert t.applied == [] and t._last_up
    t.answers = [None]
    polls(t)
    assert len(t.applied) == 1 and not t._last_up


def test_with_no_game_up_the_check_reads_as_before(tab):
    t = tab(None)
    t._last_up = False
    assert len(polls(t).applied) == 1
