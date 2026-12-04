"""PAD-1893: bulk adjustments of one music mode.

"Apply +2 dB to every audio replacement in Music Mode 5" / "remove loudness boosts from every
audio replacement in Music Mode 2, but NOT the other music modes": the loudness box did that
since PAD-1740. The EQ window's "Apply to all shown" and "Match all shown" now offer the same
choice: every listed file, the sounds' own replacements, one music mode's files or every music
mode's, each mode's files in turn with it."""

import pytest

from pinball_decryptor.core import audio, audio_eq
from tests.test_pad1740_mode_loudness_bulk import JACK, LOOP, _setup
from tests.test_webui_audio import _open, _sidecar, _wait, _wav
from tests.webui_harness import web_app


def test_eq_bulk_buttons_work_on_one_music_mode(tmp_path, monkeypatch):
    proj = _setup(tmp_path, monkeypatch)
    own = str(tmp_path / "mine" / "own jack.wav")
    _wav(own)
    with web_app(tmp_path, mfr="stern", era="spike2") as w:
        _open(w, proj)
        w.answers.append(own)
        w.call("audio.choose", JACK)
        w.call("audio.select", [JACK])
        data = w.call("audio.eq_open", JACK)
        assert data["shown"] == 6 and data["own"] == 1
        assert data["modes"] == [{"m": 2, "label": "Mode 2 (Orchestral)", "files": 3},
                                 {"m": 3, "label": "Mode 3 (Retro)", "files": 2}]

        # one mode: its files and its file in turn, nothing else
        w.answers.append("yes")
        assert w.call("audio.eq_apply_all", {"hp": 80}, "mode:2") is True
        assert w.asked[-1]["message"].startswith(
            "Put this EQ on mode 2 (Orchestral)'s 3 file(s) for the listed sounds")
        assert _sidecar(proj)["sound_modes"]["eqs"] == {
            JACK: {"2": {"hp": 80}}, LOOP: {"2": {"hp": 80}, "m2t2": {"hp": 80}}}
        assert not _sidecar(proj).get("audio_eq")

        # every mode, then take it off mode 2 alone: mode 3 keeps it
        w.answers.append("yes")
        assert w.call("audio.eq_apply_all", {"lp": 6000}, "modes") is True
        w.answers.append("yes")
        assert w.call("audio.eq_apply_all", dict(audio_eq.DEFAULTS), "mode:2") is True
        assert w.asked[-1]["message"].startswith("Take the EQ off mode 2 (Orchestral)'s 3 file(s)")
        assert _sidecar(proj)["sound_modes"]["eqs"] == {
            JACK: {"3": {"lp": 6000}}, LOOP: {"3": {"lp": 6000}}}
        assert not _sidecar(proj).get("audio_eq")

        # the sounds' own replacements alone
        w.answers.append("yes")
        assert w.call("audio.eq_apply_all", {"comp": 2}, "own") is True
        assert _sidecar(proj)["audio_eq"] == {JACK: {"comp": 2}}
        assert _sidecar(proj)["sound_modes"]["eqs"] == {
            JACK: {"3": {"lp": 6000}}, LOOP: {"3": {"lp": 6000}}}

        # a mode no listed sound has, or a scope it does not know: nothing happens
        assert w.call("audio.eq_apply_all", {"hp": 90}, "mode:5") is False
        assert w.call("audio.eq_apply_all", {"hp": 90}, "mode:x") is False
        # the default is still every file listed
        w.answers.append("yes")
        assert w.call("audio.eq_apply_all", {"hp": 70}) is True
        assert w.asked[-1]["message"].startswith("Put this EQ on all 6 replacement file(s)")


@pytest.mark.skipif(not audio.find_ffmpeg(), reason="needs ffmpeg")
def test_match_all_shown_on_one_music_mode(tmp_path, monkeypatch):
    proj = _setup(tmp_path, monkeypatch)
    with web_app(tmp_path, mfr="stern", era="spike2") as w:
        _open(w, proj)
        w.call("audio.select", [JACK])
        w.answers.append("yes")
        assert w.call("audio.eq_match_all", "mode:3") is True
        assert "Match mode 3 (Retro)'s 2 file(s)" in w.asked[-1]["message"]
        assert _wait(w, lambda: w.state("audio")["eq_busy"] is False, timeout=60)
        eqs = _sidecar(proj).get("sound_modes", {}).get("eqs") or {}
        assert all(set(v) <= {"3"} for v in eqs.values()), eqs
