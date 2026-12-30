"""PAD-2707: Find voices on the graphics card, with the processor behind it (core/model_card.py, core/voice_card.py).  No
test touches a real card: the worker process, its pipes, the files and the note on disk are real, the model and the card
are stand-ins.  One test needs the real voice model and runs it on the processor, where it was downloaded already."""
import hashlib
import os
import sys
import threading
import time
import wave

import pytest

from pinball_decryptor.core import model_card, payloads, stem_card, stem_split, voice_card, voice_groups, voice_tts

np = pytest.importorskip("numpy")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CARD = (1, "Test Card", "10de-0001-00000002", 8e9)
windows = pytest.mark.skipif(sys.platform != "win32", reason="the card is used on Windows only")
MANY = 30

#: CARD_HOW: what the card does wrong, and at which batch.  Everybody writes down which sounds they did.
WORKER = """
import os, sys, time
sys.path.insert(0, %r)
import numpy as np
from pinball_decryptor.core import voice_card, voice_groups
way, at = os.environ["CARD_HOW"].split("@")
def did(who, n):
    with open(os.environ["CARD_DID"], "a") as f:
        f.write((who + "\\n") * n)
def print_of(x):
    p = np.zeros(192, "<f4")
    p[int(np.abs(x).sum()) %% 7] = 1
    return p
class Ears:
    def __init__(self, cfg):
        assert "runtime" in cfg and "library" not in cfg
        self.bands = voice_groups._bands()
    def each(self, paths):
        for i, p in enumerate(paths):
            x = voice_groups.ready(p, self.bands)
            did("processor", x is not None)
            yield i, None if x is None else print_of(x)
class Prints:
    n = 0
    def of(self, shape, sounds):
        self.n += 1
        if self.n == int(at):
            if way == "lost":
                raise RuntimeError("887A0005 The GPU device instance has been suspended.")
            if way == "full":
                raise RuntimeError("8007000E Not enough memory resources are available.")
            if way == "die":
                os._exit(9)
            if way in ("hang", "slow"):
                time.sleep(60)
        did("card", len(sounds))
        return [print_of(x) for x in sounds]
def open_model(library, path, number):
    assert number == 1 and library.endswith("onnxruntime.dll")
    if way == "wrong":
        raise RuntimeError("its result is not right")
    return Prints()
voice_groups._Ears = Ears
voice_card.open_model = open_model
print("a library chatting on stdout", flush=True) if way == "never" else None
sys.exit(voice_groups.worker_main(sys.argv[2:]))
""" % ROOT


@pytest.fixture
def card(tmp_path, monkeypatch):
    """A PC with a card, its library downloaded: ``card(how)`` sets how the card fares, ``card.did()`` counts who did
    how many sounds."""
    script = tmp_path / "pad_worker_2707.py"
    script.write_text(WORKER, encoding="utf-8")

    class Worker(voice_groups._Worker):
        def __init__(self, _module, flag, *args):
            super().__init__("pad_worker_2707", flag, *args)
    monkeypatch.setattr(voice_groups, "_Worker", Worker)
    monkeypatch.setenv("PYTHONPATH", str(tmp_path))
    monkeypatch.setattr(voice_tts, "check", lambda *a, **k: None)
    monkeypatch.setattr(voice_tts, "unpacked_runtime", lambda: "")
    monkeypatch.setattr(voice_groups, "_CARD_LEAST", 4)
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
        got = (tmp_path / "did.txt").read_text().split()
        return got.count("card"), got.count("processor")
    _how.did = _did
    _how("ok@0")
    return _how


def _tone(path, hz, seconds):
    t = np.arange(int(16000 * seconds)) / 16000
    with wave.open(path, "wb") as w:
        w.setparams((1, 2, 16000, 0, "NONE", ""))
        w.writeframes((12000 * np.sin(2 * np.pi * hz * t)).astype("<i2").tobytes())


@pytest.fixture(scope="module")
def sounds(tmp_path_factory):
    """MANY tones of all lengths, and one empty sound among them (number 7)."""
    folder = tmp_path_factory.mktemp("sounds")
    out = []
    for i in range(MANY):
        out.append(str(folder / ("%d.wav" % i)))
        _tone(out[-1], 200 + 30 * i, 0 if i == 7 else 1.1 + (i * 7 % 13) / 3)
    return [("k%02d" % i, p) for i, p in enumerate(out)]


def _listen(tmp_path, sounds, **more):
    said = []
    ear = voice_groups.Listener(said.append)
    project = tmp_path / ("project%d" % len(os.listdir(tmp_path)))
    project.mkdir()
    try:
        return voice_groups.listen(str(project), sounds, ear, **more), " ".join(said)
    finally:
        ear.close()


def _note():
    return [(v["trying"], v.get("checked", False)) for v in stem_card._note(voice_card.JOB.note).values()]


@pytest.fixture
def right(card, tmp_path, sounds, monkeypatch):
    """The prints the processor gives."""
    monkeypatch.setenv("PAD_SPLIT_CARD", "0")
    got, said = _listen(tmp_path, sounds)
    monkeypatch.delenv("PAD_SPLIT_CARD")
    assert card.did() == (0, MANY - 1) and not said and not _note() and sorted(got) == [k for k, _p in sounds if k != "k07"]
    card("ok@0")
    return got


def _equal(a, b):
    return sorted(a) == sorted(b) and all(np.array_equal(a[k], b[k]) for k in a)


@windows
def test_the_card_listens_and_is_trusted_from_then_on(card, tmp_path, sounds, right):
    seen = []
    got, said = _listen(tmp_path, sounds, progress=lambda done, total: seen.append((done, total)))
    assert _equal(got, right) and card.did() == (MANY - 1, 0)
    assert said == "Using the graphics card (Test Card) to listen to the voices." and _note() == [(False, True)]
    assert seen[0] == (0, MANY) and seen == sorted(seen)


@windows
@pytest.mark.parametrize("how, first", [("wrong@0", 0), ("lost@1", 0), ("lost@3", 1), ("die@2", 1), ("hang@2", 1)])
def test_the_processor_does_only_what_the_card_left(card, tmp_path, sounds, right, monkeypatch, how, first):
    monkeypatch.setattr(stem_card, "PATIENCE", 4 if how == "hang@2" else 120)
    card(how)
    got, said = _listen(tmp_path, sounds)
    done = card.did()
    assert _equal(got, right) and sum(done) == MANY - 1 and bool(done[0]) == bool(first), done
    assert "now and from now on" in said and _note() == [(True, False)]
    card("ok@0")
    got, said = _listen(tmp_path, sounds)                       # and it is not used again
    assert _equal(got, right) and card.did() == (0, MANY - 1) and not said


@windows
def test_a_card_without_free_memory_is_tried_again_next_time(card, tmp_path, sounds, right):
    card("full@2")
    got, said = _listen(tmp_path, sounds)
    assert _equal(got, right) and "this time" in said and _note() == [(False, False)]
    card("ok@0")
    assert _equal(_listen(tmp_path, sounds)[0], right) and card.did() == (MANY - 1, 0)


@windows
@pytest.mark.parametrize("silent, blamed", [(False, False), (True, True)])
def test_stopping_is_the_cards_fault_only_when_it_was_hanging(card, tmp_path, sounds, monkeypatch, silent, blamed):
    monkeypatch.setattr(stem_card, "PATIENCE", 1.5 if silent else 120)
    card("slow@2")
    ear, heard, errors = voice_groups.Listener(), [], []

    def run():
        try:
            heard.extend(ear.each([p for _k, p in sounds]))
        except voice_groups.VoicesError as e:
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
    ear.stop()
    t.join(20)
    assert not t.is_alive() and errors
    ear.close()
    assert _note()[0][0] is blamed and card.did()[1] == 0


@windows
def test_a_stop_between_two_sounds_keeps_what_was_heard(card, tmp_path, sounds):
    calls = []
    got, _said = _listen(tmp_path, sounds, cancelled=lambda: calls.append(1) or len(calls) > 12)
    assert 0 < len(got) <= 12 and _note() == [(False, True)]


@windows
def test_a_few_sounds_do_not_wake_the_card(card, tmp_path, sounds):
    got, said = _listen(tmp_path, sounds[:3])
    assert len(got) == 3 and card.did() == (0, 3) and not said and not _note()


@windows
@pytest.mark.parametrize("note", [voice_card.JOB.note, stem_card.NOTE])
def test_a_card_that_took_the_pc_with_it_is_left_alone(card, tmp_path, sounds, note):
    stem_card._started(CARD, note)
    assert len(_listen(tmp_path, sounds)[0]) == MANY - 1 and card.did() == (0, MANY - 1)
    assert voice_card.JOB.download_size() == 0


@pytest.mark.parametrize("system", ["darwin", "linux"])
def test_no_card_on_a_mac_or_linux(monkeypatch, system):
    monkeypatch.setattr(stem_card.sys, "platform", system)
    monkeypatch.setattr(stem_card, "cards", lambda: pytest.fail("asked for a card"))
    assert voice_card.JOB.begin() is None and voice_card.JOB.download_size() == 0


def test_the_download_counts_the_cards_part(monkeypatch):
    model, seen = payloads.HOST_PAYLOADS["VoicePrints"], []
    monkeypatch.setattr(voice_groups, "missing", lambda: [model])
    monkeypatch.setattr(voice_card.JOB, "download_size", lambda: 100)
    monkeypatch.setattr(voice_tts, "fetch", lambda progress, *a, todo: progress and progress(model.size, model.size))
    monkeypatch.setattr(voice_card.JOB, "fetch", lambda progress, *a: progress(60, 100))
    assert voice_groups.download_size() == model.size + 100
    voice_groups.fetch(lambda done, total: seen.append((done, total)))
    assert seen == [(model.size, model.size + 100), (model.size + 60, model.size + 100)]

    def cancelled(*a):
        raise stem_split.Cancelled()
    monkeypatch.setattr(voice_card.JOB, "fetch", cancelled)
    with pytest.raises(payloads.DownloadCancelled):
        voice_groups.fetch()


def test_every_sound_is_in_one_batch_that_it_fits():
    lengths = [int(n) for n in np.random.default_rng(1).integers(100, 1501, 700)] + [100, 1500]
    got = voice_card.batches(lengths)
    assert sorted(i for _s, some in got for i in some) == list(range(len(lengths)))
    assert all(len(some) <= shape[1] and max(lengths[i] for i in some) <= shape[0] for shape, some in got)
    assert sum(len(some) < shape[1] for shape, some in got) <= 1 and voice_card.batches([]) == []
    assert [s for s, _some in got] == sorted(s for s, _some in got)
    assert max(t * n for t, n in voice_card.SHAPES) <= 640 * 8      # no batch is much more work than another


def test_the_first_use_check():
    whole = type("Whole", (), {"infer": lambda self, _n, x, _o, shape: time.sleep(0.03) or x[:, :8].sum((1, 2))[:, None]
                               * np.ones(shape, "f4")})()
    prints = type("Prints", (), {"bias": np.zeros(192), "off": 0, "slow": 0})()

    def of(shape, sounds):
        assert shape[0] >= max(map(len, sounds)) and shape[1] >= len(sounds)
        time.sleep(prints.slow)
        return [np.ones(192) * np.sign(f[:8].sum()) / 192 ** 0.5 + prints.off for f in sounds]
    prints.of = of
    voice_card.check(prints, whole)
    prints.off = 0.01
    with pytest.raises(RuntimeError, match="not right"):
        voice_card.check(prints, whole)
    prints.off, prints.slow = 0, 0.3
    with pytest.raises(RuntimeError, match="slower"):
        voice_card.check(prints, whole)


def test_a_slow_disk_is_not_the_cards_fault(monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    monkeypatch.setattr(voice_card.queue.Queue, "get", lambda self, timeout=None, _g=voice_card.queue.Queue.get:
                        _g(self, timeout=0.05))
    prints = type("Prints", (), {"of": lambda self, shape, sounds: [1] * len(sounds)})()
    with ThreadPoolExecutor(2) as pool:
        got = list(voice_card.listen(prints, lambda p: time.sleep(0.3) or np.zeros((120, 80)), pool, ["a", "b"]))
        assert None in got and sorted(g for g in got if g) == [(0, 1), (1, 1)]

        def bad(_path):
            raise RuntimeError("887A0005")
        with pytest.raises(OSError):
            list(voice_card.listen(prints, bad, pool, ["a"]))


MODEL = payloads.cache_path(payloads.HOST_PAYLOADS["VoicePrints"])


@pytest.mark.skipif(not os.path.isfile(MODEL), reason="needs the downloaded voice model")
def test_a_batch_gives_the_prints_of_the_model_as_it_was_made():
    ort = pytest.importorskip("onnxruntime")
    with open(MODEL, "rb") as f:
        model = f.read()

    def opened(b):
        opts = ort.SessionOptions()
        opts.log_severity_level = 3
        return ort.InferenceSession(b, opts, providers=["CPUExecutionProvider"])

    class Small:
        def __init__(self, b):
            self.session = opened(b)

        def run(self, feeds, outs):
            got = self.session.run([n.decode() for n, _s in outs], {n.decode(): x for n, x in feeds})
            assert [g.shape for g in got] == [s for _n, s in outs]
            return got
    prints, whole = voice_card.Prints(Small, model), opened(model)
    sounds = voice_card._made_up()
    want = [whole.run(None, {"x": f[None]})[-1][0] for f in sounds]
    for some in (sounds, sounds[2:5]):                          # a batch that is not full, too
        got = prints.of((320, 8), some)
        at = 0 if some is sounds else 2
        for g, w in zip(got, want[at:]):
            assert np.abs(g - w / np.linalg.norm(w)).max() < 2e-6
