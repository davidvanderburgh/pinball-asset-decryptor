"""PAD-2651: Draft from a movie takes an MKV's key frames by the film's index, and gets the very same pictures."""
import hashlib
import io
import os
import subprocess
import threading
import time

import numpy as np
import pytest

from pinball_decryptor.core import film_draft as fd, film_keys as fk, video

pytestmark = pytest.mark.skipif(not video.find_ffmpeg(), reason="needs ffmpeg")
LONG = 130                                                      # seconds: long enough to be read in four parts


def _make(path, gop, *more, seconds=LONG):
    """A film with a sound track before its picture, as many have."""
    subprocess.run([video.find_ffmpeg(), "-v", "error", "-nostdin", "-y", "-f", "lavfi", "-i", "sine=d=%d" % seconds,
                    "-f", "lavfi", "-i", "testsrc2=s=320x180:r=10:d=%d" % seconds, "-map", "0:a", "-map", "1:v",
                    "-c:a", "aac", "-c:v", "libx264", "-preset", "veryfast", "-bf", "2", "-g", str(gop),
                    "-sc_threshold", "0", "-pix_fmt", "yuv420p", *more, str(path)], check=True)
    return str(path)


@pytest.fixture(scope="module")
def film(tmp_path_factory):
    return _make(tmp_path_factory.mktemp("film") / "film.mkv", 15)


@pytest.fixture(scope="module")
def sparse(tmp_path_factory):
    return _make(tmp_path_factory.mktemp("film") / "sparse.mkv", 100)


class Seen:
    """In the model's place: a picture's numbers are its checksum."""

    def put(self, pic, done):
        done(np.frombuffer(hashlib.md5(pic.tobytes()).digest(), np.uint8))


def _pictures(path, stop=lambda: False):
    f = fd._sample(path, Seen(), stop, lambda v: None, lambda *a: None)()
    return [(round(float(t), 3), v.astype(np.uint8).tobytes()) for t, v in zip(f.times, f.vecs)]


def _whole(monkeypatch, path):
    """The pictures as they were read before."""
    with monkeypatch.context() as m:
        m.setattr(fk, "load", lambda *a: None)
        return _pictures(path)


def _same(got, before):
    """The way before had a key frame just past the end of a part twice, and its times are rounded to 1 ms."""
    once = {}
    for t, p in before:
        once.setdefault(p, t)
    assert [p for _t, p in got] == list(once)
    assert max(abs(t - once[p]) for t, p in got) < 0.002


def _only_by_index(monkeypatch):
    """Reading the film any other way fails the test."""
    real = fd._read_part

    def part(*args):
        assert args[8] is not None, "read the slow way"
        return real(*args)
    monkeypatch.setattr(fd, "_read_part", part)


def _changed(path, out, change):
    data = bytearray(open(path, "rb").read())
    new = change(data)
    data = data if new is None else new
    with open(str(out), "wb") as f:
        f.write(data)
    return str(out)


def _index_at(data):
    """``(start, end)`` of what the film's index holds."""
    at = data.rindex(fk.CUES.to_bytes(4, "big"))
    size, a = fk._number(data, at + 4)
    return a, a + size


def _entries(data, ident):
    """Where the elements *ident* of the index's places are."""
    a, b = _index_at(data)
    for i, x, y in fk._kids(data, a, b):
        if i != 0xBB:                                           # its checksum
            continue
        for j, p, q in fk._kids(data, x, y):
            if j == ident:
                yield p, q
            if j == 0xB7:
                yield from ((r, s) for k, r, s in fk._kids(data, p, q) if k == ident)


def _without_places(data):
    for r, _s in list(_entries(data, 0xF0)):
        assert data[r - 2] == 0xF0
        data[r - 2] = fk.VOID


def _with_16k_more(data):
    """16 KB of nothing put between two clusters half way, as in a film of David's: the header does not know."""
    at = data.index(fk.CLUSTER.to_bytes(4, "big"), len(data) // 2)
    return data[:at] + bytes(16384) + data[at:]


def test_the_key_frames_are_the_same_pictures_and_little_is_read(film, monkeypatch):
    before = _whole(monkeypatch, film)
    _only_by_index(monkeypatch)
    _same(_pictures(film), before)
    assert len(before) > 80
    out = io.BytesIO()
    fk.load(film, LONG).feed(out, 0, LONG)
    assert len(out.getvalue()) < os.path.getsize(film) / 2


def test_a_film_with_few_key_frames_is_read_whole_and_only_once(sparse, monkeypatch):
    before = _whole(monkeypatch, sparse)
    asked = []
    _only_by_index(monkeypatch)
    real = fd._read_part
    monkeypatch.setattr(fd, "_read_part", lambda *a: (asked.append(a[5]), real(*a)))
    _same(_pictures(sparse), before)
    assert len(before) > 55
    assert asked == [False] * fd.READERS


@pytest.mark.parametrize("change", [_without_places, _with_16k_more])
def test_an_index_that_is_a_little_off_still_works(film, tmp_path, monkeypatch, change):
    odd = _changed(film, tmp_path / "odd.mkv", change)
    good = _pictures(film)
    _only_by_index(monkeypatch)
    assert _pictures(odd) == good


def test_a_film_that_does_not_start_at_nought(tmp_path, monkeypatch):
    late = _make(tmp_path / "late.mkv", 15, "-output_ts_offset", "7")
    before = _whole(monkeypatch, late)
    _only_by_index(monkeypatch)
    _same(_pictures(late), before)


def _zeros(data):
    a, b = _index_at(data)
    data[a:b] = bytes(b - a)


def _wrong_times(data):
    for p, q in list(_entries(data, 0xB3)):
        data[p:q] = (int.from_bytes(data[p:q], "big") + 3).to_bytes(q - p, "big")


def _wrong_places(data):
    for p, q in list(_entries(data, 0xF1)):
        data[p:q] = (int.from_bytes(data[p:q], "big") + 3).to_bytes(q - p, "big")


@pytest.mark.parametrize("change", [
    _zeros, _wrong_times, _wrong_places, lambda d: d[:len(d) // 2], lambda d: d[:40], lambda d: d[:0], lambda d: bytes(9999),
    lambda d: d[:4] + bytes(len(d) - 4)])
def test_a_film_with_a_bad_index_is_read_as_before(film, tmp_path, change):
    assert fk.load(_changed(film, tmp_path / "bad.mkv", change), LONG) is None


def test_an_index_that_leaves_some_out_is_not_used(film):
    assert fk.load(film, LONG) is not None
    assert fk.load(film, LONG + 60) is None


def test_other_films_are_read_as_before(tmp_path):
    assert fk.load(_make(tmp_path / "film.mp4", 15, seconds=5), 5) is None
    assert fk.load(str(tmp_path / "none.mkv"), 5) is None


@pytest.mark.parametrize("which,what", [("film", "_cluster_at"), ("sparse", "stretch")])
def test_an_index_that_fails_half_way_leaves_the_whole_film_read(request, monkeypatch, which, what):
    path = request.getfixturevalue(which)
    good = _pictures(path)
    real, count = getattr(fk.Keys, what), [0]

    def fails(self, *args):
        count[0] += 1
        if count[0] > (40 if what == "_cluster_at" else 2):
            raise fk.BadIndex("not there")
        return real(self, *args)
    monkeypatch.setattr(fk.Keys, what, fails)
    _same(good, _pictures(path))


@pytest.mark.parametrize("which", ["film", "sparse"])
def test_a_stop_ends_the_reading_at_once(request, which):
    path = request.getfixturevalue(which)
    seen = []

    class Few(Seen):
        def put(self, pic, done):
            seen.append(1)
    t = time.time()
    fd._sample(path, Few(), lambda: len(seen) > 5, lambda v: None, lambda *a: None)
    assert time.time() - t < 30
    assert not [t for t in threading.enumerate() if t.name in ("pad-film-feed", "pad-film-times", "pad-film-part")]
