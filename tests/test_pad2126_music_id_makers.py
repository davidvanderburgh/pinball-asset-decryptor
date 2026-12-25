"""PAD-2126: Auto-name music on band games outside Stern.

The music ID pipeline was Stern-only: it looked at ``.wav`` files alone and
named a song by renaming its file.  JJP, Spooky, Pinball Brothers and Barrels
of Fun games ship much of their music as Ogg, and their Write finds each
sound by the game's own file name, so there a found song goes in the sound's
comment (callouts.csv, the Audio tab's Comment column) and the file keeps
its name.
"""

import csv
import os

import pytest

from pinball_decryptor.core import musicid as M
from pinball_decryptor.core.transcribe import CALLOUTS_CSV, CalloutsFile


def _hit(title, artist, score=0.95):
    return {"status": "ok", "results": [
        {"score": score, "recordings": [
            {"title": title, "artists": [{"name": artist}]}]}]}


_SONGS = {
    "ZAH.ogg": _hit("Living Dead Girl", "Rob Zombie"),
    "ZAG.wav": _hit("House of 1000 Corpses", "Rob Zombie"),
    "04 Billion Dollar Babies Loopable.wav": _hit("Billion Dollar Babies",
                                                  "Alice Cooper"),
    "ZAA.wav": _hit("Dragula", "Rob Zombie"),
}


@pytest.fixture
def online(monkeypatch):
    """Fingerprint + AcoustID faked per file name; every file 'is' 200 s."""
    seen = []

    def fp(path, *, backend):
        seen.append(os.path.basename(path))
        return (os.path.basename(path), 200)

    monkeypatch.setattr(M, "find_fingerprint_backend", lambda: ("ffmpeg", "ffmpeg"))
    monkeypatch.setattr(M, "fingerprint_file", fp)
    monkeypatch.setattr(M, "lookup", lambda f, d, k, **kw: _SONGS.get(f, {}))
    monkeypatch.setattr(M, "lookup_cut", lambda f, k, **kw: {})
    monkeypatch.setattr(M, "probe_duration", lambda p: 200.0)
    monkeypatch.setattr(M.MusicIdPipeline, "_wav_seconds", lambda self, p: 200.0)
    return seen


def _touch(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x")


def _run(assets, **kw):
    done = {}
    p = M.MusicIdPipeline(
        str(assets), lambda t, l="info": None, lambda i: None,
        lambda a, b, d: None, lambda ok, msg: done.update(ok=ok, msg=msg),
        client_key="KEY", **kw)
    p.run()
    assert done.get("ok") is True, done
    return done["msg"]


def _comments(assets):
    c = CalloutsFile(str(assets / CALLOUTS_CSV))
    return {(c.get(r, "folder") + "/" + c.get(r, "file")).lstrip("/"):
            c.get(r, "comment") for r in c.rows}


def test_ogg_songs_are_scanned(tmp_path, online):
    _touch(tmp_path / "SFX" / "_FZ" / "ZAH.ogg")
    _touch(tmp_path / "SFX" / "_FZ" / "ZAG.wav")
    _touch(tmp_path / "notes.txt")
    _run(tmp_path, rename_after=False)
    assert sorted(online) == ["ZAG.wav", "ZAH.ogg"]
    with open(tmp_path / M.MUSIC_IDS_CSV, encoding="utf-8") as f:
        rows = {r["relative_path"]: r["title"] for r in csv.DictReader(f)}
    assert rows == {"SFX/_FZ/ZAG.wav": "House of 1000 Corpses",
                    "SFX/_FZ/ZAH.ogg": "Living Dead Girl"}


def test_comment_mode_names_songs_and_keeps_file_names(tmp_path, online):
    fz = tmp_path / "SFX" / "_FZ"
    for n in ("ZAH.ogg", "ZAG.wav", "ZAA.wav"):
        _touch(fz / n)
    _touch(tmp_path / "music" / "04 Billion Dollar Babies Loopable.wav")
    # a sound with the user's own comment keeps it
    with open(tmp_path / CALLOUTS_CSV, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["folder", "file", "seconds", "classification", "text",
                    "comment"])
        w.writerow(["SFX/_FZ", "ZAA.wav", "200", "music", "", "my note"])
    msg = _run(tmp_path, comment_after=True)
    assert sorted(os.listdir(fz)) == ["ZAA.wav", "ZAG.wav", "ZAH.ogg"]
    got = _comments(tmp_path)
    assert got["SFX/_FZ/ZAH.ogg"] == "Rob Zombie - Living Dead Girl"
    assert got["SFX/_FZ/ZAG.wav"] == "Rob Zombie - House of 1000 Corpses"
    assert got["SFX/_FZ/ZAA.wav"] == "my note"
    # the file name already says the song: no comment repeating it
    assert "music/04 Billion Dollar Babies Loopable.wav" not in got
    assert "Put the song name on 2 sound(s)" in msg
    assert "1 song(s) it found already have the song in their file name" in msg
    # the commented sound was never even looked up
    assert "ZAA.wav" not in online


def test_second_run_skips_commented_sounds(tmp_path, online):
    _touch(tmp_path / "ZAH.ogg")
    _run(tmp_path, comment_after=True)
    online.clear()
    msg = _run(tmp_path, comment_after=True)
    assert online == []
    assert "already" in msg
    # the first run's title row is kept
    with open(tmp_path / M.MUSIC_IDS_CSV, encoding="utf-8") as f:
        assert [r["title"] for r in csv.DictReader(f)] == ["Living Dead Girl"]


def test_name_has_title():
    assert M._name_has_title("a/09 It_s The Little Things Loopable.wav",
                             "It's the Little Things")
    assert M._name_has_title("Theme_From_Nightmare_Castle_M2.wav",
                             "Theme From Nightmare Castle")
    assert not M._name_has_title("SFX/_FZ/ZAH.ogg", "Living Dead Girl")
    assert not M._name_has_title("Lab.wav", "Lab Rat")
    assert not M._name_has_title("x.wav", "")
    # Pinball Brothers runs the words together
    assert M._name_has_title("Juke/ABBA_MammaMia_30fps_MU_Loop.ogg", "Mamma Mia")
    assert M._name_has_title("Juke/ABBA_SOS_30fps_MU_Loop.ogg", "SOS")
    assert not M._name_has_title("Mamma_Mia/GOLD_MU_MMia.ogg", "Mamma Mia")
    assert not M._name_has_title("Fx/GOLD_FX_Prayer.ogg", "Pray")


# Makers whose band games ship code-named songs AcoustID knows (Rob Zombie's
# SFX/_FZ/ZAA.wav...).  JJP (Guns N' Roses: music/NovemberRain/...; Elton
# John: "01 Tiny Dancer.wav"), Pinball Brothers (ABBA_MammaMia_..., Queen)
# and Barrels of Fun (Bon Jovi) already name every song, so they stay off.
OFFERED = ["spooky", "cgc", "ap", "dp"]
NAMED_BY_GAME = ["jjp", "pb", "bof"]
# PAD-2361, PAD-2435: tried on real extracts of both games, and no song was
# known online
NO_KNOWN_SONGS = ["pedretti"]


@pytest.mark.parametrize("key", OFFERED + NAMED_BY_GAME + NO_KNOWN_SONGS)
def test_makers_name_songs_by_comment(manufacturers_by_key, key, tmp_path):
    mfr = manufacturers_by_key[key]
    assert mfr.capabilities.music_id == (key in OFFERED)
    assert mfr.music_id_renames is False
    p = mfr.make_music_id_pipeline(str(tmp_path), None, None, None, None,
                                   rename_after=True)
    assert isinstance(p, M.MusicIdPipeline)
    assert p.comment_after and not p.rename_after
    assert tuple(mfr.music_id_phases) == M.MusicIdPipeline.phases


def test_stern_still_renames(manufacturers_by_key, tmp_path):
    mfr = manufacturers_by_key["stern"]
    assert mfr.music_id_renames is True
    p = mfr.make_music_id_pipeline(str(tmp_path), None, None, None, None,
                                   rename_after=True)
    assert p.rename_after and not p.comment_after


def test_spooky_extract_shows_auto_name_music(manufacturers_by_key):
    """The Extract tab shows its Naming options only where the card's audio
    exports; that used to follow call-out naming alone, which Spooky lacks,
    so Auto-name music never showed there."""
    from pinball_decryptor.webui import extract_helpers as H
    mfr = manufacturers_by_key["spooky"]
    assert mfr.audio_export_supported("rzupdate_V26.zip") is True
    assert H.probe_input(mfr, [mfr], "rzupdate_V26.zip")["audio_supported"] is True


def test_lebowski_drive_names_songs(manufacturers_by_key, tmp_path, online):
    """PAD-2435: the songs of a Big Lebowski machine's drive get their names
    as comments, under the game's own file names, and the Extract tab offers
    it for an update .zip as well as the drive."""
    mfr = manufacturers_by_key["dp"]
    rel = "music/remake_lookin_loop/ZAG.wav"
    _touch(tmp_path / rel)
    p = mfr.make_music_id_pipeline(str(tmp_path), None, None, None, None,
                                   rename_after=True)
    assert mfr.audio_export_supported("TBL-v1.10.zip") is True
    _run(tmp_path, comment_after=p.comment_after)
    assert _comments(tmp_path)[rel] == "Rob Zombie - House of 1000 Corpses"
    assert (tmp_path / rel).is_file()
