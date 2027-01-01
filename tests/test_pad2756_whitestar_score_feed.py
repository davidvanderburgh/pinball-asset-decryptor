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


#: the made-up game's high score page
PPTR, RPTR, TYPING, TIMER, COUNT, BUF, CHAMPION = 0x0700, 0x0702, 0x0704, 0x0706, 0x0708, 0x0710, 0x0721
PAGES = {"far": 0x18400, "walk": 0x18440, "rank": 0x18480, "limit": 0x184C0, "pause": 0x18500, "champ": 0x18540, "end": 0x18580}


#: and what its "Send scores?" needs (PAD-2823): the page's music, the display's mailbox, the switches, the Start button
TUNE, QUEUE, SWITCHES, PRESS = 0xE490, 0x0616, 0x8F, 0x18800


def chip(room=True, window=False, pins=0xFE, pages=False, more=True, asks=True, mailbox=True, bank3=0x480):
    """A CPU chip with just the places the feed looks for, *pages* those of the initials and *more* room for them,
    *bank3* bytes of it. *asks*: its Start button asks whether someone is typing."""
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
    if pages:
        at(PAGES["far"], b"\x34\x01\xfd", 0x0730, b"\xbf", 0x0732, b"\x10\xbf", 0x0734, b"\x35\x02\xb7", 0x0736,
           b"\xae\xe4\x10\xae\x81\xa6\x80\xaf\xe4\xb1")
        at(PAGES["walk"], b"\x8e", 0x0740, b"\xbf", PPTR, b"\x8e", 0x0744, b"\xbf", RPTR, b"\xa6\x84\x27\x20\xb6", TYPING,
           b"\x8a\x10\xb7", TYPING, b"\xbd", 0x8600)
        at(PAGES["rank"], b"\xbe", RPTR, b"\xa6\x84\x4a\xc6\x0a\x3d\x8e", 0x0750, b"\x3a\x12\x23\xf0\x39")
        at(PAGES["limit"], b"\x8e\x99\x64\x12\x12\x12\x12\x12\xbf", TIMER, b"\x7f", COUNT, b"\x8e", BUF, b"\x86\x41\xb7")
        at(PAGES["pause"], b"\xbd", 0x8700, b"\x01\xb6", COUNT, b"\xb1", 0x0760, b"\x24")
        at(PAGES["champ"] - 16, b"\xb6", CHAMPION - 1, b"\x27\x20")
        at(PAGES["champ"], b"\xfc", BUF, b"\xfd", CHAMPION, b"\xb6", BUF + 2, b"\xb7")
        at(PAGES["end"], b"\xb6", TYPING, b"\x84\xef\xb7", TYPING)
        at(0x18600, b"\x86\x10\xbd", TUNE)
        if mailbox:
            at(0x18640, b"\x8e", QUEUE, b"\xe6\x84\x26\x10\x8e", QUEUE + 1, b"\xe6\x84\x27")
        at(0x18680, b"\xb6\x34\x00\x84\xfb\xaa\xe0\xc6\x02\xf7\x33\x00\x43\x97" + bytes([SWITCHES]))
        if asks:
            at(PRESS - 0xA0, b"\xb6", TYPING, b"\x85\x10")
        at(PRESS, b"\xb6", TYPING, b"\x85\x08\x10\x26\x00\x73\x85\x02\x26")
        if more:
            d[0xD000:0xD000 + bank3] = b"\xff" * bank3      # bank 3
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


def test_the_initials_are_asked_from_four_places_in_the_game():
    d = chip(pages=True)
    out, s = P.put_in(d, "x", "y", initials=True)
    n = s.pages.names
    assert (n["PPTR"], n["RPTR"], n["TYPING"], n["TIMER"], n["COUNT"], n["BUF"], n["CHAMP"], n["WHO"]) == (
        PPTR, RPTR, TYPING, TIMER, COUNT, BUF, CHAMPION, CHAMPION - 1)
    assert (n["FAR"], n["PAGE"], n["SLEEP"], n["TAIL"], n["WHOSE"]) == (0x8400, 0x8600, 0x8700, 0x8490, 0x8490)
    far = b"\xbd\x84\x00"                                   # every one a far call into the piece, in bank 3
    for i, (place, pad) in enumerate((("end", 2), ("rank", 0), ("champ", 0))):
        at = PAGES[place]
        assert out[at:at + 6 + pad] == far + (0x5001 + 3 * i).to_bytes(2, "big") + b"\x3b" + b"\x12" * pad
    assert out[PAGES["limit"] + 8:PAGES["limit"] + 14] == far + b"\x50\x0a\x3b"
    assert P.checksum_ok(out) and len(out) == P.SIZE


def question(out):
    """Where the piece that asks for the initials calls "Send scores?": its offset in *out*."""
    with open(P._FILE, encoding="utf-8") as f:
        call = json.load(f)["initials"]["ask"]["fixes"]["QUEST"][0][0] - 3
    return 0xD001 + call


def test_send_scores_is_asked_before_the_initials():
    out, s = P.put_in(chip(pages=True), "x", "y", initials=True)
    q = s.pages.question
    assert (q["TUNE"], q["TUNEN"], q["QUEUE"], q["START"], q["PRESS"]) == (TUNE, 0x10, QUEUE, SWITCHES + P.START, None)
    at = question(out)
    assert out[at:at + 3] == b"\xbd\x84\x00" and out[at + 5] == 0x3B
    asked = 0xC000 + int.from_bytes(out[at + 3:at + 5], "big") - 0x4000
    assert out[asked:asked + 5] == b"\x86\x10\xbd" + TUNE.to_bytes(2, "big")       # the page's music first
    assert b"SEND SCORES?PRESS START  NO     YES " in out[asked:asked + 400]
    assert out[PRESS:PRESS + 5] == b"\xb6" + TYPING.to_bytes(2, "big") + b"\x85\x08"  # Start is left alone


def test_start_answers_it_and_begins_no_game():
    """Austin Powers' Start button never asks whether someone is typing: it is made to."""
    typing = TYPING.to_bytes(2, "big")
    out, s = P.put_in(chip(pages=True, asks=False), "x", "y", initials=True)
    assert s.pages.question["PRESS"] == PRESS
    assert out[PRESS:PRESS + 1] == b"\xbd" and out[PRESS + 3:PRESS + 9] == b"\x12\x12\x10\x26\x00\x73"
    at = int.from_bytes(out[PRESS + 1:PRESS + 3], "big") - 0x8000 + P.FIXED
    assert out[at:at + 12] == b"\xb6" + typing + b"\x85\x10\x27\x02\x86\x02\x85\x08\x39"
    assert P.checksum_ok(out)
    feed = P.put_in(chip(pages=True, asks=False), "x", "y")[0]
    assert feed[PRESS:PRESS + 5] == b"\xb6" + typing + b"\x85\x08"                 # without the initials it is not


def test_without_room_or_its_places_the_initials_are_asked_right_away():
    for d in (chip(pages=True, bank3=0x300), chip(pages=True, mailbox=False)):
        # the feed itself goes to the largest gap of what is always there, and leaves too little of it
        out, _s = P.put_in(d, "x", "y", initials=True)
        at = question(out)
        assert out[at:at + 6] == b"\x12" * 6 and b"SEND SCORES?" not in out and P.checksum_ok(out)


def test_without_the_initials_the_page_is_left_alone():
    a, s = P.put_in(chip(pages=True), "x", "y")
    d = chip(pages=True)
    assert s.pages is None and a[0x18400:0x18600] == d[0x18400:0x18600]


def test_a_game_the_initials_do_not_fit_says_so(tmp_path):
    for d in (chip(), chip(pages=True, more=False)):         # no such page; no room left for it
        with pytest.raises(P.NoInitials):
            P.put_in(d, "x", "y", initials=True)
        rom = tmp_path / "lotr.zip"
        with zipfile.ZipFile(rom, "w") as z:
            z.writestr("lotrcpua.a00", d)
        assert F.feed_chip(str(rom), "Lord of the Rings", True)[0] == "lotrcpua.a00"
        with pytest.raises(ValueError) as e:
            F.feed_chip(str(rom), "Lord of the Rings", True, True)
        assert str(e.value) == F.NO_INITIALS and F.INITIALS_LABEL in F.NO_INITIALS


def test_names():
    d = b".. 10.00 .."
    assert F.names("Lord of the Rings", "roms/LOTRCPUA.a00", d) == ("Lord of the Rings 10.00", "lotrcpua.a00")
    assert F.names("Lord of the Rings", "lotrcpua.900", d) == ("Lord of the Rings", "lotrcpua.900")


@pytest.fixture
def project(tmp_path):
    rom = tmp_path / "lotr.zip"
    with zipfile.ZipFile(rom, "w") as z:
        z.writestr("bios.u8", b"\x00" * P.SIZE)
        z.writestr("lotrcpua.a00", chip(pages=True))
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
    assert not F.initials_on(out) and "names" not in json.dumps(F.contract("http://x/"), default=str)
    without = F.for_write(out)(rom, "Lord of the Rings")[1]
    F.save_initials(out, True)
    assert F.initials_on(out) and write_settings._feed_whitestar(out).endswith(", players asked for their initials")
    assert P.checksum_ok(F.for_write(out)(rom, "Lord of the Rings")[1]) and F.for_write(out)(rom, "Lord of the Rings")[1] != without
    said = json.dumps(F.contract("http://x/", True), default=str)
    assert "names" in said and "player_score" in said and "the letter the page opens on" in said
    assert "Send scores?" in F.INITIALS_TIP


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
        asked = F.feed_chip(path, name, True, True)[1]                          # and with the initials
        assert P.checksum_ok(asked) and b"SEND SCORES?" in asked, path
        fits += 1
    assert fits


def test_the_relay_guide_shows_the_two_resistors():
    with open(os.path.join(os.path.dirname(P._FILE), "..", "score_relay", "README.md"), encoding="utf-8") as f:
        text = f.read()
    assert "J3 pin 11 ----[ 1 kOhm ]----+---- D7 (GPIO 13) of the ESP8266" in text and "do not ask for" not in text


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
