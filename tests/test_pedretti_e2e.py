"""Pedretti Funhouse 2.0 kit (PAD-2105): extract the sound packs from a
``.code`` update, swap a sound, write a patch update holding the rebuilt
pack."""

import os
import tarfile

from pinball_decryptor.core import registry
from pinball_decryptor.plugins.pedretti import pspack
from tests import synthetic
from tests._runner import run_pipeline_sync

NOP = dict(log_cb=lambda *a, **k: None, phase_cb=lambda *a, **k: None,
           progress_cb=lambda *a, **k: None, done_cb=lambda *a, **k: None)
SOUND_REL = "sound packs/Funhouse_20" + synthetic.FH2_SOUND


def _extract(mfr, code, out):
    out.mkdir(exist_ok=True)
    return run_pipeline_sync(mfr.make_extract_pipeline(str(code), str(out),
                                                       **NOP))


def _write(mfr, code, assets, dest):
    return run_pipeline_sync(mfr.make_write_pipeline(str(code), str(assets),
                                                     str(dest), **NOP))


def test_pack_round_trips_byte_for_byte():
    for key in (0x40, 0xB5):
        raw = synthetic.make_pspack(key=key)
        pack = pspack.parse(raw)
        assert pack.key == key and pack.name == "Funhouse_20"
        assert pspack.build(pack) == raw
        assert pack.read(next(e for e in pack.entries
                              if e.filepath == synthetic.FH2_SOUND)) \
            == b"OggS-gangway-2.0"


def test_detects_the_kit_update_only(manufacturers_by_key, tmp_path):
    code = synthetic.make_fh2_code(tmp_path / "pinball-fh2-10.code")
    mfr, game = registry.detect_manufacturer(str(code))
    assert mfr.key == "pedretti" and game.key == "funhouse2"
    ped = manufacturers_by_key["pedretti"]
    upd = synthetic.make_pb_upd(tmp_path / "abba.upd", game_key="abba")
    assert ped.detect(str(upd)) is None
    # a gzip tar under the right extension but not the kit's tree
    other = tmp_path / "other.code"
    with tarfile.open(other, "w:gz") as tar:
        tar.add(str(upd), arcname="game/abba.bin")
    assert ped.detect(str(other)) is None


def test_extract_decodes_sounds(manufacturers_by_key, tmp_path):
    ped = manufacturers_by_key["pedretti"]
    code = synthetic.make_fh2_code(tmp_path / "pinball-fh2-10.code")
    out = tmp_path / "x"
    r = _extract(ped, code, out)
    assert r.success, r.log_text()
    assert (out / SOUND_REL).read_bytes() == b"OggS-gangway-2.0"
    # previews and the encrypted config stay inside the pack only
    assert not list(out.rglob("*__PREVIEW.ogg"))
    assert not list(out.rglob("*.pinsound"))
    assert not list(out.rglob("*.pspack"))
    assert (out / "update/pinball/pinterface").is_file()
    assert (out / ".checksums.md5").is_file()
    assert "Funhouse_20: 2 sounds" in r.summary
    assert ped.audio_slot_dirs(str(out)) == [str(out / "sound packs")]


def test_extract_patch_says_it_has_no_sounds(manufacturers_by_key, tmp_path):
    ped = manufacturers_by_key["pedretti"]
    code = synthetic.make_fh2_code(tmp_path / "pinball-fh2-1010_1.code",
                                   with_packs=False)
    r = _extract(ped, code, tmp_path / "x")
    assert r.success, r.log_text()
    assert "holds no sounds" in r.summary


def test_swap_and_write_patch(manufacturers_by_key, tmp_path):
    ped = manufacturers_by_key["pedretti"]
    code = synthetic.make_fh2_code(tmp_path / "pinball-fh2-10.code")
    out = tmp_path / "x"
    assert _extract(ped, code, out).success
    new = b"OggS-ed-boon-original-gangway"
    (out / SOUND_REL).write_bytes(new)
    dest = tmp_path / "pinball-fh2-mine.code"
    r = _write(ped, code, out, dest)
    assert r.success, r.log_text()
    with tarfile.open(dest) as tar:
        members = tar.getmembers()
        assert [m.name for m in members] == ["update",
                                             "update/Funhouse_20.pspack"]
        assert members[1].uname == "janos" and members[1].mode == 0o644
        raw = tar.extractfile("update/Funhouse_20.pspack").read()
    pack = pspack.parse(raw)
    by = {e.filepath: pack.read(e) for e in pack.entries}
    assert by[synthetic.FH2_SOUND] == new
    preview = synthetic.FH2_SOUND[:-4] + "__PREVIEW.ogg"
    assert bytes(b ^ pack.key for b in by[preview]) == new
    old = pspack.parse(synthetic.make_pspack())
    for e in old.entries:
        if e.filepath not in (synthetic.FH2_SOUND, preview):
            assert by[e.filepath] == old.read(e)
    assert int(pack.header[4]) == len(raw)


def test_write_refuses_other_changes(manufacturers_by_key, tmp_path):
    ped = manufacturers_by_key["pedretti"]
    code = synthetic.make_fh2_code(tmp_path / "pinball-fh2-10.code")
    out = tmp_path / "x"
    assert _extract(ped, code, out).success
    (out / "update/pinball/assets/fh2/videos/attract.mp4").write_bytes(b"x")
    (out / SOUND_REL).write_bytes(b"OggS-new")
    dest = tmp_path / "pinball-fh2-mine.code"
    r = _write(ped, code, out, dest)
    assert r.success is False
    assert "Only sounds can be changed" in r.summary
    assert "attract.mp4" in r.summary
    assert not dest.exists()


def test_write_with_nothing_changed(manufacturers_by_key, tmp_path):
    ped = manufacturers_by_key["pedretti"]
    code = synthetic.make_fh2_code(tmp_path / "pinball-fh2-10.code")
    out = tmp_path / "x"
    assert _extract(ped, code, out).success
    r = _write(ped, code, out, tmp_path / "pinball-fh2-mine.code")
    assert r.success is False and "No sound has been changed" in r.summary


def test_write_name_is_kit_shaped(manufacturers_by_key):
    ped = manufacturers_by_key["pedretti"]
    assert ped.write_name_for("pinball-fh2-10.code", "my sounds") \
        == "pinball-fh2-my_sounds.code"
    assert ped.write_name_for("a.code", "pinball-fh2-20.code") \
        == "pinball-fh2-20.code"
