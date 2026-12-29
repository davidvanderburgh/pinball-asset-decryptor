"""PAD-2650: the graphics card cuts the subject out, and the processor takes over when the card cannot.  No test touches
a real card: the helper process, the files and the note on disk are real, the model and the card are stand-ins."""
import hashlib
import os
import struct
import subprocess
import sys
import time

import pytest

from pinball_decryptor.core import cutout, cutout_card, payloads, stem_card, stem_split, video

np = pytest.importorskip("numpy")
Image = pytest.importorskip("PIL.Image")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CARD = (1, "Test Card", "10de-0001-00000002", 8e9)
FRAMES, STEP = 14, 12
windows = pytest.mark.skipif(sys.platform != "win32", reason="the card is used on Windows only")
needs_ffmpeg = pytest.mark.skipif(not video.find_ffmpeg(), reason="needs ffmpeg")

#: The subject is what is more red than green.  CARD_HOW: what the card does wrong, and at which picture.  Everybody
#: writes down who did a picture.
HELPER = """
import os, sys, time
sys.path.insert(0, %r)
import numpy as np
from pinball_decryptor.core import cutout, cutout_card, stem_split
way, at = os.environ["CARD_HOW"].split("@")
class Ort:
    who, n = "processor", 0
    def __init__(self, *a):
        pass
    def infer(self, name, x, out, shape):
        self.n += 1
        if self.who == "card" and self.n == int(at):
            if way == "lost":
                raise RuntimeError("887A0005 The GPU device instance has been suspended.")
            if way == "full":
                raise RuntimeError("8007000E Not enough memory resources are available.")
            if way == "die":
                os._exit(9)
            if way == "hang":
                time.sleep(60)
            if way == "nan":
                return np.full(shape, np.nan, np.float32)
        with open(os.environ["CARD_DID"], "a") as f:
            f.write(self.who + "\\n")
        return np.where(x[:, :1] > x[:, 1:2], 20, -20).astype(np.float32)
class Card(Ort):
    who = "card"
def open_model(library, model, folder, number, ready):
    assert number == 1 and library.endswith("onnxruntime.dll") and os.path.isdir(folder)
    return Card()
stem_split._Ort = Ort
cutout_card.open_model = open_model
print("a library chatting on stdout", flush=True)
sys.exit(cutout.worker_main(sys.argv[1:]))
""" % ROOT


@pytest.fixture
def card(tmp_path, monkeypatch):
    """A PC with a card, its library downloaded: ``card(how)`` sets how the card fares, ``card.did()`` says who did
    each picture."""
    script = tmp_path / "helper.py"
    script.write_text(HELPER, encoding="utf-8")
    monkeypatch.setattr(cutout, "_worker_command", lambda: ([sys.executable, str(script)], None))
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
    _how.did = lambda: (tmp_path / "did.txt").read_text().split()
    _how("ok@0")
    return _how


@pytest.fixture(scope="module")
def film(tmp_path_factory):
    """A red box that moves STEP pixels every frame, on green."""
    path = tmp_path_factory.mktemp("film") / "f.mov"
    subprocess.run([video.find_ffmpeg(), "-v", "error", "-nostdin", "-y",
                    "-f", "lavfi", "-i", "color=0x14C828:s=320x240:r=20", "-f", "lavfi", "-i", "color=0xD21E1E:s=60x80:r=20",
                    "-filter_complex", "[0][1]overlay=x=%d*n:y=60:shortest=1" % STEP, "-frames:v", str(FRAMES),
                    "-c:v", "prores_ks", "-profile:v", "3", str(path)], check=True)
    return str(path)


def _frames(path):
    raw = subprocess.run([video.find_ffmpeg(), "-v", "error", "-i", path, "-f", "rawvideo", "-pix_fmt", "rgba", "-"],
                         capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.uint8).reshape(-1, 240, 320, 4)


def _cut(film, tmp_path, **more):
    said, seen = [], []
    cut = cutout.cut_clip(film, str(tmp_path), cutout.plan_clip(film), ("lib", "model"),
                          lambda n, each: seen.append((n, each)), log=said.append, **more)
    now, was = ([int(np.flatnonzero(row)[0]) for row in rows]
                for rows in (_frames(cut)[:, 100, :, 3] > 128, _frames(film)[:, 100, :, 0] > 128))
    assert len(now) == len(set(was)) == FRAMES and np.abs(np.subtract(now, was)).max() <= 1, (now, was)
    assert [n for n, _each in seen] == list(range(1, FRAMES + 1)) and all(each > 0 for _n, each in seen)
    return " ".join(said)


def _note():
    return [(v["trying"], v.get("checked", False)) for v in stem_card._note(cutout_card.NOTE).values()]


@windows
@needs_ffmpeg
def test_the_card_cuts_the_clip_and_is_trusted_from_then_on(card, film, tmp_path):
    said = _cut(film, tmp_path)
    assert card.did() == ["card"] * FRAMES
    assert "Test Card" in said and "processor" not in said
    assert _note() == [(False, True)]


@windows
@needs_ffmpeg
@pytest.mark.parametrize("at", [1, 6])
@pytest.mark.parametrize("how", ["lost", "die", "nan", "hang"])
def test_the_processor_goes_on_where_the_card_fails(card, film, tmp_path, monkeypatch, how, at):
    ask = cutout.Helper._ask_card

    def _patient(self, raw):                        # the helper needs a moment to start, more on a busy PC
        monkeypatch.setattr(stem_card, "PATIENCE", 3 if how == "hang" and (self.answered or at == 1) else 60)
        return ask(self, raw)
    monkeypatch.setattr(cutout.Helper, "_ask_card", _patient)
    card("%s@%d" % (how, at))
    said = _cut(film, tmp_path)                     # every frame is there, once, in its place
    assert card.did() == ["card"] * (at - 1) + ["processor"] * (FRAMES - at + 1)
    assert "from now on" in said
    assert _note()[0][0] is True and cutout_card.begin() is None and cutout_card.download_size() == 0
    card("ok@0")                                    # it would work now: not asked
    with cutout.Running(("lib", "model"), log=lambda text: pytest.fail(text)) as helper:
        helper.mask(Image.new("RGB", (32, 32), "red"))
    assert card.did() == ["processor"]
    assert stem_card.chosen() == CARD               # songs are still split on it


@windows
def test_a_card_without_free_memory_is_tried_again_next_time(card):
    said = []
    for how, who in (("full@1", "processor"), ("ok@0", "card")):
        card(how)
        with cutout.Running(("lib", "model"), log=said.append) as helper:
            assert helper.mask(Image.new("RGB", (32, 32), "red")).min() == 1
        assert card.did() == [who] and _note()[0][0] is False
    assert "this time" in " ".join(said)


@windows
def test_stopping_is_not_the_cards_fault(card):
    card("hang@1")
    with pytest.raises(cutout.Cancelled):
        with cutout.Running(("lib", "model"), lambda: _note() == [(True, False)]) as helper:
            helper.mask(Image.new("RGB", (32, 32), "red"))
    assert _note() == [(False, False)] and stem_card.chosen(cutout_card.NOTE) == CARD


@windows
def test_closing_the_app_is_not_the_cards_fault(card):
    helper = cutout.Helper(("lib", "model"))
    helper.mask(Image.new("RGB", (32, 32), "red"))
    assert _note() == [(True, False)]
    helper.proc.stdin.close()                       # what an app that is gone looks like
    assert helper.proc.wait(20) == 0 and _note() == [(False, False)]
    helper.proc.stdout.close()


@windows
@pytest.mark.parametrize("note", [cutout_card.NOTE, stem_card.NOTE])
def test_a_card_that_took_the_pc_with_it_is_left_alone(card, note):
    stem_card._started(CARD, note)                  # nobody took it back
    assert cutout_card.begin() is None and cutout_card.download_size() == 0


@windows
def test_a_damaged_library_is_not_loaded_and_is_fetched_again(card):
    with open(stem_card._paths()[1], "wb") as f:
        f.write(b"bad")
    assert cutout_card.begin() is None
    assert cutout_card.download_size() == payloads.HOST_PAYLOADS[stem_card.RUNTIME].size


def test_the_download_counts_the_cards_part(monkeypatch):
    monkeypatch.setattr(stem_split, "platform_key", lambda: "win-x64")
    monkeypatch.setattr(cutout_card, "download_size", lambda: 25)
    seen = []

    def _fetch(models, key, what, progress, cancel, log):
        progress(60, 100)
        return "lib", ["model"]
    monkeypatch.setattr(stem_split, "fetch", _fetch)
    monkeypatch.setattr(cutout_card, "fetch", lambda progress, cancel, log: progress(20, 25))
    assert cutout.ensure(lambda *a: seen.append(a)) == ("lib", "model")
    assert seen == [(60, 125), (120, 125)]


# ------------------------------------------------------------ the strips
def _numbers(name, v):
    f = stem_split._field
    return f(5, f(1, len(v)) + f(2, 7) + f(8, name) + f(9, struct.pack("<%dq" % len(v), *v)))


def test_the_shapes_of_a_strip_are_written_into_the_model():
    step = cutout_card.Rows(b"/b", b"s", 256, 7, 8)
    keep = [_numbers(b"pads", [0, 0, 3, 3, 0, 0, 3, 3]), _numbers(b"padded", [1, 1, 64, 262, 262]), _numbers(b"one", [2])]
    shapes = [[1, 1, 1, 49, 256, 256], [1, 1, 49 * 65536, 1], [1, 1, 64, 49, 256, 256], [1, 64, 7, 7, 256, 256],
              [1, 64, 1792, 1792]]
    strips = [[1, 1, 1, 49, 32, 256], [1, 1, 49 * 8192, 1], [1, 1, 64, 49, 32, 256], [1, 64, 7, 7, 32, 256],
              [1, 64, 224, 1792]]
    made, want = (stem_split._field(7, b"".join(keep + [_numbers(b"n%d" % i, v) for i, v in enumerate(all_)]))
                  for all_ in (shapes, strips))
    assert cutout_card._strip(made, step) == want
    with pytest.raises(ValueError):                 # another model: not guessed at
        cutout_card._strip(want, step)


def test_strips_are_put_together_in_order():
    step = cutout_card.Rows(b"/b", b"s", 8, 3, 4)
    (x, look, _share), out = cutout_card._ends(step)
    look_at, freed = np.arange(8 * 8, dtype=np.float32).reshape(1, 1, 1, 1, 8, 8), []

    class Ort:
        def run(self, feeds, wanted, held):
            held.append(1)
            got = dict(feeds)
            assert got[x[0]].shape == (1, 1, 8, 8) and got[look[0]].shape == (1, 1, 1, 1, 2, 8)
            return [got[look[0]].reshape(1, 1, 2, 8)]

        def let_go(self, held):
            freed.extend(held)

    class First(Ort):
        def run(self, feeds, wanted, held):
            return [np.zeros((1, 1, 8, 8), np.float32), look_at]

    class Last(Ort):
        def run(self, feeds, wanted, held):
            return [feeds[0][1]]
    pieces = cutout_card.Pieces.__new__(cutout_card.Pieces)
    pieces.runs = [(First(), [b"input_image"], [(x[0], 0), (look[0], 0)], None), (Ort(), [x[0], look[0]], [out], step),
                   (Last(), [out[0]], [cutout_card.RESULT], None)]
    assert (pieces.infer(None, None, None, None) == look_at.reshape(1, 1, 8, 8)).all()
    assert len(freed) == 4


def test_what_counts_as_the_same_subject():
    rng = np.random.default_rng(1)
    want = np.where(rng.random((1, 1, 200, 200)) > 0.5, 9, -9).astype(np.float32)
    assert cutout_card.same(want + 1e-3, want)
    edge = want.copy()
    edge[0, 0, 0, :20] *= -1                        # half a pixel in a thousand
    assert cutout_card.same(edge, want)
    edge[0, 0, :2] *= -1
    assert not cutout_card.same(edge, want)
    assert not cutout_card.same(want * np.nan, want)
    picture = cutout_card._picture()
    assert picture.shape == (1024, 1024, 3) and (picture == cutout_card._picture()).all()


# ------------------------------------------------------------ the clip's frames
@needs_ffmpeg
def test_a_frame_that_cannot_be_finished_ends_the_clip_with_its_reason(film, tmp_path, monkeypatch):
    class Finder:
        card, seconds = None, 0.1

        def __init__(self, files, cancel=None, log=None):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def small(self, im):
            return np.ones((cutout.SIDE, cutout.SIDE), np.float32)
    monkeypatch.setattr(cutout, "Running", Finder)
    plan, seen, real = cutout.plan_clip(film), [], cutout._finished

    def _fails(im, small):
        seen.append(1)
        if len(seen) == 5:
            raise CutError("no more")
        return real(im, small)

    class CutError(Exception):
        pass
    monkeypatch.setattr(cutout, "_finished", _fails)
    at = time.monotonic()
    with pytest.raises(CutError, match="no more"):
        cutout.cut_clip(film, str(tmp_path), plan, None)
    assert os.listdir(tmp_path / "Cut outs") == [] and time.monotonic() - at < 20


def test_the_first_use_check_opens_the_whole_model_with_the_basic_clean_up_only(monkeypatch):
    """The card's library cannot open this model on the processor with every clean-up on."""
    seen, asked = [], []

    class Whole(stem_card.Basic):
        def __init__(self, *a):
            seen.append(a)
            self.C = __import__("ctypes")
            self._call = lambda name, types, options, *more: asked.append((name, more))
            self._prepare(None)

        def close(self):
            seen.append("closed")

    monkeypatch.setattr(stem_card, "Basic", Whole)
    monkeypatch.setattr(stem_card, "on_card", lambda *a: None)
    monkeypatch.setattr(stem_card, "trusted", lambda *a: False)
    monkeypatch.setattr(stem_card, "check", lambda *a: seen.append("checked"))
    monkeypatch.setattr(cutout_card, "Pieces", lambda *a: "pieces")
    assert cutout_card.open_model("lib", "model", ".", 0, lambda picture: picture) == "pieces"
    assert seen[0][:2] == ("lib", "model") and seen[1:] == ["checked", "closed"]
    assert asked == [("level", (1,))]
