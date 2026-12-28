"""PAD-2571: the sounds of the two Pinball 2000 games.  Every chip here is made
up: a few tones at made-up places, no byte of a real one."""

import os
import wave
import zipfile

import numpy as np
import pytest

from pinball_decryptor.core import registry
from pinball_decryptor.plugins.pinball2000 import (chips, dcs95, pipeline,
                                                   sound_lists)
from pinball_decryptor.plugins.pinball2000.manufacturer import \
    Pinball2000Manufacturer

U109_SOUNDS = {0x100: 40, 0x9000: 20}
U110_SOUNDS = {0x0: 30}
FLASH_SOUND = 0x20000
PLAYED = 0x11000                    # a U109 sound only the flash's index knows


def _tone(hz, frames, loud=6000):
    t = np.arange(frames * dcs95.FRAME) / dcs95.RATE
    return (loud * np.sin(2 * np.pi * hz * t)).astype(np.int16)


def _put(chip, at, hz, frames):
    packed = dcs95.encode(_tone(hz, frames), frames, 60 * frames + 64)
    chip[at:at + len(packed)] = packed


def _flash(addresses):
    """A flash with one track per address."""
    data = bytearray(b"\xff" * chips.SIZES["flash"])
    at, count = 0x10040, len(addresses) + 1
    table = at + 8
    data[at:at + 3] = table.to_bytes(3, "big")
    data[at + 6:at + 8] = count.to_bytes(2, "big")
    data[table:table + 3] = b"\xff\xff\xff"            # an unused number
    track = table + 3 * count
    for i, address in enumerate(addresses, 1):
        data[table + 3 * i:table + 3 * i + 3] = track.to_bytes(3, "big")
        body = (b"\x01\x00" + b"\x00\x00\x01" + b"\x00"
                + address.to_bytes(3, "big") + b"\x01" + b"\x00\x00\x00")
        data[track:track + len(body)] = body
        track += len(body)
    return data


@pytest.fixture(scope="module")
def made():
    u109 = bytearray(b"\xff" * chips.SIZES["u109"])
    u110 = bytearray(b"\xff" * chips.SIZES["u110"])
    for n, (at, frames) in enumerate(U109_SOUNDS.items()):
        _put(u109, at, 300 + 100 * n, frames)
    _put(u109, PLAYED, 700, 16)
    for at, frames in U110_SOUNDS.items():
        _put(u110, at, 500, frames)
    flash = _flash([0x400000 + a for a in list(U109_SOUNDS) + [PLAYED]]
                   + [0x800000 + a for a in U110_SOUNDS] + [FLASH_SOUND])
    _put(flash, FLASH_SOUND, 900, 25)
    return {"flash": bytes(flash), "u109": bytes(u109), "u110": bytes(u110)}


@pytest.fixture(autouse=True)
def one_process(monkeypatch):
    monkeypatch.setattr(pipeline, "_processes", lambda jobs: 1)
    monkeypatch.setattr(chips, "KNOWN", {
        ("rfm", "u109"): U109_SOUNDS, ("rfm", "u110"): U110_SOUNDS,
        ("swe1", "u109"): {0x33: 5000}, ("swe1", "u110"): {0x35: 5001}})


@pytest.fixture
def zipped(tmp_path, made):
    path = str(tmp_path / "chips.zip")
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("snd/u100.rom", chips.swapped(made["flash"]))
        z.writestr("snd/u109.bin", chips.swapped(made["u109"]))
        z.writestr("snd/u110.bin", made["u110"])        # the other byte order
        z.writestr("notes.txt", "mine")
    return path


def _run(cls, *args):
    log, done = [], []
    cls(*args, lambda text, level="info": log.append(text), lambda *a: None,
        lambda *a: None, lambda ok, text: done.append((ok, text))).run()
    assert len(done) == 1
    return done[0][0], done[0][1], "\n".join(log)


def _wav(path, pcm, rate=dcs95.RATE, channels=1):
    with wave.open(str(path), "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(np.repeat(pcm, channels).astype("<i2").tobytes())


def _hz(pcm):
    spec = np.abs(np.fft.rfft(pcm * np.hanning(len(pcm))))
    return spec.argmax() * dcs95.RATE / len(pcm)


@pytest.mark.parametrize("room", [200, 600, 3000])
def test_a_packed_sound_fits_and_keeps_its_length(room):
    packed = dcs95.encode(_tone(440, 40), 40, room)
    assert len(packed) <= room
    assert dcs95.frames_of(packed) == 40
    assert dcs95.size_of(packed) == len(packed)
    assert len(dcs95.decode(packed)) == 40 * dcs95.FRAME


def test_a_packed_tone_sounds_like_the_tone():
    want = _tone(440, 40)
    got = dcs95.decode(dcs95.encode(want, 40, 4000)).astype(float)
    assert abs(_hz(got) - 440) < 5
    noise = got - want
    assert 10 * np.log10((want.astype(float) ** 2).mean()
                         / (noise ** 2).mean()) > 20


def test_noise_and_silence_fit_too():
    rng = np.random.default_rng(1)
    loud = rng.integers(-32768, 32767, 30 * dcs95.FRAME).astype(np.int16)
    for pcm in (loud, np.zeros(30 * dcs95.FRAME, np.int16), loud[:100]):
        packed = dcs95.encode(pcm, 30, 400)
        assert len(packed) <= 400
        assert len(dcs95.decode(packed)) == 30 * dcs95.FRAME


def test_the_listed_sounds_lie_inside_their_chip():
    for text in (sound_lists.RFM_U109, sound_lists.RFM_U110,
                 sound_lists.SWE1_U109, sound_lists.SWE1_U110):
        listed = chips._list_of(text)
        assert len(listed) > 100
        assert max(listed) < chips.SIZES["u109"]
        assert min(listed.values()) > 0


def test_a_zip_gives_every_sound_of_the_three_chips(zipped):
    found = chips.read(zipped)
    assert found.game == "rfm" and set(found.chips) == set(chips.BASES)
    assert [(s.kind, s.offset, s.frames) for s in found.sounds()] == [
        ("flash", FLASH_SOUND, 25), ("u109", 0x100, 40), ("u109", 0x9000, 20),
        ("u109", PLAYED, 16), ("u110", 0, 30)]


def test_without_the_flash_the_listed_sounds_are_found(tmp_path, made):
    (tmp_path / "a.bin").write_bytes(made["u109"])
    found = chips.read(str(tmp_path / "a.bin"))
    assert [s.offset for s in found.sounds()] == sorted(U109_SOUNDS)


def test_a_loose_dump_brings_its_neighbours(tmp_path, made):
    for kind, data in made.items():
        (tmp_path / (kind + ".rom")).write_bytes(data)
    assert set(chips.read(str(tmp_path / "u110.rom")).chips) == set(made)


def test_other_files_are_refused_plainly(tmp_path):
    other = tmp_path / "game.bin"
    other.write_bytes(b"\x12\x34" * 0x200000)
    for path in (other, tmp_path / "missing.zip"):
        with pytest.raises(chips.ChipError):
            chips.read(str(path))
        assert Pinball2000Manufacturer().detect(str(path)) is None


def test_both_games_in_one_zip_are_refused(tmp_path, made, monkeypatch):
    other = bytearray(b"\xff" * chips.SIZES["u109"])
    _put(other, 0x33, 400, 12)
    chips.KNOWN["swe1", "u109"] = {0x33: 12}
    path = tmp_path / "both.zip"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("a.bin", made["u109"])
        z.writestr("b.bin", bytes(other))
    with pytest.raises(chips.ChipError, match="both games"):
        chips.read(str(path))


def test_replacing_a_sound_keeps_the_sums_and_the_rest(made):
    data = bytearray(made["u109"])
    sound = chips.Sound("u109", 0x9000, 20)
    room = dcs95.size_of(data, 0x9000)
    chips.replace(data, sound, _tone(1200, 20))
    assert chips.sums(data) == chips.sums(made["u109"])
    assert data[:0x9000] == made["u109"][:0x9000]
    assert data[0x9000 + room:] == made["u109"][0x9000 + room:]
    assert abs(_hz(dcs95.decode(data, 0x9000).astype(float)) - 1200) < 10


def test_extract_edit_write_revert(tmp_path, zipped, made):
    proj, out = str(tmp_path / "proj"), str(tmp_path / "out.zip")
    ok, text, _log = _run(pipeline.ExtractPipeline, zipped, proj)
    assert ok and "5 sounds" in text
    assert sorted(os.listdir(os.path.join(proj, "audio"))) == [
        "flash_020000.wav", "u109_000100.wav", "u109_009000.wav",
        "u109_011000.wav", "u110_000000.wav"]

    # nothing changed: the same chips
    ok, text, _log = _run(pipeline.WritePipeline, zipped, proj, out)
    assert ok and "No changed sounds" in text
    with zipfile.ZipFile(zipped) as a, zipfile.ZipFile(out) as b:
        assert a.namelist() == b.namelist()
        assert all(a.read(n) == b.read(n) for n in a.namelist())

    # one sound, longer than its place, stereo, another rate
    wav = os.path.join(proj, "audio", "u109_000100.wav")
    t = np.arange(44100) / 44100
    _wav(wav, 9000 * np.sin(2 * np.pi * 1000 * t), 44100, 2)
    ok, text, log = _run(pipeline.WritePipeline, zipped, proj, out)
    assert ok and "Replaced 1 sound(s)" in text
    assert "Chips to burn: snd/u109.bin" in text and "cut from 1.0 s" in log
    with zipfile.ZipFile(zipped) as a, zipfile.ZipFile(out) as b:
        assert [n for n in a.namelist() if a.read(n) != b.read(n)] \
            == ["snd/u109.bin"]
    new = chips.read(out).chips["u109"].data
    assert chips.sums(new) == chips.sums(made["u109"])
    assert abs(_hz(dcs95.decode(new, 0x100).astype(float)) - 1000) < 10

    # and back
    ok, text, _log = _run(pipeline.RevertPipeline, zipped, proj,
                          ["audio/u109_000100.wav"])
    assert ok and "Restored 1" in text
    assert pipeline.changed_wavs(proj, print) == {}


def test_loose_chips_are_written_to_a_zip(tmp_path, made):
    src = tmp_path / "src"
    src.mkdir()
    for kind in ("u109", "u110"):
        (src / (kind + ".bin")).write_bytes(chips.swapped(made[kind]))
    proj, out = str(tmp_path / "proj"), str(tmp_path / "out.zip")
    assert _run(pipeline.ExtractPipeline, str(src / "u109.bin"), proj)[0]
    _wav(os.path.join(proj, "audio", "u110_000000.wav"), _tone(800, 30))
    ok, text, _log = _run(pipeline.WritePipeline, str(src / "u109.bin"), proj,
                          out)
    assert ok and "u110.bin" in text
    with zipfile.ZipFile(out) as z:
        assert sorted(z.namelist()) == ["u109.bin", "u110.bin"]
        assert z.read("u109.bin") == (src / "u109.bin").read_bytes()
        assert len(z.read("u110.bin")) == chips.SIZES["u110"]


def test_a_wav_that_cannot_be_read_leaves_the_original(tmp_path, zipped):
    proj, out = str(tmp_path / "proj"), str(tmp_path / "out.zip")
    assert _run(pipeline.ExtractPipeline, zipped, proj)[0]
    with open(os.path.join(proj, "audio", "u110_000000.wav"), "wb") as f:
        f.write(b"no wav")
    ok, text, log = _run(pipeline.WritePipeline, zipped, proj, out)
    assert ok and "1 left out" in text and "original sound stays" in log


def test_the_maker_is_registered_and_claims_only_its_own(zipped):
    makers = {m.key: m for m in registry.all_manufacturers()}
    assert makers["pinball2000"].detect(zipped).key == "rfm"
    for key in ("williams", "data_east", "sega", "capcom", "cgc"):
        assert makers[key].detect(zipped) is None, key


# ------------------------------------------- a sound that ends too soon
def _said_longer(data, at, more):
    out = bytearray(data)
    frames = dcs95.frames_of(out, at) + more
    out[at:at + 2] = frames.to_bytes(2, "big")
    return bytes(out)


@pytest.mark.parametrize("more", [1, 2, 5, 60])
@pytest.mark.parametrize("behind", [b"", b"\0" * 400, b"\xff" * 400])
def test_a_sound_with_too_little_data_keeps_what_is_there(more, behind):
    whole = dcs95.encode(_tone(440, 40), 40, 2400)
    pcm, good = dcs95.decode_part(_said_longer(whole, 0, more) + behind)
    assert 40 <= good < 40 + more or (good == 40 + more and behind)
    assert len(pcm) == (40 + more) * dcs95.FRAME
    same = 40 * dcs95.FRAME
    assert np.array_equal(pcm[:same], dcs95.decode(whole)[:same])
    if good == 40:
        assert dcs95.size_of(_said_longer(whole, 0, more)) == len(whole)
        assert not pcm[same + 16:].any()


def test_a_sound_damaged_from_its_start_is_an_error():
    whole = dcs95.encode(_tone(440, 40), 40, 2400)
    with pytest.raises(dcs95.DcsError, match="damaged"):
        dcs95.decode(whole[:dcs95.HEADER + 3])


@pytest.fixture
def long_sounds(tmp_path, made):
    """Two sounds with a wrong length: one just, one by far."""
    end = FLASH_SOUND + dcs95.size_of(made["flash"], FLASH_SOUND)
    flash = _flash([0x400100, 0x400000 + PLAYED, FLASH_SOUND, end])
    _put(flash, FLASH_SOUND, 900, 25)
    _put(flash, end, 600, 10)               # the next sound, right behind it
    flash = _said_longer(flash, FLASH_SOUND, 5)
    u109 = bytearray(_said_longer(made["u109"], 0x9000, 100))
    end = 0x9000 + dcs95.size_of(made["u109"], 0x9000)
    u109[end:end + 4000] = np.random.default_rng(1).bytes(4000)
    u109 = bytes(u109)
    chips.KNOWN["rfm", "u109"] = {0x100: 40, 0x9000: 120}
    path = str(tmp_path / "long.zip")
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("28f800.rom", chips.swapped(flash))
        z.writestr("u109.rom", chips.swapped(u109))
        z.writestr("u110.rom", chips.swapped(made["u110"]))
    return path, {"flash": flash, "u109": u109}


def test_extract_and_write_with_sounds_that_end_early(tmp_path, long_sounds):
    path, data = long_sounds
    proj, out = str(tmp_path / "proj"), str(tmp_path / "out.zip")
    ok, text, log = _run(pipeline.ExtractPipeline, path, proj)
    assert ok and "6 sounds" in text and "could not" not in text
    assert "can't be decoded" not in log
    assert "1 sound ends just before the length the chip gives" in log
    assert "audio/u109_009000.wav: only the first 0." in log
    assert "of its 0.9 seconds" in log

    wav = os.path.join(proj, "audio", "flash_020000.wav")
    with wave.open(wav) as w:
        assert w.getnframes() == 30 * dcs95.FRAME
    _wav(wav, _tone(1200, 30))
    assert _run(pipeline.WritePipeline, path, proj, out)[0]
    new, room = chips.read(out).chips["flash"].data, \
        dcs95.size_of(data["flash"], FLASH_SOUND)
    pcm, good = dcs95.decode_part(new, FLASH_SOUND)
    assert good == 30 and abs(_hz(pcm.astype(float)) - 1200) < 10
    assert new[:FLASH_SOUND] == data["flash"][:FLASH_SOUND]
    assert new[FLASH_SOUND + room:] == data["flash"][FLASH_SOUND + room:]
    assert chips.sums(new) == chips.sums(data["flash"])

    # and back: the same WAV Extract made
    rels = ["audio/flash_020000.wav", "audio/u109_009000.wav"]
    assert "Restored 2" in _run(pipeline.RevertPipeline, path, proj, rels)[1]
    assert pipeline.changed_wavs(proj, print) == {}


# ------------------------------------------------------ a game update
def _with_updates(path, made, flashes, parts=chips.UPDATE_PARTS, number="50070"):
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("28f800.rom", chips.swapped(made["flash"]))
        z.writestr("u109.rom", chips.swapped(made["u109"]))
        for version, flash in flashes.items():
            for part in parts:
                z.writestr("up/pin2000_%s_%s_%s.rom" % (number, version, part),
                           version + part)
            z.writestr("up/pin2000_%s_%s_sf.rom" % (number, version),
                       chips.swapped(flash))
    return str(path)


def test_the_flash_of_the_newest_whole_update_is_used(tmp_path, made):
    old, new = (_said_longer(made["flash"], FLASH_SOUND, n) for n in (1, 2))
    path = _with_updates(tmp_path / "u.zip", made, {"0150": old, "0160": new})
    assert chips.game_update(path, "rfm")[0] == "0160"
    assert chips.game_update(path, "swe1") is None
    assert chips.read(path).chips["flash"].name.endswith("_0160_sf.rom")
    path = _with_updates(tmp_path / "part.zip", made, {"0160": new},
                         parts=("game", "symbols"))
    assert chips.game_update(path, "rfm") is None
    assert chips.read(path).chips["flash"].name == "28f800.rom"
