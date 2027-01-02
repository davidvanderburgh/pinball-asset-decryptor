"""PAD-2779 the movie's own music for the game: where it plays, a part of it for every music slot, and no voices in it.

Tones stand in for music and a high one for talk, and stand-in ears tell them apart.  So the real reading, matching, cutting,
repeating and levelling run without a model."""
import os
import wave

import numpy as np
import pytest

from pinball_decryptor.core import audio_balance, checksums, film_draft as fd, film_music as fm, line_draft as ld, payloads
from pinball_decryptor.core import song_draft, stem_split, video, voice_tts
from pinball_decryptor.core.registry import all_manufacturers, load_plugins
from tests import test_webui_video as tv
from tests.test_pad2468_film_draft import _draft, _ff, _review, needs_ffmpeg
from tests.webui_harness import web_app

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RATE = 44100
TALK_HZ = 3000                                                  # talk the splitter does not get out
PLAN = [(0, 10, 0), (10, 50, 300), (50, 60, 0), (60, 100, 500), (100, 110, 0), (110, 130, TALK_HZ), (130, 140, 0),
        (140, 200, 700), (200, 210, 0)]                         # the film: from, to, tone
MUSIC = [(a, b) for a, b, hz in PLAN if hz]


def _wav(path, parts, loud=0.3):
    os.makedirs(os.path.dirname(str(path)), exist_ok=True)
    x = np.concatenate([loud * np.sin(2 * np.pi * hz * np.arange(int(s * RATE)) / RATE) for s, hz in parts])
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes((x * 32767).astype("<i2").tobytes())
    return str(path)


def _ears(raws, cancelled=lambda: False, progress=lambda done: None):
    out = []
    for raw in raws:
        x = np.fromfile(raw, "<i2").reshape(-1, 2)[:, 0].astype("f4")
        rows = []
        for i in range(len(x) // (fm.RATE * fm.CELL)):
            part = x[i * fm.RATE * fm.CELL:(i + 1) * fm.RATE * fm.CELL]
            level = np.abs(np.fft.rfft(part))
            hz = np.argmax(level) / fm.CELL
            talk = abs(hz - TALK_HZ) < 50 and np.abs(part).max() > 300
            rows.append((0.9 if np.abs(part).max() > 300 else 0.0, 0.95 if talk else 0.0, 0.0))
        out.append(np.array(rows, "f4").reshape(-1, 3))
    return out


@pytest.fixture(autouse=True)
def _stand_ins(monkeypatch, tmp_path_factory):
    monkeypatch.setattr(fm, "why_not", lambda: "")
    monkeypatch.setattr(fm, "download_size", lambda: 0)
    monkeypatch.setattr(fm, "ready", lambda *a: True)
    monkeypatch.setattr(fm, "_listen", _ears)
    monkeypatch.setattr(ld, "why_not", lambda: "Not here.")
    monkeypatch.setattr(ld, "_split", lambda path, *a: {"instrumental": path, "vocals": path})
    monkeypatch.setenv("PAD_DRAFT_CACHE", str(tmp_path_factory.mktemp("draft")))


@pytest.fixture(scope="module")
def film(tmp_path_factory):
    folder = tmp_path_factory.mktemp("film")
    sound = _wav(folder / "sound.wav", [(b - a, hz) for a, b, hz in PLAN])
    path = str(folder / "My film.mkv")
    _ff("-f", "lavfi", "-i", "testsrc=s=160x90:r=5:d=210", "-i", sound, "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "flac", path)
    return path


def _apart(rows):
    spans = sorted((r["start"], r["end"]) for r in rows)
    return all(b[0] >= a[1] for a, b in zip(spans, spans[1:]))


# ------------------------------------------------------------- made-up films, as rows of numbers
def _heard(cues, seconds, seed=1, talk=()):
    """A film with music in *cues*, each as loud and busy as chance has it."""
    rng, n = np.random.default_rng(seed), int(seconds / song_draft.HOP)
    power, busy, bright = np.full(n, 1e-9), np.zeros(n), np.zeros(n)
    cells = np.zeros((int(seconds // fm.CELL), 3), "f4")
    for a, b in cues:
        i, j = int(a / song_draft.HOP), int(b / song_draft.HOP)
        power[i:j] = 10 ** rng.uniform(-4, -1) * rng.uniform(0.7, 1.3, j - i)
        busy[i:j], bright[i:j] = rng.uniform(0, 0.3) * rng.uniform(0.5, 1.5, j - i), rng.uniform(5, 9)
        cells[int(a // fm.CELL):int(b // fm.CELL), 0] = 0.9
    for a, b in talk:
        cells[int(a // fm.CELL):int(b // fm.CELL), 1] = 0.9
    return fm.Heard("film", float(seconds), {"n": 0}, cells, song_draft.Sound("film", float(seconds), power, busy, bright))


def _slots(lengths, seed=2):
    rng, out = np.random.default_rng(seed), []
    for k, s in enumerate(lengths):
        n = max(1, int(s / song_draft.HOP))
        out.append(song_draft.Sound("t%d" % k, s, np.full(n, 10 ** rng.uniform(-4, -1)), np.full(n, rng.uniform(0, 0.3)), np.full(n, rng.uniform(5, 9))))
    return out


CUES = [(k * 100 + 10, k * 100 + 90) for k in range(60)]         # 80 minutes of music in a 100 minute film


def test_every_tune_gets_its_own_part_where_music_starts():
    lengths = list(np.random.default_rng(3).uniform(20, 300, 87))   # 230 minutes of tunes: more than the film has
    heard = _heard(CUES, 6000)
    rows = fm.propose(_slots(lengths), heard)
    assert len(rows) == 87 and _apart(rows.values())
    for r in rows.values():
        assert r["end"] - r["start"] >= fm.SHORT - 0.01 and r["others"]
        assert any(a - 2 <= r["start"] and r["end"] <= b + 2 for a, b in CUES), r
        for _song, t, e, _like in r["others"]:                  # what "Another" shows is nobody's yet
            assert all(e <= o["start"] + 0.01 or t >= o["end"] - 0.01 for o in rows.values())
    assert sum(r["end"] - r["start"] for r in rows.values()) <= fm.FILL * 4800 + 1


def test_a_loud_busy_tune_gets_a_loud_busy_part():
    heard = _heard(CUES, 6000)
    slots = _slots([30.0] * 8)
    for k, s in enumerate(slots):
        s.power[:], s.busy[:], s.bright[:] = (10 ** -1.2, 0.28, 8.5) if k < 4 else (10 ** -3.8, 0.02, 5.5)
    rows = fm.propose(slots, heard)
    at = {n: song_draft._traits(heard.sound, [r["start"]], 30.0)[0] for n, r in rows.items()}
    loud, soft = (np.mean([at["t%d" % k] for k in some], 0) for some in (range(4), range(4, 8)))
    assert loud[0] > soft[0] + 5 and loud[1] > soft[1]


def test_with_songs_only_whole_parts_are_given_and_the_rest_is_left():
    heard = _heard(CUES[:5], 600)
    rows = fm.propose(_slots([40.0] * 12 + [200.0]), heard, whole=True)
    assert 3 <= len(rows) < 12 and "t12" not in rows and _apart(rows.values())
    assert all(r["end"] - r["start"] == pytest.approx(40, abs=0.01) for r in rows.values())


def test_without_the_splitter_only_music_nobody_talks_over_is_used():
    heard = _heard(CUES[:10], 1000, talk=[(0, 500)])
    rows = fm.propose(_slots([30.0] * 4), heard, split=False)
    assert len(rows) == 4 and all(r["start"] >= 498 for r in rows.values())
    with pytest.raises(fd.DraftError, match="without talk"):
        fm.propose(_slots([30.0]), _heard(CUES[:10], 1000, talk=[(0, 1000)]), split=False)


def test_a_film_without_music_and_a_stop():
    with pytest.raises(fd.DraftError, match="no music"):
        fm.propose(_slots([30.0]), _heard([], 600))
    with pytest.raises(fd.Cancelled):
        fm.propose(_slots([30.0]), _heard(CUES[:5], 600), cancelled=lambda: True)


def test_a_part_of_the_users_own_ends_with_its_music():
    where = [(10.0, 50.0), (60.0, 100.0)]
    assert fm.part_from(where, 200.0, 30.0, 12.0) == (12.0, 42.0)
    assert fm.part_from(where, 200.0, 30.0, 35.0) == (35.0, 50.0)
    assert fm.part_from(where, 200.0, 30.0, 45.0) == (45.0, 75.0)   # too little of it is left: as long as the tune
    assert fm.part_from(where, 200.0, 30.0, 500.0) == (192.0, 200.0)


def test_a_short_part_repeats_without_a_hole():
    x = np.full((10 * fm.CUT_RATE, 2), 8000, "<i2")
    out = fm.filled(x, 25 * fm.CUT_RATE)
    assert len(out) == 25 * fm.CUT_RATE and out.min() >= 7900 and out.max() <= 8000 * 1.45
    assert len(fm.filled(x, 1000)) == 1000


def test_talk_counts_where_there_is_sound():
    cells = np.array([[0.9, 0.1, 0], [0.2, 0.6, 0]], "f4")
    assert not fm._clean(cells, np.array([True, True])) and fm._clean(cells, np.array([True, False]))


# ------------------------------------------------------------- a film
@needs_ffmpeg
def test_the_music_of_a_film_is_found_once_and_at_its_times(film, monkeypatch):
    heard = fm.hear(film, 210.0)
    for (a, b), (c, d) in zip(fm.cues(heard), MUSIC):
        assert abs(a - c) <= 2 and abs(b - d) <= 2
    assert len(fm.cues(heard)) == len(MUSIC)
    monkeypatch.setattr(fm, "_listen", lambda *a: pytest.fail("heard twice"))
    again = fm.hear(film, 210.0)
    assert np.array_equal(again.cells, heard.cells) and len(again.sound.power) == len(heard.sound.power)


@needs_ffmpeg
def test_a_part_is_as_long_and_as_loud_as_its_tune_and_talk_is_told(film, tmp_path):
    track = ld.track_of(film)
    rows = {"a": {"start": 10.0, "end": 22.0, "seconds": 30.0, "stock": _wav(tmp_path / "a.wav", [(30, 440)], 0.05)},
            "b": {"start": 62.0, "end": 82.0, "seconds": 20.0, "stock": _wav(tmp_path / "b.wav", [(20, 440)], 0.4)},
            "c": {"start": 110.0, "end": 120.0, "seconds": 10.0, "stock": _wav(tmp_path / "c.wav", [(10, 440)], 0.2)}}
    got = fm.make_batch(film, track, rows)
    assert {k: wrong for k, (_p, wrong) in got.items()} == {"a": "", "b": "", "c": fm.TALKS}
    for k in "ab":
        assert video.probe_video_duration(got[k][0]) == pytest.approx(rows[k]["seconds"], abs=0.01)
        assert audio_balance.measure(got[k][0])["lufs"] == pytest.approx(audio_balance.measure(rows[k]["stock"])["lufs"], abs=1.0), k
    assert fm.kept(film, track, rows["c"])[1] == fm.TALKS
    path = fm.save(got["a"][0], str(tmp_path), film)
    assert os.path.dirname(path) == str(tmp_path / checksums.CUT_SONGS_DIR) and os.path.isfile(path)


@needs_ffmpeg
def test_a_stop_leaves_nothing(film, tmp_path):
    rows = {"a": {"start": 10.0, "end": 22.0, "seconds": 30.0, "stock": _wav(tmp_path / "a.wav", [(30, 440)])}}
    with pytest.raises(fd.Cancelled):
        fm.make_batch(film, ld.track_of(film), rows, cancelled=lambda: True)
    assert fm.kept(film, ld.track_of(film), rows["a"]) is None


# ------------------------------------------------------------- the model's part
def test_the_model_is_given_64_bands_every_10_ms():
    x = np.sin(2 * np.pi * 1000 * np.arange(fm.WINDOW * fm.RATE) / fm.RATE).astype("f4")
    got = fm.features(x, fm._bands())
    assert got.shape == (64, 401) and got.dtype == np.float32
    centre = 1127 * np.log(1 + 1000 / 700) / (1127 * np.log(1 + 8000 / 700)) * 65 - 1
    assert abs(int(got[:, 200].argmax()) - centre) <= 1


def test_what_the_model_needs_is_pinned():
    p = payloads.HOST_PAYLOADS["SoundTags"]
    assert p in fm.needed() and len(p.sha256) == 64 and p.size < 30_000_000 and p.url.startswith("https://")


def test_a_download_that_fails_or_is_stopped_is_told(monkeypatch):
    monkeypatch.undo()
    monkeypatch.setattr(voice_tts, "not_there", lambda some: some)
    for raised, told in ((payloads.DownloadCancelled("stop"), fd.Cancelled), (OSError("no network"), fd.DraftError)):
        monkeypatch.setattr(voice_tts, "fetch", lambda *a, _e=raised, **k: (_ for _ in ()).throw(_e))
        with pytest.raises(told):
            fm.ready()
    monkeypatch.setattr(voice_tts, "not_there", lambda some: [])
    monkeypatch.setattr(stem_split, "problem", lambda: "No.")
    assert fm.ready() is False


def test_the_packed_apps_carry_it():
    with open(os.path.join(ROOT, "installer", "pyinstaller_entry.py"), encoding="utf-8") as f:
        assert "--film-music-worker" in f.read()


# ------------------------------------------------------------- the window
def test_offered_to_every_maker_with_clips_and_music(monkeypatch):
    load_plugins()
    monkeypatch.setattr(next(m for m in all_manufacturers() if m.key == "stern"), "_era", "spike2")
    on = {m.key for m in all_manufacturers() if fm.offered(m)}
    assert on == {m.key for m in all_manufacturers() if m.capabilities.replace_audio and m.capabilities.replace_video}
    assert {"stern", "jjp", "spooky", "bof", "ap", "dp", "pb"} <= on


TUNES = {"music0": (30, 300), "music1": (34, 500), "music2": (26, 700), "music3": (38, 400)}


@pytest.fixture(params=[("stern", "spike2"), ("spooky", None)], ids=["stern", "spooky"])
def window(request, tmp_path, monkeypatch, film):
    folder = tv._project(tmp_path, ("video/one.mp4",))
    for name, (s, hz) in TUNES.items():
        _wav(folder / "audio" / "music" / (name + ".wav"), [(s, hz)], 0.1)
    checksums.generate_checksums(str(folder))
    mfr, era = request.param
    with web_app(tmp_path, mfr=mfr, era=era) as w:
        tv._scan(w, folder)
        monkeypatch.setattr(w.window, "ask_open", lambda key, *a, **k: film)
        assert w.call("video.draft_open", "mp4") is True
        d = w.state("video")["film_draft"]
        assert d["can_music"] and not d["no_music"] and w.call("video.draft_pick_film") is True
        w.folder = folder
        yield w


def _rows(w):
    return {r["key"]: r for r in w.state("video")["fd_songs"]}


def _all_made(d, st):
    return d["step"] == "review" and st["fd_songs"] and d["made"] >= d["of"] and {r["key"] for r in st["fd_songs"]} <= set(st["fd_files"])


@needs_ffmpeg
def test_the_films_music_is_proposed_heard_used_and_taken_back(window, film):
    w = window
    assert isinstance(w.call("video.draft_start", False, False, False, False), str)
    assert w.call("video.draft_start", False, False, False, True) is True
    st = _draft(w, _review)
    assert len(st["fd_songs"]) == 4 and not st["fd_rows"] and st["film_draft"]["reel"], st["fd_left"]
    st = _draft(w, _all_made)
    rows = _rows(w)
    assert all(r["film"] and r["song_name"] == "My film" for r in rows.values()) and _apart(rows.values())
    for k, r in rows.items():
        assert not (r["start"] < 129 and r["end"] > 111), r     # the part with talk in it went to nobody
        assert video.probe_video_duration(st["fd_files"][k]) == pytest.approx(r["seconds"], abs=0.05)
    keys = list(rows)
    before = (rows[keys[0]]["start"], rows[keys[0]]["end"])
    w.call("video.draft_another", keys[0])
    assert _apart(_rows(w).values()) and isinstance(before[0], float)
    # the user's own part of the movie
    assert w.call("video.draft_song_set", keys[1], film, 141.0) is True
    r = _rows(w)[keys[1]]
    assert r["sure"] == "own" and r["film"] and r["start"] == 141.0
    w.call("video.draft_keep", keys[1:3], "keep")
    assert w.call("video.draft_use") is True
    st = _draft(w, lambda d, st: d.get("step") == "review" and d["note"])
    audio = w.window.service("audio")
    assert "2 pieces of music are now" in st["film_draft"]["note"] and st["film_draft"]["songs_back"] == "music", st["film_draft"]
    assert len(audio._assign) == 2 and all(checksums.CUT_SONGS_DIR in p for p in audio._assign.values())
    assert len(w.window.service("video")._fd.music["used"]) == 2
    assert w.call("video.draft_songs_back") is True and not audio._assign
    assert not w.window.service("video")._fd.music["used"]


@needs_ffmpeg
def test_a_part_with_talk_in_it_makes_way_for_another(window, film):
    """The splitter left somebody talking: the row is given the next part nobody has, by itself."""
    w = window
    w.call("video.draft_start", False, False, False, True)
    _draft(w, _all_made)
    d, service = w.window.service("video")._fd, w.window.service("video")
    key = list(d.tunes)[0]
    row = d.tunes[key]
    row["others"] = [[film, 111.0, 121.0, 0.0], [film, 181.0, 191.0, 0.0]]
    row.update(start=111.0, end=121.0, n=0, sure="good")
    row.pop("bad", None)
    others = {k: d.tunes.pop(k) for k in list(d.tunes) if k != key}
    assert others
    w.run(lambda: service._fd_again(d, key))
    _draft(w, lambda x, st: d.tunes[key]["start"] == 181.0 and key in st["fd_files"])
    # and when there is no other, it goes
    row["others"] = [[film, 111.0, 121.0, 0.0]]
    row.update(start=111.0, end=121.0, n=0, sure="good")
    w.run(lambda: service._fd_again(d, key))
    st = _draft(w, lambda x, st: key not in d.tunes)
    assert [key, "nomusic"] in [list(x) for x in st["fd_left"]]


@needs_ffmpeg
def test_it_is_still_there_after_the_app_was_closed(window):
    w = window
    w.call("video.draft_start", False, False, False, True)
    st = _draft(w, _all_made)
    w.run(w.window.service("video")._fd_end)
    assert w.call("video.draft_open", "mp4") is True
    back = _draft(w, _all_made)
    assert back["fd_songs"] == st["fd_songs"] and back["film_draft"]["reel"] and back["film_draft"]["film"]["name"]


@needs_ffmpeg
def test_songs_fill_what_the_film_has_no_music_for(window, film, tmp_path, monkeypatch):
    w, song = window, _wav(tmp_path / "songs" / "Own.wav", [(60, 350)])
    _wav(w.folder / "audio" / "music" / "music2.wav", [(90, 700)], 0.1)   # no part of the film is as long
    checksums.generate_checksums(str(w.folder))
    monkeypatch.setattr(w.window, "ask_open", lambda key, *a, **k: [song] if k.get("multiple") else song)
    monkeypatch.setattr(w.window, "ask_open_many", lambda key, *a, **k: [song], raising=False)
    assert w.call("video.draft_pick_songs") is not False
    w.call("video.draft_start", False, False, False, True)
    st = _draft(w, _review)
    by = {r["film"] for r in st["fd_songs"]}
    assert len(st["fd_songs"]) == 4 and by == {True, False}
    key = next(r["key"] for r in st["fd_songs"] if r["film"])   # after the film's parts a song is offered
    seen = []
    for _ in range(next(r["of"] for r in st["fd_songs"] if r["key"] == key)):
        w.call("video.draft_another", key)
        seen.append(_rows(w)[key])
    assert any(not r["film"] and r["song_name"] == "Own" for r in seen)


@needs_ffmpeg
def test_a_film_without_music_leaves_the_songs_to_do_it(window, tmp_path, monkeypatch):
    w, song = window, _wav(tmp_path / "songs" / "Own.wav", [(60, 350)])
    monkeypatch.setattr(w.window, "ask_open", lambda key, *a, **k: [song] if k.get("multiple") else song)
    monkeypatch.setattr(w.window, "ask_open_many", lambda key, *a, **k: [song], raising=False)
    w.call("video.draft_pick_songs")
    monkeypatch.setattr(fm, "_listen", lambda raws, *a: [np.zeros((os.path.getsize(r) // 4 // 32000, 3), "f4") for r in raws])
    w.call("video.draft_start", False, False, False, True)
    st = _draft(w, _review)
    assert len(st["fd_songs"]) == 4 and not any(r["film"] for r in st["fd_songs"])
    assert "from your songs only" in st["film_draft"]["music_warn"]
