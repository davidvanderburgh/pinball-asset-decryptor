"""End-to-end Extract -> modify -> Write round-trip for Pinball Brothers.

Generates a synthetic .upd, runs the plugin's full Extract pipeline,
modifies a file in the output, runs Write to repack, then re-extracts
the output and verifies our edit landed.
"""

import os

import pytest

from tests import synthetic
from tests._runner import run_pipeline_sync


# ---------------------------------------------------------------------------
# Extract only
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("game_key", ["abba", "alien", "queen", "predator"])
def test_pb_extract_synthetic_upd(manufacturers_by_key, tmp_path, game_key):
    pb = manufacturers_by_key["pb"]
    upd = synthetic.make_pb_upd(tmp_path / f"{game_key}.upd",
                                game_key=game_key)
    out_dir = tmp_path / "extracted"
    out_dir.mkdir()

    pipeline = pb.make_extract_pipeline(
        str(upd), str(out_dir),
        log_cb=lambda *a, **k: None,
        phase_cb=lambda *a, **k: None,
        progress_cb=lambda *a, **k: None,
        done_cb=lambda *a, **k: None)
    result = run_pipeline_sync(pipeline)

    assert result.success is True, \
        f"Extract failed for {game_key}: {result.summary}\n{result.log_text()}"
    # Baseline checksum file should have been written
    assert (out_dir / ".checksums.md5").is_file()
    # And every synthetic file we put in should be on disk
    from pinball_decryptor.plugins.pb.games import GAME_DB
    internal_dir = GAME_DB[game_key]["internal_dir"]
    expected = out_dir / internal_dir / "main.cfg"
    assert expected.is_file()


# ---------------------------------------------------------------------------
# Full round trip
# ---------------------------------------------------------------------------

def test_pb_round_trip(manufacturers_by_key, tmp_path):
    """Extract -> modify a file -> Write a new .upd -> re-extract -> verify."""
    pb = manufacturers_by_key["pb"]
    game_key = "abba"

    # 1. Synthesize input
    upd_in = synthetic.make_pb_upd(tmp_path / "in.upd", game_key=game_key)
    extracted = tmp_path / "extracted"
    extracted.mkdir()

    # 2. Extract
    p1 = pb.make_extract_pipeline(
        str(upd_in), str(extracted),
        log_cb=lambda *a, **k: None, phase_cb=lambda *a, **k: None,
        progress_cb=lambda *a, **k: None, done_cb=lambda *a, **k: None)
    r1 = run_pipeline_sync(p1)
    assert r1.success is True, r1.summary

    # 3. Modify main.cfg
    from pinball_decryptor.plugins.pb.games import GAME_DB
    internal = GAME_DB[game_key]["internal_dir"]
    cfg = extracted / internal / "main.cfg"
    cfg.write_bytes(b"# modified by test\nversion=ROUND_TRIP\n")

    # 4. Write a new .upd
    upd_out = tmp_path / "out.upd"
    p2 = pb.make_write_pipeline(
        str(upd_in), str(extracted), str(upd_out),
        log_cb=lambda *a, **k: None, phase_cb=lambda *a, **k: None,
        progress_cb=lambda *a, **k: None, done_cb=lambda *a, **k: None)
    r2 = run_pipeline_sync(p2)
    assert r2.success is True, r2.summary
    assert upd_out.is_file() and upd_out.stat().st_size > 0

    # 5. Re-extract the output to a fresh dir
    re_extracted = tmp_path / "re_extracted"
    re_extracted.mkdir()
    p3 = pb.make_extract_pipeline(
        str(upd_out), str(re_extracted),
        log_cb=lambda *a, **k: None, phase_cb=lambda *a, **k: None,
        progress_cb=lambda *a, **k: None, done_cb=lambda *a, **k: None)
    r3 = run_pipeline_sync(p3)
    assert r3.success is True, r3.summary

    # 6. Verify our edit survived the round trip
    cfg_after = re_extracted / internal / "main.cfg"
    assert cfg_after.is_file()
    assert b"ROUND_TRIP" in cfg_after.read_bytes()


# ---------------------------------------------------------------------------
# PAD-1731: Write from a Clonezilla restore .iso extract builds a delta .upd
# ---------------------------------------------------------------------------

def _iso_extract(root):
    """An assets folder laid out like IsoExtractPipeline leaves it."""
    from pinball_decryptor.core.checksums import generate_checksums
    song = root / "game" / "queen" / "audio" / "Song_Modes"
    song.mkdir(parents=True)
    (song / "Who_Wants_To_Live_Forever_11.ogg").write_bytes(b"OggS original")
    (song / "Under_Pressure_04.ogg").write_bytes(b"OggS other song")
    (root / "game" / "queen" / "main.cfg").write_bytes(b"version=2.0d\n")
    generate_checksums(str(root))
    return song / "Who_Wants_To_Live_Forever_11.ogg"


@pytest.mark.parametrize("iso_name", ["clonezilla-live-queen20d.iso",
                                      "my restore image.iso"])
def test_pb_write_from_iso_extract_builds_a_delta_upd(manufacturers_by_key,
                                                      tmp_path, iso_name):
    import tarfile
    pb = manufacturers_by_key["pb"]
    extracted = tmp_path / "Queen Extract"
    target = _iso_extract(extracted)
    target.write_bytes(b"OggS replaced with my song")

    iso = tmp_path / iso_name           # never opened: the extract is the source
    out = tmp_path / "build" / iso_name
    p = pb.make_write_pipeline(
        str(iso), str(extracted), str(out),
        log_cb=lambda *a, **k: None, phase_cb=lambda *a, **k: None,
        progress_cb=lambda *a, **k: None, done_cb=lambda *a, **k: None)
    r = run_pipeline_sync(p)
    assert r.success is True, f"{r.summary}\n{r.log_text()}"

    stem = os.path.splitext(iso_name)[0]
    built = tmp_path / "build" / f"pbq-{stem}-modified.upd"
    assert built.is_file() and not out.exists()
    assert str(built) in r.summary
    with tarfile.open(built, "r:gz") as tar:
        members = {m.name: m for m in tar.getmembers()}
        data = tar.extractfile(
            "./game/queen/audio/Song_Modes/Who_Wants_To_Live_Forever_11.ogg"
        ).read()
    # the factory delta's layout: ./, ./game/, ./game/queen/..., root-owned
    # (tarfile reads a directory's name back without its trailing "/")
    assert sorted(members) == [
        ".", "./game", "./game/queen", "./game/queen/audio",
        "./game/queen/audio/Song_Modes",
        "./game/queen/audio/Song_Modes/Who_Wants_To_Live_Forever_11.ogg"]
    assert data == b"OggS replaced with my song"
    song = members["./game/queen/audio/Song_Modes/Who_Wants_To_Live_Forever_11.ogg"]
    assert song.mode == 0o644 and song.uid == 0 and song.gid == 0
    assert members["./game/queen"].isdir()

    # the app reads it back as a Queen update
    from pinball_decryptor.plugins.pb.formats import detect_game
    assert detect_game(str(built)) == "queen"


def test_pb_write_from_iso_extract_with_no_changes_says_so(manufacturers_by_key,
                                                           tmp_path):
    pb = manufacturers_by_key["pb"]
    extracted = tmp_path / "Queen Extract"
    _iso_extract(extracted)
    p = pb.make_write_pipeline(
        str(tmp_path / "clonezilla-live-queen20d.iso"), str(extracted),
        str(tmp_path / "build" / "x.iso"),
        log_cb=lambda *a, **k: None, phase_cb=lambda *a, **k: None,
        progress_cb=lambda *a, **k: None, done_cb=lambda *a, **k: None)
    r = run_pipeline_sync(p)
    assert r.success is False and "No modified files" in r.summary
    assert not (tmp_path / "build").exists() or not os.listdir(tmp_path / "build")


def test_pb_build_name_for_an_iso_source(manufacturers_by_key):
    pb = manufacturers_by_key["pb"]
    iso = r"C:\x\clonezilla-live-queen20d.iso"
    assert pb.write_name_for(iso, "clonezilla-live-queen20d.iso") == \
        "pbq-clonezilla-live-queen20d-modified.upd"
    assert pb.write_name_for(iso, "Queen Mod") == "pbq-Queen Mod-modified.upd"
    assert pb.write_name_for(iso, "pbq_mine.upd") == "pbq_mine.upd"
    assert pb.write_name_for(r"C:\x\alien40.iso", "a.iso") == \
        "pbap-a-modified.upd"
    # a .upd source keeps its name
    assert pb.write_name_for(r"C:\x\pbq0210G.upd", "pbq0210G.upd") == \
        "pbq0210G.upd"
