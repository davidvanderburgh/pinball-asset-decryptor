"""PAD-1774 round 2: EQ on music mode files and sounds in turn.

"How can I use these EQ settings for replacement audio in music modes?" The EQ
window works on whatever file the Replacement pane holds: the sound's own
replacement, a music mode's file, a file in turn or a music mode's own file in
turn. Each keeps its own EQ in ``sound_modes.eqs`` (keyed "2", "t3", "m2t3" as
the mod routes carry the file), the build converts each mode file through it,
and mod packs, mod transfer and the media share carry it with the file."""

import os
import shutil

import numpy as np
import pytest

from pinball_decryptor.core import audio, audio_eq, staged_changes
from pinball_decryptor.plugins.stern import sound_modes as SMo
from tests.test_pad1774_audio_eq import RATE, _read, _tone_power, _two_tones, _write

needs_ffmpeg = pytest.mark.skipif(not audio.find_ffmpeg(), reason="needs ffmpeg")

REL = "audio/idx0001 - Jackpot.wav"


# ---------------------------------------------------------------- the record

def test_eq_keys_follow_the_carried_keys():
    assert SMo.eq_key(2) == "2"
    assert SMo.eq_key(SMo.turn_mode(3)) == "t3"
    assert SMo.eq_key(SMo.mode_turn(2, 3)) == "m2t3"
    # sounds that keep no EQ of their own
    assert SMo.eq_key(SMo.attract_mode(1)) == ""
    assert SMo.eq_key(SMo.juke_mode(1)) == ""


def test_the_record_keeps_eqs_of_files_it_has_only():
    raw = {"slots": {REL: {"2": "a.wav", "3": "b.wav"}},
           "turns": {REL: ["t.wav"]},
           "mode_turns": {REL: {"2": ["m.wav"]}},
           "eqs": {REL: {"2": {"hp": 200, "lp": 0}, "3": {},
                         "4": {"hp": 90},                 # no file for mode 4
                         "t2": {"comp": 2}, "t3": {"hp": 50},   # one file in turn only
                         "m2t2": {"lp": 6000}},
                   "audio/other.wav": {"2": {"hp": 100}}}}
    m = SMo.clean(raw)
    assert m.eqs == {REL: {"2": {"hp": 200}, "t2": {"comp": 2}, "m2t2": {"lp": 6000}}}
    assert m.eq(REL, 2) == {"hp": 200}
    assert m.eq(REL, 3) == {}
    assert m.eq(REL, SMo.turn_mode(2)) == {"comp": 2}
    assert m.eq(REL, SMo.mode_turn(2, 2)) == {"lp": 6000}
    assert SMo.to_json(m)["eqs"] == m.eqs
    assert SMo.clean(SMo.to_json(m)).eqs == m.eqs


def test_mod_routes_carry_the_eqs_and_renumber_files_in_turn():
    data = {"sound_modes": {
        "slots": {REL: {"2": "a.wav"}}, "levels": {},
        "turns": {REL: ["t2.wav", "t3.wav"]},
        "eqs": {REL: {"2": {"hp": 200}, "t3": {"lp": 5000}}}}}
    rec = staged_changes.sound_modes_of(data)
    assert rec["eqs"] == {REL: {"2": {"hp": 200}, "t3": {"lp": 5000}}}
    # into a project that has its own files in turn already: the record's take their place
    into = {"sound_modes": {"slots": {}, "levels": {}, "turns": {REL: ["x.wav"]},
                            "eqs": {REL: {"t2": {"comp": 3}}}}}
    assert staged_changes.merge_sound_modes(into, rec) == 1
    sm = into["sound_modes"]
    assert sm["turns"] == {REL: ["t2.wav", "t3.wav"]}
    assert sm["eqs"] == {REL: {"2": {"hp": 200}, "t3": {"lp": 5000}}}
    # a carried record whose file in turn 2 is gone: file 3 is now file 2, its EQ with it
    rec2 = {"names": [], "slots": {REL: {"t3": "t3.wav"}}, "levels": {},
            "eqs": {REL: {"t3": {"lp": 5000}}}}
    out = {}
    staged_changes.merge_sound_modes(out, rec2)
    assert out["sound_modes"]["turns"] == {REL: ["t3.wav"]}
    assert out["sound_modes"]["eqs"] == {REL: {"t2": {"lp": 5000}}}
    assert SMo.clean(out["sound_modes"]).eq(REL, SMo.turn_mode(2)) == {"lp": 5000}


def test_a_mod_pack_keeps_the_eqs(tmp_path):
    from pinball_decryptor.core import modpack
    src = tmp_path / "a.wav"
    _write(str(src), np.zeros(800))
    data = {"sound_modes": {"slots": {REL: {"2": str(src)}}, "levels": {},
                            "eqs": {REL: {"2": {"hp": 200}}}}}
    rec = staged_changes.sound_modes_of(data)
    out, _files, _gone = modpack.pack_sound_modes(rec)
    assert out["eqs"] == {REL: {"2": {"hp": 200}}}


# ---------------------------------------------------------------- the build

@needs_ffmpeg
def test_a_mode_file_is_converted_through_its_eq(tmp_path):
    proj = str(tmp_path / "proj")
    t = np.arange(RATE) / RATE
    _write(os.path.join(proj, *REL.split("/")), 0.2 * np.sin(2 * np.pi * 1000 * t))
    src = str(tmp_path / "mine.wav")
    _write(src, _two_tones())
    plain = SMo.convert(proj, REL, 2, src)
    shaped = SMo.convert(proj, REL, 2, src, eq={"hp": 400})
    assert plain != shaped                                 # one file at two EQs: two conversions
    assert SMo.convert(proj, REL, 3, src, eq={"hp": 400}) == shaped   # the same EQ: one
    x, rate = _read(plain)
    assert abs(_tone_power(x, rate, 2000) - _tone_power(x, rate, 60)) < 3
    x, rate = _read(shaped)
    assert _tone_power(x, rate, 2000) - _tone_power(x, rate, 60) > 20


def test_the_build_converts_each_mode_file_with_its_own_eq(tmp_path, monkeypatch):
    """Stern Spike 2: the music modes' build hands each file its own EQ; one file at two EQs
    is two records."""
    from pinball_decryptor.plugins.stern import engine as E
    from pinball_decryptor.plugins.stern.spike2.emulator import BLOCK
    from tests.test_pad494_sound_modes import BOC, _p, _wav
    base = _wav(tmp_path / "conv_a.wav", 2.0)
    seen = []

    def convert(project, rel, mode, src, log=None, eq=None):
        seen.append((mode, dict(eq or {})))
        if not eq:
            return base
        out = str(tmp_path / ("conv_a_hp%d.wav" % eq["hp"]))
        shutil.copyfile(base, out)
        return out
    monkeypatch.setattr(SMo, "convert", convert)
    params = [_p(2095, 44100 + BLOCK), _p(10, 3 * 44100 + BLOCK), _p(11, 3 * 44100 + BLOCK),
              _p(12, 3 * 44100 + BLOCK)]
    m = SMo.clean({"slots": {BOC: {"2": "a.wav", "3": "a.wav", "4": "a.wav"}},
                   "eqs": {BOC: {"2": {"hp": 200}, "4": {"hp": 200}}}})
    edits, grows, used = E._sound_modes_grow(str(tmp_path), params, {}, {}, m,
                                             lambda t, lvl="info": None)
    assert sorted(seen) == [(2, {"hp": 200}), (3, {}), (4, {"hp": 200})]
    host = {u["mode"]: u["host"] for u in used}
    assert host[2] == host[4] != host[3]                   # same file + same EQ share a record
    assert len(edits) == 2


def test_spike3_music_modes_pass_the_eq(tmp_path, monkeypatch):
    import inspect
    from pinball_decryptor.plugins.stern import spike3_music
    assert "eq=modes.eq(rel, m)" in inspect.getsource(spike3_music)


# ---------------------------------------------------------------- the Audio tab

def _offer(monkeypatch):
    monkeypatch.setattr(SMo, "offer", lambda project, rels, probe=True: ("", {r: "" for r in rels}))
    monkeypatch.setattr(SMo, "offer_turns", lambda project, rels, probe=True: (
        "", {r: "" for r in rels}))


@needs_ffmpeg
def test_the_eq_window_works_on_the_mode_file_in_the_pane(tmp_path, monkeypatch):
    from tests.test_webui_audio import _open, _project, _sidecar, _wait
    from tests.webui_harness import web_app
    _offer(monkeypatch)
    proj = _project(tmp_path)
    files = {}
    for n in ("Own.wav", "Orchestral.wav", "Turn A.wav", "Turn B.wav", "Mode turn.wav"):
        files[n] = str(tmp_path / "mine" / n)
        _write(files[n], _two_tones(0.5))
    with web_app(tmp_path, mfr="stern", era="spike2") as w:
        _open(w, proj)
        w.answers.append(files["Own.wav"])
        w.call("audio.choose", REL)
        w.answers.append(files["Orchestral.wav"])
        assert w.call("audio.menu_action", "mode_pick:2", REL) is True
        w.answers.append([files["Turn A.wav"], files["Turn B.wav"]])
        assert w.call("audio.menu_action", "turn_add", REL) is True
        w.answers.append([files["Mode turn.wav"]])
        assert w.call("audio.menu_action", "mturn_add:2", REL) is True
        w.call("audio.select", [REL])

        # mode 2's file in the pane: the EQ button and window are that file's
        assert w.call("audio.menu_action", "mode_play:2", REL) is True
        assert _wait(w, lambda: w.state("audio")["eq_enabled"] is True)
        data = w.call("audio.eq_open", REL)
        assert data["name"] == "Mode 2 (Custom A): Orchestral.wav (idx0001 - Jackpot.wav)"
        assert data["eq"] == audio_eq.DEFAULTS
        got = w.call("audio.eq_set", REL, dict(data["eq"], hp=150))
        assert got["desc"] == "high-pass 150 Hz"
        sm = _sidecar(proj)["sound_modes"]
        assert sm["eqs"] == {REL: {"2": {"hp": 150}}}
        assert not _sidecar(proj).get("audio_eq")          # the sound's own replacement: none
        # the pane plays the EQ'd copy of the mode file, still that file's
        assert _wait(w, lambda: w.state("audio")["panes"]["rep"].get("eq") == "high-pass 150 Hz",
                     timeout=20)
        pane = w.state("audio")["panes"]["rep"]
        assert os.path.basename(pane["path"]).startswith("eq-")
        assert "Orchestral.wav" in pane["name"]
        assert w.state("audio")["level_label"] == "Mode 2's loudness:"
        r = next(r for r in w.state("audio")["rows"] if r["k"] == REL)
        assert "Orchestral.wav with EQ" in r["md_tip"]

        # Match the stock sound on the mode file keeps it under the mode file
        assert w.call("audio.eq_match", REL) is True
        assert _wait(w, lambda: w.state("audio")["eq_busy"] is False, timeout=60)
        assert _sidecar(proj)["sound_modes"]["eqs"][REL]["2"] != {"hp": 150}
        assert not _sidecar(proj).get("audio_eq")

        # files in turn and the mode's own file in turn: each its own
        assert w.call("audio.menu_action", "turn_play:3", REL) is True
        w.call("audio.eq_set", REL, {"lp": 5000})
        assert w.call("audio.menu_action", "mturn_play:2:2", REL) is True
        w.call("audio.eq_set", REL, {"comp": 2})
        eqs = _sidecar(proj)["sound_modes"]["eqs"][REL]
        assert eqs["t3"] == {"lp": 5000} and eqs["m2t2"] == {"comp": 2}
        assert SMo.load(proj).eq(REL, SMo.turn_mode(3)) == {"lp": 5000}

        # file 2 in turn goes: file 3 moves up, its EQ with it
        assert w.call("audio.menu_action", "turn_off:2", REL) is True
        eqs = _sidecar(proj)["sound_modes"]["eqs"][REL]
        assert "t3" not in eqs and eqs["t2"] == {"lp": 5000}

        # back on the sound's own replacement: the window is its own again
        other = next(r["k"] for r in w.state("audio")["rows"] if r["k"] != REL)
        w.call("audio.select", [other])
        assert _wait(w, lambda: w.state("audio")["level_label"] != "Sound 3 in turn's loudness:")
        w.call("audio.select", [REL])
        assert _wait(w, lambda: (w.call("audio.eq_open", REL) or {}).get("name")
                     == "idx0001 - Jackpot.wav")
        data = w.call("audio.eq_open", REL)
        assert data["name"] == "idx0001 - Jackpot.wav" and data["eq"] == audio_eq.DEFAULTS
        # Apply to all shown: the own replacement and every mode file / file in turn
        assert data["shown"] == 4
        w.answers.append("yes")
        assert w.call("audio.eq_apply_all", {"hp": 80}) is True
        assert _sidecar(proj)["audio_eq"] == {REL: {"hp": 80}}
        assert _sidecar(proj)["sound_modes"]["eqs"] == {
            REL: {"2": {"hp": 80}, "t2": {"hp": 80}, "m2t2": {"hp": 80}}}

        # the mode goes: its EQ and its own files in turn's go with it
        assert w.call("audio.menu_action", "mode_off:2", REL) is True
        assert _sidecar(proj)["sound_modes"]["eqs"] == {REL: {"t2": {"hp": 80}}}


def test_a_mod_transfer_carries_each_files_eq_to_the_sound_it_pairs_with():
    from pinball_decryptor.core import mod_transfer as MT
    tgt_rel = "audio/idx0009 - Jackpot.wav"
    sm = {"matched": [{"src_rel": REL, "tgt_rel": tgt_rel,
                       "repl": {"2": "a.wav", "t2": "b.wav"}}],
          "names": [], "levels": {}, "random": [],
          "eqs": {REL: {"2": {"hp": 200}, "t2": {"lp": 5000}}}}
    tgt = {}
    MT._apply_sound_modes(tgt, {MT._SOUND_MODES_KEY: sm}, {MT._SOUND_MODES_KEY: {}}, {}, False)
    assert tgt["sound_modes"]["eqs"] == {tgt_rel: {"2": {"hp": 200}, "t2": {"lp": 5000}}}
    m = SMo.clean(tgt["sound_modes"])
    assert m.eq(tgt_rel, 2) == {"hp": 200} and m.eq(tgt_rel, SMo.turn_mode(2)) == {"lp": 5000}
