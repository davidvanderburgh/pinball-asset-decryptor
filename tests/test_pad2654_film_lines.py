"""PAD-2654 callouts from a movie: a line somebody says in the user's own film, proposed for every callout.

Tones stand in for speech: every line of the film and every callout is a tone, and the stand-in ears know which words a tone
is.  So the real reading, cutting, matching and levelling run without a model."""
import json
import os
import time
import wave

import numpy as np
import pytest

from pinball_decryptor.core import audio_balance, checksums, film_draft as fd, line_draft as ld, staged_changes, stem_split, video
from pinball_decryptor.core.registry import all_manufacturers, load_plugins
from tests import test_webui_video as tv
from tests.test_pad2468_film_draft import _draft, _ff, _review, needs_ffmpeg
from tests.webui_harness import web_app

SAID = {400: "Open the door.", 600: "Where is my pizza?", 800: "The night is young.", 1000: "Run for the river!",
        1200: "My father told me.", 1400: "Nobody eats my pizza.", 1600: "Good morning, captain.", 1800: "Turtles never sleep."}
LONG, REST = 1.5, 1.0                                           # seconds of each line of the film, and between two
RATE = 44100


def _tones(path, tones, seconds=LONG, rest=REST, loud=0.3):
    parts = []
    for hz in tones:
        t = np.arange(int(seconds * RATE)) / RATE
        parts += [np.zeros(int(rest * RATE)), loud * np.sin(2 * np.pi * hz * t) if hz else np.zeros(len(t))]
    parts = parts[1:] if not rest else parts + [np.zeros(int(rest * RATE))]
    os.makedirs(os.path.dirname(str(path)), exist_ok=True)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes((np.concatenate(parts) * 32767).astype("<i2").tobytes())
    return str(path)


def _hear(_self, samples, progress=lambda done: None, apart=()):
    """What the tones in *samples* say: the words of each, spread over it."""
    hop = ld.RATE // 100
    loud = np.abs(samples[:len(samples) // hop * hop].reshape(-1, hop).astype(np.int32)).max(1) > 600
    edges = np.flatnonzero(np.diff(np.concatenate([[0], loud.astype(int), [0]])))
    out = []
    for a, b in edges.reshape(-1, 2):
        x = samples[a * hop:b * hop].astype(float)
        hz = np.argmax(np.abs(np.fft.rfft(x))) * ld.RATE / len(x)
        near = min(SAID, key=lambda k: abs(k - hz))
        if b - a < 20 or abs(near - hz) > 30:
            continue
        words, step = SAID[near].split(), 0.01
        step = (b - a) / 100 / len(words)
        out += [(a / 100 + i * step, a / 100 + (i + 1) * step, " " + w, 0.9) for i, w in enumerate(words)]
    progress(1.0)
    return out


@pytest.fixture(autouse=True)
def _ears(monkeypatch, tmp_path_factory):
    monkeypatch.setattr(ld, "why_not", lambda: "")
    monkeypatch.setattr(ld, "download_size", lambda: 0)
    monkeypatch.setattr(ld.Ears, "words", _hear)
    monkeypatch.setattr(ld, "_prints", lambda lines, *a: [np.eye(4, dtype=np.float32)[i % 2] for i in range(len(lines))])
    monkeypatch.setattr(ld, "_without_music", lambda path, *a: path)
    monkeypatch.setenv("PAD_DRAFT_CACHE", str(tmp_path_factory.mktemp("draft")))


@pytest.fixture(scope="module")
def film(tmp_path_factory):
    folder = tmp_path_factory.mktemp("film")
    sound = _tones(folder / "talk.wav", list(SAID))
    path = str(folder / "My film.mkv")
    _ff("-f", "lavfi", "-i", "testsrc=s=320x180:r=10:d=21", "-i", sound, "-c:v", "libx264", "-c:a", "flac", "-shortest", path)
    return path


# ------------------------------------------------------------- lines, voices, tracks
def _w(*words):
    return [(a, b, " " + w, p) for a, b, w, p in words]


def test_a_line_ends_at_a_pause_and_with_a_sentence():
    got = ld.to_lines(_w((0, .4, "Come", .9), (.4, .8, "here.", .9), (.9, 1.2, "Now", .9), (2.0, 2.4, "go", .9)))
    assert [s[2] for s in got] == ["Come here.", "Now", "go"] and got[0][:2] == [0, .8]


def test_what_is_heard_into_noise_is_no_line():
    noise = _w((0, .4, "Mmh", .1), (1, 1.3, "...", .9)) + _w(*[(2 + i, 2.5 + i, "Thanks.", .9) for i in range(9)])
    assert [s[2] for s in ld.to_lines(noise)] == ["Thanks."] * 3


def test_a_cut_moves_to_the_quiet_beside_the_line_and_not_into_the_next():
    x = np.zeros(ld.RATE * 6, "<i2")
    x[ld.RATE:2 * ld.RATE] = x[int(2.1 * ld.RATE):3 * ld.RATE] = 8000
    a, b = ld.snap([[1.05, 1.95, "one"], [2.15, 2.95, "two"]], x)
    assert 0.8 <= a[0] <= 1.05 and 1.98 <= a[1] <= 2.12 and a[1] <= b[0] + 0.05 and 2.98 <= b[1] <= 3.25


def test_a_short_line_between_two_of_one_voice_is_that_voices():
    one, two = np.eye(4, dtype=np.float32)[:2]
    lines = [[0, 2, "a"], [2.2, 2.6, "b"], [3, 5, "c"], [5.2, 5.6, "d"], [6, 8, "e"], [8.1, 10, "f"], [20, 22, "g"], [23, 25, "h"], [30, 32, "i"], [40, 42, "j"]]
    who = ld.voices(lines, [one, None, one, None, two, two, one, two, one, two])
    assert who[0] == who[1] == who[2] == who[6] != who[4] == who[5] == who[7] and who[3] == 0


def test_the_english_track_is_heard_and_never_a_commentary():
    said = """  Stream #0:0(eng): Video: h264 (High), 1920x1080
  Stream #0:1(fre): Audio: ac3, 48000 Hz, 5.1(side), fltp (default)
  Stream #0:2(eng): Audio: aac, 48000 Hz, stereo, fltp (default)
      title           : Commentary with the director
  Stream #0:3(eng): Audio: dts, 48000 Hz, 5.1(side), fltp
  Stream #0:4(eng): Subtitle: subrip
      title           : Commentary"""
    tracks = ld.parse_tracks(said)
    assert [t["n"] for t in tracks] == [0, 1, 2, 3][:len(tracks)] and len(tracks) == 3
    got = ld.choose_track(tracks)
    assert got["n"] == 2 and got["centre"] and not got["comment"]
    with pytest.raises(fd.DraftError):
        ld.choose_track([])


def test_a_damaged_sound_and_another_language_are_told():
    track = {"n": 0, "lang": "eng", "centre": True}
    assert ld.warning({"track": track, "read": 7000, "seconds": 7010}) == ""
    assert "28:56 of 2:04:00" in ld.warning({"track": track, "read": 1736, "seconds": 7440})
    assert "English" in ld.warning({"track": {**track, "lang": "ger"}, "read": 7440, "seconds": 7440})


# --------------------------------------------------------------------- matching
def _film_lines(n=60, long=2.0):
    return [[i * 4.0, i * 4.0 + long + (i % 5) * 0.3, "Number %d speaks about item%d." % (i, i), 1 + i % 2] for i in range(n)]


def test_the_words_win_and_no_line_is_too_long_for_its_callout():
    lines = _film_lines()
    calls = [ld.Callout("c%d" % i, 3.0, "Tell me about item%d" % (i * 7)) for i in range(8)]
    got = ld.propose(calls, lines)
    for i, c in enumerate(calls):
        r = got[c.rel]
        assert (r["i"], r["j"]) == (i * 7, i * 7), r
        for a, b, _like in [[r["i"], r["j"], 0]] + r["others"]:
            assert lines[b][1] - lines[a][0] <= 3.0 * ld.OVER + 0.06
        assert len(r["others"]) >= 3


def test_a_line_is_not_given_twice_while_there_are_more():
    got = ld.propose([ld.Callout("c%d" % i, 2.4, "Hello there") for i in range(36)], _film_lines())
    assert len({r["i"] for r in got.values()}) == 36            # all that are short enough


def test_whole_sentences_come_before_torn_ones():
    lines = [[0, 2, "and then the", 1], [2.6, 4.6, "end of it.", 1], [9, 11, "A whole one.", 1]]
    r = ld.propose([ld.Callout("c", 2.0, "Hello")], lines)["c"]
    assert (r["i"], r["j"]) == (2, 2)


def test_matching_can_be_stopped():
    with pytest.raises(fd.Cancelled):
        ld.propose([ld.Callout("c", 2, "x")], _film_lines(), lambda: True)


def test_a_word_finds_every_line_that_has_it_and_a_voice_its_lines():
    lines = [[0, 1, "No pizzas here.", 1], [1, 2, "The pizza is mine.", 2], [2, 3, "Mine is the pizza!", 1], [3, 4, "Hello.", 2]]
    assert ld.find(lines, "pizza") == [1, 2, 0]
    assert ld.find(lines, "PIZZA is") == [1, 2]
    assert ld.find(lines, "pizza", 1) == [2, 0] and ld.find(lines, "", 2) == [1, 3] and ld.find(lines, " ") == []


# --------------------------------------------------------------------- the film
@needs_ffmpeg
def test_a_film_is_heard_once_and_its_times_are_right(film, monkeypatch):
    heard = ld.hear(film, 21.0, ld.Ears())
    assert [s[2] for s in heard["lines"]] == list(SAID.values()) and {s[3] for s in heard["lines"]} == {1, 2}
    for i, s in enumerate(heard["lines"]):
        at = REST + i * (LONG + REST)
        assert s[0] == pytest.approx(at, abs=0.25) and s[1] == pytest.approx(at + LONG, abs=0.3)
    monkeypatch.setattr(ld.Ears, "words", lambda *a: pytest.fail("heard again"))
    assert ld.hear(film, 21.0, ld.Ears()) == heard
    clip = ld.preview(film, heard["track"], 1.0, 2.5)
    assert video.probe_video_duration(clip) == pytest.approx(1.5, abs=0.02)
    assert ld.preview(film, heard["track"], 3.0, 4.0, lambda: True) is None


@needs_ffmpeg
def test_voices_that_failed_are_tried_again_without_listening_again(film, monkeypatch):
    good = ld._prints
    monkeypatch.setattr(ld, "_prints", lambda *a: (_ for _ in ()).throw(OSError("busy")))
    told = []
    first = ld.hear(film, 21.0, ld.Ears(), log=lambda *a: told.append(a))
    assert {s[3] for s in first["lines"]} == {0} and "busy" in told[0][0]
    monkeypatch.setattr(ld, "_prints", good)
    monkeypatch.setattr(ld.Ears, "words", lambda *a: pytest.fail("heard again"))
    again = ld.hear(film, 21.0, ld.Ears())
    assert {s[3] for s in again["lines"]} == {1, 2} and [s[:3] for s in again["lines"]] == [s[:3] for s in first["lines"]]


@needs_ffmpeg
def test_the_lines_come_out_as_loud_and_as_long_as_their_callouts(film, tmp_path):
    track = ld.track_of(film)
    rows = {"a": {"start": 1.0, "end": 2.5, "seconds": 1.4, "stock": _tones(tmp_path / "a.wav", [500], 1.4, 0, 0.03), "film_words": "Open: the door?"},
            "b": {"start": 1.0, "end": 2.5, "seconds": 3.0, "stock": _tones(tmp_path / "b.wav", [500], 3.0, 0, 0.5), "film_words": "Open the door."}}
    made, raw = ld.make(film, track, rows, str(tmp_path))
    assert raw == 0 and {os.path.dirname(p) for p in made.values()} == {str(tmp_path / checksums.FILM_LINES_DIR)}
    assert video.probe_video_duration(made["a"]) == pytest.approx(1.4, abs=0.03)      # said a little faster
    assert video.probe_video_duration(made["b"]) == pytest.approx(1.5, abs=0.03)
    for k, path in made.items():
        assert audio_balance.measure(path)["lufs"] == pytest.approx(audio_balance.measure(rows[k]["stock"])["lufs"], abs=1.0), k


@needs_ffmpeg
def test_a_stop_and_a_failure_leave_no_files(film, tmp_path, monkeypatch):
    track = ld.track_of(film)
    rows = {"a": {"start": 1.0, "end": 2.5, "seconds": 3.0, "stock": _tones(tmp_path / "a.wav", [500], 1, 0), "film_words": "Open"}}
    told = []
    assert ld.make(film, track, rows, str(tmp_path), lambda: any(v >= 0.8 for v in told), lambda v, t: told.append(v)) is None
    monkeypatch.setattr(ld, "_finish", lambda *a: (_ for _ in ()).throw(fd.DraftError("full")))
    with pytest.raises(fd.DraftError):
        ld.make(film, track, rows, str(tmp_path))
    folder = tmp_path / checksums.FILM_LINES_DIR
    assert not folder.exists() or not os.listdir(folder)


@needs_ffmpeg
def test_a_voice_the_splitter_lost_keeps_the_films_sound(film, tmp_path, monkeypatch):
    def silent(path, folder, *a):
        out = os.path.join(folder, "v.wav")
        with wave.open(path) as r, wave.open(out, "wb") as w:
            w.setparams(r.getparams())
            w.writeframes(b"\0" * (r.getnframes() * 4))
        return out
    monkeypatch.setattr(ld, "_without_music", silent)
    rows = {"a": {"start": 1.0, "end": 2.5, "seconds": 3.0, "stock": _tones(tmp_path / "a.wav", [500], 1, 0), "film_words": "Open"}}
    made, raw = ld.make(film, ld.track_of(film), rows, str(tmp_path))
    assert raw == 1 and audio_balance.measure(made["a"])["lufs"] > -40


def test_the_lines_folder_is_not_the_games():
    assert checksums.FILM_LINES_DIR in checksums.NON_ASSET_DIRS and checksums.FILM_LINES_DIR in staged_changes.OWN_DIRS


def test_no_splitter_on_this_computer_is_said(monkeypatch):
    monkeypatch.undo()
    monkeypatch.setattr(stem_split, "problem", lambda: "No.")
    told = []
    assert ld._without_music("x", "y", lambda: False, lambda *a: None, lambda *a: told.append(a)) is None and "music stays" in told[0][0]


# ------------------------------------------------------------------- the window
def test_offered_to_every_maker_with_clips_and_callouts(monkeypatch):
    load_plugins()
    # Stern answers for the era picked last, and an earlier test may have left it on one with no clips
    monkeypatch.setattr(next(m for m in all_manufacturers() if m.key == "stern"), "_era", "spike2")
    on = {m.key for m in all_manufacturers() if ld.offered(m)}
    assert on == {m.key for m in all_manufacturers() if m.capabilities.replace_audio and m.capabilities.replace_video}
    assert {"stern", "jjp", "spooky"} <= on


CALLS = {"idx0000": 600, "idx0001": 1000, "idx0002": 1800, "idx0003 - Good day": 1600, "idx0004": 0}


def _open(tmp_path, monkeypatch, film, mfr="stern", era="spike2"):
    folder = tv._project(tmp_path, ("video/one.mp4",))
    for name, hz in CALLS.items():
        _tones(folder / "audio" / (name + ".wav"), [hz], 1.6, 0, 0.1)
    checksums.generate_checksums(str(folder))
    return web_app(tmp_path, mfr=mfr, era=era), folder


@pytest.fixture(params=[("stern", "spike2"), ("spooky", None)], ids=["stern", "spooky"])
def window(request, tmp_path, monkeypatch, film):
    app, folder = _open(tmp_path, monkeypatch, film, *request.param)
    with app as w:
        tv._scan(w, folder)
        monkeypatch.setattr(w.window, "ask_open", lambda key, *a, **k: film)
        assert w.call("video.draft_open", "mp4") is True
        assert w.state("video")["film_draft"]["can_lines"] and w.call("video.draft_pick_film") is True
        w.folder = folder
        yield w


@needs_ffmpeg
def test_callouts_nobody_has_named_get_lines_that_are_kept_used_and_taken_back(window):
    w = window
    assert isinstance(w.call("video.draft_start", False, False, False, False), str)       # nothing ticked
    assert w.call("video.draft_start", False, False, True) is True
    st = _draft(w, _review)
    rows = {r["name"]: r for r in st["fd_lines"]}
    assert set(rows) == {n for n, hz in CALLS.items() if hz}, st["fd_left"]          # the silent one is no callout
    assert not st["fd_rows"] and [v for v, _n in st["film_draft"]["voices"]] == [1, 2]
    for name, r in rows.items():
        assert r["words"] == r["film_words"] == SAID[CALLS[name]] and r["sure"] == "good", r
    keys = {n: r["key"] for n, r in rows.items()}
    assert not st["fd_files"]                                   # a line is cut when its row is seen
    w.call("video.draft_seen", [keys["idx0000"]])
    st = _draft(w, lambda d, st: keys["idx0000"] in st["fd_files"])
    assert os.path.isfile(st["fd_files"][keys["idx0000"]])
    hits = w.call("video.draft_line_find", "pizza", 0)
    assert hits["total"] == 2 and {h["words"] for h in hits["hits"]} == {SAID[600], SAID[1400]}
    other = next(h for h in hits["hits"] if h["words"] == SAID[1400])
    assert w.call("video.draft_line_play", other["key"]) is True
    st = _draft(w, lambda d, st: other["key"] in st["fd_files"])
    assert w.call("video.draft_line_play", "said:999") is False
    assert w.call("video.draft_line_set", keys["idx0001"], other["key"]) is True
    row = next(r for r in w.state("video")["fd_lines"] if r["key"] == keys["idx0001"])
    assert row["film_words"] == SAID[1400] and row["sure"] == "own" and w.state("video")["fd_keep"] == {keys["idx0001"]: "keep"}
    assert w.call("video.draft_another", keys["idx0002"]) is True
    w.call("video.draft_keep", [keys["idx0000"]], "keep")
    audio = w.window.service("audio")
    assert not audio._assign
    assert w.call("video.draft_use") is True
    st = _draft(w, lambda d, st: d.get("step") == "review" and d["note"])
    assert "2 lines are now" in st["film_draft"]["note"] and st["film_draft"]["songs_back"] == "lines"
    assert {os.path.basename(p) for p in audio._assign.values()} == {
        "My film - Where is my pizza.wav", "My film - Nobody eats my pizza.wav"}, audio._assign
    assert {r["name"] for r in st["fd_lines"]} == {"idx0002", "idx0003 - Good day"}
    assert w.call("video.draft_songs_back") is True and not audio._assign


def test_a_draft_is_kept_though_something_has_the_old_one_open(tmp_path, monkeypatch):
    """Windows refuses to swap a file in while a virus scanner reads the old one: the choice was lost."""
    real, refused = os.replace, []

    def _replace(src, dst):
        if not refused:
            refused.append(dst)
            raise PermissionError(13, "Access is denied")
        return real(src, dst)
    base = {"rows": {}, "songs": {}}
    fd.save_draft(str(tmp_path), base)
    monkeypatch.setattr(os, "replace", _replace)
    fd.save_draft(str(tmp_path), dict(base, keep={"a": "keep"}))
    assert refused and fd.load_draft(str(tmp_path))["keep"] == {"a": "keep"}
    assert not [n for n in os.listdir(tmp_path) if n.endswith(".tmp")]


@needs_ffmpeg
def test_the_lines_are_still_there_after_the_app_was_closed(window):
    w = window
    w.call("video.draft_start", False, False, True)
    st = _draft(w, _review)
    w.call("video.draft_keep", [st["fd_lines"][0]["key"]], "keep")
    end = time.time() + 15
    while not (fd.load_draft(str(w.folder)) or {}).get("keep"):
        assert time.time() < end
        time.sleep(0.1)
    w.run(w.window.service("video")._fd_end)
    assert w.call("video.draft_open", "mp4") is True
    back = _draft(w, _review)
    assert back["fd_lines"] == st["fd_lines"] and list(back["fd_keep"].values()) == ["keep"]
    assert w.call("video.draft_line_find", "pizza", 0)["total"] == 2
    kept = fd.load_draft(str(w.folder))                         # a draft of an older PAD has no lines in it
    w.run(w.window.service("video")._fd_end)
    for k in ("lines", "heard"):
        kept.pop(k)
    fd.save_draft(str(w.folder), kept)
    assert w.call("video.draft_open", "mp4") is True and w.state("video")["film_draft"]["step"] == "pick"


@needs_ffmpeg
def test_a_transcript_is_believed_and_a_replaced_callout_left_alone(window, film):
    w = window
    (w.folder / "callouts.csv").write_text(
        "folder,file,seconds,classification,text\naudio,idx0000.wav,1.6,non-speech,\n", encoding="utf-8")
    w.call("video.draft_start", False, False, True)
    st = _draft(w, _review)
    assert "idx0000" not in {r["name"] for r in st["fd_lines"]} and "idx0001" in {r["name"] for r in st["fd_lines"]}
    audio = w.window.service("audio")
    rel = next(r for r in audio._by_rel if "Good day" in r)
    w.run(lambda: audio._assign.__setitem__(rel, film))
    w.call("video.draft_restart")
    w.call("video.draft_start", False, False, True)
    st = _draft(w, _review)
    assert "idx0003 - Good day" not in {r["name"] for r in st["fd_lines"]}
    assert json.dumps(st["fd_left"]).count("replaced") <= 1
