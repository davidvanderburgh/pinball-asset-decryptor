"""PAD-2334: a song is split on the graphics card, and the processor does it
when the card cannot.  No test touches a real card: the helper process, the
files and the note on disk are real, the model and the card are stand-ins."""
import hashlib
import json
import os
import shutil
import sys

import pytest

from pinball_decryptor.core import payloads, stem_card, stem_split
from tests.test_pad2286_split_song import HELPER, _read, _song

np = pytest.importorskip("numpy")
CARD = (1, "Test Card", "10de-0001-00000002", 8e9)

#: The helper of PAD-2286's tests, with a card whose ways CARD_HOW names.
CARD_HELPER = HELPER.replace(
    "how = sys", "from pinball_decryptor.core import stem_card\nhow = sys",
    1).replace("s.worker_main(", """
import os
way = os.environ["CARD_HOW"]
class Card:
    def vocals(self, chunk):
        if way == "lost":
            raise RuntimeError("887A0005 The GPU device instance has been suspended.")
        if way == "die":
            s.os._exit(9)
        if way == "hang":
            time.sleep(60)
        if way == "nan":
            return chunk * np.nan
        return chunk * 0.5
def open_model(library, model, folder, number):
    assert number == 1 and library.endswith("onnxruntime.dll")
    if way == "full":
        raise RuntimeError("8007000E Not enough memory resources are available.")
    return Card()
stem_card.open_model = open_model
s.worker_main(""")


@pytest.fixture
def card(tmp_path, monkeypatch):
    """A PC with a card, its library downloaded.  Set ``card["how"]``."""
    script = tmp_path / "helper.py"
    script.write_text(CARD_HELPER, encoding="utf-8")
    monkeypatch.setattr(stem_split, "_worker_command",
                        lambda: ([sys.executable, str(script)], None))
    monkeypatch.setenv("PAD_PAYLOAD_DIR", str(tmp_path / "cache"))
    monkeypatch.delenv("PAD_SPLIT_CARD")
    monkeypatch.setattr(stem_split, "platform_key", lambda: "win-x64")
    monkeypatch.setattr(stem_card, "cards", lambda: [CARD])
    small = [(m, 3, hashlib.sha256(b"lib").hexdigest())
             for m, _size, _sha in stem_card.FILES]
    monkeypatch.setattr(stem_card, "FILES", tuple(small))
    os.makedirs(os.path.dirname(stem_card._paths()[0]))
    for p in stem_card._paths():
        with open(p, "wb") as f:
            f.write(b"lib")
    src, proj = str(tmp_path / "in" / "s.wav"), str(tmp_path / "proj")
    song = np.repeat(_song(src, 1, 1), 2, 1).astype(int)

    def _split(how, **more):
        shutil.rmtree(proj, ignore_errors=True)     # parts made before are found again
        os.makedirs(proj)
        monkeypatch.setenv("CARD_HOW", how)
        said = []
        got = stem_split.split(src, proj, "ok", "model", log=said.append, **more)
        voc = _read(got["vocals"]).astype(int)
        loud = {0.5: "card", 0.25: "processor"}
        share = min(loud, key=lambda k: np.abs(voc - song * k).max())
        assert np.abs(voc - song * share).max() <= 2
        assert np.abs(voc + _read(got["instrumental"]) - song).max() <= 1
        return loud[share], " ".join(said)
    return _split


windows = pytest.mark.skipif(sys.platform != "win32",
                             reason="the card is used on Windows only")


def _trying():
    return [v["trying"] for v in stem_card._note().values()]


@windows
def test_the_card_does_the_split_and_is_trusted_from_then_on(card):
    did, said = card("ok")
    assert did == "card" and "Test Card" in said and "processor" not in said
    assert _trying() == [False]
    assert [v["checked"] for v in stem_card._note().values()] == [True]


@windows
@pytest.mark.parametrize("how", ["lost", "die", "nan", "hang"])
def test_a_card_that_fails_is_not_used_again(card, monkeypatch, how):
    monkeypatch.setattr(stem_card, "PATIENCE", 6 if how == "hang" else 60)
    did, said = card(how)
    assert did == "processor" and "from now on" in said
    assert _trying() == [True] and stem_card.chosen() is None
    assert stem_card.download_size() == 0
    did, said = card("ok")                  # the card would work now: not asked
    assert did == "processor" and said == ""


@windows
def test_a_card_without_free_memory_is_tried_again_next_time(card):
    did, said = card("full")
    assert did == "processor" and "this time" in said
    assert _trying() == [False]
    assert card("ok")[0] == "card"


@windows
def test_a_pc_that_went_off_during_a_split_does_not_use_the_card(card):
    stem_card._started(CARD)                # the note is there, nobody took it back
    assert card("ok") == ("processor", "")


@windows
def test_stopping_a_split_is_not_the_cards_fault(card):
    with pytest.raises(stem_split.Cancelled):
        card("hang", cancel=lambda: _trying() == [True])
    assert _trying() == [False] and stem_card.chosen() == CARD


@windows
def test_a_damaged_library_is_not_loaded(card):
    with open(stem_card._paths()[1], "wb") as f:
        f.write(b"bad")
    assert card("ok")[0] == "processor"
    assert stem_card.download_size() == payloads.HOST_PAYLOADS[stem_card.RUNTIME].size


@windows
def test_the_best_card_is_chosen_and_built_in_graphics_are_left_out(card, monkeypatch):
    built_in = (0, "Built in", "1002-0001-00000001", 2e9)
    small = (2, "Small", "10de-0002-00000003", 4e9)
    monkeypatch.setattr(stem_card, "cards", lambda: [built_in, small, CARD])
    assert stem_card.chosen() == CARD
    monkeypatch.setattr(stem_card, "cards", lambda: [built_in])
    assert stem_card.chosen() is None and stem_card.download_size() == 0
    monkeypatch.setattr(stem_card, "cards", lambda: [CARD])
    monkeypatch.setenv("PAD_SPLIT_CARD", "0")
    assert stem_card.chosen() is None


@windows
def test_windows_names_its_cards():
    for number, name, key, memory in stem_card.cards():
        assert number >= 0 and name and len(key) == 18 and memory >= 0


def test_other_systems_use_the_processor(monkeypatch):
    monkeypatch.delenv("PAD_SPLIT_CARD")
    monkeypatch.setattr(stem_card.sys, "platform", "linux")
    monkeypatch.setattr(stem_card, "cards", lambda: 1 / 0)
    assert stem_card.chosen() is None and stem_card.download_size() == 0


def test_a_failed_card_download_leaves_the_split_to_the_processor(monkeypatch, tmp_path):
    monkeypatch.setenv("PAD_PAYLOAD_DIR", str(tmp_path))
    monkeypatch.delenv("PAD_NO_TOOL_DOWNLOAD", raising=False)

    def _no(*a, **k):
        raise RuntimeError("no internet")
    monkeypatch.setattr(payloads, "ensure_cached", _no)
    said = []
    assert stem_card.fetch(log=said.append) is False and "no internet" in said[0]


def test_a_cards_result_and_speed_are_compared_with_the_processors(monkeypatch):
    clock = [0.0]
    monkeypatch.setattr(stem_card.time, "perf_counter", lambda: clock[0])

    def _runs(seconds, add=0.0):
        def infer(x):
            clock[0] += seconds
            return x + add
        return infer
    stem_card.check(_runs(0.2), _runs(1))
    stem_card.check(_runs(0.2, 1e-4), _runs(1))
    for wrong in (0.01, np.nan):
        with pytest.raises(RuntimeError, match="not right"):
            stem_card.check(_runs(0.2, wrong), _runs(1))
    with pytest.raises(RuntimeError, match="slower"):
        stem_card.check(_runs(1.5), _runs(1))


def test_the_pieces_hand_on_what_the_next_ones_need(monkeypatch, tmp_path):
    """Three steps cut into three models: a=mix, b=a, c=a+b."""
    from tests.test_pad2334_split_last_step import MODEL, _names
    shape = (1, 2)
    monkeypatch.setattr(stem_card, "PIECES", (
        ((b"a", shape),), ((b"b", shape),), ((b"stems", shape),)))

    def _clean(_library, model, path):
        with open(path, "wb") as f:
            f.write(model)
    monkeypatch.setattr(stem_card, "_clean", _clean)
    made = []
    got = stem_card.Pieces(made.append, MODEL, str(tmp_path), "lib")
    assert [ins for _o, ins, _outs in got.runs] == [[b"mix"], [b"a"], [b"a", b"b"]]
    assert [_names(m, 11, 1) for m in made] == [[b"mix"], [b"a"], [b"a", b"b"]]
    assert [_names(m, 12, 1) for m in made] == [[b"a"], [b"b"], [b"stems"]]
    assert os.listdir(tmp_path) == []


def test_a_note_that_cannot_be_read_is_no_note(monkeypatch, tmp_path):
    monkeypatch.setenv("PAD_PAYLOAD_DIR", str(tmp_path))
    for text in ("", "[]", '{"a": 1}'):
        with open(stem_card._note_path(), "w") as f:
            f.write(text)
        assert stem_card._note() == {}
    stem_card._started(CARD)
    with open(stem_card._note_path()) as f:
        assert list(json.load(f).values())[0]["trying"] is True
