"""PAD-2515: a Spike 1 build says before it starts that the card is another game's, or that the longer sounds don't fit.

The card is synthetic.py's made-up one: a real ext2 partition, with as much room as each test gives it."""

import json
import os
import wave

import pytest

pytest.importorskip("numpy")
from pinball_decryptor.core import checksums, ext4_grow, lineage
from pinball_decryptor.core.pipeline_base import PipelineError
from pinball_decryptor.core.registry import get_manufacturer, load_plugins
from pinball_decryptor.plugins.stern import spike1, spike1_room as room, spike1_video_modes
from pinball_decryptor.plugins.stern.formats import spike1_linux_partitions
from tests import synthetic

FREE = 1000             # KB, the made-up partition
LONG = 44100 * 20       # frames: 1.7 MB in mono, more than it has


@pytest.fixture
def stern(monkeypatch):
    load_plugins()
    mfr = get_manufacturer("stern")
    era = mfr.current_era
    mfr.set_era("spike1")
    monkeypatch.setattr(ext4_grow, "available", lambda: (True, ""))
    monkeypatch.delenv("PAD_STERN_AUDIO_GROW", raising=False)
    yield mfr
    mfr.set_era(era)


def _wav(path, frames, rate=44100, ch=1):
    with wave.open(str(path), "wb") as w:
        w.setnchannels(ch)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(b"\1\0" * (frames * ch))
    return str(path)


def _card(tmp_path, folder="WWE_LE", name="card.iso"):
    card = str(tmp_path / name)
    synthetic.make_spike1_card(card, game_dir=folder, fs_blocks=FREE)
    return card


@pytest.fixture
def project(tmp_path):
    """``(card, project)`` as an extract leaves them."""
    card = _card(tmp_path)
    out = str(tmp_path / "project")
    os.makedirs(out)
    spike1.extract_all(card, spike1_linux_partitions(card), out)
    checksums.generate_checksums(out)
    _made_from(out, "wwe_le-1_35.sidx")
    return card, out


def _made_from(out, sidx):
    lineage.write_lineage(out, lineage._new({"sidx": sidx}))


def _stage(out, **data):
    with open(os.path.join(out, ".staged_changes.json"), "w", encoding="utf-8") as f:
        json.dump(data, f)


def _replace(out, name, frames):
    """A replacement put in the project by hand, after the extract."""
    path = _wav(os.path.join(out, "audio", name), frames)
    later = os.path.getmtime(os.path.join(out, checksums.CHECKSUMS_FILE)) + 5
    os.utime(path, (later, later))


def _assign(out, tmp_path, name="idx0000.wav", frames=LONG, **more):
    src = _wav(tmp_path / "my song.wav", frames)
    _stage(out, audio={"audio/" + name: src}, **more)


# ---- room -----------------------------------------------------------------------------------------------------------

def test_a_project_with_nothing_changed_goes_on(stern, project):
    assert stern.write_preflight(*project) is None


def test_an_assigned_song_that_is_too_long_is_refused_in_plain_words(stern, project, tmp_path):
    card, out = project
    _assign(out, tmp_path)
    why = stern.write_preflight(card, out)
    assert why.startswith("This build does not fit the card. It adds 1.8 MB (longer sounds)")
    assert "too big" in why and "Cut to the original's length" in why
    assert "idx0000.wav" in why


def test_a_song_that_fits_goes_on(stern, project, tmp_path):
    card, out = project
    _assign(out, tmp_path, frames=44100)
    assert stern.write_preflight(card, out) is None


def test_a_song_put_in_the_project_by_hand_counts(stern, project):
    card, out = project
    _replace(out, "idx0000.wav", LONG)
    assert "does not fit" in stern.write_preflight(card, out)


def test_the_assigned_file_counts_and_not_the_one_it_replaces(stern, project, tmp_path):
    card, out = project
    _replace(out, "idx0000.wav", LONG)
    _assign(out, tmp_path, frames=100)
    assert stern.write_preflight(card, out) is None


@pytest.mark.parametrize("cut", [{"audio_cut": True}, {"audio_cut_rels": ["audio/idx0000.wav"]}])
def test_a_song_that_is_cut_adds_nothing(stern, project, tmp_path, cut):
    card, out = project
    _assign(out, tmp_path, **cut)
    assert stern.write_preflight(card, out) is None


def test_growing_turned_off_adds_nothing(stern, project, tmp_path, monkeypatch):
    card, out = project
    _assign(out, tmp_path)
    monkeypatch.setenv("PAD_STERN_AUDIO_GROW", "0")
    assert stern.write_preflight(card, out) is None


def test_a_layered_sound_keeps_its_length_so_it_adds_nothing(stern, project, tmp_path):
    card, out = project
    layered = sorted(n for n in os.listdir(os.path.join(out, "audio")) if "-t" in n)[0]
    _assign(out, tmp_path, name=layered)
    assert stern.write_preflight(card, out) is None


def test_a_compressed_song_counts_at_its_measured_length(stern, project, tmp_path, monkeypatch):
    from pinball_decryptor.core import audio
    card, out = project
    src = tmp_path / "song.mp3"
    src.write_bytes(b"ID3")
    _stage(out, audio={"audio/idx0000.wav": str(src)})
    monkeypatch.setattr(audio, "probe_duration", lambda p: 60.0)
    assert "does not fit" in stern.write_preflight(card, out)
    monkeypatch.setattr(audio, "probe_duration", lambda p: None)
    assert stern.write_preflight(card, out) is None         # can't be measured: the build checks it converted


def test_a_computer_that_cannot_grow_the_card_cuts_the_song_instead(stern, project, tmp_path, monkeypatch):
    card, out = project
    monkeypatch.setattr(ext4_grow, "available", lambda: (False, "no WSL"))
    _assign(out, tmp_path)
    assert stern.write_preflight(card, out) is None
    _replace(out, "idx0000.wav", LONG)

    def no(*a, **k):
        raise ext4_grow.Ext4GrowUnavailable("no WSL")
    monkeypatch.setattr(ext4_grow, "grow_files", no)
    lines = []
    res = spike1.write_image(card, out, str(tmp_path / "out.iso"), log=lambda m, *a: lines.append(m))
    assert res["audio"] == 1
    assert any("cut to the original's" in ln for ln in lines)


def test_the_build_itself_refuses_and_leaves_an_older_build_alone(stern, project, tmp_path):
    card, out = project
    _replace(out, "idx0000.wav", LONG)
    old = tmp_path / "out.iso"
    old.write_bytes(b"last week's build")
    with pytest.raises(spike1.Spike1Error, match="does not fit the card"):
        spike1.write_image(card, out, str(old))
    assert old.read_bytes() == b"last week's build"


def test_modes_keep_some_room(stern, project, monkeypatch):
    card, out = project
    assert "your modes" in room.check(card, out, modes=True)
    assert room.check(card, out) == ""
    monkeypatch.setattr(spike1_video_modes, "plan", lambda *a: {"slug": "x"})
    why = stern.write_preflight(card, out)
    assert "your modes" in why and "sounds" not in why


def test_modes_that_do_not_go_on_leave_no_half_build(stern, project, tmp_path, monkeypatch):
    from pinball_decryptor.plugins.stern import pipeline
    card, out = project
    built = str(tmp_path / "out.iso")
    monkeypatch.setattr("pinball_decryptor.plugins.stern.formats.detect_spike1_game", lambda p: "wwe_wrestlemania")
    monkeypatch.setattr(spike1_video_modes, "plan",
                        lambda *a: {"slug": "x", "title": "WWE", "modes": "", "folder": ""})
    monkeypatch.setattr(room, "MODES_ROOM", 0)

    def full(*a, **k):
        raise ext4_grow.Ext4GrowError("no room")
    monkeypatch.setattr(spike1_video_modes, "write_project_mode", full)
    p = pipeline.Spike1WritePipeline(card, out, built, lambda *a: None, lambda *a: None, lambda *a: None,
                                     lambda *a: None)
    with pytest.raises(PipelineError, match="could not be put on the card"):
        p._run()
    assert not os.path.exists(built)


# ---- the right card -------------------------------------------------------------------------------------------------

def test_another_games_card_is_refused_by_name(stern, project, tmp_path):
    _card_, out = project
    other = _card(tmp_path, "GOT_LE", "other.iso")
    why = stern.write_preflight(other, out)
    assert "WrestleMania" in why and "Game of Thrones" in why and "(Spike 1)" not in why
    with pytest.raises(spike1.Spike1Error, match="Game of Thrones"):
        _replace(out, "idx0000.wav", 100)
        spike1.write_image(other, out, str(tmp_path / "out.iso"))


@pytest.mark.parametrize("folder", ["WWE_PRO", "WWE_LE"])
def test_another_edition_of_the_game_is_not_refused_here(stern, project, tmp_path, folder):
    assert stern.write_preflight(_card(tmp_path, folder, "e.iso"), project[1]) is None


@pytest.mark.parametrize("a, b, same", [
    ("wwe_le-1_35.sidx", "WWE_PRO", True), ("WN-1_0.sidx", "WN", True), ("primus-1_0.sidx", "primus", True),
    ("primus-1_0.sidx", "can_crusher", False), ("got_le-1_37.sidx", "KISS_LE", False)])
def test_game_names(tmp_path, a, b, same):
    _made_from(str(tmp_path), a)
    assert (room.other_game(str(tmp_path), b) == "") is same


def test_a_project_whose_game_is_not_known_is_not_refused(tmp_path):
    assert room.other_game(str(tmp_path), "WWE_LE") == ""


def test_a_file_that_is_no_spike1_card_is_refused(stern, project, tmp_path):
    bad = tmp_path / "holiday.iso"
    bad.write_bytes(b"\0" * 100000)
    assert "no Spike 1 game" in stern.write_preflight(str(bad), project[1])


def test_a_card_that_cannot_be_read_is_left_to_the_build(stern, project, tmp_path):
    assert stern.write_preflight(str(tmp_path / "gone.iso"), project[1]) is None


def test_the_app_does_not_ask_about_a_card_the_build_refuses(stern, project, tmp_path):
    card, out = project
    assert stern.refuses_other_game(_card(tmp_path, "GOT_LE", "other.iso"), out)
    assert not stern.refuses_other_game(card, out)
    assert not stern.refuses_other_game(str(tmp_path / "gone.iso"), out)
    stern.set_era("spike2")
    assert not stern.refuses_other_game(_card(tmp_path, "GOT_LE", "other.iso"), out)


def test_the_app_goes_straight_to_the_refusal(stern, project, tmp_path):
    from types import SimpleNamespace as NS

    from pinball_decryptor.app import App
    other = _card(tmp_path, "GOT_LE", "other.iso")
    assert App._refuses_other_game(NS(_current_mfr=stern), other, project[1])
    assert not App._refuses_other_game(NS(_current_mfr=None), other, project[1])
