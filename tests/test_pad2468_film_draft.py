"""PAD-2468 "Draft from a movie": a stretch of the user's movie, and of their songs, proposed for every slot."""
import os
import subprocess
import threading
import time

import numpy as np
import pytest

from pinball_decryptor.core import checksums, clip_cut, film_draft as fd, film_music, film_picture, picture_search, song_draft, video
from pinball_decryptor.core.registry import all_manufacturers, load_plugins
from tests import test_webui_video as tv
from tests.webui_harness import web_app

needs_ffmpeg = pytest.mark.skipif(not video.find_ffmpeg(), reason="needs ffmpeg")
SHOTS = ["red", "green", "blue", "yellow", "magenta", "cyan", "white", "orange"]
LONG = 4                                                        # seconds of each shot


def _ff(*args):
    subprocess.run([video.find_ffmpeg(), "-v", "error", "-nostdin", "-y", *map(str, args)], check=True)


def _shots(path, colours, seconds, size="320x180", sound=False):
    """A clip with one plain colour after another.  A white line down the middle: a flat picture shows nothing."""
    os.makedirs(os.path.dirname(str(path)), exist_ok=True)
    args = []
    for c in colours:
        args += ["-f", "lavfi", "-i", "color=%s:s=%s:r=20:d=%s,drawbox=x=iw/2:w=iw/8:color=gray:t=fill" % (c, size, seconds)]
    n = len(colours)
    if sound:
        args += ["-f", "lavfi", "-i", "sine=d=%s" % (n * seconds)]
    _ff(*args, "-filter_complex", "".join("[%d:v]" % i for i in range(n)) + "concat=n=%d:v=1:a=0[v]" % n, "-map", "[v]",
        *(["-map", "%d:a" % n, "-c:a", "aac"] if sound else []), "-c:v", "libx264", "-g", "20", "-pix_fmt", "yuv420p", path)
    return str(path)


def _tone(path, seconds, loud, busy=False):
    os.makedirs(os.path.dirname(str(path)), exist_ok=True)
    _ff("-f", "lavfi", "-i", "sine=f=%d:d=%s,volume=%s%s" % (
        900 if busy else 200, seconds, loud, ",tremolo=f=6:d=0.9" if busy else ""), "-ar", "44100", path)
    return str(path)


class Eyes:
    """The picture model's stand-in: the numbers of a picture are its colours."""
    hold = None

    def __init__(self, files):
        self.files = files

    def pictures(self, pics):
        if Eyes.hold is not None:
            Eyes.hold.wait(20)
        x = np.asarray(pics, np.float32).reshape(len(pics), -1, 3).mean(1) / 255.0
        x = np.concatenate([x, np.full((len(x), 1), 0.2, np.float32), np.zeros((len(x), 764), np.float32)], 1)
        return x / np.linalg.norm(x, axis=1, keepdims=True)

    def close(self):
        pass


@pytest.fixture(autouse=True)
def _model(monkeypatch, tmp_path_factory):
    Eyes.hold = None
    monkeypatch.setattr(picture_search, "Helper", Eyes)
    monkeypatch.setattr(picture_search, "ensure", lambda *a, **k: ("m",))
    monkeypatch.setattr(picture_search, "problem", lambda *a: "")
    monkeypatch.setattr(picture_search, "download_size", lambda *a: 0)
    monkeypatch.setattr(film_music, "why_not", lambda: "Not here.")             # PAD-2779: no download in a test
    monkeypatch.setenv("PAD_DRAFT_CACHE", str(tmp_path_factory.mktemp("draft")))


@pytest.fixture(scope="module")
def film(tmp_path_factory):
    return _shots(tmp_path_factory.mktemp("film") / "My film.mp4", SHOTS, LONG, sound=True)


# ---------------------------------------------------------------- the matching
def _unit(rows):
    rows = np.asarray(rows, np.float32)
    return rows / np.linalg.norm(rows, axis=1, keepdims=True)


def _fake_film(kinds, step=2.0):
    """A film that shows ``kinds[i]`` (a number) for *step* seconds each."""
    vecs = _unit(np.eye(max(kinds) + 1)[kinds] + 0.05)
    n = len(kinds)
    return fd.Film("film.mkv", n * step, (1920, 1080), (0.0, 0.0, 1.0, 1.0), "", np.arange(n) * step + 0.1, vecs,
                   np.ones(n, bool), 0.0, n * step)


def _fake_clip(name, kind, seconds, of, sha=""):
    c = fd.Clip(name, name, seconds, (1360, 768))
    c.vecs = _unit(np.eye(of)[[kind] * 3] + 0.05)
    c.sha = sha
    return c


def test_every_clip_gets_the_part_that_shows_the_same_as_long_as_itself():
    kinds = [k for k in range(10) for _ in range(5)]            # ten shots of ten seconds
    film = _fake_film(kinds)
    clips = [_fake_clip("c%d" % k, k, 2.5 + k / 3, 10) for k in range(10)]
    got = fd.propose(film, clips)
    assert set(got) == {c.rel for c in clips}
    for k, c in enumerate(clips):
        r = got[c.rel]
        assert 10 * k - 0.6 <= r["start"] and r["end"] <= 10 * k + 10.6, (k, r)
        assert r["end"] - r["start"] == pytest.approx(c.seconds, abs=0.002)
        assert r["sure"] == "good" and len(r["others"]) >= 3


def test_the_film_is_not_given_twice_while_there_is_more_of_it():
    film = _fake_film([0] * 20 + [1] * 20)                      # 40 seconds of each
    clips = [_fake_clip("c%d" % i, i % 2, 6.0, 2) for i in range(8)]
    got = sorted((r["start"], r["end"]) for r in fd.propose(film, clips).values())
    for (_a, end), (start, _b) in zip(got, got[1:]):
        assert start >= end - 0.6, got


def test_the_same_clip_in_two_slots_gets_the_same_part():
    film = _fake_film([0] * 20 + [1] * 20)
    got = fd.propose(film, [_fake_clip("a", 0, 3.0, 2, "x"), _fake_clip("b", 0, 3.0, 2, "x"), _fake_clip("c", 1, 3.0, 2)])
    assert got["a"] == got["b"] != got["c"]


def test_a_film_shorter_than_the_slot_is_used_whole():
    film = _fake_film([0] * 4)
    r = fd.propose(film, [_fake_clip("a", 0, 30.0, 1)])["a"]
    assert (r["start"], r["end"]) == (0.0, 8.0)


def test_a_match_that_is_none_is_called_weak():
    film = _fake_film([0] * 10 + [1] * 10 + [3] * 10)
    clips = [_fake_clip("c%d" % k, k, 3.0, 4) for k in range(3)]
    got = fd.propose(film, clips)
    assert got["c2"]["sure"] == "weak" and got["c0"]["sure"] != "weak"


def test_matching_can_be_stopped():
    with pytest.raises(fd.Cancelled):
        fd.propose(_fake_film([0] * 9), [_fake_clip("a", 0, 3.0, 1)], cancelled=lambda: True)


def test_the_credits_are_the_long_dark_run_at_the_end():
    times = np.arange(0, 400, 2.0)
    first, last = fd.credits_at(times, times > 340, 400.0)
    assert first < 5 and 335 <= last <= 345
    assert fd.credits_at(times, np.zeros(len(times), bool), 400.0)[1] == pytest.approx(400, abs=3)


def test_the_studio_logos_are_left_out_and_a_trailer_keeps_its_start():
    times = np.arange(0, 7000, 5.0)
    good = ~np.isin(times, (0, 35, 50, 55, 60, 900))            # black between the logos, and once later on
    assert fd.logos_end(times, good, 7000.0) == 60
    assert fd.logos_end(times, np.ones(len(times), bool), 7000.0) == 0
    assert fd.logos_end(times[:24], good[:24], 120.0) == 0


@needs_ffmpeg
def test_a_real_film_is_read_once_and_the_part_is_cut_to_the_slot(tmp_path, film):
    clips = []
    for i, c in enumerate(("cyan", "green")):
        clips.append(fd.Clip(c, _shots(tmp_path / (c + ".mp4"), [c], 2.5 + i), 2.5 + i, (320, 180)))
    dark = fd.Clip("dark", _shots(tmp_path / "dark.mp4", ["black"], 2), 2.0, (320, 180))
    _ff("-f", "lavfi", "-i", "color=black:s=320x180:r=20:d=2", "-pix_fmt", "yuv420p", dark.path)
    look = fd.look(film, clips + [dark], ("m",))
    assert dark.why == "blank" and not clips[0].why
    got = fd.propose(look, clips)
    for name, shot in (("cyan", 5), ("green", 1)):
        assert shot * LONG - 0.6 <= got[name]["start"] and got[name]["end"] <= (shot + 1) * LONG + 0.6, got
    again = fd.look(film, clips, None)                          # no model is started: both are remembered
    assert len(again.times) == len(look.times)
    r = got["cyan"]
    small = fd.preview(look, r["start"], r["end"] - r["start"], (320, 180))
    info = video.detect_video_info(small)
    assert info.duration == pytest.approx(2.5, abs=0.06) and not info.has_audio
    assert fd.preview(look, r["start"], r["end"] - r["start"], (320, 180)) == small
    assert fd.preview(look, 1.0, 2.0, (320, 180), cancelled=lambda: True) is None


def test_hdr_is_turned_into_ordinary_colours_only_for_hdr():
    for kind, word in (("smpte2084", "smpte2084"), ("arib-std-b67", "arib-std-b67")):
        chain = ",".join(film_picture.to_sdr(kind))
        assert "tonemap" in chain and "bt709" in chain and word in chain
    assert film_picture.to_sdr("") == [] or not film_picture.to_sdr("")


@needs_ffmpeg
def test_an_ordinary_film_is_not_hdr(film):
    assert not film_picture.hdr_kind(film)


# ------------------------------------------------------------------- the songs
def _sound(name, seconds, level, seed=0):
    n = int(seconds / song_draft.HOP)
    rng = np.random.default_rng(seed)
    return song_draft.Sound(name, seconds, np.full(n, level) * rng.uniform(0.9, 1.1, n), rng.uniform(0, 0.1, n) * level,
                            np.full(n, 1000.0))


def test_every_music_slot_gets_a_part_of_a_song_and_the_songs_take_turns():
    songs = [_sound("s%d" % i, 200, 0.1, i) for i in range(4)]
    slots = [_sound("m%d" % i, 10 + 5 * i, 0.1, 9 + i) for i in range(12)]
    got = song_draft.propose(slots, songs)
    assert set(got) == {s.name for s in slots}
    for s in slots:
        assert got[s.name]["end"] - got[s.name]["start"] == pytest.approx(s.seconds, abs=0.01)
    used = [sum(r["song"] == s.name for r in got.values()) for s in songs]
    assert min(used) >= 2, used
    for song in songs:
        parts = sorted((r["start"], r["end"]) for r in got.values() if r["song"] == song.name)
        assert all(b[0] >= a[1] - 1 for a, b in zip(parts, parts[1:])), parts


def test_a_loud_tune_gets_a_loud_part():
    n = 2000
    power = np.concatenate([np.full(n, 1e-4), np.full(n, 1e-1)])
    song = song_draft.Sound("s", 200, power, power, np.full(2 * n, 1000.0))
    slots = [_sound("quiet%d" % i, 12, 1e-4, i) for i in range(3)] + [_sound("loud%d" % i, 12, 1e-1, i) for i in range(3)]
    got = song_draft.propose(slots, [song])
    assert all((r["start"] >= 95) == k.startswith("loud") for k, r in got.items()), got


@needs_ffmpeg
def test_a_song_is_heard_and_cut_and_a_stop_leaves_nothing(tmp_path):
    song = _tone(tmp_path / "Song.mp3", 20, 0.8)
    assert song_draft.listen(song).seconds == pytest.approx(20, abs=0.2)
    _ff("-f", "lavfi", "-i", "anullsrc", "-t", "2", tmp_path / "still.wav")
    assert song_draft.listen(str(tmp_path / "still.wav")) is None
    project = tmp_path / "proj"
    project.mkdir()
    rows = {"a": {"song": song, "start": 1.0, "end": 4.0}, "b": {"song": song, "start": 5.0, "end": 12.5}}
    made = song_draft.make(rows, str(project))
    assert [video.probe_video_duration(made[k]) for k in "ab"] == pytest.approx([3.0, 7.5], abs=0.05)
    there = set(os.listdir(project / checksums.CUT_SONGS_DIR))
    told = []
    assert song_draft.make(rows, str(project), lambda: bool(told), told.append) is None
    assert set(os.listdir(project / checksums.CUT_SONGS_DIR)) == there


# ------------------------------------------------------------------ the window
def test_offered_to_every_maker_with_replace_video():
    load_plugins()
    for m in all_manufacturers():
        assert fd.offered(m) == bool(m.capabilities.replace_video), m.key


def _draft(w, want, timeout=180):
    end = time.time() + timeout
    while time.time() < end:
        w.drain()
        st = w.state("video")
        if want(st["film_draft"] or {}, st):
            return st
        assert not (st["film_draft"] or {}).get("error"), st["film_draft"]
        time.sleep(0.05)
    raise AssertionError("timed out: %r" % {k: v for k, v in st.items() if k == "film_draft" or k.startswith("fd_")})


def _review(d, st):
    return d.get("step") == "review" and d["made"] == d["of"]


@pytest.fixture
def project(tmp_path):
    folder = tv._project(tmp_path, ("video/cyan.mp4", "video/green.mp4", "video/blue.mp4", "video/taken.mp4",
                                    "video/broken.mp4"))
    for i, c in enumerate(("cyan", "green", "blue")):
        _shots(folder / "video" / (c + ".mp4"), [c], 2 + i / 2, sound=c == "green")
    _shots(folder / "video/taken.mp4", ["red"], 2)
    for i in range(3):
        _tone(folder / "audio" / ("idx000%d.wav" % i), 21 + i, 0.2 + 0.2 * i)
    _tone(folder / "audio/idx0003.wav", 3, 0.5)                 # short: an effect, not music
    checksums.generate_checksums(str(folder))
    return folder


@pytest.fixture
def open_draft(tmp_path, project, film, monkeypatch):
    """The window, open on the project with one slot taken already: ``(w, tab, rel of a name)``."""
    with web_app(tmp_path, mfr="stern", era="spike2") as w:
        st = tv._scan(w, project)
        rels = {os.path.splitext(os.path.basename(r))[0]: r for r in tv._rels(st)}
        tab = w.window.service("video")
        w.run(lambda: tab._assign.__setitem__(rels["taken"], film))
        picked = {"film_draft": film, "song_draft": []}
        monkeypatch.setattr(w.window, "ask_open", lambda key, *a, **k: picked[key])
        assert w.call("video.draft_open", "mp4") is True
        w.picked = picked
        yield w, tab, rels


def _make(w, redo=False):
    assert w.call("video.draft_pick_film") is True
    assert w.call("video.draft_start", redo) is True
    return _draft(w, _review)


@needs_ffmpeg
def test_a_draft_is_made_kept_and_used_as_one_undo_step(open_draft, film, project):
    w, tab, rels = open_draft
    assert isinstance(w.call("video.draft_start"), str)         # nothing picked yet
    st = _make(w)
    rows = {r["key"]: r for r in st["fd_rows"]}
    assert set(rows) == {rels[c] for c in ("cyan", "green", "blue")}
    assert sorted(map(tuple, st["fd_left"])) == [(rels["broken"], "unreadable"), (rels["taken"], "replaced")]
    for c in ("cyan", "green", "blue"):
        r, at = rows[rels[c]], SHOTS.index(c) * LONG
        assert at - 0.6 <= r["start"] and r["end"] <= at + LONG + 0.6
        assert video.probe_video_duration(st["fd_files"][rels[c]]) == pytest.approx(r["seconds"], abs=0.06)
    assert dict(tab._assign) == {rels["taken"]: film}           # nothing is anybody's replacement yet
    assert isinstance(w.call("video.draft_use"), str)
    w.call("video.draft_keep", [rels["cyan"], rels["green"]], "keep")
    w.call("video.draft_keep", [rels["blue"]], "drop")
    assert w.call("video.draft_use") is True
    st = _draft(w, lambda d, st: d.get("step") == "review" and d["note"])
    assert "2 clips" in st["film_draft"]["note"] and [r["key"] for r in st["fd_rows"]] == [rels["blue"]]
    for c in ("cyan", "green"):
        path = tab._assign[rels[c]]
        assert os.path.dirname(path) == str(project / checksums.CUT_CLIPS_DIR)
        info = video.detect_video_info(path)
        assert info.duration == pytest.approx(rows[rels[c]]["seconds"], abs=0.06)
        assert bool(info.has_audio) == (c == "green")           # sound only where the game's clip has it
        assert clip_cut.find(str(project), path)["source"] == film
    w.call("video.undo")
    assert dict(tab._assign) == {rels["taken"]: film}


@needs_ffmpeg
def test_another_goes_round_and_change_takes_a_place_of_the_users(open_draft):
    w, tab, rels = open_draft
    st = _make(w)
    key = rels["cyan"]
    first = next(r for r in st["fd_rows"] if r["key"] == key)
    w.call("video.draft_keep", [key], "keep")
    seen = {first["start"]}
    for _ in range(first["of"] - 1):
        assert w.call("video.draft_another", key) is True
        row = next(r for r in w.state("video")["fd_rows"] if r["key"] == key)
        assert row["end"] - row["start"] == pytest.approx(first["seconds"], abs=0.01)
        seen.add(row["start"])
    assert len(seen) == first["of"] and key not in w.state("video")["fd_keep"]
    w.call("video.draft_another", key)
    assert next(r for r in w.state("video")["fd_rows"] if r["key"] == key)["start"] == first["start"]
    assert w.call("video.draft_change", key) is True
    clip = tv._wait(w, lambda st: st["clip_cut"] and st["clip_cut"]["clip"])["clip_cut"]["clip"]
    assert clip["at"] + clip["start"] == pytest.approx(first["start"], abs=0.1)
    assert w.call("video.clipcut_pick") is False                # it is the movie's window
    assert w.call("video.draft_scene", 9.0) is True
    clip = tv._wait(w, lambda st: st["clip_cut"]["clip"])["clip_cut"]["clip"]
    assert clip["at"] + clip["start"] == pytest.approx(9.0, abs=0.1)
    assert w.call("video.clipcut_use", clip["start"], clip["end"], None) is True
    st = _draft(w, _review)
    row = next(r for r in st["fd_rows"] if r["key"] == key)
    assert row["start"] == pytest.approx(9.0, abs=0.1) and row["sure"] == "own" and st["fd_keep"][key] == "keep"
    assert st["clip_cut"] is None and not tab._assign.get(key)


@needs_ffmpeg
def test_the_draft_is_still_there_after_the_app_was_closed(open_draft, project):
    w, tab, rels = open_draft
    st = _make(w)
    w.call("video.draft_keep", [rels["cyan"]], "keep")
    end = time.time() + 15
    while not (fd.load_draft(str(project)) or {}).get("keep"):        # None while it is being written
        assert time.time() < end
        time.sleep(0.1)
    w.run(tab._fd_end)
    assert w.state("video")["film_draft"] is None
    assert w.call("video.draft_open", "mp4") is True
    back = _draft(w, _review)
    assert back["fd_rows"] == st["fd_rows"] and back["fd_keep"] == {rels["cyan"]: "keep"} and back["fd_left"] == st["fd_left"]
    assert w.call("video.draft_restart") is True
    assert fd.load_draft(str(project)) is None and w.state("video")["film_draft"]["step"] == "pick"


@needs_ffmpeg
def test_cancel_goes_back_to_the_start_and_closing_does_not_stop_it(open_draft):
    w, tab, rels = open_draft
    Eyes.hold = threading.Event()
    w.call("video.draft_pick_film")
    assert w.call("video.draft_start") is True
    _draft(w, lambda d, st: d.get("step") == "work")
    assert w.chips() == {"film": "work"}
    assert w.call("video.draft_cancel") is True
    assert w.chips() == {}
    st = w.state("video")
    assert st["film_draft"]["step"] == "pick" and st["film_draft"]["film"]["name"] == "My film.mp4"
    assert w.call("video.draft_start") is True
    w.call("video.draft_hide")
    Eyes.hold.set()
    st = _draft(w, _review)
    assert st["film_draft"]["open"] is False and len(st["fd_rows"]) == 3
    assert w.chips() == {"film": "done"}
    assert w.call("dock.open", "film") is True and w.state("video")["film_draft"]["open"]


@needs_ffmpeg
def test_a_draft_that_fails_with_its_window_closed_says_so_in_the_dock(open_draft, monkeypatch):
    w, tab, rels = open_draft

    closed = threading.Event()

    def broken(*_a, **_k):
        closed.wait(20)
        raise fd.DraftError("The movie could not be read.")
    monkeypatch.setattr(tab, "_fd_clips", broken)
    w.call("video.draft_pick_film")
    assert w.call("video.draft_start") is True
    w.call("video.draft_hide")
    closed.set()
    end = time.time() + 30
    while w.chips() != {"film": "failed"} and time.time() < end:
        time.sleep(0.05)
    assert w.chips() == {"film": "failed"} and not w.state("video")["film_draft"]["open"]
    assert w.call("dock.open", "film") is True
    d = w.state("video")["film_draft"]
    assert d["open"] and d["step"] == "pick" and "could not be read" in d["error"]


@needs_ffmpeg
def test_slots_with_a_replacement_are_drafted_when_asked(open_draft):
    w, tab, rels = open_draft
    st = _make(w, True)
    assert rels["taken"] in [r["key"] for r in st["fd_rows"]]


@needs_ffmpeg
def test_the_songs_go_into_the_audio_tab_and_out_again(open_draft, tmp_path):
    w, tab, rels = open_draft
    songs = [_tone(tmp_path / "Loud.mp3", 40, 0.9), _tone(tmp_path / "Soft.mp3", 30, 0.2)]
    w.picked["song_draft"] = songs
    assert w.call("video.draft_pick_songs") is True
    assert w.call("video.draft_start") is True
    st = _draft(w, _review)
    assert len(st["fd_songs"]) == 3 and not st["fd_left"]
    assert not st["fd_rows"] and {r["song"] for r in st["fd_songs"]} == set(songs)
    keys = [r["key"] for r in st["fd_songs"]]
    assert w.call("video.draft_song_set", keys[0], songs[0], 3.0) is True
    assert w.call("video.draft_another", keys[1]) is True
    w.call("video.draft_keep", keys, "keep")
    w.run(lambda: setattr(w.window.service("audio"), "_scan_dir", ""))      # as after a restart: that tab not read yet
    assert w.call("video.draft_use") is True
    st = _draft(w, lambda d, st: d.get("step") == "review" and d["note"])
    audio = w.window.service("audio")
    assert len(audio._assign) == 3 and not st["fd_songs"] and st["film_draft"]["songs_back"]
    for r, path in audio._assign.items():
        assert os.path.basename(os.path.dirname(path)) == checksums.CUT_SONGS_DIR
    assert w.call("video.draft_songs_back") is True
    assert not audio._assign


def test_the_drafts_file_is_not_the_games(tmp_path):
    from pinball_decryptor.core import time_machine
    assert fd.DRAFT_FILE in checksums.TRACKING_SIDECARS and fd.DRAFT_FILE in time_machine._SKIP_FILES
    fd.save_draft(str(tmp_path), {"rows": {}, "songs": {}})
    assert fd.load_draft(str(tmp_path))["rows"] == {}
    (tmp_path / fd.DRAFT_FILE).write_text("{damaged", encoding="utf-8")
    assert fd.load_draft(str(tmp_path)) is None
