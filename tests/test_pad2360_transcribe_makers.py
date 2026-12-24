"""PAD-2360: Auto-name call-outs on the makers whose sounds keep their names.

The words go in the sound's comment in callouts.csv; no file is renamed, and
callouts.csv never ends up inside a build."""

import csv
import os
import struct
import sys
import types
import wave

import pytest

from pinball_decryptor.core import registry, transcribe
from pinball_decryptor.core.checksums import (generate_checksums,
                                              pad_entries_at_root)
from pinball_decryptor.core.transcribe import (CALLOUTS_CSV, CalloutsFile,
                                               TranscribePipeline)

registry.load_plugins()

COMMENT_MAKERS = ("ap", "bof", "dp", "jjp", "pb", "pedretti", "spooky")
RENAME_MAKERS = ("cgc", "stern", "williams")


def _wav(path, seconds=1.0, rate=8000):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(b"\0\0" * int(rate * seconds))


def _ogg(path, seconds=2.0):
    """The two pages detect_audio_info reads: the header and the last."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    head = (b"\x01vorbis" + struct.pack("<IBIiiiB", 0, 1, 8000, 0, 64000, 0,
                                        0xB8) + b"\x01")

    def page(flag, gran, seq, body):
        return (b"OggS" + struct.pack("<BBqIIIB", 0, flag, gran, 1, seq, 0, 1)
                + bytes([len(body)]) + body)
    with open(path, "wb") as f:
        f.write(page(2, 0, 0, head) + page(4, int(8000 * seconds), 1, b"x"))


@pytest.fixture
def ears(monkeypatch):
    """A stand-in for the listening: the words per file name, and what it was
    asked to listen to."""
    heard = types.SimpleNamespace(words={}, asked=[])
    monkeypatch.setitem(sys.modules, "faster_whisper",
                        types.SimpleNamespace(WhisperModel=object))
    monkeypatch.setattr(transcribe.transcribe_metal, "available",
                        lambda size: False)

    def listen(self, wavs):
        rows, counts = [], {"speech": 0, "non": 0, "error": 0, "music": 0}
        for p in wavs:
            rel = os.path.relpath(p, self.assets_dir).replace(os.sep, "/")
            heard.asked.append(rel)
            text = heard.words.get(rel.rpartition("/")[2], "")
            rows.append((rel, "speech" if text else "non-speech", text))
            counts["speech" if text else "non"] += 1
        return rows, counts
    monkeypatch.setattr(TranscribePipeline, "_transcribe_cuda",
                        lambda self, wavs: None)
    monkeypatch.setattr(TranscribePipeline, "_transcribe_serial", listen)
    return heard


def _run(key, folder):
    """Auto-name now for the maker *key*; the end message."""
    done = []
    registry.get_manufacturer(key).make_transcribe_pipeline(
        str(folder), lambda *a: None, lambda i: None, lambda *a: None,
        lambda ok, text: done.append((ok, text)), rename_after=True).run()
    assert len(done) == 1
    return done[0]


def _rows(folder):
    with open(os.path.join(folder, CALLOUTS_CSV), encoding="utf-8-sig",
              newline="") as f:
        return {r["file"]: r for r in csv.DictReader(f)}


@pytest.mark.parametrize("key", COMMENT_MAKERS)
def test_these_makers_have_it_and_never_rename(key):
    mfr = registry.get_manufacturer(key)
    assert mfr.capabilities.transcribe
    assert not mfr.transcribe_renames
    assert "Rename" not in mfr.transcribe_phases
    assert any(p.name == "faster-whisper" for p in mfr.prerequisites)
    p = mfr.make_transcribe_pipeline("x", None, None, None, None,
                                     rename_after=True)
    assert p.comment_after and not p.rename_after


@pytest.mark.parametrize("key", RENAME_MAKERS)
def test_the_others_still_rename(key):
    mfr = registry.get_manufacturer(key)
    assert mfr.transcribe_renames and "Rename" in mfr.transcribe_phases
    p = mfr.make_transcribe_pipeline("x", None, None, None, None,
                                     rename_after=True)
    assert p.rename_after and not p.comment_after


def test_the_words_become_the_comment_and_the_file_keeps_its_name(
        tmp_path, ears):
    _wav(str(tmp_path / "audio" / "vo_12.wav"))
    _ogg(str(tmp_path / "audio" / "vo_13.ogg"), 2.0)
    _wav(str(tmp_path / "audio" / "boom.wav"))
    ears.words = {"vo_12.wav": "Super  jackpot!", "vo_13.ogg": "Get out."}
    ok, text = _run("spooky", tmp_path)
    assert ok and "2 sound(s)" in text and "No file was renamed" in text
    assert sorted(os.listdir(tmp_path / "audio")) == [
        "boom.wav", "vo_12.wav", "vo_13.ogg"]
    rows = _rows(tmp_path)
    assert rows["vo_12.wav"]["comment"] == "Super jackpot!"
    assert rows["vo_13.ogg"]["comment"] == "Get out."
    assert rows["vo_13.ogg"]["seconds"] == "2.000"
    assert rows["boom.wav"]["classification"] == "non-speech"
    assert not rows["boom.wav"]["comment"]


def test_a_second_run_listens_only_to_what_has_no_words(tmp_path, ears):
    _wav(str(tmp_path / "a" / "one.wav"))
    ears.words = {"one.wav": "One.", "two.wav": "Two."}
    _run("pb", tmp_path)
    _wav(str(tmp_path / "a" / "two.wav"))
    ears.asked.clear()
    _run("pb", tmp_path)
    assert ears.asked == ["a/two.wav"]
    ears.asked.clear()
    ok, text = _run("pb", tmp_path)
    assert ok and not ears.asked and "already has its words" in text
    assert _rows(tmp_path)["one.wav"]["comment"] == "One."


def test_a_note_and_the_layout_of_the_csv_are_kept(tmp_path, ears):
    """The user's own note stays, and a CSV saved by a spreadsheet keeps its
    semicolons and its extra column."""
    _wav(str(tmp_path / "a" / "one.wav"))
    _wav(str(tmp_path / "a" / "two.wav"))
    (tmp_path / CALLOUTS_CSV).write_text(
        "folder;file;text;comment;mine\n"
        "a;one.wav;;my note;x\n"
        "gone;old.wav;Old.;;y\n", encoding="utf-8-sig")
    ears.words = {"one.wav": "One.", "two.wav": "Two."}
    _run("dp", tmp_path)
    c = CalloutsFile(str(tmp_path / CALLOUTS_CSV))
    got = {c.get(r, "file"): r for r in c.rows}
    assert c.get(got["one.wav"], "comment") == "my note"
    assert c.get(got["one.wav"], "text") == "One."
    assert got["one.wav"]["mine"] == "x"
    assert c.get(got["old.wav"], "text") == "Old."
    assert c.get(got["two.wav"], "comment") == "Two."
    assert ";" in (tmp_path / CALLOUTS_CSV).read_text(
        encoding="utf-8-sig").splitlines()[0]


def test_a_song_with_words_is_left_for_music_id(tmp_path, ears):
    _wav(str(tmp_path / "m" / "track.wav"), 25)
    ears.words = {"track.wav": "Here I go again"}
    ok, text = _run("spooky", tmp_path)
    row = _rows(tmp_path)["track.wav"]
    assert row["text"] == "Here I go again" and not row["comment"]
    assert ok and "1 long clip(s)" in text


def test_a_csv_that_cannot_be_read_stops_before_the_listening(tmp_path, ears,
                                                              monkeypatch):
    _wav(str(tmp_path / "a" / "one.wav"))
    (tmp_path / CALLOUTS_CSV).write_text("x", encoding="utf-8")

    def refuse(path):
        raise OSError("locked")
    monkeypatch.setattr(transcribe, "CalloutsFile", refuse)
    ok, text = _run("ap", tmp_path)
    assert not ok and CALLOUTS_CSV in text and not ears.asked


def test_barrels_of_fun_listens_only_to_the_editable_sounds(tmp_path, ears):
    mfr = registry.get_manufacturer("bof")
    _wav(str(tmp_path / "pck" / "_EDITABLE ASSETS" / "vo.wav"))
    _wav(str(tmp_path / "pck" / "other" / "copy.wav"))
    roots = mfr.audio_slot_dirs(str(tmp_path))
    ears.words = {"vo.wav": "Welcome.", "copy.wav": "Welcome."}
    _run("bof", tmp_path)
    assert roots and ears.asked == ["pck/_EDITABLE ASSETS/vo.wav"]


# -- callouts.csv stays out of every build ----------------------------------

@pytest.fixture
def project(tmp_path):
    _wav(str(tmp_path / "sound" / "one.wav"))
    generate_checksums(str(tmp_path))
    (tmp_path / CALLOUTS_CSV).write_text("folder,file\n", encoding="utf-8")
    (tmp_path / "voices.json").write_text("{}", encoding="utf-8")
    # a game's own file of that name, deeper down, is the game's
    (tmp_path / "sound" / CALLOUTS_CSV).write_text("game", encoding="utf-8")
    return tmp_path


def test_the_skip_list_names_the_sidecars(project):
    got = pad_entries_at_root(str(project))
    assert CALLOUTS_CSV in got and "voices.json" in got


def test_a_sidecar_the_game_shipped_is_still_the_games(tmp_path):
    from pinball_decryptor.core.checksums import CHECKSUMS_FILE
    (tmp_path / "voices.json").write_text("{}", encoding="utf-8")
    (tmp_path / CHECKSUMS_FILE).write_text(
        "%s  ./voices.json\n" % ("0" * 32), encoding="utf-8")
    assert "voices.json" not in pad_entries_at_root(str(tmp_path))


def _packed_spooky(p):
    from pinball_decryptor.plugins.spooky.formats import _scan_for_tar
    return [rel for _a, rel in _scan_for_tar(p)[0]]


def _listed_spooky(p):
    from pinball_decryptor.plugins.spooky import pipeline
    cls = next(c for c in vars(pipeline).values()
               if isinstance(c, type) and "_scan_changes" in vars(c))
    _c, added, _r = cls._scan_changes(types.SimpleNamespace(assets_dir=p))
    return added


def _packed_dp(p):
    from pinball_decryptor.plugins.dp.pipeline import TblWritePipeline
    return [e[0] for e in TblWritePipeline._find_extra_files(
        types.SimpleNamespace(assets_dir=p), {"sound/one.wav"})]


def _packed_pb(p):
    from pinball_decryptor.plugins.pb.pipeline import WritePipeline
    return [e[0] for e in WritePipeline._find_extra_files(
        types.SimpleNamespace(assets_dir=p), {"sound/one.wav"})]


def _baseline_jjp(p):
    from pinball_decryptor.plugins.jjp import pipeline
    cls = next(c for c in vars(pipeline).values() if isinstance(c, type)
               and "_write_checksums_parallel" in vars(c))
    me = types.SimpleNamespace(log=lambda *a: None, cancelled=False,
                               on_progress=lambda *a: None)
    cls._write_checksums_parallel(me, p)
    with open(os.path.join(p, ".checksums.md5"), encoding="utf-8") as f:
        return [line.rstrip("\n").split("./", 1)[1] for line in f]


@pytest.mark.parametrize("packed", [
    _packed_spooky, _listed_spooky, _packed_dp, _packed_pb, _baseline_jjp])
def test_a_build_does_not_carry_the_projects_own_files(project, packed):
    got = [str(r).replace("\\", "/") for r in packed(str(project))]
    assert CALLOUTS_CSV not in got and "voices.json" not in got
    assert "sound/" + CALLOUTS_CSV in got


def test_an_american_pinball_build_leaves_them_out(project):
    import zipfile
    from pinball_decryptor.plugins.ap import formats
    out = project.parent / (project.name + ".pkg")
    formats.create_zip(str(project), str(out))
    names = zipfile.ZipFile(out).namelist()
    assert not [n for n in names if n in (CALLOUTS_CSV, "voices.json")]
    assert "sound/" + CALLOUTS_CSV in names


# -- the words where they are used ------------------------------------------

def test_a_voices_lines_are_named_by_what_they_say(tmp_path):
    from pinball_decryptor.webui.voices import __dict__ as names
    cls = next(c for c in names.values()
               if isinstance(c, type) and "_vg_words" in vars(c))
    c = CalloutsFile.empty(str(tmp_path / CALLOUTS_CSV))
    c.rows.append({"folder": "a", "file": "vo_12.wav",
                   "text": "Super jackpot!"})
    c.save()
    me = types.SimpleNamespace(
        _scan_dir=str(tmp_path), mfr=registry.get_manufacturer("spooky"),
        _callout_finder=lambda got: lambda row: "a/" + got.get(row, "file"),
        _words_make=lambda *a: False)
    assert cls._vg_words(me, ["a/vo_12.wav"]) == [("Super jackpot!", True)]


def test_a_sound_that_is_not_a_wav_is_decoded_for_the_voices(tmp_path,
                                                             monkeypatch):
    np = pytest.importorskip("numpy")
    from pinball_decryptor.core import audio_eq, voice_groups
    p = tmp_path / "vo.ogg"
    _ogg(str(p))
    monkeypatch.setattr(audio_eq, "decode_mono",
                        lambda path, rate, max_s: np.full(rate, 0.5))
    got = voice_groups.read_sound(str(p))
    assert len(got) == voice_groups.RATE and got.dtype == "f4"
    monkeypatch.setattr(audio_eq, "decode_mono", lambda *a, **k: None)
    assert voice_groups.read_sound(str(p)) is None


# -- PAD-2425: Pedretti's two games, extract to build -----------------------

def _names(build):
    import tarfile
    import zipfile
    if zipfile.is_zipfile(build):
        with zipfile.ZipFile(build) as z:
            return z.namelist()
    with tarfile.open(build) as t:
        return t.getnames()


@pytest.mark.parametrize("make, src, out, folder", [
    ("make_fh2_code", "pinball-fh2-10.code", "pinball-fh2-mine.code",
     "sound packs/"),
    ("make_totan_zip", "totan.zip", "totan-mine.zip", "sounds/")])
def test_pedretti_from_extract_to_build(tmp_path, ears, make, src, out,
                                        folder):
    from tests import synthetic
    from tests._runner import run_pipeline_sync
    from pinball_decryptor.core.audio_slots import scan_audio_slots
    mfr = registry.get_manufacturer("pedretti")
    code = str(getattr(synthetic, make)(tmp_path / src))
    proj = str(tmp_path / "proj")
    none = (None,) * 4
    r = run_pipeline_sync(mfr.make_extract_pipeline(code, proj, *none))
    assert r.success, r.log_text()
    slots = scan_audio_slots(proj, roots=mfr.audio_slot_dirs(proj),
                             exts=mfr.audio_slot_exts(proj), probe=False)
    rels = sorted(s.rel_path for s in slots)
    assert rels and all(rel.startswith(folder) for rel in rels)
    said = rels[0]
    ears.words = {said.rpartition("/")[2]: "It's midnight!"}

    assert _run("pedretti", proj)[0]
    assert sorted(ears.asked) == rels
    row = _rows(proj)[said.rpartition("/")[2]]
    assert row["text"] == row["comment"] == "It's midnight!"
    assert all(os.path.isfile(os.path.join(proj, rel)) for rel in rels)

    # nothing but the CSV was added, so there is still nothing to build
    dest = str(tmp_path / out)
    r = run_pipeline_sync(mfr.make_write_pipeline(code, proj, dest, *none))
    assert not r.success and "Nothing has been changed" in r.summary
    path = os.path.join(proj, said)
    if said.endswith(".wav"):
        _wav(path, rate=48000)
    else:
        with open(path, "ab") as f:
            f.write(b"new")
    r = run_pipeline_sync(mfr.make_write_pipeline(code, proj, dest, *none))
    assert r.success, r.log_text()
    assert not [n for n in _names(dest) if CALLOUTS_CSV in n]
