"""Text, videos, sounds, music modes, options and modes in Compare projects (Simon, 2026-12-22: "we want to know what's
different (compare) and selectively merge one file into another")."""
import json
import os
import wave

import numpy as np
import pytest

from pinball_decryptor.core import project_compare as PC, project_merge as PM, project_pack as PK, project_parts as PP
from pinball_decryptor.core import staged_changes, text_manifest
from tests.test_compare_projects import CARD, make  # noqa: F401


def _wav(path, tone=440, secs=0.4, gain=0.5, rate=8000):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    t = np.arange(int(rate * secs)) / rate
    with wave.open(path, "wb") as w:
        w.setparams((1, 2, rate, 0, "NONE", ""))
        w.writeframes((np.sin(2 * np.pi * tone * t) * gain * 32000).astype("<i2").tobytes())
    return path


def _file(root, rel, blob):
    path = os.path.join(root, *rel.split("/"))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(blob)
    return path


def _set(root, **kw):
    staged_changes.save(root, dict(staged_changes.load(root) or {}, **kw))


def _all(root):
    out = {}
    for d, _s, fs in os.walk(root):
        for f in fs:
            with open(os.path.join(d, f), "rb") as fh:
                out[os.path.relpath(os.path.join(d, f), root).replace("\\", "/")] = fh.read()
    return out


def _cmp(a, b, *kinds):
    return PC.Comparison(a, b, kinds=kinds or PP.KEYS)


def _rows(cmp, part):
    return {r["name"]: r for r in cmp.more[part]["rows"]}


def _ids(cmp):
    return [r["id"] for p in cmp.more.values() for r in p["rows"] if not PM.why_not(r)]


def _merge(a, b, cmp=None, ids=None):
    cmp = cmp or _cmp(a, b)
    return PM.merge(cmp, _ids(cmp) if ids is None else ids)


@pytest.fixture
def pair(make):  # noqa: F811
    a, b = make("a"), make("b")
    for root, words in ((a, "TILT"), (b, "OOPS")):
        with open(os.path.join(root, ".extract_source.json"), "w", encoding="utf-8") as f:   # a mode is for one game
            json.dump({"input_name": "godzilla_pro-1_15_0_spike2.Release.8G.sdcard.raw"}, f)
        text_manifest.save(root, [{"path": CARD, "original": "TILT", "replacement": "" if words == "TILT" else words},
                                  {"path": CARD, "original": "SAME", "replacement": ""}])
        for i, tone in enumerate((300, 500)):
            _wav(os.path.join(root, "audio", "idx%04d.wav" % i), tone)
        for n in ("one", "two"):
            _file(root, "video/%s.mp4" % n, b"clip " + n.encode())
    return a, b


def test_two_alike_have_no_rows(pair):
    a, b = pair
    text_manifest.save(b, text_manifest.load(a))
    c = _cmp(a, b)
    assert {k: (len(p["rows"]), p["same"]) for k, p in c.more.items()} == {
        "text": (0, 2), "video": (0, 2), "audio": (0, 2), "service": (0, 0), "modes": (0, 0)}


def test_everything_ticked_comes_in_and_undo_is_exact(pair, tmp_path):
    from pinball_decryptor.plugins.stern import mode_project as MP
    a, b = pair
    away = tmp_path / "Pat Smith"
    clip, more = _file(str(away), "my clip.mp4", b"new clip"), _file(str(away), "x.mp4", b"by chance")
    snd, song = _wav(str(away / "bang.wav"), 900), _wav(str(away / "song.wav"), 700)
    _set(b, video={"video/one.mp4": clip}, video_variants={"video/one.mp4": [more]}, audio={"audio/idx0000.wav": snd},
         audio_levels={"audio/idx0000.wav": 3}, handicap={"on": True},
         sound_modes={"names": ["Standard", "Heisei"], "slots": {"audio/idx0001.wav": {"2": song}},
                      "levels": {"audio/idx0001.wav": {"2": -2}}})
    MP.new_mode(b, "Night Shift")
    was, theirs = _all(a), _all(b)
    out = _merge(a, b)
    assert out["left"] == {} and _all(b) == theirs
    assert all(not p["rows"] for p in out["cmp"].more.values())       # A now reads as B does
    s = staged_changes.load(a)
    picks = [s["video"]["video/one.mp4"], s["video_variants"]["video/one.mp4"][0], s["audio"]["audio/idx0000.wav"],
             s["sound_modes"]["slots"]["audio/idx0001.wav"]["2"]]
    assert all(os.path.dirname(p) == os.path.join(a, PP.FILES_DIR) and os.path.isfile(p) for p in picks)
    assert s["audio_levels"] == {"audio/idx0000.wav": 3} and s["handicap"] == {"on": True}
    assert [x["replacement"] for x in text_manifest.load(a)] == ["OOPS", ""]
    assert "Pat Smith" not in json.dumps(s)
    out["undo"].put_back()
    assert _all(a) == was


def test_only_the_ticked_rows_come_in(pair):
    a, b = pair
    _file(b, "video/one.mp4", b"other")
    _file(b, "video/two.mp4", b"other too")
    c = _cmp(a, b)
    _merge(a, b, c, [_rows(c, "video")["one.mp4"]["id"]])
    s = staged_changes.load(a)
    assert list(s["video"]) == ["video/one.mp4"] and not s.get("audio")
    # it comes off a card, so the next Write puts it on as it is
    assert s["video_asis_slots"] == {"video/one.mp4": True} and s["video_color_slots"] == {"video/one.mp4": False}
    assert [r["replacement"] for r in text_manifest.load(a)] == ["", ""]


def test_a_sound_is_judged_by_ear(pair, tmp_path):
    a, b = pair
    x = _wav(str(tmp_path / "x.wav"), 300)
    assert PP.heard(x, _wav(str(tmp_path / "again.wav"), 300, gain=0.4999)) == ""
    assert "quieter in B" in PP.heard(x, _wav(str(tmp_path / "soft.wav"), 300, gain=0.25))
    assert "longer in B" in PP.heard(x, _wav(str(tmp_path / "long.wav"), 300, secs=0.6))
    assert PP.heard(x, _wav(str(tmp_path / "other.wav"), 777)) == "Another sound"


def test_a_music_mode_goes_beside_the_ones_there(pair, tmp_path):
    a, b = pair
    one, two = _wav(str(tmp_path / "1.wav"), 600), _wav(str(tmp_path / "2.wav"), 800)
    _set(a, sound_modes={"names": ["Standard", "Rock"], "slots": {"audio/idx0000.wav": {"2": one}}, "levels": {}})
    _set(b, sound_modes={"names": ["Standard", "Jazz"], "slots": {"audio/idx0000.wav": {"2": two}}, "levels": {}})
    c = _cmp(a, b, "audio")
    rows = _rows(c, "audio")
    assert PM.why_not(rows["Music mode: Rock"]) and not PM.why_not(rows["Music mode: Jazz"])
    _merge(a, b, c)
    rec = staged_changes.load(a)["sound_modes"]
    assert rec["names"] == ["Standard", "Rock", "Jazz"]
    got = rec["slots"]["audio/idx0000.wav"]
    assert got["2"] == one and PP.same_file(got["3"], two, True)


def test_no_room_for_another_music_mode_is_said(pair, tmp_path):
    from pinball_decryptor.plugins.stern import sound_modes as SM
    a, b = pair
    song = _wav(str(tmp_path / "s.wav"), 600)
    full = {str(m): song for m in range(2, SM.MAX_MODES + 1)}
    _set(a, sound_modes={"names": ["Standard"] + ["M%d" % m for m in range(2, SM.MAX_MODES + 1)],
                         "slots": {"audio/idx0000.wav": full}, "levels": {}})
    _set(b, sound_modes={"names": ["Standard", "Jazz"], "slots": {"audio/idx0000.wav": {"2": song}}, "levels": {}})
    out = _merge(a, b, _cmp(a, b, "audio"))
    assert "music modes in use" in str(out["left"])


def test_an_option_brings_its_files_but_no_server(pair):
    a, b = pair
    _file(b, "coop/face.png", b"face")
    from pinball_decryptor.core.project_bundle import CONNECTION_KEYS, CONNECTION_RECORDS
    rec, key = sorted(CONNECTION_RECORDS)[0], sorted(CONNECTION_KEYS)[0]
    _set(b, coop_play={"on": True, "picture": "coop/face.png"}, **{rec: {"on": True, key: "secret.example"}})
    _set(a, **{rec: {"on": False, key: "mine.example"}})
    c = _cmp(a, b, "service")
    assert "secret" not in json.dumps(c.more["service"]["rows"], default=str)
    was = _all(a)
    out = _merge(a, b, c)
    s = staged_changes.load(a)
    assert s[rec] == {"on": True, key: "mine.example"}
    assert s["coop_play"]["picture"] == "coop/face.png" and os.path.isfile(os.path.join(a, "coop", "face.png"))
    out["undo"].put_back()
    assert _all(a) == was


def test_a_mode_takes_the_place_of_the_one_there(pair):
    from pinball_decryptor.plugins.stern import mode_project as MP
    a, b = pair
    for root, note in ((a, b"mine"), (b, b"theirs")):
        MP.new_mode(root, "Night Shift")
        _file(root, "modes/night_shift/look.png", note)
    c = _cmp(a, b, "modes")
    assert len(_rows(c, "modes")) == 1
    was = _all(a)
    out = _merge(a, b, c)
    assert out["left"] == {} and _all(a)["modes/night_shift/look.png"] == b"theirs"
    out["undo"].put_back()
    assert _all(a) == was


def test_a_pack_of_every_kind(pair, tmp_path):
    from pinball_decryptor.plugins.stern import mode_project as MP
    a, b = pair
    away = tmp_path / "Pat Smith"
    clip, song = _file(str(away), "my clip.mp4", b"new clip"), _wav(str(away / "song.wav"), 700)
    _set(b, video={"video/one.mp4": clip}, handicap={"on": True}, spoken_scores={"on": True},
         sound_modes={"names": ["Standard", "Jazz"], "slots": {"audio/idx0001.wav": {"2": song}}, "levels": {}})
    _wav(os.path.join(b, "audio", "idx0000.wav"), 950)
    MP.new_mode(b, "Night Shift")
    c = _cmp(a, b)
    ids = [i for i in _ids(c) if c.row(i)["name"] != "Spoken scores"]
    path = str(tmp_path / ("p" + PK.EXT))
    PK.write(c, ids, path)
    with open(path, "rb") as f:
        blob = f.read()
    there = PK.unpack(path, str(tmp_path / "opened"))
    assert b"Pat Smith" not in blob and "Pat Smith" not in str(_all(there))
    got = _cmp(a, there)
    assert sorted(got.row(i)["name"] for i in _ids(got)) == sorted(c.row(i)["name"] for i in ids)
    was = _all(a)
    out = _merge(a, there, got)
    assert out["left"] == {}
    assert [r["name"] for p in _cmp(a, b).more.values() for r in p["rows"]] == ["Spoken scores"]
    out["undo"].put_back()
    assert _all(a) == was


def test_no_room_on_the_disk_stops_before_anything_is_written(pair, monkeypatch):
    a, b = pair
    _file(b, "video/one.mp4", b"other")
    was = _all(a)
    monkeypatch.setattr(PP.shutil, "disk_usage", lambda _p: type("U", (), {"free": 0})())
    with pytest.raises(PC.CompareError, match="free space"):
        _merge(a, b)
    assert _all(a) == was


@pytest.mark.parametrize("rel", [".git/hooks/post-checkout", "art/.orig/x.png", "art/..\\..\\x.png"])
def test_an_option_never_brings_a_hidden_file(pair, rel):
    # PR #110 review: a pack from someone else could put a file into the project's .git or its own records
    a, b = pair
    if "\\" not in rel:
        _file(b, rel, b"theirs")
    _set(b, coop_play={"on": True, "art": rel})
    before = set(_all(a))
    _merge(a, b)
    assert staged_changes.load(a)["coop_play"]["on"] is True
    assert not any(n.startswith(".git/") or ".orig/x.png" in n for n in set(_all(a)) - before)


def test_every_option_has_a_name():
    missing = set(PP._options()) - set(PP.OPTIONS) - {PP.LAYOUT, PP.GAME_MODES}
    assert not missing, "name these in project_parts.OPTIONS: %s" % sorted(missing)


def test_a_clip_with_hidden_data_is_the_same_clip_once_merged(pair, tmp_path):
    # PR #110 review: a merge leaves the date and owner out of the copy, and the row then stayed "still different"
    import subprocess
    from pinball_decryptor.core import audio, hidden_data
    ffmpeg = audio.find_ffmpeg()
    if not ffmpeg or not audio.find_ffprobe():
        pytest.skip("needs ffmpeg")
    a, b = pair

    def film(name, color):
        path = str(tmp_path / name)
        subprocess.run([ffmpeg, "-v", "error", "-y", "-f", "lavfi", "-i", "color=%s:s=64x64:d=0.5" % color, "-metadata",
                        "artist=Pat Smith", "-metadata", "creation_time=2026-01-02T03:04:05Z", path], check=True)
        return path
    clip, other = film("mine.mp4", "red"), film("other.mp4", "blue")
    assert hidden_data.found(clip) and not PP.same_file(clip, other)
    _set(b, video={"video/one.mp4": clip})
    for _again in (1, 2):
        out = _merge(a, b)
        assert out["left"] == {} and not out["cmp"].more["video"]["rows"]
        copies = os.listdir(os.path.join(a, PP.FILES_DIR))
        assert copies == ["mine.mp4"] and not hidden_data.found(os.path.join(a, PP.FILES_DIR, "mine.mp4"))
        _set(a, video={})


def test_a_merged_in_file_is_found_again_after_the_project_moves(tmp_path):
    """A pick in "Merged files" follows the project folder, as the app's other own folders do."""
    from pinball_decryptor.core import staged_changes
    from pinball_decryptor.core.checksums import MERGED_FILES_DIR
    new = tmp_path / "moved"
    (new / MERGED_FILES_DIR).mkdir(parents=True)
    (new / MERGED_FILES_DIR / "clip.mp4").write_bytes(b"x")
    old = tmp_path / "gone" / MERGED_FILES_DIR / "clip.mp4"
    staged_changes.save(str(new), {"video": {"video/a.mp4": str(old)}})
    got = staged_changes.load(str(new))["video"]["video/a.mp4"]
    assert os.path.normcase(got) == os.path.normcase(str(new / MERGED_FILES_DIR / "clip.mp4"))
