"""PAD-1781: an EQ of their own for the attract flipper sounds, the sounds on shots and the jukebox
songs. They ride on no sound row of the card (the build picks a slot for them), so each one's EQ
is kept with the file: ``attract_eqs`` {k: eq} beside ``attract``, ``eq`` on a shot row and on a
jukebox song. The build converts each through it; the Audio tab's EQ window works on them as
"@attract:k", "@shot:k" and "@juke:k"."""
import os

import numpy as np
import pytest

from pinball_decryptor.core import audio, audio_eq, staged_changes
from pinball_decryptor.plugins.stern import jukebox as JB
from pinball_decryptor.plugins.stern import sound_modes as SMo
from tests.test_pad1774_audio_eq import RATE, _read, _tone_power, _two_tones, _write

needs_ffmpeg = pytest.mark.skipif(not audio.find_ffmpeg(), reason="needs ffmpeg")

SHOT = {"mode": 16, "mode_name": "Grendel Mode", "switch": 85, "switch_name": "R ramp made opto",
        "file": "C:/s.wav"}


# ---------------------------------------------------------------- the record

def test_each_kind_keeps_its_own_eq_and_the_build_reads_it():
    m = SMo.clean({"attract": ["a.wav", "b.wav", "c.wav"],
                   "attract_eqs": {"2": {"hp": 200}, "3": {}, "9": {"hp": 50}, "x": {"hp": 1}},
                   "shots": [dict(SHOT), dict(SHOT, switch=99, eq={"lp": 5000, "junk": 3})]})
    assert m.attract_eqs == {2: {"hp": 200}}                        # none, junk and past the end dropped
    assert m.eq("", SMo.attract_mode(2)) == {"hp": 200}
    assert m.eq("", SMo.attract_mode(1)) == {}
    assert m.eq("", SMo.shot_mode(2)) == {"lp": 5000}
    assert m.eq("", SMo.shot_mode(1)) == {} and m.eq("", SMo.shot_mode(7)) == {}
    m.juke_eqs = [{}, {"comp": 2}]                                  # the build sets these from the jukebox
    assert m.eq("", SMo.juke_mode(2)) == {"comp": 2} and m.eq("", SMo.juke_mode(1)) == {}
    back = SMo.to_json(m)
    assert back["attract_eqs"] == {"2": {"hp": 200}}
    assert back["shots"][1]["eq"] == {"lp": 5000} and "eq" not in back["shots"][0]
    assert "juke_eqs" not in back
    assert SMo.clean(back).attract_eqs == {2: {"hp": 200}}


def test_a_jukebox_song_keeps_its_eq():
    box = JB.clean({"songs": [{"audio": "a.wav"}, {"audio": "b.wav", "eq": {"hp": 120, "nope": 1}}]})
    assert [s.eq for s in box.songs] == [{}, {"hp": 120}]
    out = JB.to_json(box)
    assert "eq" not in out["songs"][0] and out["songs"][1]["eq"] == {"hp": 120}


def test_the_carried_record_keeps_the_attract_eqs():
    rec = staged_changes.sound_modes_of({"sound_modes": {
        "slots": {}, "levels": {}, "attract": ["a.wav", "b.wav"], "attract_eqs": {"2": {"hp": 200}},
        "shots": [dict(SHOT, eq={"lp": 5000})]}})
    assert rec["attract_eqs"] == {"2": {"hp": 200}}
    assert rec["shots"][0]["eq"] == {"lp": 5000}
    into = {"sound_modes": {"attract": ["x.wav"], "attract_eqs": {"1": {"comp": 3}}}}
    staged_changes.merge_sound_modes(into, rec)
    assert into["sound_modes"]["attract"] == ["a.wav", "b.wav"]
    assert into["sound_modes"]["attract_eqs"] == {"2": {"hp": 200}}  # the record's, not the old one's
    # a record with no flipper sounds leaves the project's and their EQs alone
    into = {"sound_modes": {"attract": ["x.wav"], "attract_eqs": {"1": {"comp": 3}}}}
    staged_changes.merge_sound_modes(into, {"names": [], "slots": {"audio/x.wav": {"2": "y.wav"}}, "levels": {}})
    assert into["sound_modes"]["attract_eqs"] == {"1": {"comp": 3}}


def test_the_transfer_plan_carries_them():
    from pinball_decryptor.core import mod_transfer as MT
    plan = {"sound_modes": {"matched": [], "remapped": [], "names": [], "levels": {}, "attract": ["a.wav"],
                            "attract_eqs": {"1": {"hp": 200}}}}
    tgt = {}
    MT._apply_sound_modes(tgt, plan, {"sound_modes": {}}, {}, False)
    assert tgt["sound_modes"]["attract_eqs"] == {"1": {"hp": 200}}


def test_the_music_modes_file_carries_them(tmp_path):
    from pinball_decryptor.plugins.stern import media_share as MS
    from tests.test_webui_audio import _wav as wav
    src = str(tmp_path / "src")
    wav(os.path.join(src, "audio", "idx0002.wav"), seconds=0.3)
    a, b, c = (str(tmp_path / "mine" / n) for n in ("Shaken.wav", "Gone.wav", "Bond.wav"))
    wav(a, seconds=0.4, amp=700)
    wav(c, seconds=0.5, amp=900)
    staged_changes.save(src, {"sound_modes": {"names": [], "slots": {}, "attract": [a, b, c],
                                              "attract_eqs": {"1": {"lp": 4000}, "3": {"hp": 200}}}})
    path = str(tmp_path / "modes.zip")
    MS.save_music_modes(src, path)
    dst = str(tmp_path / "dst")
    wav(os.path.join(dst, "audio", "idx0002.wav"), seconds=0.3)
    got = MS.load_music_modes(dst, path)
    # Gone.wav is not on this PC: Bond.wav is flipper sound 2 now, its EQ with it
    assert [os.path.basename(f) for f in got["record"]["attract"]] == ["Shaken.wav", "Bond.wav"]
    assert got["record"]["attract_eqs"] == {"1": {"lp": 4000}, "2": {"hp": 200}}
    assert MS.put_music(dst, got["record"]) == 1
    assert SMo.load(dst).attract_eqs == {1: {"lp": 4000}, 2: {"hp": 200}}


# ---------------------------------------------------------------- the build

@needs_ffmpeg
def test_a_flipper_sound_is_converted_through_its_eq(tmp_path):
    proj = str(tmp_path / "proj")
    t = np.arange(RATE) / RATE
    rel = "audio/idx0001.wav"
    _write(os.path.join(proj, *rel.split("/")), 0.2 * np.sin(2 * np.pi * 1000 * t))
    src = str(tmp_path / "mine.wav")
    _write(src, _two_tones())
    m = SMo.clean({"attract": [src], "attract_eqs": {"1": {"hp": 400}}})
    mode = SMo.attract_mode(1)
    plain = SMo.convert(proj, rel, mode, src)
    shaped = SMo.convert(proj, rel, mode, src, eq=m.eq(rel, mode))
    assert plain != shaped
    x, rate = _read(shaped)
    assert _tone_power(x, rate, 2000) - _tone_power(x, rate, 60) > 20


def test_the_build_hands_the_jukebox_songs_eqs_to_the_modes():
    import inspect
    from pinball_decryptor.plugins.stern import engine as E
    src = inspect.getsource(E)
    assert "modes.juke_eqs = [dict(s.eq) for s in box.songs]" in src
    assert "eq=modes.eq(rel, mode)" in src


# ---------------------------------------------------------------- the Audio tab

def _offers(monkeypatch):
    monkeypatch.setattr(SMo, "offer", lambda project, rels, probe=True: ("not here", {}))
    monkeypatch.setattr(SMo, "offer_turns", lambda project, rels, probe=True: ("not here", {}))
    monkeypatch.setattr(SMo, "offer_attract", lambda project, probe=True: "")
    monkeypatch.setattr(SMo, "offer_shots", lambda project, probe=True: "")
    monkeypatch.setattr(SMo, "shot_choices", lambda project: (
        "", [(12, "Riot Mode"), (16, "Grendel Mode")], [(85, "R ramp made opto"), (99, "Left orbit")], {99}))
    monkeypatch.setattr(JB, "offer", lambda project, probe=True: "")


@needs_ffmpeg
def test_the_eq_window_works_on_each_kind(tmp_path, monkeypatch):
    from tests.test_webui_audio import _open, _project, _sidecar, _wait
    from tests.webui_harness import web_app
    _offers(monkeypatch)
    proj = _project(tmp_path)
    f = {}
    for n in ("Shaken.wav", "Stirred.wav", "Bond.wav", "Hey Jude.wav", "Revolution.wav"):
        f[n] = str(tmp_path / "mine" / n)
        _write(f[n], _two_tones(0.5))
    with web_app(tmp_path, mfr="stern", era="spike2") as w:
        _open(w, proj)
        for n in ("Shaken.wav", "Stirred.wav", "Bond.wav"):
            w.answers.append(f[n])
            assert w.call("audio.attract_action", "add") is True
        assert w.state("audio")["attract"]["eqs"] == [False, False, False]
        w.answers.append([f["Hey Jude.wav"], f["Revolution.wav"]])
        w.call("audio.jukebox_action", "add")
        w.call("audio.menu_action", "shot_here", "audio/idx0002.wav")
        assert w.call("audio.shots_action", "add:16:85")["rows"][0]["eq"] is False

        # a flipper sound in attract: the window is that file's, with no stock sound to match
        data = w.call("audio.eq_open", "@attract:3")
        assert data["name"] == "Attract flipper sound 3: Bond.wav"
        assert data["extra"] is True and data["can_match"] is False and data["shown"] == 0
        assert data["eq"] == audio_eq.DEFAULTS
        got = w.call("audio.eq_set", "@attract:3", dict(data["eq"], hp=150))
        assert got["desc"] == "high-pass 150 Hz"
        assert _sidecar(proj)["sound_modes"]["attract_eqs"] == {"3": {"hp": 150}}
        assert w.state("audio")["attract"]["eqs"] == [False, False, True]
        assert w.call("audio.eq_match", "@attract:3") is False
        # its Play: the EQ'd copy in the Replacement pane, under the file's name
        assert w.call("audio.eq_play", "@attract:3") is True
        assert _wait(w, lambda: w.state("audio")["panes"]["rep"].get("eq") == "high-pass 150 Hz", timeout=20)
        pane = w.state("audio")["panes"]["rep"]
        assert os.path.basename(pane["path"]).startswith("eq-")
        assert pane["name"] == "Attract flipper sound 3: Bond.wav"
        # flipper sound 1 goes: Bond.wav is 2 now, its EQ with it
        assert w.call("audio.attract_action", "off:1") is True
        assert _sidecar(proj)["sound_modes"]["attract_eqs"] == {"2": {"hp": 150}}
        assert w.call("audio.eq_open", "@attract:2")["eq"]["hp"] == 150
        assert w.call("audio.eq_open", "@attract:3") is None          # no third one now

        # a sound on a shot
        data = w.call("audio.eq_open", "@shot:1")
        assert data["name"] == "R ramp made opto in Grendel Mode: idx0002.wav"
        w.call("audio.eq_set", "@shot:1", {"lp": 5000})
        assert _sidecar(proj)["sound_modes"]["shots"][0]["eq"] == {"lp": 5000}
        assert w.call("audio.shots_action", "rows")["rows"][0]["eq"] is True
        assert SMo.load(proj).eq("", SMo.shot_mode(1)) == {"lp": 5000}

        # a jukebox song: kept on the song, and it moves with it
        data = w.call("audio.eq_open", "@juke:2")
        assert data["name"] == "Jukebox song 2: Revolution.wav"
        w.call("audio.eq_set", "@juke:2", {"comp": 2})
        assert _sidecar(proj)["jukebox"]["songs"][1]["eq"] == {"comp": 2}
        rows = w.call("audio.jukebox_action", "up:2")
        assert [(g["audio"], g["eq"]) for g in rows["songs"]] == [("Revolution.wav", True), ("Hey Jude.wav", False)]
        assert JB.load(proj).songs[0].eq == {"comp": 2}

        # back to no EQ: nothing kept
        w.call("audio.eq_set", "@juke:1", dict(audio_eq.DEFAULTS))
        assert "eq" not in _sidecar(proj)["jukebox"]["songs"][0]
        w.call("audio.eq_set", "@attract:2", dict(audio_eq.DEFAULTS))
        assert "attract_eqs" not in _sidecar(proj)["sound_modes"]
        assert w.call("audio.eq_open", "@juke:9") is None
        assert w.call("audio.eq_open", "@nope:1") is None
    # a fresh session has them back
    with web_app(tmp_path / "again", mfr="stern", era="spike2") as w:
        _open(w, proj)
        assert w.call("audio.eq_open", "@shot:1")["eq"]["lp"] == 5000
