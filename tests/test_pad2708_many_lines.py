"""PAD-2708 Translate all and Speak all work on several lines at once, and end up with what one at a time gave."""

import os
import random
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import pytest

from pinball_decryptor.core import many_lines
from pinball_decryptor.core import translate as T
from pinball_decryptor.core import translate_model, voice_world
from pinball_decryptor.core.transcribe_worker import WhisperWorkerError
from tests import test_pad2336_translate as P
from tests.test_pad2336_translate import fakes  # noqa: F401
from tests.webui_harness import web_app

A, TT = P.A, P.TT

STUB = '''
import os, sys, threading, time
from pinball_decryptor.core import many_lines
from pinball_decryptor.core.transcribe_worker import send_reply

log = threading.Lock()

def answer(ask):
    text = ask["text"]
    with log, open(sys.argv[2], "a") as f:
        f.write(text + "\\n")
    if text == "die":
        time.sleep(0.2)
        os._exit(3)
    if text == "wrong":
        raise ValueError("no")
    time.sleep(ask.get("wait", 0))
    return {"text": text.upper()}

many_lines.lanes = lambda: (8, 1)
if os.path.exists(sys.argv[2] + ".broken"):
    with open(sys.argv[2], "a") as f:
        f.write("start\\n")
    send_reply(fatal="It will not start.")
    sys.exit(1)
send_reply(ready=True)
many_lines.answer_lines(answer, "Not that line: %s")
'''


class _Error(WhisperWorkerError):
    pass


class _Worker(many_lines.LinesWorker):
    error_type, name = _Error, "stub"


@pytest.fixture
def lines(tmp_path, monkeypatch):
    (tmp_path / "pad2708_stub.py").write_text(STUB, encoding="utf-8")
    monkeypatch.setenv("PYTHONPATH", os.pathsep.join(
        filter(None, [str(tmp_path), os.path.dirname(os.path.dirname(os.path.abspath(__file__))), os.environ.get("PYTHONPATH")])))
    log, started = str(tmp_path / "asked.txt"), []

    def start():
        started.append(1)
        return _Worker("pad2708_stub", "--stub", log)
    got = many_lines.Lines(start, _Error, "It was stopped.")
    got.log, got.started = log, started
    yield got
    got.close()


def _ask(lines, payload):
    try:
        return lines.ask(payload)
    except _Error as exc:
        return exc


@pytest.mark.parametrize("cpus,want", [(1, (1, 1)), (2, (1, 1)), (4, (2, 2)), (8, (4, 2)), (12, (6, 2)), (16, (8, 2)), (64, (8, 2))])
def test_how_many_lines_a_computer_takes(cpus, want):
    assert many_lines.lanes(cpus) == want


def test_every_caller_gets_its_own_answer(lines):
    asks = [{"text": "line %d" % i, "wait": 0.05 * (8 - i % 8)} for i in range(40)]      # the first asked ends last
    began = time.monotonic()
    with ThreadPoolExecutor(8) as pool:
        got = list(pool.map(lines.ask, asks))
    assert got == [{"text": a["text"].upper()} for a in asks]
    assert time.monotonic() - began < sum(a["wait"] for a in asks)
    assert len(lines.started) == 1
    assert lines.ask({"text": "wrong"}) == {"error": "Not that line: no"}


def test_a_line_that_kills_the_model_fails_alone(lines):
    texts = ["a", "b", "die", "c", "d", "e", "f", "g", "h", "i"]
    with ThreadPoolExecutor(8) as pool:
        got = list(pool.map(lambda t: _ask(lines, {"text": t, "wait": 0.5}), texts))
    assert isinstance(got[2], _Error)
    assert [g["text"] for i, g in enumerate(got) if i != 2] == [t.upper() for t in texts if t != "die"]
    assert len(lines.started) <= 3                      # one for them all, one again, one after the bad line


def test_closing_ends_it_in_the_middle_of_lines(lines):
    with ThreadPoolExecutor(8) as pool:
        jobs = [pool.submit(_ask, lines, {"text": "x", "wait": 30}) for _i in range(8)]
        until = time.monotonic() + 20
        while not (os.path.exists(lines.log) and open(lines.log).read().count("x") == 8) and time.monotonic() < until:
            time.sleep(0.02)
        began = time.monotonic()
        lines.close()
        got = [j.result() for j in jobs]
    assert time.monotonic() - began < 5
    assert {str(g) for g in got} == {"It was stopped."}
    assert str(_ask(lines, {"text": "y"})) == "It was stopped." and len(lines.started) == 1


def test_a_model_that_will_not_start_is_not_tried_for_every_line(lines):
    open(lines.log + ".broken", "w").close()
    with ThreadPoolExecutor(8) as pool:
        gate = threading.Barrier(8)
        got = list(pool.map(lambda _i: (gate.wait(), _ask(lines, {"text": "x"}))[1], range(8)))
    assert {str(g) for g in got} == {"It will not start."}
    assert len(lines.started) < 8


# ---------------------------------------------------------------- the window
N = 24


def _callouts(tmp_path):
    names = ["idx%04d.wav" % i for i in range(10, 10 + N)]
    folder = A._project(tmp_path, ["audio/" + n for n in names])
    with open(os.path.join(folder, "callouts.csv"), "w", encoding="utf-8", newline="") as f:
        f.write("folder,file,seconds,classification,text\r\n")
        for i, n in enumerate(names):
            f.write("audio,%s,0.3,speech,Shoot tower number %d\r\n" % (n, 10 + i))
    return folder


@pytest.fixture
def eight(monkeypatch, fakes):  # noqa: F811
    monkeypatch.setattr(many_lines, "lanes", lambda cpus=None: (8, 2))


def _slowly(monkeypatch, cls, name):
    real, busy, most, dice = getattr(cls, name), [], [0], random.Random(5)

    def slow(self, *args, **kw):
        busy.append(1)
        most[0] = max(most[0], len(busy))
        time.sleep(dice.random() * 0.05)
        try:
            return real(self, *args, **kw)
        finally:
            busy.pop()
    monkeypatch.setattr(cls, name, slow)
    return most


def test_all_callouts_translated_and_spoken_in_order(tmp_path, monkeypatch, eight):
    order = []
    from pinball_decryptor.core import voice_takes
    real = voice_takes.save
    monkeypatch.setattr(voice_takes, "save", lambda *a: order.append(a[4]) or real(*a))
    asked, spoke = _slowly(monkeypatch, P._Translator, "__call__"), _slowly(monkeypatch, P._Speaker, "say")
    folder = _callouts(tmp_path)
    with web_app(tmp_path, mfr="stern", era="spike2") as w:
        A._open(w, folder)
        w.call("audio.tr_open")
        P._idle(w, "audio")
        w.call("audio.tr_start")
        P._idle(w, "audio")
        rows = w.call("audio.tr_rows", 0)["rows"]
        mine = [r for r in rows if "tower number" in r["en"]]
        assert len(mine) == N and all(r["to"].endswith(r["en"].split()[-1]) for r in mine)
        w.call("audio.tr_tick", [r["key"] for r in rows], False)
        w.call("audio.tr_tick", [r["key"] for r in mine], True)
        w.call("audio.tr_apply")
        svc = A._svc(w)
        TT._wait(w, lambda: len(svc._assign) == N)
        P._idle(w, "audio")
        assert len(order) == N and order == ["%s de" % r["name"] for r in mine]
        assert len({os.path.normcase(p) for p in svc._assign.values()}) == N
    assert asked[0] > 1 and spoke[0] > 1


def test_stop_keeps_what_is_done(tmp_path, monkeypatch, eight):
    folder = _callouts(tmp_path)
    seen = []
    real = P._Translator.__call__

    def slow(self, text):
        seen.append(text)
        time.sleep(0.1)
        return real(self, text)
    monkeypatch.setattr(P._Translator, "__call__", slow)
    with web_app(tmp_path, mfr="stern", era="spike2") as w:
        A._open(w, folder)
        w.call("audio.tr_open")
        P._idle(w, "audio")
        w.call("audio.tr_start")
        TT._wait(w, lambda: len(seen) >= 9)
        w.call("audio.tr_stop")
        assert P._idle(w, "audio")["error"] == ""
        done = [r for r in w.call("audio.tr_rows", 0)["rows"] if r["to"]]
        assert len(done) == len(seen) < N                       # every line that was started, and no more
        assert len([e for e in T.Translation(folder).langs["de"]["callouts"].values() if e.get("to")]) == len(done)


def test_three_that_fail_with_none_spoken_end_it(tmp_path, monkeypatch, eight):
    tried = []

    def say(self, text, *a, **kw):
        tried.append(text)
        time.sleep(0.02)
        raise voice_world.VoiceError("The voice stopped.")
    monkeypatch.setattr(P._Speaker, "say", say)
    folder = _callouts(tmp_path)
    with web_app(tmp_path, mfr="stern", era="spike2") as w:
        A._open(w, folder)
        w.call("audio.tr_open")
        P._idle(w, "audio")
        w.call("audio.tr_start")
        P._idle(w, "audio")
        w.call("audio.tr_apply")
        P._idle(w, "audio")
        TT._wait(w, lambda: P._tr(w, "audio")["said"])
        assert P._tr(w, "audio")["error"] == "The voice stopped."
        assert P._tr(w, "audio")["said"].startswith("3 callouts could not be spoken")
    assert len(tried) < N


def test_a_translation_that_fails_is_said_and_ends_it(tmp_path, monkeypatch, eight):
    def broken(self, text):
        raise translate_model.TranslateError("The translation could not start.")
    monkeypatch.setattr(P._Translator, "__call__", broken)
    with web_app(tmp_path, mfr="stern", era="spike2") as w:
        A._open(w, _callouts(tmp_path))
        w.call("audio.tr_open")
        P._idle(w, "audio")
        w.call("audio.tr_start")
        assert P._idle(w, "audio")["error"] == "The translation could not start."


def test_the_best_few_are_the_full_sorts():
    np = pytest.importorskip("numpy")
    rng = np.random.default_rng(3)
    for row in [rng.standard_normal(5000) for _i in range(50)] + [rng.integers(0, 30, 5000) / 7.0 for _i in range(20)]:
        assert list(translate_model._best(np, row)) == list(np.argsort(-row)[:translate_model.BEAM])
