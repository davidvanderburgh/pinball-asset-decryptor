"""PAD-2668: the sounds of WPC games with the DCS sound board.  Every chip here
is made up: a few tones at made-up places, no byte of a real one."""

import os
import wave
import zipfile

import numpy as np
import pytest

from pinball_decryptor.core import registry
from pinball_decryptor.plugins.pinball2000 import dcs95
from pinball_decryptor.plugins.williams import dcs_chips, dcs_pipeline
from pinball_decryptor.plugins.williams.manufacturer import (
    WilliamsManufacturer)

SIZE = 0x40000
BASES = {2: 0, 3: 0x100000, 4: 0x200000}
NAMES = {2: "afm_s2.l1", 3: "afm_s3.l1", 4: "afm_s4.l1"}
INDEX, STEPS = 0x8000, 0x8100
#: track: (chip, offset, hz, frames)
SOUNDS = {1: (2, 0x9000, 300, 40), 2: (3, 0x0, 400, 60), 3: (3, None, 500, 30),
          4: (4, 0x0, 600, 50), 5: (4, None, 700, 20)}
AUDIO = "attack_from_mars/audio"


def _tone(hz, frames, loud=6000):
    t = np.arange(frames * dcs95.FRAME) / dcs95.RATE
    return (loud * np.sin(2 * np.pi * hz * t)).astype(np.int16)


def _noise(frames, seed=1):
    rng = np.random.default_rng(seed)
    return rng.normal(0, 6000, frames * dcs95.FRAME).clip(
        -30000, 30000).astype(np.int16)


def _set_sum(chip, want):
    chip[-2:] = b"\0\0"
    now = dcs_chips.sums(chip)
    chip[-2] = (want >> 8) - (now >> 8) & 0xff
    chip[-1] = (want & 0xff) - (now & 0xff) & 0xff


def _step(wait, address, repeat=1):
    return (wait.to_bytes(2, "big") + b"\x01\x00" + address.to_bytes(3, "big")
            + bytes([repeat]))


def _make(catalog=0x6000, program=dcs_chips._PROGRAM_1994, fill=0):
    """The three chips. *fill*: how much of each stays unused (0: a lot)."""
    chips = {n: bytearray(b"\xff" * SIZE) for n in BASES}
    where, end = {}, dict.fromkeys(BASES, 0)
    for track, (n, at, hz, frames) in SOUNDS.items():
        at = end[n] + 1 & ~1 if at is None else at
        packed = dcs95.encode(_tone(hz, frames), frames, 60 * frames + 64)
        chips[n][at:at + len(packed)] = packed
        end[n], where[track] = at + len(packed), (n, at)
    if fill:
        for n in BASES:                 # 0x55 is neither a sound nor unused
            chips[n][end[n] + fill:-2] = b"\x55" * (
                SIZE - 2 - end[n] - fill)
    u2 = chips[2]
    u2[0x1000:0x1000 + len(program)] = program
    # tracks 1 to 5 play a sound each; 6 plays two of them, 7 starts track 1
    bodies = {t: b"\x01\x00" + _step(0, BASES[n] + at) + b"\0\0\0"
              for t, (n, at) in where.items()}
    bodies[6] = (b"\x01\x00"
                 + b"".join(_step(9, BASES[where[t][0]] + where[t][1], 3)
                            for t in (3, 1)) + b"\xff\xff\0")
    bodies[7] = b"\x02\x00\x00\x01"
    at = STEPS
    u2[INDEX:INDEX + 3] = b"\xff\xff\xff"
    for t, body in sorted(bodies.items()):
        u2[INDEX + 3 * t:INDEX + 3 * t + 3] = at.to_bytes(3, "big")
        u2[at:at + len(body)] = body
        at += len(body)
    u2[catalog:catalog + 0x48] = bytes(0x48)
    for n in (3, 4):
        _set_sum(chips[n], 0x1234 * n & 0xffff)
    for i, n in enumerate(BASES):
        u2[catalog + 6 * i:catalog + 6 * i + 6] = b"".join(
            v.to_bytes(2, "big") for v in (
                SIZE >> 12, BASES[n] >> 12,
                0 if n == 2 else dcs_chips.sums(chips[n])))
    u2[catalog + 0x40:catalog + 0x48] = (
        INDEX.to_bytes(3, "big") + bytes(3) + (8).to_bytes(2, "big"))
    _set_sum(u2, 0)
    return {n: bytes(c) for n, c in chips.items()}


def _zip(path, chips, names=NAMES):
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("afm_113b.bin", b"\x11" * 0x80000)
        for n, data in chips.items():
            z.writestr(names[n], data)
        z.writestr("readme.txt", b"hello")
    return str(path)


@pytest.fixture(scope="module")
def made():
    return _make()


@pytest.fixture(scope="module")
def tight():
    return _make(fill=400)


def _files(chips):
    return [(NAMES[n], len(d), d) for n, d in chips.items()]


class _Run:
    def __init__(self, make, *args, **kw):
        self.log, self.end = [], []
        make(*args, lambda text, *_a: self.log.append(text),
             lambda *_a: None, lambda *_a: None,
             lambda ok, text, *_a: self.end.append((ok, text)), **kw).run()
        self.ok, self.text = self.end[-1]
        self.said = "\n".join(self.log)


def _project(tmp_path, chips):
    """The zip, and a project with its sounds as Extract leaves them."""
    from pinball_decryptor.core.checksums import generate_checksums
    src, project = _zip(tmp_path / "afm_113b.zip", chips), tmp_path / "proj"
    game = project / "attack_from_mars"
    (game / "roms").mkdir(parents=True)
    for n, data in chips.items():
        (game / "roms" / NAMES[n]).write_bytes(data)

    class Pipe:
        def __getattr__(self, name):
            return lambda *_a, **_k: None
    count = dcs_pipeline.extract_sounds(Pipe(), dcs_chips.read(src),
                                        str(game))
    assert count == len(SOUNDS)
    generate_checksums(str(project))
    return src, project


def _wav(project, track):
    found = [p for p in (project / AUDIO).iterdir()
             if p.name.endswith("_track%04x.wav" % track)]
    assert len(found) == 1
    return found[0]


def _save(path, pcm, rate=dcs95.RATE):
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(np.asarray(pcm, np.int16).tobytes())


def _heard(chip_set, sound):
    data = chip_set.chips[sound.chip].data
    return dcs95.decode(data[sound.offset:]).astype(float)


def _alike(a, b):
    n = min(len(a), len(b))
    return np.corrcoef(a[:n], np.asarray(b[:n], float))[0, 1]


# -- reading ----------------------------------------------------------------

@pytest.mark.parametrize("catalog", [0x4000, 0x6000])
def test_reads_both_boards(catalog):
    got = dcs_chips.read(_files(_make(catalog)))
    assert got.catalog == catalog and sorted(got.chips) == [2, 3, 4]
    sounds = got.sounds()
    assert [s.frames for s in sounds] == [40, 60, 30, 50, 20]
    assert sounds[0].tracks == [1, 6] and len(sounds[0].refs) == 2
    assert sounds[0].stem == "u2_009000_track0001"
    assert all(s.whole for s in sounds) and got.unread == 0


def test_chips_are_told_by_their_checksums_not_their_names(made):
    swapped = [("a", SIZE, made[4]), ("b", SIZE, made[2]),
               ("c", SIZE, made[3])]
    got = dcs_chips.read(swapped)
    assert [got.chips[n].name for n in (2, 3, 4)] == ["b", "c", "a"]


def test_a_missing_or_damaged_chip_is_named(made):
    with pytest.raises(dcs_chips.ChipError, match="U4 is missing or damaged"):
        dcs_chips.read(_files({n: made[n] for n in (2, 3)}))
    bad = bytearray(made[3])
    bad[5] ^= 1
    with pytest.raises(dcs_chips.ChipError, match="U3 is missing or damaged"):
        dcs_chips.read(_files({**made, 3: bytes(bad)}))
    bad = bytearray(made[2])
    bad[0x100] ^= 1
    with pytest.raises(dcs_chips.ChipError, match="damaged"):
        dcs_chips.read(_files({**made, 2: bytes(bad)}))


def test_other_games_are_turned_down(tmp_path):
    with pytest.raises(dcs_chips.NoDcs, match="1993 to 1998"):
        dcs_chips.read([("x.rom", SIZE, b"\xff" * SIZE)])
    with pytest.raises(dcs_chips.OldProgram, match="Indiana Jones"):
        dcs_chips.read(_files(_make(program=b"\0" * 16)))
    junk = tmp_path / "junk.zip"
    junk.write_bytes(b"no zip")
    assert not dcs_chips.has_dcs(str(junk))
    with pytest.raises(dcs_chips.ChipError, match="can't be read"):
        dcs_chips.read(str(junk))


def test_a_header_stays_inside_the_boards_window():
    assert dcs_chips.header_fits(0) and dcs_chips.header_fits(0x800 - 18)
    assert not dcs_chips.header_fits(0x800 - 16)
    assert not dcs_chips.header_fits(0x801)


# -- writing ----------------------------------------------------------------

def _write(src, project, tmp_path):
    out = tmp_path / "out" / "afm_113b.zip"
    out.parent.mkdir(exist_ok=True)
    return _Run(dcs_pipeline.WritePipeline, src, str(project), str(out)), out


def _check_set(src, out, changed):
    """The written zip against the original: names, sizes, sums, and all but
    the *changed* tracks byte for byte.  ``{track: (old, new)}``."""
    with zipfile.ZipFile(src) as a, zipfile.ZipFile(out) as b:
        assert ([(i.filename, i.file_size) for i in a.infolist()]
                == [(i.filename, i.file_size) for i in b.infolist()])
        for name in ("afm_113b.bin", "readme.txt"):
            assert a.read(name) == b.read(name)
    old, new = dcs_chips.read(src), dcs_chips.read(str(out))
    assert [dcs_chips.sums(c.data) for c in new.chips.values()] == [
        dcs_chips.sums(c.data) for c in old.chips.values()]
    pairs, by_ref = {}, {s.refs[0]: s for s in new.sounds()}
    for s in old.sounds():
        t = by_ref[s.refs[0]]
        assert (t.refs, t.frames, t.tracks) == (s.refs, s.frames, s.tracks)
        assert dcs_chips.header_fits(t.offset)
        pairs[s.tracks[0]] = s, t
        if s.tracks[0] not in changed:
            assert t.key == s.key
            assert (new.chips[t.chip].data[t.offset:t.offset + t.size]
                    == old.chips[s.chip].data[s.offset:s.offset + s.size])
    return new, pairs


def test_replaced_sounds_are_on_the_chips(made, tmp_path):
    src, project = _project(tmp_path, made)
    want = {2: _tone(900, 60, 5000), 5: _tone(1100, 20, 5000)}
    for track, pcm in want.items():
        _save(_wav(project, track), pcm)
    run, out = _write(src, project, tmp_path)
    assert run.ok, run.text
    assert "Replaced 2 sound(s)" in run.text
    assert "afm_s3.l1 (256 KB)" in run.text and "afm_s2" not in run.text
    assert "Room left on the chips" in run.said
    new, pairs = _check_set(src, out, want)
    for track, pcm in want.items():
        assert _alike(_heard(new, pairs[track][1]), pcm) > 0.99


def test_a_bigger_sound_moves_and_every_track_follows(made, tmp_path):
    src, project = _project(tmp_path, made)
    hiss = _noise(30)                   # far more bytes than the tone it was
    _save(_wav(project, 3), hiss)
    run, out = _write(src, project, tmp_path)
    assert run.ok, run.text
    new, pairs = _check_set(src, out, {3})
    old, now = pairs[3]
    assert now.size > old.size and old.tracks == [3, 6]
    assert _alike(_heard(new, now), hiss) > 0.9
    # and a sound in the middle of a chip, which can't grow where it is
    _save(_wav(project, 2), _noise(60, 2))
    run, out = _write(src, project, tmp_path)
    assert run.ok, run.text
    new, pairs = _check_set(src, out, {2, 3})
    assert pairs[2][0].key != pairs[2][1].key
    assert "afm_s2.l1" in run.text      # the address is in U2
    assert _alike(_heard(new, pairs[2][1]), _noise(60, 2)) > 0.9


def test_full_chips_lower_the_quality_and_still_fit(tight, tmp_path):
    src, project = _project(tmp_path, tight)
    for track in (2, 3, 4):
        _save(_wav(project, track), _noise(SOUNDS[track][3], track))
    run, out = _write(src, project, tmp_path)
    assert run.ok, run.text
    assert "lower quality" in run.said
    new, pairs = _check_set(src, out, {2, 3, 4})
    for track in (2, 3, 4):
        assert _alike(_heard(new, pairs[track][1]),
                      _noise(SOUNDS[track][3], track)) > 0.1


def test_a_written_zip_can_be_changed_again(made, tmp_path):
    src, project = _project(tmp_path, made)
    _save(_wav(project, 2), _noise(60, 2))
    _run, out = _write(src, project, tmp_path)
    (tmp_path / "two").mkdir()
    again = tmp_path / "two"
    chips = {n: c.data for n, c in dcs_chips.read(str(out)).chips.items()}
    src2, project2 = _project(again, chips)
    _save(_wav(project2, 4), _tone(1300, 50, 5000))
    run, out2 = _write(src2, project2, again)
    assert run.ok, run.text
    new, pairs = _check_set(src2, out2, {4})
    assert _alike(_heard(new, pairs[4][1]), _tone(1300, 50)) > 0.99


def test_lengths_are_kept(made, tmp_path):
    src, project = _project(tmp_path, made)
    _save(_wav(project, 2), _tone(900, 90, 5000))
    _save(_wav(project, 4), _tone(900, 20, 5000))
    run, out = _write(src, project, tmp_path)
    assert run.ok, run.text
    assert "cut from" in run.said and "silence after" in run.said
    new, pairs = _check_set(src, out, {2, 4})
    assert np.abs(_heard(new, pairs[4][1])[25 * dcs95.FRAME:]).max() < 60


def test_nothing_changed_is_a_copy(made, tmp_path):
    src, project = _project(tmp_path, made)
    run, out = _write(src, project, tmp_path)
    assert run.ok and "No changed sounds" in run.text
    _check_set(src, out, {})


def test_a_project_without_sounds_says_what_to_do(made, tmp_path):
    src = _zip(tmp_path / "afm_113b.zip", made)
    (tmp_path / "proj").mkdir()
    run, out = _write(src, tmp_path / "proj", tmp_path)
    assert not run.ok and "Extract the game again" in run.text
    assert not out.exists()


def test_revert_puts_the_original_back(made, tmp_path):
    src, project = _project(tmp_path, made)
    path = _wav(project, 2)
    first = path.read_bytes()
    _save(path, _tone(900, 60))
    run = _Run(dcs_pipeline.RevertPipeline, src, str(project),
               ["%s/%s" % (AUDIO, path.name)])
    assert run.ok and run.text == "Restored 1 original sound(s)."
    assert path.read_bytes() == first


# -- the room note ----------------------------------------------------------

def test_the_room_note(made, tight, tmp_path):
    mfr = WilliamsManufacturer()
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    _src, project = _project(tmp_path / "a", made)

    def note(where, picks):
        return mfr.audio_room(str(where), picks, {}, lambda: False)
    first = note(project, {})
    assert first["text"].startswith("Room left: ") and first["kind"] == ""
    hiss = tmp_path / "hiss.wav"
    _save(hiss, _noise(60))
    less = note(project, {"%s/%s" % (AUDIO, _wav(project, 2).name):
                          str(hiss)})
    free = [float(n["text"].split()[2]) for n in (first, less)]
    assert free[1] < free[0]
    assert "The changed sound fits" in less["lines"][0]
    _src, full = _project(tmp_path / "b", tight)
    picks = {"%s/%s" % (AUDIO, _wav(full, t).name): str(hiss)
             for t in (2, 3, 4)}
    over = note(full, picks)
    assert over["kind"] == "warn" and over["text"].startswith("Chips full: ")
    assert mfr.audio_room(str(tmp_path / "none"), {}, {}, bool) is None
    # a maker without such chips says nothing
    assert registry.Manufacturer.audio_room(mfr, "", {}, {}, bool) is None


def test_the_room_note_finds_chips_in_a_folder_of_the_zip(made, tmp_path):
    _src, project = _project(tmp_path, made)
    roms = project / "attack_from_mars" / "roms"
    (roms / "sound").mkdir()
    for name in NAMES.values():
        (roms / name).rename(roms / "sound" / name)
    got = WilliamsManufacturer().audio_room(str(project), {}, {},
                                            lambda: False)
    assert got["text"].startswith("Room left: ")


def test_a_mod_pack_carries_the_sounds(made, tmp_path):
    from pinball_decryptor.core import modpack
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    _src, mine = _project(tmp_path / "a", made)
    src, theirs = _project(tmp_path / "b", made)
    _save(_wav(mine, 2), _tone(900, 60, 5000))
    pack = str(tmp_path / "pack.zip")
    modpack.export_mod_pack(str(mine), pack)
    modpack.import_mod_pack(pack, str(theirs))
    run, out = _write(src, theirs, tmp_path)
    assert run.ok and "Replaced 1 sound(s)" in run.text
    new, pairs = _check_set(src, out, {2})
    assert _alike(_heard(new, pairs[2][1]), _tone(900, 60)) > 0.99


def test_what_the_app_offers(made, tmp_path):
    mfr, (src, project) = WilliamsManufacturer(), _project(tmp_path, made)
    caps = mfr.capabilities
    assert caps.write and caps.replace_audio and caps.modpack
    assert mfr.write_output_ext() == ".zip" and not mfr.badge
    assert [os.path.normpath(p) for p in mfr.audio_slot_dirs(str(project))
            ] == [os.path.normpath(str(project / AUDIO))]
    assert mfr.audio_forces_length_match(str(project))
    assert mfr.audio_export_supported(src)
