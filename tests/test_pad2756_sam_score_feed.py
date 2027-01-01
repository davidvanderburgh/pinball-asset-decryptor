"""PAD-2756: the score feed on Stern SAM: a small program Write puts into the game file, which sends each game's scores
out of the CPU board's serial plug, and the relay beside the machine that posts them.

The program itself is played in PinMAME, not here. PAD_SAM_ROMS, a folder of Stern's own files, adds a check of every one."""
import glob
import hashlib
import http.server
import json
import os
import struct
import threading

import pytest

from pinball_decryptor.core import extract_source, live_pages, phone_page, trophies
from pinball_decryptor.plugins.pinmame_classic import sam, sam_sound
from pinball_decryptor.plugins.pinmame_classic.sam_games import SAM_GAME_DB
from pinball_decryptor.plugins.stern import pipeline, sam_audio
from pinball_decryptor.plugins.stern import sam_feed_patch as FP
from pinball_decryptor.plugins.stern import sam_score_feed as F
from pinball_decryptor.plugins.stern import spike1_score_feed as S1
from pinball_decryptor.webui import write_settings
from tests.test_stern_sam_audio import make_image
from tests.webui_harness import web_app

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ROMS = os.environ.get("PAD_SAM_ROMS", "")
SITES = dict(audit=0x1000, hsbuf=0x1100, hsdone=0x1200, match=0x1300, step=0x1400)
TABLE, DRAWN = 0x1500, 0x01002344                          # the page table's word for the initials page; its function
FIRST, SECOND = 0xE3A00001, 0xE3A01002                      # mov r0, #1 / mov r1, #2: they work anywhere


def _match(romset, exact=True):
    key = next(k for k, v in SAM_GAME_DB.items() if romset in v["romsets"])
    return sam.SamMatch(key, romset, "", exact, SAM_GAME_DB[key]["romsets"][romset][3])


def _image(size=0x900000):
    out = bytearray(b"\x11" * size)
    out[0x100000:0x110000] = b"\xff" * 0x10000              # the gap after the program
    for site in SITES.values():
        struct.pack_into("<2I", out, site, FIRST, SECOND)
    struct.pack_into("<I", out, TABLE, DRAWN)
    return out


@pytest.fixture
def found(monkeypatch):
    sites = FP.Sites(players=1, printf=0x04001000, fields=(0,) * 6, alphabets=(0, 0), hsbuf_reg=4,
                     table=TABLE, drawn=DRAWN, hooks=tuple(SITES.values()), **SITES)
    monkeypatch.setattr(FP, "find", lambda data: sites)
    return sites


@pytest.fixture
def project(tmp_path):
    out = tmp_path / "Metallica"
    out.mkdir()
    rom = tmp_path / "mtl_170.bin"
    rom.write_bytes(b"x")
    extract_source.write_extract_source(str(out), str(rom))
    return str(out)


# ---- the names in a report
@pytest.mark.parametrize("romset,game", [
    ("mtl_170", "Metallica 1.70"), ("potc_600as", "Pirates of the Caribbean 6.00"), ("wpt_140a", "World Poker Tour 14.0"),
    ("acd_168h", "AC/DC Limited Edition 1.68"), ("twenty4_150", "24 1.50")])
def test_a_game_is_named_with_its_version(romset, game):
    assert F.names(_match(romset)) == (game, romset)


def test_every_name_fits_the_program():
    for info in SAM_GAME_DB.values():
        for romset in info["romsets"]:
            game, port = F.names(_match(romset))
            assert game.isascii() and len(game) < 48 and len(port) < 16, (game, port)
            assert game[-1].isdigit() or "MOD" in game, game


def test_a_file_pinmame_does_not_know_gets_no_guessed_version():
    assert F.names(_match("mtl_170", exact=False)) == ("Metallica", "mtl")


def test_the_game_is_known_when_its_file_has_moved(project, tmp_path):
    (tmp_path / "mtl_170.bin").unlink()
    assert F.project_title(project) == "mtl" and not F.title_refusal("mtl")
    assert F.title_refusal(F.project_title(str(tmp_path))) == F.NO_TITLE


# ---- the program in the file
def test_the_program_was_built_from_its_source():
    text = b""
    for name in ("sam_feed.h", "sam_feed.c", "sam_ask.c", "sam_feed.ld"):
        with open(os.path.join(ROOT, "tools", "sam_feed", name), "rb") as f:
            text += f.read().replace(b"\r", b"")
    with open(os.path.join(os.path.dirname(FP.blob_path()), "source.sha256"), encoding="ascii") as f:
        assert f.read().strip() == hashlib.sha256(text).hexdigest(), "run tools/sam_feed/build.sh"


@pytest.mark.parametrize("initials,live,hooked", [
    (False, False, {"audit"}), (False, True, {"audit", "step"}),
    (True, False, {"audit", "hsbuf", "hsdone", "match"}), (True, True, set(SITES))])
def test_only_what_the_ticks_need_is_put_in(found, initials, live, hooked):
    image = _image()
    old = bytes(image)
    changes = FP.patch(image, "Metallica 1.70", "mtl_170", initials=initials, live=live)
    at = 0x100000 + 16
    size = os.path.getsize(FP.blob_path())
    asking = os.path.getsize(FP.blob_path("sam_ask.bin"))
    page, = struct.unpack_from("<I", image, TABLE)          # PAD-2822: "Send scores?" is a program of its own
    there = image.find(struct.pack("<I", FP.ASK_MAGIC))
    if initials:
        assert at + size <= there < page - 0x04000000 < there + asking
        # the page jumps on to the game's own initials page when no question is up
        assert struct.pack("<2I", FP.JUMP, DRAWN) in image[there:there + asking]
    else:
        assert page == DRAWN and there < 0
    for name, site in SITES.items():
        jump, to = struct.unpack_from("<2I", image, site)
        if name in hooked:
            assert jump == FP.JUMP and at <= to - 0x04000000 < at + size
        else:
            assert (jump, to) == (FIRST, SECOND)
    assert b"Metallica 1.70\0" in image[at:at + size] and b"mtl_170\0" in image[at:at + size]
    # nothing but what is listed changed, and the sums the file's checksums move by are right
    want = bytearray(old)
    for a, b, delta in changes:
        assert sum(image[a:b]) - sum(old[a:b]) == delta
        want[a:b] = image[a:b]
    assert want == image and len(changes) == 1 + len(hooked) + 2 * initials


def test_the_question_fits_family_guys_second_gap():
    """PAD-2822: Family Guy has two gaps, of 3300 and 2336 bytes: one program for each, starting 16 bytes in."""
    for name, room in (("sam_feed.bin", 3300), ("sam_feed_port.bin", 3300), ("sam_ask.bin", 2336)):
        assert os.path.getsize(FP.blob_path(name)) <= room - 16, name


@pytest.mark.parametrize("port,name,plays", [("wof_500", "sam_ask_tune.bin", 29), ("wof_500f", "sam_ask_tune.bin", 29),
                                             ("wof_300", "sam_ask.bin", 53), ("mtl_170", "sam_ask.bin", 53)])
def test_wheel_of_fortune_plays_a_tune_by_number(found, port, name, plays):
    """It has no high score music. The others play theirs for an event, here 53."""
    found.events = (53, 54)
    image = _image()
    FP.patch(image, "x", port, initials=True)
    there = image.find(struct.pack("<I", FP.ASK_MAGIC))
    head = struct.unpack_from(FP.ASK_HEAD, image, there)
    assert head[1] == os.path.getsize(FP.blob_path(name)) and head[-3:-1] == (plays, 54)


def test_the_question_goes_where_there_is_room_for_it(found):
    image = _image()
    image[0x100000:0x110000] = b"\x11" * 0x10000
    image[0x90000:0x90000 + 3300], image[0xA0000:0xA0000 + 2336] = b"\xff" * 3300, b"\xff" * 2336
    alone = bytearray(image)
    FP.patch(image, "Family Guy 12.0", "fg_1200al", initials=True, live=True)
    assert [image.find(struct.pack("<I", m)) >> 12 for m in (FP.MAGIC, FP.ASK_MAGIC)] == [0x90, 0xA0]
    alone[0xA0000:0xA0000 + 2336] = b"\x11" * 2336
    before = bytes(alone)
    with pytest.raises(FP.NotFound, match="no room"):
        FP.patch(alone, "Family Guy 12.0", "fg_1200al", initials=True)
    assert alone == before                                  # refused before anything is written


def test_a_file_with_the_feed_or_with_no_room_is_refused(found):
    image = _image()
    FP.patch(image, "Metallica 1.70", "mtl_170")
    with pytest.raises(FP.NotFound, match="already"):
        FP.patch(image, "Metallica 1.70", "mtl_170")
    with pytest.raises(FP.NotFound, match="no room"):
        FP.patch(bytearray(b"\x11" * 0x900000), "Metallica 1.70", "mtl_170")


def test_a_program_that_is_not_a_known_one_is_refused():
    with pytest.raises(FP.NotFound):
        FP.find(bytes(0x200000))


@pytest.mark.skipif(not ROMS, reason="PAD_SAM_ROMS is not set")
@pytest.mark.parametrize("path", sorted(glob.glob(os.path.join(ROMS, "*.[bBeE]*"))) if ROMS else [])
def test_it_goes_into_sterns_own_files(path):
    with open(path, "rb") as f:
        data = f.read()
    image, (game, port) = bytearray(data), F.names(sam.identify(path))
    changes = FP.patch(image, game, port, initials=True, live=True)
    assert len(changes) == 8 and len(image) == len(data)
    sam_sound.fix_checksums(image, changes, sam_sound.has_trailer(data))


# ---- Write
def _write(project, monkeypatch, rom, out, result=None):
    said = []
    if result is not None:
        monkeypatch.setattr(sam_audio, "write_image", lambda *a, **k: dict(
            {"audio": 0, "images": 0, "animations": 0, "text": 0, "feed": False, "skipped": []}, **result))
        monkeypatch.setattr(pipeline, "_sam_game_line", lambda path: "Metallica")
    pipeline.SamWritePipeline(rom, project, out, lambda *a: None, lambda *a: None, lambda *a: None,
                              lambda ok, msg: said.append((ok, msg))).run()
    return said[-1]


@pytest.mark.parametrize("result,says", [
    ({"feed": True}, "Wrote the score feed to "), ({"audio": 2, "feed": True}, "And the score feed."),
    ({"text": 3}, "Wrote 3 changed line(s) of display text to "),
    ({"audio": 1, "text": 3}, "And 3 changed line(s) of display text."), ({}, "is an unmodified copy of the original")])
def test_the_build_says_what_it_put_in(project, monkeypatch, result, says):
    ok, msg = _write(project, monkeypatch, "in.bin", "out.bin", result)
    assert ok and says in msg and ("unmodified" in msg) is (not result)


def test_the_tick_decides_what_write_does(tmp_path, monkeypatch):
    data = make_image()[0]
    monkeypatch.setattr(sam_audio, "read_image", lambda path: (bytes(data), _match("mtl_170")))
    project, out = tmp_path / "p", tmp_path / "out.bin"
    (project / "audio").mkdir(parents=True)
    calls = []
    monkeypatch.setattr(FP, "patch", lambda image, game, port, **kw: calls.append((game, port, kw)) or [])
    assert sam_audio.write_image("x", str(project), str(out))["feed"] is False and not calls
    assert out.read_bytes() == bytes(data)                  # off: byte for byte the original
    F.save(str(project), True, "http://192.168.1.50:8080/scores")
    F.save_live(str(project), True)
    assert sam_audio.write_image("x", str(project), str(out))["feed"] is True
    assert calls == [("Metallica 1.70", "mtl_170", {"initials": False, "live": True})]

    def refuse(*a, **k):
        raise FP.NotFound("the game's audits: not found")
    monkeypatch.setattr(FP, "patch", refuse)
    with pytest.raises(sam_audio.SamAudioError, match="Untick Score feed"):
        sam_audio.write_image("x", str(project), str(out))


# ---- the app
def test_the_network_tab_on_sam(tmp_path, project):
    with web_app(tmp_path, mfr="stern") as w:
        w.run(w.window.set_era, "sam")
        mfr = w.window.current_mfr
        assert live_pages.offered(mfr) and trophies.offered(mfr) and not phone_page.offered(mfr)
        net = w.window.service("network")
        assert net._online_missing("") == net.MISSING_SAM and net._online_missing(project) == ""
        modes = w.window.service("modes")
        assert modes._project_feed() is F
        F.save(project, True, "http://192.168.1.50:8080/scores")
        F.save_initials(project, True)
        w.run(modes._publish_feed, project)
        s, n = w.state("modes"), w.state("network")
        assert s["feed_shown"] and s["feed_serial"] and s["feed_tip"] == F.TIP and not s["feed_note_kind"]
        assert s["feed_initials"] and s["feed_sounds"] == [] and s["feed_lights"] is None
        assert n["sam"] and n["relay"] and not n["spike1"] and "serial plug" in n["intro"]
        assert write_settings.staged(mfr, project) == [
            ("Score feed: each game's final scores go to the relay, players asked for their initials", "Network")]


def test_the_tip_says_what_the_display_asks():
    assert "Send scores?" in F.INITIALS_TIP and "not sent" in F.INITIALS_TIP


def test_what_the_server_gets_is_described_for_sam():
    got = json.dumps(F.contract("http://192.168.1.50:8080/scores", True))
    assert "mtl_170" in got and "Spike 1" not in got and "Ghostbusters" not in got
    assert "Ghostbusters" in json.dumps(S1.contract("", True))


# ---- the relay
def _relay(dest):
    scope = {"__name__": "relay"}
    with open(os.path.join(dest, "score_relay.py"), encoding="utf-8") as f:
        exec(compile(f.read(), "score_relay.py", "exec"), scope)
    return scope


def test_the_saved_relay_has_the_address_and_the_machines_speed(tmp_path):
    url = "http://192.168.1.50:8080/scores"
    F.save_relay(str(tmp_path / "sam"), url)
    S1.save_relay(str(tmp_path / "s1"), url)
    a, b = _relay(tmp_path / "sam"), _relay(tmp_path / "s1")
    assert (a["URL"], a["BAUD"]) == (url, 57600) and (b["URL"], b["BAUD"]) == (url, 115200)
    text = (tmp_path / "sam" / "score_relay.py").read_text(encoding="utf-8")
    assert "termios.B115200" not in text                    # every port is opened at BAUD


def test_the_relay_posts_a_sam_report_that_comes_in_pieces(tmp_path):
    got = []

    class Server(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            got.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
            self.send_response(204)
            self.end_headers()

        def log_message(self, *a):
            pass

    server = http.server.HTTPServer(("127.0.0.1", 0), Server)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        F.save_relay(str(tmp_path))
        scope = _relay(tmp_path)
        relay = scope["Relay"]("http://127.0.0.1:%d/scores" % server.server_port, say=lambda *a: None)
        # the game's own console text comes down the same plug
        line = b"SAM boot\r\n" + json.dumps(F.SAMPLE).encode() + b"\r\n"
        for i in range(0, len(line), 7):
            relay.take(line[i:i + 7])
        assert relay.step(0)
    finally:
        server.shutdown()
        server.server_close()
    assert got == [F.SAMPLE]
