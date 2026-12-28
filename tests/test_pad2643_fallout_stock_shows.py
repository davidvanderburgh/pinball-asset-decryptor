"""PAD-2643: Fallout's own expression light shows.

Fallout (Spike 3) keeps a show for each of seven songs, one set only, in rows of 24 bytes ``{u32 period, u32 frames,
u64 A, u64 B}`` whose pointers are relocations, and the request each row belongs to only in the code of a static
constructor (cab_stock._read_rows_a64). A frame with B is 184 RGB pixels: the 144 cabinet pixels, outer strips
included, then the 40 speaker lights in an order of their own; A alone (LE 0.81) is the 144 cabinet pixels. The program here is made up, with
the same shape; the library's card is read when it is here.
"""
import os
import re
import struct

import pytest

from pinball_decryptor.plugins.stern import cab_rec as CR, cab_shows as CS, cab_stock as ST, cab_words as CW
from pinball_decryptor.plugins.stern import mode_project as MP
from tests import stern_cards
from tests.test_pad646_light_shows import _node_run

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SDK = os.path.join(ROOT, "tools", "spike2_emu", "modes", "sdk")
PORTS = os.path.join(SDK, "ports", "spike3")
PORT = os.path.join(PORTS, "fallout_le-0.83.port")
TABS = os.path.join(ROOT, "pinball_decryptor", "webui", "static", "js", "tabs")
CARD = "fallout_le-0_83_0_spike3.Release.64G.sdcard-secure.raw"
REQS = [0xC4, 0xC5, 0xC7, 0xC6]

DYN, INIT, RELA, CODE, TABLE, DATA = 0x200, 0x300, 0x400, 0x1000, 0x2000, 0x3000
LIST = 0x5000000                                            # the game's list, past the file (bss)


def _read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def _adrp(rd, pc, va):
    d = (va >> 12) - (pc >> 12)
    return 0x90000000 | (d & 3) << 29 | ((d >> 2) & 0x7FFFF) << 5 | rd


def program(reqs=REQS, narrow=(), frames=120):
    """A 64-bit program of Fallout's shape: a constructor that makes a list of (request, its row) from *reqs*."""
    n = len(REQS)
    size = frames * ST.WIDE_PX * 3
    raw = bytearray(DATA + n * size)
    struct.pack_into("<4sBBB", raw, 0, b"\x7fELF", 2, 1, 1)
    struct.pack_into("<HHIQQQIHHHHHH", raw, 16, 3, 183, 1, 0, 64, 0x500, 0, 64, 56, 3, 64, 1, 0)
    ph = lambda k, *a: struct.pack_into("<IIQQQQQQ", raw, 64 + 56 * k, *a)     # noqa: E731
    ph(0, 1, 7, 0, 0, 0, len(raw), len(raw), 0x1000)
    ph(1, 1, 6, 0, LIST, LIST, 0, 0x1000, 0x1000)
    ph(2, 2, 6, DYN, DYN, DYN, 48, 48, 8)
    struct.pack_into("<qQqQqQ", raw, DYN, 25, INIT, 27, 8, 0, 0)
    rel = [(INIT, CODE)]
    for k in range(n):
        struct.pack_into("<II", raw, TABLE + 24 * k, 25, frames)
        rel.append((TABLE + 24 * k + (8 if k in narrow else 16), DATA + k * size))
        for i in range(size):
            raw[DATA + k * size + i] = (i * 7 + k * 31) % 251
    for i, (slot, va) in enumerate(rel):
        struct.pack_into("<QQq", raw, RELA + 24 * i, slot, 0x403, va)
        struct.pack_into("<Q", raw, slot, va)
    struct.pack_into("<IIQQQQIIQQ", raw, 0x500, 0, 4, 2, RELA, RELA, 24 * len(rel), 0, 0, 8, 24)
    code = [_adrp(1, CODE, TABLE), 0x91000000 | 1 << 5 | 1, _adrp(2, CODE + 8, LIST), 0x91000000 | 2 << 5 | 2]
    for k, r in enumerate(reqs):
        code += [0x52800000 | r << 5 | 3, 0x79000000 | (k * ST.REQ_STEP // 2) << 10 | 2 << 5 | 3]
    code.append(0xD65F03C0)
    struct.pack_into("<%dI" % len(code), raw, CODE, *code)
    return bytes(raw)


def test_the_rows_and_the_requests_the_constructor_gives_them():
    pytest.importorskip("unicorn")
    raw = program()
    got = ST.read(raw)
    assert got["arch"] == "a64" and got["table"] == TABLE and got["reqs"] == REQS and got["pixels"] == 184
    assert [(r["request"], r["period"], r["frames"], r["remix"]) for r in got["rows"]] == [(q, 25, 120, 0) for q in REQS]
    spk = [g[0] for g in got["speakers"]]                    # the order the game's own painting gave on the emulator
    assert spk[:20] == [153, 152, 151, 150, 149, 148, 147, 146, 145, 144, 155, 154, 174, 173, 172, 171, 170, 169, 168, 175]
    assert spk[20:] == [165, 164, 163, 162, 161, 160, 159, 158, 157, 156, 167, 166, 182, 181, 180, 179, 178, 177, 176, 183]
    assert ST.sets_of(got) == ["original"] and ST.sets_of({}) == ["original", "remix"]
    size = 120 * 184 * 3
    assert ST.frames(raw, got, 2) == raw[DATA + 2 * size:DATA + 3 * size]
    assert ST.frames(raw, got, 2, "remix") == ST.frames(raw, got, 2)       # one set: never pointer 0
    assert [s["req"] for s in ST.songs(got)] == REQS


def test_requests_that_do_not_match_the_rows_are_no_answer():
    pytest.importorskip("unicorn")
    assert ST.read(program(REQS[:3])) is None and ST.read(program(REQS + [0x67])) is None
    assert ST.read(program([0xC4, 0xC5, 0xC5, 0xC6])) is None


def test_a_row_of_the_cabinets_pixels_alone_gets_its_speakers_worked_out_and_never_reaches_a_card():
    pytest.importorskip("unicorn")
    raw = program(narrow=(1,))
    got = ST.read(raw)
    assert [r["narrow"] for r in got["rows"]] == [False, True, False, False]
    at = got["rows"][1]["original"]
    src, fr = raw[at:at + 432], ST.frames(raw, got, 1)
    assert len(fr) == 120 * 184 * 3 and fr[:432] == src and fr[552:552 + 432] == raw[at + 432:at + 864]
    px = lambda i: src[3 * i:3 * i + 3]                      # noqa: E731
    mean = lambda i, j: bytes((a + b) >> 1 for a, b in zip(px(i), px(j)))      # noqa: E731
    assert fr[432:435] == mean(0, 47) and fr[432 + 57:432 + 60] == mean(19, 28)
    assert fr[492:495] == mean(95, 48) and fr[549:552] == mean(114, 29)
    show = _show(0xC5)
    assert CS.cfg_text([show], {5: [9]}, True, stock=got)[1] == [show["name"]]


def _show(req, which="original"):
    step = CS.game_step(req, 8000, which)
    return CS.norm_show({"name": "Mine", "slot": 5, "blades": [step], "speakers": [dict(step)]})


def test_the_cards_file_names_the_rows_requests():
    stock = {"arch": "a64", "table": 0x195aed8, "reqs": REQS, "sets": ["original"], "pixels": 184,
             "speakers": [[p] for p in range(144, 184)], "rows": [{"request": r} for r in REQS]}
    text, skipped = CS.cfg_text([_show(0xC7)], {5: [77]}, True, stock=stock)
    lines = text.splitlines()
    assert not skipped and "songs 0x195aed8 4 184" in lines and "songreq 196,197,199,198" in lines
    assert lines.index("songs 0x195aed8 4 184") < lines.index("songreq 196,197,199,198")
    assert next(x for x in lines if x.startswith("songspk ")).split()[1:] == [str(p) for p in range(144, 184)]
    assert "blades game 8000 199 0 0 0" in lines
    # AC/DC Remastered's keep their list of requests
    text, _s = CS.cfg_text([_show(110)], {5: [77]}, True, stock={"table": 0x89b2b8, "ids": 0x752390, "n_ids": 21,
                                                               "pixels": 96, "speakers": [], "rows": [{"request": 110}]})
    assert "songreq" not in text


def test_an_answer_from_an_ai_asks_for_no_remix_of_a_game_with_one_set():
    got = CW.one_set(_show(0xC5, "remix"))
    assert [st["set"] for lane in CS.LANES for st in got[lane]] == ["original", "original"]


# ---- one light, one source ------------------------------------------------------------------------------------------
NAMES = ["CABINET L-IN UPPER 1", "CABINET R-IN UPPER 96", "CABINET L-OUT 97", "CABINET L-OUT 120", "CABINET R-OUT 121",
         "CABINET R-OUT 144", "SPEAKER L 1", "SPEAKER R 1", "SPEAKER R 20", "LEFT RAMP"]
WANT = [0, 95, 96, 119, 120, 143, -2, -22, -41, -1]


def test_the_page_and_the_app_show_the_outer_strips_their_own_pixels(tmp_path):
    js = _read(os.path.join(TABS, "cabfx.js")).replace("export ", "") + \
        "\nconsole.log(%r.map((n) => srcOf(n, 20, 184)).join('\\n'));\n" % NAMES
    assert [int(x) for x in _node_run(tmp_path, js)] == WANT
    got = [ST.pixel_of(n, 184) for n in NAMES]
    assert [-1 if g is None else g[1] if g[0] == "blade" else -2 - g[1] for g in got] == WANT


def test_the_runtime_finds_a_row_by_its_place():
    rt = _read(os.path.join(SDK, "pad_mode_runtime.c"))
    for frag in ('str_starts(s, "songreq ")', "if (wide) return n >= 1 && n <= CAB_WIDE_PX ? (int)n - 1 : -1;",
                 "row = (const unsigned char *)(unsigned long)(cab_songs + (pm_addr)game_base + r * 24u);",
                 "cab_src_of(x->name, (int)i, cab_songs_px >= CAB_WIDE_PX)"):
        assert frag in rt, frag


def test_the_page_hides_the_remix_of_a_game_without_one():
    page = _read(os.path.join(TABS, "lights.js"))
    assert "const twoSets = (s) =>" in page and page.count("${twoSets(s) ?") == 3


# ---- Record on Spike 3 ----------------------------------------------------------------------------------------------
@pytest.mark.parametrize("name", sorted(n for n in os.listdir(PORTS) if n.endswith(".port")))
def test_every_spike_3_cabinet_light_has_its_channels(name):
    path = os.path.join(PORTS, name)
    places = CS.layout_from_port(MP.read_port(path))
    if not places:
        pytest.skip("no cabinet lights in this port")
    chans = CR.channels_from_port(path, places)
    flat = [c for light in chans for c in light]
    assert len(chans) == len(places) and len(set(flat)) == 3 * len(places)      # no channel twice
    for p, light in zip(places, chans):
        (node, red), (_n, green), (_m, blue) = light
        assert node == (7 if p["lane"] == 1 else 2) and (green, blue) == (red - 1, red + 1) and red % 3 == 1


def test_record_on_spike_3_samples_the_runs_own_rig(monkeypatch):
    from pinball_decryptor.webui import emulate_core as EC
    monkeypatch.setattr(EC, "_s3_argv", lambda *a: list(a))
    assert EC.spike3_cabrec_cmd(4, "/tmp/x.bin", 30, 25, "2:1") == ["--cabrec", 4, "/tmp/x.bin", 30, 25, "2:1"]
    sh = _read(os.path.join(ROOT, "tools", "spike3_emu", "s3launch.sh"))
    assert re.search(r"--cabrec\)[^;]*cabrec\.py\" \"/var/tmp/pad-s3/slot\$SLOT/dump/padled\" \"\$\{@:3\}\"", sh)


# ---- the real card --------------------------------------------------------------------------------------------------
def _card():
    for d in (os.environ.get("PAD_SPIKE3_IMG_DIR"), r"E:\PAD-2443-cards", "/mnt/e/PAD-2443-cards"):
        p = stern_cards.in_library(d, CARD) if d else ""
        if p and os.path.isfile(p):
            return p
    pytest.skip("the card %s is not here" % CARD)


def test_fallouts_seven_shows_are_read_off_its_program():
    if not os.environ.get("PAD_SPIKE3_KEYFILE") and not os.path.isfile(
            os.path.join(os.path.expanduser("~"), ".pad", "spike3_padkeys.json")):
        pytest.skip("no Spike 3 key here")
    from pinball_decryptor.plugins.stern import title_reader as TR
    card = _card()
    elf = TR.game_program(card)[2]
    got = ST.read(elf)
    assert got["table"] == 0x195aed8 and got["reqs"] == [0xC4, 0xC5, 0xC7, 0xC6, 0xC8, 0xC9, 0x67]
    assert [r["frames"] for r in got["rows"]] == [7484, 9425, 8647, 6116, 7237, 5516, 1400]
    assert {r["period"] for r in got["rows"]} == {25} and not any(r["narrow"] for r in got["rows"])
    assert ST.request_slots_a64(card, got["reqs"]) == {
        196: -5111809, 197: -2359297, 198: -2293761, 199: -2424833, 200: -2490369, 201: -2621441, 103: -589825}
