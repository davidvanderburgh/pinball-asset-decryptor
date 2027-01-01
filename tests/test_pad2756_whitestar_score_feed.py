"""PAD-2756: the score feed on Stern Whitestar: a small program Write puts into the CPU chip (U210), which makes a spare pin
of the driver board a serial output and sends each game's scores.

The program itself is played in PinMAME, not here; a small 6809 walk-through would only repeat it. PAD_WHITESTAR_ROMS, a
folder of ROM zips, adds a check of every one."""
import glob
import json
import os
import zipfile

import pytest

from pinball_decryptor.core import extract_source, live_pages
from pinball_decryptor.plugins.pinmame_classic import sound_pipeline
from pinball_decryptor.plugins.stern import whitestar_feed_patch as P
from pinball_decryptor.plugins.stern import whitestar_score_feed as F
from pinball_decryptor.plugins.stern.manufacturer import SternManufacturer, _WHITESTAR_CAPS, _whitestar_name
from pinball_decryptor.webui import write_settings

ROMS = os.environ.get("PAD_WHITESTAR_ROMS", "")
SCORES, CUR, SHADOW, HANDLER = 0x165B, 0x036A, 0x0245, 0xA7C2


def chip(room=True, window=False, pins=0xFE):
    """A CPU chip with just the places the feed looks for."""
    d = bytearray(b"\x12" * P.SIZE)

    def at(i, *parts):
        b = b"".join(p if isinstance(p, bytes) else p.to_bytes(2, "big") for p in parts)
        d[i:i + len(b)] = b
    at(0x1000, b"\x86\x05\x3d\xc3", SCORES)
    at(0x1100, b"\x8e", SCORES, b"\xb6", CUR, b"\x27\x10\x4a\xc6\x05\x3d\x3a\xbf", 0x0400)
    at(0x18100, b"\x86" + bytes([pins]) + b"\xb7\x20\x0b\xb7", SHADOW, b"10.00")
    at(0x18000 + HANDLER - 0x8000, b"\x34\x36")
    at(0x18200, b"\xb6", 0x0243, b"\x84\x3f\x8a\x38\xb7\x32\x00")
    at(0x18240, b"\xb6", 0x0244, b"\x84\x80\xba", 0x0243, b"\xb7\x32\x00\x39")
    if room:
        d[0x1F800:0x1FC00] = b"\xff" * 0x400
    if window:
        d[0x9000:0x9400] = b"\xff" * 0x400                  # bank 2
        d[0x1F000:0x1F030] = b"\xff" * 0x30
    at(P.FIRQ, HANDLER)
    d[P.SUM + 1] = 0xFF
    # the sum's high byte is in the sum too: filler makes the low byte 0xFF, as Stern's own ADJUST does
    for top in range(256):
        d[P.SUM] = top
        d[P.ADJUST] = 0
        need = (top << 8 | 0xFF) - sum(d) & 0xFFFF
        if need < 256:
            d[P.ADJUST] = need
            break
        if need < 0x100 * 200:
            for i in range(0x2000, 0x2000 + 250):
                more = min(need, 0xFF - d[i])
                d[i] += more
                need -= more
            if not need:
                break
    assert P.checksum_ok(d)
    return bytes(d)


def test_the_places_are_found_and_the_game_keeps_its_own_code():
    d = chip()
    out, s = P.put_in(d, "Lord of the Rings 10.00", "lotrcpua.a00")
    assert (s.scores, s.up, s.shadow, s.firq) == (SCORES, CUR, SHADOW, HANDLER)
    assert P.checksum_ok(out) and len(out) == P.SIZE
    entry = int.from_bytes(out[P.FIRQ:P.FIRQ + 2], "big") - 0x8000 + P.FIXED
    assert out[entry:entry + 2] == b"\x34\x76" and out[entry + 7:entry + 10] == b"\x7e" + HANDLER.to_bytes(2, "big")
    moved = [i for i in range(P.SIZE) if out[i] != d[i]]
    assert all(d[i] == 0xFF or i in (P.FIRQ, P.FIRQ + 1, P.ADJUST) for i in moved)
    assert b'"game":"Lord of the Rings 10.00","port":"lotrcpua.a00","game_number":\x81\x00' in out


def test_a_full_fixed_bank_puts_it_in_the_window():
    d = chip(room=False, window=True)
    out, _s = P.put_in(d, "x", "y")
    entry = int.from_bytes(out[P.FIRQ:P.FIRQ + 2], "big") - 0x8000 + P.FIXED
    stub = out[entry:entry + 33]
    both = b"\xb6\x02\x43\xba\x02\x44"
    assert stub.startswith(b"\x34\x76" + both + b"\x84\xf8\x8a\x02\xb7\x32\x00\xbd")       # shows bank 2
    assert both + b"\xb7\x32\x00\x35\x76\x7e" in stub and P.checksum_ok(out)                # and the game's own after
    assert int.from_bytes(stub[16:18], "big") == 0x4000 + 0x1001


def test_what_it_refuses():
    with pytest.raises(P.NoRoom):
        P.put_in(chip(room=False), "x", "y")
    with pytest.raises(P.NotFound):
        P.find(b"\xff" * P.SIZE)
    with pytest.raises(P.NotFound):
        P.find(chip()[:-1] + b"\x00")                       # a chip someone changed without its checksum


def test_a_game_that_uses_the_pin_itself_is_refused():
    with pytest.raises(P.PinUsed):
        P.find(chip(pins=0xC6))


def test_live_off_leaves_only_the_final_line():
    a, b = (P.put_in(chip(), "x", "y", live=live)[0] for live in (True, False))
    with open(P._FILE, encoding="utf-8") as f:
        made = json.load(f)
    code = bytes.fromhex(made["code"])
    assert len(made["live"]) == 3 and all(code[i] == 0x85 for i in made["live"])
    assert sum(x != y for x, y in zip(a, b)) >= 3


def test_names():
    d = b".. 10.00 .."
    assert F.names("Lord of the Rings", "roms/LOTRCPUA.a00", d) == ("Lord of the Rings 10.00", "lotrcpua.a00")
    assert F.names("Lord of the Rings", "lotrcpua.900", d) == ("Lord of the Rings", "lotrcpua.900")


@pytest.fixture
def project(tmp_path):
    rom = tmp_path / "lotr.zip"
    with zipfile.ZipFile(rom, "w") as z:
        z.writestr("bios.u8", b"\x00" * P.SIZE)
        z.writestr("lotrcpua.a00", chip())
        z.writestr("lotr-u7.101", b"\x01" * 0x10000)
    out = tmp_path / "LOTR"
    out.mkdir()
    extract_source.write_extract_source(str(out), str(rom))
    return str(out), str(rom)


def test_the_tick_the_list_and_the_page(project):
    out, rom = project
    assert F.project_title(out) == "lotrcpua.a00" and not F.title_refusal("lotrcpua.a00")
    assert F.title_refusal("") == F.NO_TITLE and F.for_write(out) is None
    mfr = type("M", (), {"capabilities": _WHITESTAR_CAPS, "key": "stern", "_era": "whitestar"})()
    assert live_pages.offered(mfr)
    F.save(out, True, "http://192.168.1.50:8080/scores")
    assert write_settings._feed_whitestar(out) == "Score feed: each game's final scores go to the relay"
    name, data = F.for_write(out)(rom, "Lord of the Rings")
    assert name == "lotrcpua.a00" and P.checksum_ok(data) and b"Lord of the Rings 10.00" in data
    F.save_live(out, True)
    assert "during the game" in write_settings._feed_whitestar(out)
    assert F.initials_on(out) is False
    assert '"names"' not in json.dumps(F.contract("http://x/"), default=str)


def test_write_changes_the_cpu_chip_alone(project, tmp_path, monkeypatch):
    out, rom = project
    F.save(out, True, "http://192.168.1.50:8080/scores")
    board = type("B", (), {"chips": {7: sound_pipeline.chips.Chip("lotr-u7.101", b"\x01" * 0x10000)},
                           "recordings": {}, "songs": lambda s: [], "sounds": lambda s: []})()
    monkeypatch.setattr(sound_pipeline.chips, "read_board", lambda p: board)
    monkeypatch.setattr(sound_pipeline.fit, "build", lambda *a: {})
    monkeypatch.setattr(sound_pipeline.fit, "check", lambda *a: None)
    monkeypatch.setattr("pinball_decryptor.plugins.stern.manufacturer._whitestar_name", lambda p: "Lord of the Rings")
    said = []
    made = str(tmp_path / "new.zip")
    mfr = SternManufacturer()
    mfr._era = "whitestar"
    mfr.make_write_pipeline(rom, out, made, lambda *a: None, lambda *a: None, lambda *a: None,
                            lambda ok, msg: said.append((ok, msg))).run()
    assert said and said[0][0], said
    assert "Chip to burn: lotrcpua.a00 (U210, 128 KB)" in said[0][1]
    with zipfile.ZipFile(made) as a, zipfile.ZipFile(rom) as b:
        assert [n for n in b.namelist() if a.read(n) != b.read(n)] == ["lotrcpua.a00"]


@pytest.mark.skipif(not ROMS, reason="PAD_WHITESTAR_ROMS is not set")
def test_every_real_game():
    fits = 0
    for path in sorted(glob.glob(os.path.join(ROMS, "*.zip"))):
        name = _whitestar_name(path)
        if not name:
            continue
        try:
            _chip, data = F.feed_chip(path, name, True)
        except ValueError as e:
            assert ("Ripley" in name and str(e) == F.NO_ROOM) or ("Monopoly" in name and str(e) == F.PIN_USED), \
                (path, str(e))
            continue
        assert P.checksum_ok(data)
        fits += 1
    assert fits


def test_the_relay_drops_noise_in_front_of_a_report():
    """Some games make noise on the pin at power-on, with or without a line break after it."""
    from pinball_decryptor.resources.score_relay import score_relay
    report = b'{"source":"PAD score feed","scores":[100]}'
    for noise in (b"\xff" * 840, b"\xff" * 5000, b"\xff" * 840 + b"\r\n"):
        for size in (1, 64, 9000):
            relay = score_relay.Relay("http://a/b", post=lambda *a: True, say=lambda text: None)
            data = noise + report + b"\n"
            for i in range(0, len(data), size):
                relay.take(data[i:i + size])
            assert relay.waiting == [report]
