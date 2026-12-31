"""PAD-2707: the one way to run a model on the graphics card, with the processor behind it (core/model_card.py).  No test
touches a real card: the worker process, its pipes and the note on disk are real, the model and the card are stand-ins."""
import hashlib
import json
import os
import sys
import threading
import time

import pytest

from pinball_decryptor.core import model_card, payloads, stem_card, stem_split, voice_groups, voice_tts
from pinball_decryptor.core.transcribe_worker import WhisperWorkerError

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CARD = (1, "Test Card", "10de-0001-00000002", 8e9)
JOB = model_card.Job("test-card.json", "test model", "the test")
windows = pytest.mark.skipif(sys.platform != "win32", reason="the card is used on Windows only")
ITEMS = list(range(30))

#: The model doubles a number, and has no answer for 7.  CARD_HOW: what the card does wrong, and at which batch of 8.
#: Everybody writes down how many they did.
WORKER = """
import json, os, sys, time
sys.path.insert(0, %r)
from pinball_decryptor.core import model_card
way, at = os.environ["CARD_HOW"].split("@")
card = "card" in json.loads(sys.argv[2])
def open_model():
    if card and way == "wrong":
        raise RuntimeError("its result is not right")
    def do(items):
        for a in range(0, len(items), 8):
            if card and a // 8 + 1 == int(at):
                if way == "lost":
                    raise RuntimeError("887A0005 The GPU device instance has been suspended.")
                if way == "full":
                    raise RuntimeError("8007000E Not enough memory resources are available.")
                if way == "die":
                    os._exit(9)
                if way in ("hang", "slow"):
                    time.sleep(60)
                if way == "disk":
                    for _ in range(12):
                        time.sleep(0.25)
                        yield None
            some = items[a:a + 8]
            with open(os.environ["CARD_DID"], "a") as f:
                f.write(("card" if card else "processor") + (" %%d\\n" %% len(some)))
            for n in reversed(range(len(some))):
                yield a + n, None if some[n] == 7 else 2 * some[n]
    return do
print("a library chatting on stdout", flush=True) if way == "never" else None
sys.exit(model_card.serve(model_card.Job("test-card.json", "", ""), "test model", open_model, card))
""" % ROOT


class Oops(WhisperWorkerError):
    pass


class Worker(model_card.Worker):
    error_type = Oops
    name = "test model"


@pytest.fixture
def card(tmp_path, monkeypatch):
    """A PC with a card, its library downloaded: ``card(how)`` sets how the card fares, ``card.did()`` counts who did
    how many."""
    (tmp_path / "pad_worker_2707.py").write_text(WORKER, encoding="utf-8")
    monkeypatch.setenv("PYTHONPATH", str(tmp_path))
    monkeypatch.setenv("PAD_PAYLOAD_DIR", str(tmp_path / "cache"))
    monkeypatch.setenv("CARD_DID", str(tmp_path / "did.txt"))
    monkeypatch.delenv("PAD_SPLIT_CARD", raising=False)
    monkeypatch.setattr(stem_split, "platform_key", lambda: "win-x64")
    monkeypatch.setattr(stem_card, "cards", lambda: [CARD])
    monkeypatch.setattr(stem_card, "FILES",
                        tuple((m, 3, hashlib.sha256(b"lib").hexdigest()) for m, _size, _sha in stem_card.FILES))
    os.makedirs(os.path.dirname(stem_card._paths()[0]))
    for p in stem_card._paths():
        with open(p, "wb") as f:
            f.write(b"lib")

    def _how(how):
        monkeypatch.setenv("CARD_HOW", how)
        (tmp_path / "did.txt").write_text("")

    def _did():
        out = {"card": 0, "processor": 0}
        for line in (tmp_path / "did.txt").read_text().splitlines():
            out[line.split()[0]] += int(line.split()[1])
        return out["card"], out["processor"]
    _how.did = _did
    _how("ok@0")
    return _how


def _helper(said=None, job=JOB, least=4):
    def _start(use):
        return Worker("pad_worker_2707", "--test", json.dumps({"card": use[0][0]} if use else {}))
    return model_card.Helper(job, _start, "do the sums", said.append if said is not None else None, least, Oops)


def _run(items=ITEMS, **more):
    said = []
    helper = _helper(said, **more)
    try:
        got = list(helper.each(items))
    finally:
        helper.close()
    assert sorted(got) == [(i, None if n == 7 else 2 * n) for i, n in enumerate(items)]     # each once, and right
    return " ".join(said)


def _note():
    return [(v["trying"], v.get("checked", False)) for v in stem_card._note(JOB.note).values()]


@windows
def test_the_card_does_it_and_is_trusted_from_then_on(card):
    assert _run() == "Using the graphics card (Test Card) to do the sums."
    assert card.did() == (30, 0) and _note() == [(False, True)]


@windows
@pytest.mark.parametrize("how, first", [("wrong@0", 0), ("lost@1", 0), ("lost@3", 16), ("die@2", 8), ("hang@2", 8)])
def test_the_processor_does_only_what_the_card_left(card, monkeypatch, how, first):
    monkeypatch.setattr(stem_card, "PATIENCE", 4 if how == "hang@2" else 120)
    card(how)
    assert "now and from now on" in _run() and _note() == [(True, False)]
    assert card.did() == (first, 30 - first)
    card("ok@0")
    assert not _run() and card.did() == (0, 30)                 # and it is not used again


@windows
def test_a_card_without_free_memory_is_tried_again_next_time(card):
    card("full@2")
    assert "this time" in _run() and _note() == [(False, False)] and card.did() == (8, 22)
    card("ok@0")
    assert _run() and card.did() == (30, 0)


@windows
def test_a_wait_for_the_disk_is_not_the_cards_fault(card, monkeypatch):
    monkeypatch.setattr(stem_card, "PATIENCE", 2)
    card("disk@3")
    assert "could not" not in _run() and card.did() == (30, 0) and _note() == [(False, True)]


@windows
@pytest.mark.parametrize("silent, blamed", [(False, False), (True, True)])
def test_stopping_is_the_cards_fault_only_when_it_was_hanging(card, monkeypatch, silent, blamed):
    monkeypatch.setattr(stem_card, "PATIENCE", 1.5 if silent else 120)
    card("slow@2")
    helper, errors = _helper(), []

    def run():
        try:
            list(helper.each(ITEMS))
        except Oops as e:
            errors.append(e)
    if silent:                                                  # stopped before the watch would have ended it
        monkeypatch.setattr(model_card.threading.Event, "wait", lambda self, t=None, _w=threading.Event.wait:
                            _w(self, 60 if t and t < 1 else t))
    t = threading.Thread(target=run)
    t.start()
    for _ in range(600):
        if card.did()[0]:
            break
        time.sleep(0.05)
    time.sleep(1.2)
    helper.stop()
    t.join(20)
    assert not t.is_alive() and errors
    helper.close()
    assert _note()[0][0] is blamed and card.did()[1] == 0


@windows
def test_what_was_answered_before_a_stop_counts(card):
    helper = _helper()
    answers = helper.each(ITEMS)
    assert [next(answers) for _ in range(3)] == [(7, None), (6, 12), (5, 10)]
    answers.close()
    helper.close()
    assert _note() == [(False, True)]


@windows
def test_a_few_do_not_wake_the_card(card):
    assert not _run(ITEMS[:3]) and card.did() == (0, 3) and not _note()


@windows
@pytest.mark.parametrize("note", [JOB.note, stem_card.NOTE])
def test_a_card_that_took_the_pc_with_it_is_left_alone(card, note):
    stem_card._started(CARD, note)
    assert not _run() and card.did() == (0, 30) and JOB.download_size() == 0


def test_without_a_job_it_is_the_processor(card, monkeypatch):
    monkeypatch.setattr(stem_card, "cards", lambda: pytest.fail("asked for a card"))
    assert not _run(job=None, least=1) and card.did() == (0, 30) and not _note()


@pytest.mark.parametrize("system", ["darwin", "linux"])
def test_no_card_on_a_mac_or_linux(monkeypatch, system):
    monkeypatch.setattr(stem_card.sys, "platform", system)
    monkeypatch.setattr(stem_card, "cards", lambda: pytest.fail("asked for a card"))
    assert JOB.begin() is None and JOB.download_size() == 0


def test_find_voices_never_asks_for_a_card(card, tmp_path, monkeypatch):
    """Measured on an RTX 5090: slower than the processor, for 439 callouts and for 4390."""
    monkeypatch.setattr(stem_card, "cards", lambda: pytest.fail("asked for a card"))
    monkeypatch.setattr(voice_tts, "check", lambda *a, **k: None)
    monkeypatch.setattr(voice_tts, "unpacked_runtime", lambda: "")
    asked = []

    class Fake(model_card.Worker):
        def __init__(self, _module, _flag, cfg):
            asked.append(json.loads(cfg))
            super().__init__("pad_worker_2707", "--test", "{}")

        def answers(self, items):
            for reply in super().answers(list(range(len(items)))):
                yield dict(reply, got=None) if "at" in reply else reply
    monkeypatch.setattr(voice_groups, "_Worker", Fake)
    ear = voice_groups.Listener()
    try:
        assert sorted(ear.each(["x.wav"] * 300)) == [(i, None) for i in range(300)]
    finally:
        ear.close()
    assert [sorted(c) for c in asked] == [["model", "runtime"]] and not _note()
    assert voice_groups.needed()[0] is payloads.HOST_PAYLOADS["VoicePrints"]


def test_a_chain_hands_each_small_model_what_it_needs(monkeypatch):
    monkeypatch.setattr(stem_split, "cut", lambda model, outs, known: ((outs[0][0], dict(known)), [n for n in known]))
    opened = []

    class Small:
        def __init__(self, small):
            opened.append(small)

        def run(self, feeds, outs):
            return [sum(v for _n, v in feeds) + k for k in range(len(outs))]
    chain = model_card.Chain(Small, b"model", {b"x": (1,)}, (((b"a", (2,)), (b"b", (3,))), ((b"c", (4,)),)))
    assert opened == [(b"a", {b"x": (1,)}), (b"c", {b"x": (1,), b"a": (2,), b"b": (3,)})]
    assert chain.run({b"x": 5}) == [16]                         # 5 + (5) + (5 + 1)
