"""PAD-2712: Data East / Sega / Whitestar sounds read from the chips and written to new ones, on made-up chips."""
import os
import shutil
import wave
import zipfile

import numpy as np
import pytest

from pinball_decryptor.plugins.pinmame_classic import sound_chips as S, sound_fit as F, sound_pipeline as P

KINDS = ("bsmt", "bsmt-wide", "arm8", "arm18")
TABLES = {"arm18": (0x34, 0x634)}
SONG1, SONG2, SHARED, CALLOUT = 0x1200, 0x1300, 0x1400, 0x1500
SIZE = 0x20000


def word(v):
    return v.to_bytes(2, "big")


def noise(n, seed):
    """Signed bytes that are never one value for long."""
    t = np.arange(n)
    return (np.sin(t * (0.05 + seed * 0.03)) * 60 + np.random.default_rng(seed).integers(-20, 20, n)).astype(
        "i1").tobytes()


def record(kind, chip, start, size):
    """A record that plays *size* signed bytes from *start* of *chip* once."""
    if kind == "arm18":
        base = {37: 0x20400000, 21: 0x20400001, 36: 0x20600000, 17: 0x20600001}[chip]
        return b"".join(v.to_bytes(4, "big") for v in (start, start + size, start + size - 1, base)) + b"\x3c\x08"
    slot = (17, 21, 36, 37).index(chip)
    low, bank = start & 0xFFFF, start >> 16
    code = bank | slot << 3 if kind == "arm8" else bank | (slot & 3) << 3
    return word(low) + word(low + size) + word(low + size - 1) + bytes((0x3C, code))


def make(kind, full=False):
    """``[(name, bytes)]``: two songs, an effect that shares a sample with the second, a callout in table 1."""
    u7 = bytearray(b"\xff" * 0x10000)

    def put(at, raw):
        u7[at:at + len(raw)] = raw
        return at + len(raw)
    tables = TABLES.get(kind, (0x2C, 0x62C))
    put(0, bytes(tables[1] + 0x600))
    if kind.startswith("arm"):
        put(0, b"\x00\x0d")
        if kind == "arm18":
            put(8, b"NEWPATCH")
    else:
        table = b"\x86\x02\x3d\x8e%s\x30\x8b\xec\x84\x34\x06"
        put(0x8000, table % word(0x8800))
        put(0x8020, table % word(0x8100))
        put(0x8040, b"\x86\x06\x3d\xc3" + word(tables[0]))
        put(0x8050, b"\x86\x06\x3d\xc3" + word(tables[1]))
        for o in range(16):
            put(0x8100 + 2 * o, word(0x8200 if o < 2 else 0x8400))
        put(0x8200, (b"\x10\x83\xff\xf3" if kind == "bsmt-wide" else b"").ljust(200, b"\x12"))
        put(0x8400, b"\x86\x02\x3d\x8e" + word(0x8500))
        put(0x8500, word(0x8600) * 11 + word(0x8700) + b"\xff\xff")
    data = {17: bytearray(noise(SIZE, 1) if full else b"\xff" * SIZE), 36: bytearray(b"\xff" * 0x8000)}
    if full:
        data[36][:] = noise(0x8000, 2)
    where = {"a": (17, 0x100, 0x3000), "b": (17, 0x4000, 0x2000), "c": (36, 0x200, 0x2800)}
    recs, at = {}, 0x1600
    for i, (k, (chip, start, size)) in enumerate(where.items()):
        data[chip][start:start + size] = noise(size, 5 + i)
        recs[k] = at
        at = put(at, record(kind, chip, start, size))
    long = b"\x00\x60" if kind == "bsmt-wide" else b"\x60"

    def track(at, rec, note, back):
        end = put(at, b"\x0e\x64\x05" + word(recs[rec]) + b"\x09\x00\x01" + bytes((note,)) + long)
        put(end, b"\x02" + word(at) if back else b"\x0f")
        return at
    entries = {(0, 1): (1, SONG1, ("a", "a")), (0, 2): (1, SONG2, ("b",)), (0, 0x10): (2, SHARED, ("b",)),
               (1, 0x11): (2, CALLOUT, ("c",))}
    for (table, number), (type_, at, used) in entries.items():
        put(tables[table] + 6 * number, bytes((type_, 0)) + word((1 << len(used)) - 1) + word(at))
        for i, rec in enumerate(used):
            put(at + 2 * i, word(track(at + 0x20 + 0x20 * i, rec, 0x24 + 7 * i, type_ == 1)))
    return [("t.u7", bytes(u7)), ("t.u17", bytes(data[17])), ("t.u36", bytes(data[36])), ("tcpua.123", b"game" * 99)]


def board(kind, **kw):
    return S.read_board(make(kind, **kw))


def zipped(path, kind, **kw):
    with zipfile.ZipFile(path, "w") as z:
        for name, data in make(kind, **kw):
            z.writestr(name, data)
    return str(path)


def tone(path, seconds, hz=440, rate=22050):
    x = np.sin(np.arange(int(seconds * rate)) * hz * 2 * np.pi / rate) * 12000
    with wave.open(str(path), "wb") as w:
        w.setparams((1, 2, rate, 0, "NONE", ""))
        w.writeframes(x.astype("<i2").tobytes())


def run(cls, *args, **kw):
    log, done = [], []
    cls(*args, lambda t, level="info": log.append((level, t)), lambda i: None, lambda *a: None,
        lambda ok, text: done.append((ok, text)), **kw).run()
    return done[-1][0], done[-1][1], [t for _level, t in log]


@pytest.fixture(params=KINDS)
def project(request, tmp_path):
    src = zipped(tmp_path / "game.zip", request.param)
    out = tmp_path / "out"
    out.mkdir()
    ok, text, _log = run(P.ExtractPipeline, src, str(out), detect=lambda p: "Test game")
    assert ok, text
    return src, out, request.param


def files(out, kind):
    return sorted(os.listdir(out / "audio" / kind))


def write(src, out):
    return run(P.WritePipeline, src, str(out), str(out / "new.zip"), detect=lambda p: "Test game")


# ---------------------------------------------------------------- the reader
@pytest.mark.parametrize("kind", KINDS)
def test_reads_songs_sounds_and_their_records(kind):
    b = board(kind)
    assert b.clean, b.unknown
    assert [e.number for e in b.songs()] == [1, 2]
    assert len(b.recordings) == 3
    assert {(r.chip, r.start, r.size) for r in b.recordings.values()} == {
        (17, 0x100, 0x3000), (17, 0x4000, 0x2000), (36, 0x200, 0x2800)}
    assert b.wide.get(1, False) is (kind == "bsmt-wide")


def test_the_arm_board_counts_faster():
    assert board("arm8").ticks / board("bsmt").ticks == pytest.approx(1.0056)


def test_the_old_board_is_named(tmp_path):
    path = tmp_path / "tmnt.zip"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("tmntf7.rom", b"x" * 99)
    with pytest.raises(S.SoundChipError, match="older sound board"):
        S.read_board(str(path))


@pytest.mark.parametrize("fmt,least", [(S.PCM8, 35), (S.PCM16, 80), (S.ADPCM, 15), (S.IMA, 25)])
def test_formats_come_back(fmt, least):
    x = np.sin(np.arange(4000) * 0.12) * 20000
    y = np.asarray(S.decode(fmt, S.encode(fmt, x.astype(np.int16))), float)[:len(x)]
    y *= (x @ y) / (y @ y)
    assert 10 * np.log10((x ** 2).sum() / ((x - y) ** 2).sum()) > least


# ---------------------------------------------------------------- what is free
@pytest.mark.parametrize("kind", KINDS)
def test_a_shared_sample_stays_when_one_user_goes(kind):
    b = board(kind, full=True)
    one, two = b.songs()

    def free(songs):
        return {(a, z) for spans in F.free_samples(b, songs).values() for a, z in spans}
    assert any(a <= 0x140 and z >= 0x30C0 for a, z in free([one]))
    used = next(r for r in b.recordings.values() if r.start == 0x4000)
    left = F.free_samples(b, [one, two])[17]
    assert not any(a < used.end and z > used.start for a, z in left)


@pytest.mark.parametrize("kind", KINDS)
def test_too_long_is_refused_with_the_room(kind):
    b = board(kind)
    with pytest.raises(F.TooLong) as e:
        F.plan(b, {b.songs()[0]: 900.0})
    assert e.value.free > 1 and "Shorten it" in str(e.value)
    assert F.plan(b, {b.songs()[0]: 1.0}).rate == 24000


def test_the_song_that_makes_the_room_is_named(monkeypatch):
    b = board("bsmt")
    one, two = b.songs()
    monkeypatch.setattr(F, "free_samples", lambda _b, songs, kept=(): {17: [(0, 0xF000)] if two in songs else []})
    with pytest.raises(F.TooLong, match="Replace song 2 too, and there is room for") as e:
        F.plan(b, {one: 5.0})
    assert e.value.opener[0] == 2


def test_no_room_at_all_is_said_plainly():
    assert str(F.TooLong(1, 5.0, 0.0)).startswith("There is no free room on the sound chips for this song.")


# ---------------------------------------------------------------- the pipelines
def test_extract_lays_out_the_project(project):
    _src, out, _kind = project
    assert files(out, "songs") == ["song_001.wav", "song_002.wav"]
    assert len(files(out, "sounds")) + len(files(out, "instruments")) == 3
    assert (out / "audio" / "sounds.csv").is_file()


def test_write_changes_only_what_was_changed(project):
    src, out, _kind = project
    name = next(n for n in files(out, "sounds") if n.startswith("u36_000200"))
    tone(out / "audio" / "songs" / "song_001.wav", 2.0, 300)
    tone(out / "audio" / "sounds" / name, 0.1, 900)
    ok, text, log = write(src, out)
    assert ok, (text, log)
    old, new = S.read_board(src), S.read_board(str(out / "new.zip"))
    with zipfile.ZipFile(out / "new.zip") as z:
        assert [(i.filename, i.file_size) for i in z.infolist()] == [(n, len(d)) for n, d in make(_kind)]
        assert z.read("tcpua.123") == b"game" * 99
    # the callout: same place and size, new content
    a, b = ({r.stem: r for r in x.recordings.values()}["u36_000200"] for x in (old, new))
    assert (a.start, a.end) == (b.start, b.end) and old.raw(a) != new.raw(b)
    # the other song, and the sample it shares with an effect, as they were
    keep = next(r for r in old.recordings.values() if r.start == 0x4000)
    assert new.chips[17].data[0x4000:0x6000] == old.raw(keep)
    two, two_new = old.songs()[1], new.songs()[1]
    assert (two.ptr, two.mask) == (two_new.ptr, two_new.mask)
    # the new song: one voice that sounds like what went in
    song = new.songs()[0]
    assert bin(song.mask).count("1") == 1
    pcm = np.asarray(S.play(new, song, 1.5)[0], float)
    spectrum = np.abs(np.fft.rfft(pcm[2000:26000] * np.hanning(24000)))
    assert abs(spectrum.argmax() - 300) <= 2


def test_a_song_that_does_not_fit_stops_the_write(project):
    src, out, _kind = project
    tone(out / "audio" / "songs" / "song_001.wav", 200.0, rate=8000)
    room = P.room(str(out), {}, {}, lambda: False)
    assert room["kind"] == "err" and room["text"].startswith("Too long")
    ok, text, _log = write(src, out)
    assert not ok and "of room" in text
    assert not (out / "new.zip").exists()


def test_a_long_callout_is_said_in_the_room_line(project):
    _src, out, _kind = project
    name = next(n for n in files(out, "sounds") if n.startswith("u36"))
    tone(out / "audio" / "sounds" / name, 9.0)
    room = P.room(str(out), {}, {}, lambda: False)
    assert room["kind"] == "warn" and room["text"] == "1 sound will be cut"


def test_a_mod_pack_carries_the_sounds_to_another_project(project, tmp_path):
    from pinball_decryptor.core import modpack
    src, out, _kind = project
    other = tmp_path / "other"
    shutil.copytree(out, other)
    rels = ["audio/songs/song_001.wav",
            "audio/sounds/" + next(n for n in files(out, "sounds") if n.startswith("u36_000200"))]
    for rel in rels:
        tone(out / rel, 0.1, 900)
    modpack.export_mod_pack(str(out), str(tmp_path / "pack.zip"))
    result = modpack.import_mod_pack(str(tmp_path / "pack.zip"), str(other))
    assert sorted(result["applied"]) == rels
    assert all((out / r).read_bytes() == (other / r).read_bytes() for r in rels)
    ok, text, log = write(src, other)
    assert ok, (text, log)
    assert write(src, out)[0]
    assert (out / "new.zip").read_bytes() == (other / "new.zip").read_bytes()


def test_revert_brings_the_originals_back(project):
    src, out, _kind = project
    rels = ["audio/songs/song_002.wav", "audio/sounds/" + files(out, "sounds")[0]]
    was = [(out / r).read_bytes() for r in rels]
    for r in rels:
        tone(out / r, 0.5)
    ok, text, _log = run(P.RevertPipeline, src, str(out), rels, detect=lambda p: "Test game")
    assert ok, text
    assert [(out / r).read_bytes() for r in rels] == was


# ---------------------------------------------------------------- the makers
@pytest.mark.parametrize("key,era", [("data_east", ""), ("sega", ""), ("stern", "whitestar")])
def test_only_songs_may_grow(manufacturers_by_key, key, era):
    m = manufacturers_by_key[key]
    if era:
        m.set_era(era)
    try:
        assert m.capabilities.write and m.capabilities.replace_audio and m.capabilities.modpack
        assert m.write_output_ext() == ".zip" and m.audio_grows()
        assert m.audio_slot_grows("audio/songs/song_002.wav")
        assert not m.audio_slot_grows("audio/sounds/u36_000200.wav")
        assert m.audio_length_note() and m.write_build_button == "Build ROM zip"
    finally:
        if era:
            m.set_era("")
    assert m.audio_slot_grows("anything.wav") or key != "stern"
