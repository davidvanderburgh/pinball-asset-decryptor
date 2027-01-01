"""PAD-2774: Draft from a movie plays a film with too few key frames on the graphics card, where that gives the same."""
import sys
import threading
import time
from types import SimpleNamespace

import numpy as np
import pytest

from pinball_decryptor.core import film_card as fc, film_draft as fd, film_keys as fk, video
from tests.test_pad2651_film_keys import Seen, _make, _pictures

pytestmark = pytest.mark.skipif(not video.find_ffmpeg(), reason="needs ffmpeg")
CARD = fc.Card("none", "none", "nv12")


@pytest.fixture(scope="module")
def sparse(tmp_path_factory):
    return _make(tmp_path_factory.mktemp("film") / "sparse.mkv", 100)


@pytest.fixture(scope="module")
def mp4(tmp_path_factory):
    return _make(tmp_path_factory.mktemp("film") / "sparse.mp4", 100)


@pytest.fixture
def asked(monkeypatch):
    """A card is wanted, for a film this short as well."""
    monkeypatch.delenv("PAD_FILM_CARD")
    monkeypatch.setattr(fc, "WORTH", 60.0)


class Fake:
    """In the card's place: the processor plays it, and *change(number, time, picture)* may spoil that.  The trial has
    a clock of its own, on which a picture takes the processor 4 seconds and the card *pace*: a busy computer must not
    decide a test."""

    def __init__(self, monkeypatch, change=None, after=None, pace=1.0):
        clock = [0.0]
        monkeypatch.setattr(fc, "time", SimpleNamespace(perf_counter=lambda: clock[0]))

        def paced(seconds, put, long):
            def taken(at, pic):
                clock[0] += long
                put(at, pic)
            return taken if round(seconds) == fc.TRIAL else put
        self.parts, real = [], fd._read_part

        def part(ffmpeg, path, start, seconds, chain, keys, put, stop, index=None, origin=0.0, card=None):
            self.parts.append((card, round(seconds)))
            if card is None:
                return real(ffmpeg, path, start, seconds, chain, keys, paced(seconds, put, 4.0), stop, index, origin)
            n = [0]

            def changed(at, pic):
                n[0] += 1
                at, pic = change(n[0], at, pic) if change and round(seconds) == fc.TRIAL else (at, pic)
                if after and round(seconds) != fc.TRIAL:
                    after(n[0])
                paced(seconds, put, pace)(at, pic)
            real(ffmpeg, path, start, seconds, chain.replace(card.down + ",", ""), keys, changed, stop, index, origin)
        monkeypatch.setattr(fd, "_read_part", part)
        monkeypatch.setattr(fc, "cards", lambda *_a: [CARD])

    @property
    def whole(self):
        return [card for card, seconds in self.parts if seconds != fc.TRIAL]


def _before(path):
    """The pictures the processor gives."""
    with pytest.MonkeyPatch.context() as m:
        m.setenv("PAD_FILM_CARD", "0")
        return _pictures(path)


def _said(path):
    got = []
    fd._sample(path, Seen(), lambda: False, lambda v: None, lambda *a: None, got.append)
    return got


@pytest.mark.parametrize("which", ["sparse", "mp4"])
def test_the_card_plays_the_film_when_it_is_as_good_and_sooner(request, monkeypatch, asked, which):
    path = request.getfixturevalue(which)
    before = _before(path)
    fake = Fake(monkeypatch)
    assert _pictures(path) == before
    assert [c for c in fake.whole if c] == [CARD] * fd.READERS
    assert "graphics card plays it" in " ".join(_said(path))


def _late(n, at, pic):
    return at + 0.1 * (n == 3), pic


def _other(n, at, pic):
    return at, np.zeros_like(pic) if n == 3 else pic


def _dead(n, at, pic):
    raise fc.Failed("no")


@pytest.mark.parametrize("change,pace", [(_late, 1.0), (_other, 1.0), (_dead, 1.0), (None, 4.0), (None, 9.0)])
def test_the_processor_plays_it_when_the_card_is_not(sparse, monkeypatch, asked, change, pace):
    before = _before(sparse)
    fake = Fake(monkeypatch, change, pace=pace)
    assert _pictures(sparse) == before
    assert fake.whole == [None] * fd.READERS
    assert "processor plays it, which" in " ".join(_said(sparse))


def test_a_card_that_stops_half_way_leaves_the_rest_to_the_processor(sparse, monkeypatch, asked):
    before = _before(sparse)
    count = []

    def after(n):
        count.append(n)
        if len(count) > 20:
            raise fc.Failed("gone")
    fake = Fake(monkeypatch, after=after)
    assert _pictures(sparse) == before
    assert fake.whole.count(CARD) == fd.READERS and fake.whole.count(None) >= 1


def test_an_index_that_fails_under_the_card_is_still_a_bad_index(sparse, monkeypatch, asked):
    before = _before(sparse)
    real, count = fk.Keys.stretch, [0]

    def fails(self, *args):
        count[0] += 1
        if count[0] > 2:
            raise fk.BadIndex("not there")
        return real(self, *args)
    monkeypatch.setattr(fk.Keys, "stretch", fails)
    fake = Fake(monkeypatch)
    got = _pictures(sparse)
    assert len(got) >= len(before) and CARD in fake.whole


@pytest.mark.parametrize("had,code,fed,fine", [
    ([0.0, 2.0, 4.0, 6.0, 8.0], 0, [True], True), ([0.0, 2.0, 4.0], 0, [True], False), ([0.0, 9.0], 0, [True], False),
    ([], 0, [True], False), ([0.0, 2.0, 4.0, 6.0, 8.0], 1, [True], False), ([0.0, 2.0, 4.0, 6.0, 8.0], 0, [], False)])
def test_what_counts_as_played_to_the_end(had, code, fed, fine):
    class Proc:
        def wait(self, _t):
            return code
    args = (Proc(), had, 11.0, fed, threading.Thread())
    if fine:
        return fd._played_to_the_end(*args)
    with pytest.raises(fc.Failed):
        fd._played_to_the_end(*args)


def _part(path, card, stop=lambda: False):
    got = []
    fd._read_part(video.find_ffmpeg(), path, 0.0, 130.0, fd._look_chain((320, 180), (0, 0, 1, 1), "", 1.95, card), False,
                  lambda at, pic: got.append(at), stop, None, 0.0, card)
    return got


def test_ffmpeg_without_such_a_card_fails_and_says_so(mp4):
    with pytest.raises(fc.Failed):
        _part(mp4, fc.Card("no-such-card", "nv12", "nv12"))


def test_a_card_that_hangs_is_given_up(mp4, monkeypatch):
    monkeypatch.setattr(fc, "STILL", -1.0)
    monkeypatch.setattr(fd, "_look_chain", lambda *a: "realtime,select='not(mod(n,20))',scale=224:224,showinfo")
    monkeypatch.setattr(fc.Card, "args", property(lambda self: []))
    t = time.time()
    with pytest.raises(fc.Failed):
        _part(mp4, CARD)
    assert time.time() - t < 30


def test_only_the_frames_looked_at_leave_the_card():
    chain = fd._look_chain((3840, 2160), (0, 0.1, 1, 0.8), "", 1.95, fc.Card("a", "b", "p010le"))
    assert chain.split(",").index("hwdownload") < chain.split(",").index("format=p010le")
    assert chain.index("select=") < chain.index("hwdownload") < chain.index("crop=") < chain.index("scale=")
    assert "hwdownload" not in fd._look_chain((3840, 2160), (0, 0.1, 1, 0.8), "", 1.95)


def test_which_cards_are_tried(monkeypatch, asked):
    monkeypatch.setattr(fc, "WORTH", 600.0)
    for system, ways in (("win32", ["d3d11va", "cuda"]), ("linux", ["cuda", "vaapi"]), ("darwin", ["videotoolbox"])):
        monkeypatch.setattr(sys, "platform", system)
        assert [c.way for c in fc.cards("yuv420p10le", 7000)] == ways
        assert {c.back for c in fc.cards("yuv420p10le", 7000)} == {"p010le"}
        assert {c.back for c in fc.cards("yuv420p", 7000)} == {"nv12"}
        assert not fc.cards("yuv444p", 7000) and not fc.cards("yuv420p", 599) and not fc.cards("", 7000)
    monkeypatch.setenv("PAD_FILM_CARD", "0")
    assert not fc.cards("yuv420p", 7000)


def test_a_dark_stretch_says_nothing_about_the_card():
    dark, light = np.zeros((4, 4, 3), np.uint8), np.full((4, 4, 3), 90, np.uint8)
    at, clock = [], [0.0]

    def play(card, start, seconds, put):
        at.append(start)
        for n in range(3):
            clock[0] += 1.0 if card else 4.0
            put(start + 2 * n, dark if start == 500 or card else light)
    with pytest.MonkeyPatch.context() as m:
        m.setattr(fc, "cards", lambda *_a: [CARD])
        m.setattr(fc, "time", SimpleNamespace(perf_counter=lambda: clock[0]))
        assert fc.choose("yuv420p", 1000, play, lambda pic: pic.any())[0] is None      # the card shows nothing at all
        assert sorted(set(at)) == [350, 500]


def test_the_processor_stops_the_trial_once_it_is_behind(monkeypatch):
    pic, clock, asked = np.full((4, 4, 3), 90, np.uint8), [0.0], []

    def play(card, start, seconds, put):
        for n in range(10):
            clock[0] += 1.0 if card else 4.0
            asked.append(card)
            put(start + 2 * n, pic)
    monkeypatch.setattr(fc, "cards", lambda *_a: [CARD])
    monkeypatch.setattr(fc, "time", SimpleNamespace(perf_counter=lambda: clock[0]))
    assert fc.choose("yuv420p", 1000, play, lambda pic: True) == (CARD, 4.0)
    assert asked.count(CARD) == 10 and asked.count(None) == fc.ENOUGH


def test_a_stop_ends_it_at_once(sparse, monkeypatch, asked):
    Fake(monkeypatch)
    seen = []

    class Few(Seen):
        def put(self, pic, done):
            seen.append(1)
    t = time.time()
    fd._sample(sparse, Few(), lambda: len(seen) > 5, lambda v: None, lambda *a: None)
    assert time.time() - t < 30
    assert not [t for t in threading.enumerate() if t.name in ("pad-film-feed", "pad-film-times", "pad-film-part")]


@pytest.mark.parametrize("pix_fmt", ["yuv420p", "yuv420p10le"])
def test_this_computers_own_card(tmp_path, pix_fmt):
    """Skipped where there is none.  The card's pictures are the processor's, 8 bits a color and 10."""
    path = str(tmp_path / "film.mkv")
    import subprocess
    subprocess.run([video.find_ffmpeg(), "-v", "error", "-nostdin", "-y", "-f", "lavfi", "-i", "testsrc2=s=640x360:r=10:d=40",
                    "-c:v", "libx265", "-preset", "ultrafast", "-x265-params", "log-level=none:keyint=100:min-keyint=100",
                    "-pix_fmt", pix_fmt, path], check=True)
    chain = (640, 360), (0, 0, 1, 1), "", 1.95

    def play(card):
        got = []
        fd._read_part(video.find_ffmpeg(), path, 0.0, 40.0, fd._look_chain(*chain, card), False,
                      lambda at, pic: got.append((at, pic)), lambda: False, fk.load(path, 40.0), 0.0, card)
        return got
    for way, frames in fc.WAYS.get(sys.platform, ()):
        try:
            got = play(fc.Card(way, frames, fc.BACK[pix_fmt]))
        except fc.Failed:
            continue
        assert fc.same(got, play(None)), "the card shows something else"
        return
    pytest.skip("no card that plays H.265 here")
