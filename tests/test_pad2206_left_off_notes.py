"""PAD-2206 (sushko): music-mode files built with MUSIC MODE unticked never reached the card, and only
the build log said so.  The Write tab's "Before you build" card and the Emulate tab now say it up
front, in plain words (sound_modes.left_off_notes)."""
import json

import pytest

from pinball_decryptor.core import staged_changes
from pinball_decryptor.plugins.stern import sound_modes, split_battle

SONG = "audio/idx0000 - music.wav"


def _project(tmp_path, ticked=(), profiles=0):
    proj = tmp_path / "proj"
    (proj / "audio").mkdir(parents=True)
    (proj / ".checksums.md5").write_text("", encoding="utf-8")
    data = {sound_modes.STAGED_KEY: {
        "names": ["Standard", "Rock"],
        "slots": {SONG: {"2": "C:/songs/a.wav"}, "audio/idx0001.wav": {"2": "C:/songs/b.wav"}},
        "mode_turns": {SONG: {"2": ["C:/songs/c.wav", "C:/songs/d.wav"]}}}}
    if ticked:
        data["service_menu"] = {"on": list(ticked)}
    if profiles:
        data["audio_profiles"] = {"names": ["P%d" % i for i in range(1, profiles + 1)]}
    staged_changes.save(str(proj), data)
    return proj


def test_music_mode_unticked_says_the_files_stay_off(tmp_path):
    proj = _project(tmp_path)
    notes = sound_modes.left_off_notes(str(proj))
    assert len(notes) == 1
    text = notes[0]
    assert text.startswith("Your 4 sound file(s) for music modes 2 and up won't go on the card, because "
                           "Music Mode is not ticked on the Service menu tab.")
    assert "That includes the 2 you set to play in turn." in text
    assert "Music Mode row in the operator menu" in text


def test_music_mode_ticked_says_nothing(tmp_path):
    proj = _project(tmp_path, ticked=("music_mode",))
    assert sound_modes.left_off_notes(str(proj)) == []


def test_no_modes_says_nothing(tmp_path):
    proj = tmp_path / "empty"
    proj.mkdir()
    assert sound_modes.left_off_notes(str(proj)) == []
    assert sound_modes.left_off_notes("") == []


def test_audio_profiles_unticked(tmp_path):
    proj = _project(tmp_path, ticked=("music_mode",), profiles=3)
    notes = sound_modes.left_off_notes(str(proj))
    assert notes == ["Only audio profile 1 of your 3 goes on the card, because Audio Profile is not ticked on "
                     "the Service menu tab. Tick Audio Profile there to add the others, with an Audio Profile "
                     "row in the operator menu to pick one."]


def test_does_not_reset_the_build_layout(tmp_path):
    """The tabs call it any time: it must not touch sound_modes.load's per-build state."""
    proj = _project(tmp_path)
    sound_modes.PROFILE_LAYOUT = marker = object()
    try:
        sound_modes.left_off_notes(str(proj))
        assert sound_modes.PROFILE_LAYOUT is marker
    finally:
        sound_modes.PROFILE_LAYOUT = None


def test_stern_hook_and_default(tmp_path):
    from pinball_decryptor.core import registry
    from pinball_decryptor.plugins.stern.manufacturer import SternManufacturer
    proj = _project(tmp_path)
    assert SternManufacturer().build_warnings(str(proj)) == sound_modes.left_off_notes(str(proj))
    assert registry.Manufacturer.build_warnings(None, str(proj)) == []


def test_write_tab_before_you_build(tmp_path):
    from tests.webui_harness import web_app
    proj = _project(tmp_path)
    with web_app(tmp_path, mfr="stern") as w:
        w.call("ui.set", "extract", "output", str(proj))
        svc = w.window.service("write")
        w.run(svc._refresh_prebuild_notes)
        notes = w.state("write")["prebuild"]
        assert {"kind": "warn", "text": sound_modes.left_off_notes(str(proj))[0]} in notes


def test_emulate_tab_note_with_edits_on_top(tmp_path):
    from tests.webui_harness import web_app
    proj = _project(tmp_path)
    with web_app(tmp_path, mfr="stern") as w:
        emu = w.window.service("emulate")
        if emu is None:
            pytest.skip("no Emulate tab here")
        w.run(lambda: emu.emulate_overrides_var.set(False))
        assert emu._left_off_notes(str(proj)) == []
        w.run(lambda: emu.emulate_overrides_var.set(True))
        assert emu._left_off_notes(str(proj)) == sound_modes.left_off_notes(str(proj))


def test_battle_music_for_other_modes_unticked(tmp_path):
    """PAD-2078 round 26: the battle's own music for modes 2 and up stays off the same way, and the note says so."""
    proj = tmp_path / "battle"
    proj.mkdir()
    data = {split_battle.STAGED_KEY: {"on": True, "music": {"round1": "a.wav", "round1@5": "b.wav"}}}
    staged_changes.save(str(proj), data)
    notes = sound_modes.left_off_notes(str(proj))
    assert len(notes) == 1 and notes[0].startswith("The battle's music for music modes 2 and up won't go on the card")
    data[split_battle.STAGED_KEY]["on"] = False
    staged_changes.save(str(proj), data)
    assert sound_modes.left_off_notes(str(proj)) == []
