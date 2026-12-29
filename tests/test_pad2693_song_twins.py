"""PAD-2693: two files for one song, and the one with the replacement is the song.

silentcorp_co (Fallout LE 0.83): music_cat38_0000 and music_cat35_0000 replaced on the Audio tab, and the Expression
lights page played and timed the original: the project had a second file for each, listed first.
"""
import hashlib
import types
import wave

import pytest

from pinball_decryptor.plugins.stern import engine as E, sound_modes as SMo, spike3_write as W
from pinball_decryptor.webui.tabs import lights as LT

from tests.test_pad1068_songs_after_slow_scan import _Win

NAMED, BARE = "audio/music_cat38_0000 - Yellow Rose of Texas.wav", "audio/music_cat38_0000.wav"
SLOT = SMo.bank_slot_key(38, 0)


def _wav(path, secs, level=0):
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(1000)
        w.writeframes(bytes([level, 0]) * int(secs * 1000))
    return path


@pytest.fixture
def page(tmp_path, monkeypatch):
    """``page(rels, assign, changed, foreign)``: the Lights page on a project with those sounds."""
    class Now:
        def __init__(self, target=None, **_kw):
            self.start = target
    monkeypatch.setattr(LT.threading, "Thread", Now)

    def make(rels, assign=None, changed=(), foreign=()):
        win = _Win(str(tmp_path))
        a = win.audio
        a._scan_dir, a._scanning = str(tmp_path), False
        a._slots = [types.SimpleNamespace(rel_path=r, abs_path=str(_wav(tmp_path / r, 90)), duration=90.0,
                                          info=object()) for r in rels]
        a._assign, a._changed, a._foreign = dict(assign or {}), set(changed), set(foreign)
        tab = LT.LightsTab(win)
        monkeypatch.setattr(tab, "_maker", lambda: "")
        return tab, a
    return make


def _one(tab):
    tab._songs_now()
    songs = tab.get("songs")
    assert [s["id"] for s in songs] == [str(SLOT)]
    return tab._song_of(str(SLOT))


@pytest.mark.parametrize("rels", [(NAMED, BARE), (BARE, NAMED)])
@pytest.mark.parametrize("which", [NAMED, BARE])
def test_the_replaced_file_is_the_song(page, tmp_path, rels, which):
    new = str(_wav(tmp_path / "mine" / "Working for the Man.wav", 120))
    song = _one(page(rels, {which: new})[0])
    assert (song["path"], song["rel"], song["replaced"], song["seconds"]) == (new, which, True, 120.0)
    assert song["name"] == "music_cat38_0000 - Yellow Rose of Texas"


def test_a_replacement_whose_file_is_gone_does_not_count(page, tmp_path):
    new = str(_wav(tmp_path / "mine" / "x.wav", 120))
    song = _one(page((NAMED, BARE), {NAMED: str(tmp_path / "gone.wav"), BARE: new})[0])
    assert song["path"] == new


def test_a_file_changed_on_disk_is_the_song_once_the_audio_tab_has_compared(page, tmp_path):
    tab, audio = page((NAMED, BARE))
    assert _one(tab)["rel"] == NAMED                    # nothing changed: the first
    audio._changed = {BARE}
    tab.on_audio_compared(str(tmp_path))
    assert tab._song_of(str(SLOT))["rel"] == BARE
    audio._changed, audio._foreign = {BARE, NAMED}, {NAMED}     # a leftover is "changed" too
    tab.on_audio_compared(str(tmp_path))
    assert tab._song_of(str(SLOT))["rel"] == BARE


def test_no_second_read_of_the_songs_without_twins(page, tmp_path, monkeypatch):
    tab, _audio = page((BARE,))
    monkeypatch.setattr(tab, "_songs_now", lambda: pytest.fail("read again"))
    tab.on_audio_compared(str(tmp_path))


def test_a_menu_sound_never_stands_for_the_games_song(page, tmp_path):
    new = str(_wav(tmp_path / "mine" / "beep.wav", 120))
    tab, _audio = page(("audio/idx0012.wav", "audio_spike_menu/idx0012.wav"), {"audio_spike_menu/idx0012.wav": new})
    tab._songs_now()
    assert [s["rel"] for s in tab.get("songs")] == ["audio/idx0012.wav"]


# ---- Write takes the same one ------------------------------------------------------------------------------------
def _md5(p):
    return hashlib.md5(p.read_bytes()).hexdigest()


@pytest.mark.parametrize("stem,named,bare,key", [
    ("music_cat38", NAMED, BARE, 0), (None, "audio/idx0007 - music.wav", "audio/idx0007.wav", 7)])
@pytest.mark.parametrize("swap", [False, True])
def test_write_takes_the_projects_edit_over_a_leftover(tmp_path, stem, named, bare, key, swap):
    mine, left = (bare, named) if swap else (named, bare)
    base = {mine: _md5(_wav(tmp_path / mine, 2))}
    _wav(tmp_path / left, 2)                            # a plain copy, not in the baseline
    spike2 = (lambda b: E._changed_music_banks(str(tmp_path), b)) if stem else (
        lambda b: list(E._select_changed_idx_wavs(str(tmp_path), b).values()))
    assert W._changed_wavs(str(tmp_path), "audio", base, stem) == {}
    assert spike2(base) == []
    _wav(tmp_path / mine, 3, 5)
    E._HASHCACHES.pop(str(tmp_path), None)
    want = str(tmp_path / "audio" / mine.split("/")[1])
    assert W._changed_wavs(str(tmp_path), "audio", base, stem) == {key: want}
    assert spike2(base) == [want]
    _wav(tmp_path / left, 4, 9)                         # another extract's version of it: still the project's own
    E._HASHCACHES.pop(str(tmp_path), None)
    assert W._changed_wavs(str(tmp_path), "audio", base, stem) == {key: want}
    assert spike2(base) == [want]
