"""PAD-2361: a song the game shortened still gets its name.

AcoustID only compares recordings about as long as the clip, so Pulp Fiction's
1:55 cut of a longer song came back unknown.  A clip with no match is asked
about again under other lengths, and only a sure match counts there.
"""

import csv
import gzip
import json
import urllib.error
import urllib.parse

import pytest

from pinball_decryptor.core import musicid as M


def _hit(title, artist, score):
    return {"score": score, "recordings": [
        {"title": title, "artists": [{"name": artist}]}]}


class _Resp:
    def __init__(self, data):
        self.data = data

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self):
        return json.dumps(self.data).encode("utf-8")


def _opener(sent, answer):
    def open_(req, timeout=None):
        sent.append(dict(urllib.parse.parse_qsl(
            gzip.decompress(req.data).decode("ascii"))))
        return _Resp(answer(sent[-1]))
    return open_


def _batch(q):
    """The song is on record at 132 s only."""
    out = []
    for i in range(sum(k.startswith("duration.") for k in q)):
        near = abs(int(q["duration.%d" % i]) - 132) <= 7
        out.append({"index": str(i), "results": [
            _hit("Jungle Boogie", "Kool & the Gang", 0.81)] if near else []})
    return {"status": "ok", "fingerprints": out}


def test_every_length_goes_in_one_request():
    sent = []
    got = M.lookup_cut("F" * 3594, "KEY", _opener=_opener(sent, _batch))
    assert len(sent) == 1
    assert sent[0]["batch"] == "1" and sent[0]["client"] == "KEY"
    assert [int(sent[0]["duration.%d" % i])
            for i in range(len(M.CUT_LENGTHS))] == list(M.CUT_LENGTHS)
    assert M.recording_candidates(got, M.CUT_MIN_SCORE)[0][:2] == (
        "Jungle Boogie", "Kool & the Gang")


def test_a_long_fingerprint_is_split_under_the_size_limit():
    sent = []
    got = M.lookup_cut("F" * 9000, "KEY", _opener=_opener(sent, _batch))
    assert len(sent) > 1
    assert all(sum(map(len, q.values())) < 80000 for q in sent)
    assert sum(k.startswith("duration.") for q in sent for k in q) == len(
        M.CUT_LENGTHS)
    assert M.recording_candidates(got, M.CUT_MIN_SCORE)


def test_a_short_clip_needs_a_well_known_recording():
    def answer(sources):
        hit = _hit("Down", "Lit", 0.95)
        hit["recordings"][0]["sources"] = sources
        return {"status": "ok", "results": [hit]}

    assert M.cut_candidates(answer(1), 42) == []        # Metallica, wrong
    assert M.cut_candidates(answer(569), 36)            # a real song
    assert M.cut_candidates(answer(1), 115)             # Jungle Boogie


def test_a_refused_request_is_an_error():
    with pytest.raises(ValueError):
        M.lookup_cut("F", "KEY", _opener=_opener([], lambda q: {
            "status": "error", "error": {"message": "request too large"}}))


def test_a_busy_server_is_asked_again(monkeypatch):
    waits = []
    monkeypatch.setattr(M.time, "sleep", waits.append)
    left = [429, 429]

    def busy(req, timeout=None):
        if left:
            raise urllib.error.HTTPError(req.full_url, left.pop(), "busy",
                                         {}, None)
        return _Resp({"status": "ok", "results": []})

    assert M.lookup("F", 100, "KEY", _opener=busy)["status"] == "ok"
    assert [w for w in waits if w >= 1] == [1, 3]
    left[:] = [500]
    with pytest.raises(ValueError):
        M.lookup("F", 100, "KEY", _opener=busy)
    assert not left


@pytest.fixture
def run(tmp_path, monkeypatch):
    def go(first, cut):
        """The pipeline over one 115 s clip; returns (title, cut lookups)."""
        asked = []

        def lookup_cut(fp, key, **kw):
            asked.append(fp)
            if isinstance(cut, Exception):
                raise cut
            return {"status": "ok", "results": cut}

        monkeypatch.setattr(M, "find_fingerprint_backend",
                            lambda: ("ffmpeg", "ffmpeg"))
        monkeypatch.setattr(M, "fingerprint_file",
                            lambda p, *, backend: ("FP", 115))
        monkeypatch.setattr(M, "lookup", lambda f, d, k, **kw: {
            "status": "ok", "results": first})
        monkeypatch.setattr(M, "lookup_cut", lookup_cut)
        monkeypatch.setattr(M, "probe_duration", lambda p: 115.0)
        monkeypatch.setattr(M.MusicIdPipeline, "_wav_seconds",
                            lambda self, p: 115.0)
        (tmp_path / "pfmusic_sound_006.wav").write_bytes(b"x")
        done = {}
        M.MusicIdPipeline(
            str(tmp_path), lambda t, l="info": None, lambda i: None,
            lambda a, b, d: None, lambda ok, msg: done.update(ok=ok),
            client_key="KEY", comment_after=True).run()
        assert done["ok"] is True
        with open(tmp_path / M.MUSIC_IDS_CSV, encoding="utf-8") as f:
            return next(csv.DictReader(f))["title"], len(asked)
    return go


def test_a_shortened_song_is_named(run):
    assert run([], [_hit("Jungle Boogie", "Kool & the Gang", 0.81)]) == (
        "Jungle Boogie", 1)


def test_a_loose_second_match_is_left_alone(run):
    # 0.74 was the wrong song on Pulp Fiction
    assert run([], [_hit("Don't Go Please Stay", "Someone", 0.74)]) == ("", 1)


def test_a_song_found_at_its_own_length_is_not_asked_twice(run):
    assert run([_hit("Ezekiel 25:17", "Samuel L. Jackson", 0.78)], []) == (
        "Ezekiel 25:17", 0)


def test_a_failed_second_try_does_not_stop_the_run(run):
    assert run([], ValueError("AcoustID request failed")) == ("", 1)


def test_a_recognized_song_does_not_take_the_other_tracks_out_of_music(tmp_path):
    """Music ID names one of Pulp Fiction's tracks: the ones it could not name
    stay Music by their length, in the Type column and in the Type filter."""
    from pinball_decryptor.core import audio_categories as AC
    named, other = "data/pfmusic/pfmusic_sound_001.wav", "data/pfmusic/pfmusic_sound_000.wav"
    (tmp_path / "music_titles.csv").write_text(
        "relative_path,title,artist,score\n%s,Jungle Boogie,Kool & the Gang,0.81\n"
        "%s,,,0.000\n" % (named, other), encoding="utf-8")
    (tmp_path / "callouts.csv").write_text(
        "folder,file,classification\ndata/pfmusic,pfmusic_sound_001.wav,music\n",
        encoding="utf-8")
    rels = [named, other]
    cats = AC.classify(str(tmp_path), rels)
    songs = AC.partial_songs(str(tmp_path), rels)
    assert cats == {named: AC.MUSIC, other: AC.OTHER} and songs == {named}
    by_length = AC.needs_length_fallback(cats, songs)
    assert AC.effective_category(cats[other], 46.0, by_length) == AC.MUSIC
    assert AC.effective_category(cats[other], 3.0, by_length) == AC.OTHER


def test_a_sound_music_id_renamed_still_settles_what_is_music(tmp_path):
    """A Stern sound renamed to its title: long effects stay out of Music."""
    from pinball_decryptor.core import audio_categories as AC
    rel = "audio/idx0100 - Kiss - Detroit Rock City.wav"
    (tmp_path / "music_titles.csv").write_text(
        "relative_path,title,artist,score\n%s,Detroit Rock City,Kiss,0.95\n" % rel,
        encoding="utf-8")
    cats = AC.classify(str(tmp_path), [rel])
    assert cats == {rel: AC.MUSIC}
    assert not AC.needs_length_fallback(cats, AC.partial_songs(str(tmp_path), [rel]))
