"""PAD-2766: "Sharpen with AI" shown arriving: the frames a clip's job hands the page while it works, the row of them, the
emulator's job over a card, and the clip as picked that the page lays over the sharpened one.  The tool is faked; what
the page does with them was filmed for the ticket (scripts/shot_pad2766.py)."""
import contextlib
import io
import os
import shutil
import subprocess
import time

import pytest
from PIL import Image

from pinball_decryptor.core import hd_videos, sharpen, sharpen_peek
from tests.test_pad2290_sharpen import RED, _until, clip, tool  # noqa: F401
from tests.webui_harness import web_app


POPEN = subprocess.Popen


def _png(size=(32, 18), color=(10, 20, 200)):
    b = io.BytesIO()
    Image.new("RGB", size, color).save(b, "PNG")
    return b.getvalue()


def _file(path, data):
    with open(path, "wb") as f:
        f.write(data)
    return str(path)


def _gone(folder, seconds=6.0):
    end = time.time() + seconds
    while os.path.isdir(folder) and time.time() < end:
        time.sleep(0.05)
    return not os.path.isdir(folder)


@pytest.fixture(autouse=True)
def no_grace(monkeypatch):
    monkeypatch.setattr(sharpen_peek, "GRACE", 0.0)


# ------------------------------------------------- the loop round the tool
class FakeTool:
    """Writes one enlarged picture at every look, its first half first."""
    half = True

    def __init__(self, cmd, **_k):
        self.src, self.dst = cmd[cmd.index("-i") + 1], cmd[cmd.index("-o") + 1]
        self.todo = sorted(os.listdir(self.src))
        self.part = None
        self.code = None

    def poll(self):
        if self.part:
            _file(*self.part)
            self.part = None
        elif self.todo:
            n = self.todo.pop(0)
            with Image.open(os.path.join(self.src, n)) as im:
                b = io.BytesIO()
                im.resize((im.width * 2, im.height * 2)).save(b, "PNG")
            path, data = os.path.join(self.dst, n), b.getvalue()
            _file(path, data[:len(data) // 2] if self.half else data)
            self.part = (path, data) if self.half else None
        elif self.code is None:
            self.code = 0
        return self.code

    def kill(self):
        self.code = 1

    wait = kill


@pytest.fixture
def loop(tmp_path, monkeypatch):
    monkeypatch.setattr(sharpen.subprocess, "Popen", FakeTool)
    monkeypatch.setattr(sharpen, "tool_dir", lambda: str(tmp_path))
    monkeypatch.setattr(sharpen, "_exe", lambda folder: "tool")
    images = [Image.new("RGB", (16, 8), (20 * i, 50, 90)) for i in range(5)]

    def run(show):
        return sharpen._enlarge(images, str(tmp_path / "work"), "m", 2, None, show=show)
    return run


def test_every_picture_is_shown_whole_and_in_order(loop):
    peek_says, got = [], []

    def show(i, before, after):
        with open(after, "rb") as f:
            whole = f.read().endswith(sharpen_peek._WHOLE)
        peek_says.append(whole)
        if not whole:
            return False
        with Image.open(before) as a, Image.open(after) as b:
            got.append((i, a.size, b.size))
        return True
    assert len(loop(show)) == 5
    assert got == [(i, (16, 8), (32, 16)) for i in range(5)]
    assert False in peek_says                   # a half-written one came by, and was offered again


def test_a_preview_that_breaks_does_not_stop_the_job(loop):
    def show(*_a):
        raise RuntimeError("no preview today")
    assert len(loop(show)) == 5


# --------------------------------------------------------- a clip's frames
def test_the_row_fills_from_the_left_and_goes_with_the_job(tmp_path):
    was, now = _file(tmp_path / "a.png", _png()), _file(tmp_path / "b.png", _png((64, 36), RED))
    told = []
    peek = sharpen_peek.Peek(cells=4, on_change=lambda: told.append(list(peek.cells)))
    peek.first(_png())
    peek.settle()
    assert peek.pair[0] and not peek.pair[1]
    for i in range(10):
        assert peek.frame(i, 10, was, now)
    peek.settle()
    assert all(peek.cells) and told
    for one in told:                            # never a gap
        filled = [bool(c) for c in one]
        assert filled == sorted(filled, reverse=True)
    with Image.open(peek.pair[0]) as a, Image.open(peek.pair[1]) as b:
        assert a.size == b.size == (64, 36)     # the two lie on each other
    peek.close()
    assert _gone(peek.folder)
    assert peek.frame(0, 10, was, now)          # late: nothing to do, nothing raised


def test_a_half_written_frame_is_asked_for_again(tmp_path):
    png = _png((64, 36), RED)
    was, now = _file(tmp_path / "a.png", _png()), _file(tmp_path / "b.png", png[:-20])
    peek = sharpen_peek.Peek(cells=2)
    assert peek.frame(0, 2, was, now) is False
    _file(now, png)
    assert peek.frame(0, 2, was, now) is True
    peek.settle()
    assert peek.cells[0] and not peek.cells[1]
    peek.close()


# ------------------------------------------------------------ the Video tab
def test_the_video_tab_shows_the_frames_then_both_clips(tmp_path, clip, tool, monkeypatch):  # noqa: F811
    from pinball_decryptor.core import checksums
    monkeypatch.setattr(sharpen_peek, "EVERY", 0.0)
    assets, _slots, rep, _slot = clip("mp4")
    checksums.generate_checksums(assets)
    rel, seen = "clips/intro.mp4", []
    with web_app(tmp_path, mfr="stern") as w:
        w.run(lambda: w.window.write_assets_var.set(assets))
        w.call("video.scan")
        _until(w, "video", lambda s: not s.get("scanning") and s.get("rows"))
        w.answers = [rep]
        w.call("video.choose", rel)
        w.call("video.select", rel)
        st = _until(w, "video", lambda s: s["sharp"] and s["sharp"]["rel"] == rel and s["preview"]["rep"]["poster"])
        assert st["preview"]["pick"] is None and "cells" not in st["sharp"]
        poster = st["preview"]["rep"]["poster"]
        drawn = []                              # the folders the frames were in
        made = sharpen_peek.Peek

        def peek(*a, **k):
            drawn.append(made(*a, **k))
            return drawn[-1]
        monkeypatch.setattr(sharpen_peek, "Peek", peek)

        def look(s):
            seen.append(dict(s["sharp"]))
            return s["sharp"]["phase"] == "done" and "cells" not in s["sharp"]
        w.call("video.set_sharpen", [rel], True)
        st = _until(w, "video", look)
        # the clip as picked is there at once, its still with it: the sweep starts on it
        pick = st["preview"]["pick"]
        assert pick["path"] == st["sharp"]["pick"] == rep and pick["poster"] == poster
        assert st["preview"]["rep"]["path"] != rep
        assert len(drawn) == 1 and _gone(drawn[0].folder)
        assert all(drawn[0].cells) and drawn[0].pair[1]
        # unticked: one clip again
        w.call("video.set_sharpen", [rel], False)
        st = _until(w, "video", lambda s: not s["sharp"]["on"])
        assert st["preview"]["pick"] is None and st["preview"]["rep"]["path"] == rep


def test_a_still_on_its_way_is_not_lost_when_the_pane_reloads(tmp_path, clip, tool, monkeypatch):  # noqa: F811
    from pinball_decryptor.core import checksums
    from pinball_decryptor.webui import video_helpers as vh
    assets, _slots, rep, _slot = clip("mp4")
    checksums.generate_checksums(assets)
    rel, real = "clips/intro.mp4", vh.representative_poster

    def slow(*a, **k):
        time.sleep(0.5)
        return real(*a, **k)
    monkeypatch.setattr(vh, "representative_poster", slow)
    with web_app(tmp_path, mfr="stern") as w:
        w.run(lambda: w.window.write_assets_var.set(assets))
        w.call("video.scan")
        _until(w, "video", lambda s: not s.get("scanning") and s.get("rows"))
        w.answers = [rep]
        w.call("video.choose", rel)
        w.call("video.select", rel)
        _until(w, "video", lambda s: s["preview"]["rep"]["facts"] and not s["preview"]["rep"]["poster"])
        w.call("video.set_length", rel, "stretch")       # loads the pane again
        _until(w, "video", lambda s: s["preview"]["rep"]["poster"])


# --------------------------------------------------------- the emulator's job
def test_the_row_of_finished_clips_keeps_the_last_ones(tmp_path):
    was, now = _file(tmp_path / "a.png", _png()), _file(tmp_path / "b.png", _png((64, 36), RED))
    film = sharpen_peek.Film()
    n = sharpen_peek.KEEP + 9
    for i in range(n):
        peek = film.begin(hd_videos.Clip("/v/%02d.asset" % i, "", "k%d" % i, 64, 36, 3, 30.0))
        assert film.name == "%02d.asset" % i
        peek.frame(0, 3, was, now)
        film.made()
    assert len(film.done) == sharpen_peek.KEEP + 4
    assert all(os.path.isfile(p) for p in film.done)
    assert len(os.listdir(film.folder)) == len(film.done)
    folder = film.folder
    film.close()
    assert _gone(folder)


def test_the_card_says_which_clip_it_is_on_from_the_first(tmp_path, monkeypatch):
    from pinball_decryptor.webui import hd_videos_ui as ui
    was, now = _file(tmp_path / "a.png", _png()), _file(tmp_path / "b.png", _png((64, 36), RED))

    class Tab(ui.HdVideosMixin):
        def set(self, **k):
            states.append(k["hdv"])
    states = []
    film = sharpen_peek.Film()
    job = {"film": film, "n": 1, "of": 3, "part": 0.0}
    assert Tab._hdv_film(job) is None and Tab._hdv_film(None) is None
    peek = film.begin(hd_videos.Clip("/game/video/intro.mp4", "", "k", 64, 36, 3, 30.0))
    shown = Tab._hdv_film(job)
    assert shown["name"] == "intro.mp4" and (shown["n"], shown["of"], shown["done"]) == (1, 3, [])
    peek.frame(0, 3, was, now)
    peek.settle()
    film.made()
    shown = Tab._hdv_film(dict(job, part=0.5))
    assert shown["before"] and shown["after"] and shown["part"] == 0.5 and len(shown["done"]) == 1
    film.close()


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="needs ffmpeg")
@pytest.mark.parametrize("changed", [False, True])
def test_a_spike_3_cards_job_shows_its_clips_too(tmp_path, monkeypatch, changed):
    """PAD-2810: its clips come off the locked games volume and are made in 4K. Filmed on a Fallout LE card."""
    from pinball_decryptor.plugins.stern import engine
    from tests.test_pad2526_hd_videos import RIG, _mp4
    if not os.path.isdir(RIG):
        pytest.skip("rig not present")
    mod = hd_videos.rules(RIG)
    monkeypatch.setenv("PAD_HD_VIDEOS", str(tmp_path / "store"))
    with open(_mp4(tmp_path / "on_card.mp4"), "rb") as f:
        data = f.read()

    class Reader:
        def read_range(self, node, at, n):
            return data[at:at + n]

    @contextlib.contextmanager
    def games(image):
        opened.append(image)
        yield Reader()
    opened, seen = [], []
    monkeypatch.setattr(engine, "_spike3_card", lambda image: True)
    monkeypatch.setattr(hd_videos, "_spike3_games", games)
    monkeypatch.setattr(hd_videos, "_node", lambda reader, where: {"size": len(data)})
    monkeypatch.setattr(FakeTool, "half", False)
    monkeypatch.setattr(sharpen, "tool_dir", lambda: str(tmp_path))
    monkeypatch.setattr(sharpen, "_exe", lambda folder: "tool")
    monkeypatch.setattr(sharpen.subprocess, "Popen",
                        lambda cmd, **k: (FakeTool if "-i" in cmd and "-o" in cmd else POPEN)(cmd, **k))
    src, mine = "", data
    if changed:                                         # the last byte of the clip replaced in place
        mine = data[:-1] + bytes([data[-1] ^ 1])
        monkeypatch.setattr(hd_videos, "_runs", lambda path: [(len(data) - 1, mine[-1:])])
        src = hd_videos.RANGES + "ranges"
    card = hd_videos.Clip("/game/video/81.asset", src, mod.key_of(io.BytesIO(mine), len(mine)), 64, 36, 6, 30.0)
    film = sharpen_peek.Film(lambda: seen.append((film.name, film.now.pair if film.now else None)))
    assert hd_videos.make(mod, "card", [card], 2160, hd_videos.FB_SPIKE3, film=film) == (1, 0)
    assert opened == ["card"] and film.name == "81.asset"
    assert any(pair and pair[0] and pair[1] for _n, pair in seen)
    assert len(film.done) == 1 and os.path.isfile(film.done[0])
    film.close()
