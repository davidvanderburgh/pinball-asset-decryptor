"""Pedretti Funhouse 2.0 kit (PAD-2105): extract the sound packs from a
``.code`` update, swap a sound, write a patch update holding the rebuilt
pack.  PAD-2163: swap a clip or picture, and the patch carries the game
program with its asset checks updated."""

import hashlib
import os
import tarfile

import pytest

from pinball_decryptor.core import registry
from pinball_decryptor.plugins.pedretti import assetcheck, pspack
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


CLIP = "update/pinball/assets/fh2/videos/attract.mp4"
UNCHECKED = "update/pinball/assets/fh2/videos/amode/speedrun.mp4"
PICTURE = "update/pinball/assets/fh2/pictures/rudy.png"
FONT = "update/pinball/assets/fh2/generated_fonts/score/score.png"
PROGRAM = "update/pinball/pinterface"


def _sha(b):
    return hashlib.sha256(b).hexdigest()


def _members(dest):
    with tarfile.open(dest) as tar:
        return {m.name: (m, tar.extractfile(m).read() if m.isfile() else None)
                for m in tar.getmembers()}


def test_assetcheck_swaps_in_place():
    prog = synthetic.make_fh2_program()
    old = _sha(synthetic.FH2_ASSETS[CLIP][0])
    assert assetcheck.checked(prog, old) == 1
    assert assetcheck.checked(prog, _sha(b"nope")) == 0
    new = _sha(b"new clip")
    out = assetcheck.patch_program(prog, {old: new})
    assert len(out) == len(prog)
    assert sum(x != y for x, y in zip(out, prog)) <= 64
    assert assetcheck.checked(out, new) == 1 and old not in out.decode("latin1")
    twice = prog + old.encode() + b"\0"
    with pytest.raises(assetcheck.CheckError):
        assetcheck.patch_program(twice, {old: new})


def test_write_clip_and_picture_patch_the_program(manufacturers_by_key,
                                                  tmp_path):
    ped = manufacturers_by_key["pedretti"]
    code = synthetic.make_fh2_code(tmp_path / "pinball-fh2-10.code")
    out = tmp_path / "x"
    assert _extract(ped, code, out).success
    clip, pic = b"\x00\x00\x00\x18ftypmp42-mine", b"\x89PNG-mine"
    (out / CLIP).write_bytes(clip)
    (out / UNCHECKED).write_bytes(clip + b"2")
    (out / PICTURE).write_bytes(pic)
    dest = tmp_path / "out" / "pinball-fh2-mine.code"
    r = _write(ped, code, out, dest)
    assert r.success, r.log_text()
    got = _members(dest)
    assert list(got)[0] == "update"
    assert not any(n.endswith(".pspack") for n in got)   # no sound changed
    assert got[CLIP][1] == clip and got[PICTURE][1] == pic
    assert got[UNCHECKED][1] == clip + b"2"
    assert set(n for n, (m, _) in got.items() if m.isfile()) \
        == {CLIP, UNCHECKED, PICTURE, PROGRAM}
    m, prog = got[PROGRAM]
    assert m.mode == 0o755 and m.uname == m.gname == "janos"
    assert got[CLIP][0].mode == 0o644 and got[CLIP][0].uname == "janos"
    assert got["update/pinball/assets/fh2/videos"][0].isdir()
    old = synthetic.make_fh2_program()
    assert len(prog) == len(old)
    assert sum(x != y for x, y in zip(prog, old)) <= 128
    assert assetcheck.checked(prog, _sha(clip)) == 1
    assert assetcheck.checked(prog, _sha(pic)) == 1
    for rel in (CLIP, PICTURE):
        assert assetcheck.checked(prog, _sha(synthetic.FH2_ASSETS[rel][0])) \
            == 0
    assert "Changed clips: 2" in r.summary
    assert "Changed pictures: 1" in r.summary
    assert "pinball-fh2-10.code" in r.summary          # where the program is from
    assert "doesn't check" in r.log_text()


def test_write_sound_and_clip_together(manufacturers_by_key, tmp_path):
    ped = manufacturers_by_key["pedretti"]
    code = synthetic.make_fh2_code(tmp_path / "pinball-fh2-10.code")
    out = tmp_path / "x"
    assert _extract(ped, code, out).success
    (out / SOUND_REL).write_bytes(b"OggS-new")
    (out / CLIP).write_bytes(b"clip")
    dest = tmp_path / "pinball-fh2-mine.code"
    r = _write(ped, code, out, dest)
    assert r.success, r.log_text()
    got = _members(dest)
    assert {"update/Funhouse_20.pspack", CLIP, PROGRAM} <= set(got)
    assert "Changed sounds: 1" in r.summary and "Changed clips: 1" in r.summary


def test_write_refuses_font_sheets(manufacturers_by_key, tmp_path):
    ped = manufacturers_by_key["pedretti"]
    code = synthetic.make_fh2_code(tmp_path / "pinball-fh2-10.code")
    out = tmp_path / "x"
    assert _extract(ped, code, out).success
    (out / FONT).write_bytes(b"x")
    (out / SOUND_REL).write_bytes(b"OggS-new")
    dest = tmp_path / "pinball-fh2-mine.code"
    r = _write(ped, code, out, dest)
    assert r.success is False
    assert "Only sounds, clips and pictures" in r.summary
    assert "score.png" in r.summary
    assert not dest.exists()


def test_write_refuses_a_shared_check(manufacturers_by_key, tmp_path):
    # two files with the same bytes share one hash in the program: changing
    # one alone would fail the other's check
    ped = manufacturers_by_key["pedretti"]
    twin = "update/pinball/assets/fh2/videos/attract_copy.mp4"
    assets = dict(synthetic.FH2_ASSETS)
    assets[twin] = (assets[CLIP][0], False)
    code = synthetic.make_fh2_code(tmp_path / "pinball-fh2-10.code",
                                   assets=assets)
    out = tmp_path / "x"
    assert _extract(ped, code, out).success
    (out / CLIP).write_bytes(b"mine")
    dest = tmp_path / "pinball-fh2-mine.code"
    r = _write(ped, code, out, dest)
    assert r.success is False and "attract.mp4" in r.summary
    assert "another file" in r.summary and not dest.exists()
    # the same hash written twice in the program is refused as well
    prog = synthetic.make_fh2_program(
        extra_hashes=[_sha(synthetic.FH2_ASSETS[CLIP][0])])
    (tmp_path / "b").mkdir()
    code2 = synthetic.make_fh2_code(tmp_path / "b" / "pinball-fh2-10.code",
                                    program=prog)
    out2 = tmp_path / "x2"
    assert _extract(ped, code2, out2).success
    (out2 / CLIP).write_bytes(b"mine")
    r = _write(ped, code2, out2, dest)
    assert r.success is False and "attract.mp4" in r.summary


def test_write_uses_a_newer_patch_beside_it(manufacturers_by_key, tmp_path):
    ped = manufacturers_by_key["pedretti"]
    code = synthetic.make_fh2_code(tmp_path / "pinball-fh2-10.code",
                                   mtime=1000)
    # a 1.1-like patch: no packs, a newer program checking the same files,
    # and a changed picture of its own
    newer = (synthetic.make_fh2_program().replace(b"ELF-arm-game",
                                                  b"ELF-arm-g1.1"))
    emu = "update/pinball/assets/fh2/emulation/seg.png"
    patch_assets = {emu: (b"\x89PNG-seg-1.1", False),
                    CLIP: synthetic.FH2_ASSETS[CLIP]}
    synthetic.make_fh2_code(tmp_path / "pinball-fh2-1010_1.code",
                            with_packs=False, assets=patch_assets,
                            program=newer, mtime=2000)
    # an update whose program checks other files is not used
    synthetic.make_fh2_code(tmp_path / "pinball-fh2-20.code",
                            with_packs=False, assets={},
                            program=b"\x7fELF-other" + b"a" * 64 + b"\0",
                            mtime=3000)
    out = tmp_path / "x"
    assert _extract(ped, code, out).success
    (out / CLIP).write_bytes(b"mine")
    dest = tmp_path / "pinball-fh2-mine.code"
    r = _write(ped, code, out, dest)
    assert r.success, r.log_text()
    got = _members(dest)
    prog = got[PROGRAM][1]
    assert b"ELF-arm-g1.1" in prog
    assert assetcheck.checked(prog, _sha(b"mine")) == 1
    assert got[emu][1] == b"\x89PNG-seg-1.1"        # the patch's own file
    assert got[CLIP][1] == b"mine"
    assert "pinball-fh2-1010_1.code" in r.summary
    assert "pinball-fh2-20.code" in r.log_text()
    # Write again into the same folder: its own output isn't taken for a
    # newer update
    r = _write(ped, code, out, dest)
    assert r.success, r.log_text()
    assert b"ELF-arm-g1.1" in _members(dest)[PROGRAM][1]


def test_clip_and_picture_slots(manufacturers_by_key, tmp_path):
    from pinball_decryptor.core.video_slots import scan_video_slots
    ped = manufacturers_by_key["pedretti"]
    assert ped.capabilities.replace_video is True
    code = synthetic.make_fh2_code(tmp_path / "pinball-fh2-10.code")
    out = tmp_path / "x"
    assert _extract(ped, code, out).success
    slots = scan_video_slots(str(out), roots=ped.video_slot_dirs(str(out)),
                             exts=ped.video_slot_exts(str(out)), probe=False)
    assert sorted(s.rel_path.replace("\\", "/") for s in slots) \
        == sorted([CLIP, UNCHECKED])
    pics = ped.image_slot_dirs(str(out))
    assert str(out / "update/pinball/assets/fh2/pictures") in \
        [os.path.normpath(p) for p in pics]
    assert not any("generated_fonts" in p for p in pics)


def test_write_with_nothing_changed(manufacturers_by_key, tmp_path):
    ped = manufacturers_by_key["pedretti"]
    code = synthetic.make_fh2_code(tmp_path / "pinball-fh2-10.code")
    out = tmp_path / "x"
    assert _extract(ped, code, out).success
    r = _write(ped, code, out, tmp_path / "pinball-fh2-mine.code")
    assert r.success is False and "Nothing has been changed" in r.summary


def test_write_name_is_kit_shaped(manufacturers_by_key):
    ped = manufacturers_by_key["pedretti"]
    assert ped.write_name_for("pinball-fh2-10.code", "my sounds") \
        == "pinball-fh2-my_sounds.code"
    assert ped.write_name_for("a.code", "pinball-fh2-20.code") \
        == "pinball-fh2-20.code"
