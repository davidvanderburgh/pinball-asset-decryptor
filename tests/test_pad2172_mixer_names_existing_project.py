"""PAD-2172: Audio > More > Name songs from the DJ Mixer, for a project extracted before the
DJ Mixer names existed (PAD-2118), without extracting it again.

The game program is read off the project's card (faked here with the synthetic program of
test_pad2118); the project's own sound_requests.tsv says which sound each song is. A song
with no real name (none, Auto-name's "music" tag, words it guessed) takes its song name; a
Sound Test name, a music ID title or a name the user typed stays.
"""
import csv
import os

import pytest

from pinball_decryptor.core import checksums
from pinball_decryptor.core import name_memory as NM
from pinball_decryptor.plugins.stern import clip_sounds as CS
from pinball_decryptor.plugins.stern import dj_mixer as DJ
from pinball_decryptor.webui import compat
from tests.test_gui_audio_rename import _load, _rows, _wait, _wav
from tests.test_pad2118_dj_mixer_names import SONGS, _program
from tests.webui_harness import web_app

# request -> idx of the sound it plays (SONGS asks 127, 129, 132, 156)
IDX = {127: 10, 129: 11, 132: 12, 156: 13, 3: 14}
FILES = {10: "idx0010 - music.wav",                          # auto-name tag: renamed
         11: "idx0011.wav",                                  # no name: renamed
         12: "idx0012 - SE GZ MX SHOOTER GROOVE.wav",        # Sound Test name: kept
         13: "idx0013 - Thank you for watching!.wav",        # a guess at words: renamed
         14: "idx0014 - Jackpot.wav"}                        # not a song: untouched


def _project(tmp_path):
    assets = str(tmp_path / "proj")
    for k, (idx, name) in enumerate(sorted(FILES.items())):
        _wav(os.path.join(assets, "audio", name), amp=1000 + 100 * k)
    checksums.generate_checksums(assets)
    lists = [[i] for i in range(160)]
    names = {3: "SE JACKPOT"}
    CS.write_requests(os.path.join(assets, CS.REQUESTS_TSV), lists,
                      {r: [i] for r, i in IDX.items()}, names, also={})
    with open(os.path.join(assets, "sound_test_names.csv"), "w", encoding="utf-8",
              newline="") as f:
        w = csv.writer(f)
        w.writerow(["sound_number", "name"])
        w.writerow([7, "SE GZ MX SHOOTER GROOVE"])
    with open(os.path.join(assets, "callouts.csv"), "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["folder", "file", "seconds", "classification", "text"])
        w.writerow(["audio", FILES[10], "93.1", "music", ""])
        w.writerow(["audio", "idx0013.wav", "60.0", "speech", "Thank you for watching!"])
        w.writerow(["audio", FILES[14], "0.4", "speech", "Jackpot"])
    return assets


def test_songs_map_through_the_projects_requests_and_fill_its_names(tmp_path):
    assets = _project(tmp_path)
    raw, _ids = _program(SONGS)
    names, songs = DJ.project_songs(assets, raw)
    assert names == {r: n for r, n, _f in SONGS}
    assert songs == [(127, 10, "GODZILLA"), (129, 11, "MAIN PLAY THEME"),
                     (132, 12, "SHOOTER GROOVE"), (156, 13, "MECHAGODZILLA BATTLE")]
    assert DJ.fill_request_names(assets, names) == 4
    got = CS.read_requests(assets)
    assert got[127]["name"] == "GODZILLA" and got[3]["name"] == "SE JACKPOT"
    assert got[127]["also"] == []                  # the other columns are kept
    assert DJ.fill_request_names(assets, names) == 0          # already named
    guesses = DJ.placeholder_labels(assets)
    assert guesses["audio/idx0013"] == "thank you for watching!"
    ph = lambda rel: DJ.is_placeholder(rel, rel.partition(" - ")[2][:-4], guesses)  # noqa: E731
    assert [ph("audio/" + FILES[i]) for i in (10, 11, 12, 13)] == [True, True, False, True]
    assert not ph("audio/idx0013 - Godzilla theme.wav")                  # typed by the user
    assert not ph("audio/idx0010 - music - AC_DC - War Machine.wav")     # a music ID title


def test_a_project_without_a_request_map_has_no_songs(tmp_path):
    raw, _ids = _program(SONGS)
    assert DJ.project_songs(str(tmp_path), raw) is None


def test_a_card_of_another_build_is_refused(tmp_path, monkeypatch):
    from pinball_decryptor.plugins.stern import mode_project, title_reader
    card = tmp_path / "card.raw"
    card.write_bytes(b"x")
    monkeypatch.setattr(mode_project, "project_card", lambda p: mode_project.ProjectCard(
        str(tmp_path / "gone.raw"), "godzilla_le", "1.16.0", ""))
    monkeypatch.setattr(title_reader, "game_program",
                        lambda c: ("godzilla_le", "1.15.0", b"\x7fELF"))
    assert DJ.project_program(str(tmp_path)) is None           # its card is not here
    with pytest.raises(DJ.CardMismatch):
        DJ.project_program(str(tmp_path), str(card))
    monkeypatch.setattr(title_reader, "game_program",
                        lambda c: ("godzilla_le", "1.16.0", b"\x7fELF"))
    assert DJ.project_program(str(tmp_path), str(card)) == (b"\x7fELF", str(card))


@pytest.fixture
def boxes(monkeypatch, tmp_path):
    monkeypatch.setattr(NM, "AUDIO_NAMES_FILE", str(tmp_path / "audio_names.json"))
    said = []
    monkeypatch.setattr(compat.messagebox, "showinfo", lambda t, m: said.append(m))
    monkeypatch.setattr(compat.messagebox, "showerror", lambda t, m: said.append(m))
    monkeypatch.setattr(compat.messagebox, "askyesno", lambda t, m: said.append(m) or True)
    return said


def test_the_audio_tab_names_the_songs_and_files_them_under_music(tmp_path, boxes, monkeypatch):
    assets = _project(tmp_path)
    raw, _ids = _program(SONGS)
    monkeypatch.setattr(DJ, "project_program", lambda p, card=None: (raw, "card.raw"))
    with web_app(tmp_path, mfr="stern") as w:
        _load(w, assets)
        assert w.state("audio")["mixer"] is True
        assert w.call("audio.name_mixer_songs") is True
        assert _wait(w, lambda: boxes and boxes[-1].startswith("Named"), timeout=20), boxes
        assert "Name 3 song(s)" in boxes[0]
        assert "Named 3 song(s)." in boxes[-1]
        assert "1 already had a real name" in boxes[-1]
        assert "All 4 of the game's DJ Mixer songs" in boxes[-1]
        want = ["audio/idx0010 - GODZILLA.wav", "audio/idx0011 - MAIN PLAY THEME.wav",
                "audio/idx0012 - SE GZ MX SHOOTER GROOVE.wav",
                "audio/idx0013 - MECHAGODZILLA BATTLE.wav", "audio/idx0014 - Jackpot.wav"]
        assert _wait(w, lambda: sorted(_rows(w)) == want and not w.state("audio")["scanning"],
                     timeout=20), _rows(w)
        svc = w.window.service("audio")
        assert all(svc._cats.get(r) == "music" for r in want[:4]), svc._cats
        assert svc._cats.get(want[4]) != "music"
    assert DJ.song_sounds(assets) == {10, 11, 12, 13}
    assert CS.read_requests(assets)[129]["name"] == "MAIN PLAY THEME"
    assert checksums.changed_rels(assets, want) == set()       # renamed, not changed


def _old_project(tmp_path):
    """The reporter's case: a project extracted before Extract wrote sound_requests.tsv."""
    assets = _project(tmp_path)
    os.remove(os.path.join(assets, CS.REQUESTS_TSV))
    return assets


def _fake_card_map(calls, mapped=True):
    """engine.write_card_requests as it writes a Spike 2 card's map: the map and the songs
    file into the folder it is given."""
    def write(card, out_dir, log=None):
        calls.append((card, out_dir))
        if log:
            log("Extracting firmware (1.0 MB)...", "info")
        if not mapped:
            return 0
        CS.write_requests(os.path.join(out_dir, CS.REQUESTS_TSV), [[i] for i in range(160)],
                          {r: [i] for r, i in IDX.items()}, {3: "SE JACKPOT"}, also={})
        with open(os.path.join(out_dir, DJ.SONGS_TSV), "w", encoding="utf-8") as f:
            f.write("127\t10\tGODZILLA\n")
        return len(IDX)
    return write


def test_an_old_project_needs_the_map_and_gets_it_from_the_card(tmp_path, monkeypatch):
    from pinball_decryptor.plugins.stern import engine
    assets = _old_project(tmp_path)
    assert DJ.needs_request_map(assets)
    calls = []
    monkeypatch.setattr(engine, "write_card_requests", _fake_card_map(calls))
    assert DJ.build_request_map(assets, str(tmp_path / "card.raw")) == len(IDX)
    assert calls and calls[0][1] != assets            # built aside, then the map copied in
    assert not os.path.isdir(calls[0][1])             # the scratch folder is gone
    assert not DJ.needs_request_map(assets)
    assert CS.read_requests(assets)[127]["idx"] == [10]
    # the songs file waits for the renames to be agreed to
    assert not os.path.exists(os.path.join(assets, DJ.SONGS_TSV))


def test_a_card_whose_map_cannot_be_read_leaves_the_project_alone(tmp_path, monkeypatch):
    from pinball_decryptor.plugins.stern import engine
    assets = _old_project(tmp_path)
    monkeypatch.setattr(engine, "write_card_requests", _fake_card_map([], mapped=False))
    assert DJ.build_request_map(assets, str(tmp_path / "card.raw")) == 0
    assert not os.path.exists(os.path.join(assets, CS.REQUESTS_TSV))


def test_the_audio_tab_names_the_songs_of_a_project_with_no_map(tmp_path, boxes, monkeypatch):
    """PAD-2172 reopened: the reporter's project predates the map, and the item was hidden."""
    from pinball_decryptor.plugins.stern import engine
    assets = _old_project(tmp_path)
    raw, _ids = _program(SONGS)
    monkeypatch.setattr(DJ, "project_program", lambda p, card=None: (raw, "card.raw"))
    calls = []
    monkeypatch.setattr(engine, "write_card_requests", _fake_card_map(calls))
    with web_app(tmp_path, mfr="stern") as w:
        _load(w, assets)
        assert w.state("audio")["mixer"] is True            # shown, though there is no map
        assert w.state("audio")["req_note"] == CS.WHY_EXTRACT_AGAIN
        assert w.call("audio.name_mixer_songs") is True
        assert _wait(w, lambda: boxes and boxes[-1].startswith("Named"), timeout=30), boxes
        assert calls and calls[0][0] == "card.raw"
        assert "Named 3 song(s)." in boxes[-1]
        want = ["audio/idx0010 - GODZILLA.wav", "audio/idx0011 - MAIN PLAY THEME.wav",
                "audio/idx0012 - SE GZ MX SHOOTER GROOVE.wav",
                "audio/idx0013 - MECHAGODZILLA BATTLE.wav", "audio/idx0014 - Jackpot.wav"]
        assert _wait(w, lambda: sorted(_rows(w)) == want and not w.state("audio")["scanning"],
                     timeout=20), _rows(w)
        assert w.state("audio")["req_note"] == ""          # the Requests column is back
        svc = w.window.service("audio")
        assert all(svc._cats.get(r) == "music" for r in want[:4]), svc._cats
    assert DJ.song_sounds(assets) == {10, 11, 12, 13}


def test_an_old_project_whose_card_has_no_map_says_so(tmp_path, boxes, monkeypatch):
    from pinball_decryptor.plugins.stern import engine
    assets = _old_project(tmp_path)
    raw, _ids = _program(SONGS)
    monkeypatch.setattr(DJ, "project_program", lambda p, card=None: (raw, "card.raw"))
    monkeypatch.setattr(engine, "write_card_requests", _fake_card_map([], mapped=False))
    with web_app(tmp_path, mfr="stern") as w:
        _load(w, assets)
        assert w.call("audio.name_mixer_songs") is True
        assert _wait(w, lambda: boxes and "couldn't be matched" in boxes[-1], timeout=30), boxes
        assert "Extract the card again" in boxes[-1]
    assert sorted(os.listdir(os.path.join(assets, "audio"))) == sorted(FILES.values())


def test_a_project_with_no_decoded_sounds_has_no_item(tmp_path, boxes):
    assets = str(tmp_path / "proj")
    _wav(os.path.join(assets, "video", "clip.wav"))
    with web_app(tmp_path, mfr="stern") as w:
        _load(w, assets)
        assert w.state("audio")["mixer"] is False
