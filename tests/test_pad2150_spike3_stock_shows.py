"""PAD-2150: the game's own light shows on Spike 3.

Of the nine Spike 3 programs in the library only AC/DC Remastered 0.87 keeps song shows of its own: a table of 24-byte
rows ``{u32 period, u32 frames, u64 original, u64 remix}`` (row 0 empty) filled by a static constructor, a list of
``{u16 request, u16 0, s32 row}`` naming each song request's row, 96 RGB pixels a frame and a 40-entry speaker map
(cab_stock.read_a64). The runtime reads the rows from the game's memory (``songs <table> <rows> <pixels> <ids> <n>``).

Rig run, 2026-12-15, Spike 3 slot 7, muted (PCM kept) and hidden, the library card: in play, node 2's 432 channels
and node 7's 120 matched request 110's original frames exactly (G, R, B a pixel); a card show playing that song's
remix frames for 8 s matched them exactly and gave the lights back. The outer strips copy inner pixels: L-OUT 97..120
shows pixels 0..23, R-OUT 121..144 pixels 95 down to 72. The values pinned below were read off padled then.
"""
from tests import stern_cards
import json
import os

import pytest

from pinball_decryptor.plugins.stern import cab_shows as CS, cab_stock as ST
from tests.test_pad646_light_shows import _node_run

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SDK = os.path.join(ROOT, "tools", "spike2_emu", "modes", "sdk")
PORT = os.path.join(SDK, "ports", "spike3", "ac_dc_remastered-0.87.port")
JS = os.path.join(ROOT, "pinball_decryptor", "webui", "static", "js", "tabs", "cabfx.js")
CARD = "ac_dc_remastered-0_87_0_spike3.Release.64G.sdcard-secure.raw"
IMG_DIRS = [d for d in (os.environ.get("PAD_SPIKE3_IMG_DIR"), r"D:\Pinball\images\Stern\spike3",
                         "/mnt/d/Pinball/images/Stern/spike3") if d]
#: AC/DC's speaker map (0x752440): speaker k shows frame pixel SPEAKERS[k]; L1..L20 then R1..R20
SPEAKERS = [5, 3, 1, 0, 2, 4, 6, 8, 10, 11, 9, 7, 16, 14, 13, 15, 17, 19, 20, 18,
            89, 91, 93, 95, 94, 92, 90, 88, 86, 84, 85, 87, 78, 80, 82, 81, 79, 77, 75, 76]


def _read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def _card():
    for d in IMG_DIRS:
        p = stern_cards.in_library(d, CARD)
        if os.path.isfile(p):
            return p
    pytest.skip("the card %s is not here" % CARD)


def _program():
    if not os.environ.get("PAD_SPIKE3_KEYFILE") and not os.path.isfile(
            os.path.join(os.path.expanduser("~"), ".pad", "spike3_padkeys.json")):
        pytest.skip("no Spike 3 key here")
    from pinball_decryptor.plugins.stern import title_reader as TR
    got = TR.game_program(_card())
    if not got:
        pytest.skip("the card's program could not be read here")
    return got[2]


# ---- the real program ---------------------------------------------------------------------------------------------
def test_ac_dc_remastereds_own_shows_are_read_off_its_program():
    elf = _program()
    got = ST.read(elf)
    assert got and got["arch"] == "a64"
    assert (got["table"], got["ids"], got["n_ids"], got["pixels"]) == (0x89b2b8, 0x752390, 21, 96)
    assert [g[0] for g in got["speakers"]] == SPEAKERS and all(len(g) == 1 for g in got["speakers"])
    assert sorted(r["request"] for r in got["rows"]) == list(range(90, 111))
    assert {r["period"] for r in got["rows"]} == {50}
    row = {r["request"]: r["row"] for r in got["rows"]}
    # request 110's original frame 325, as the rig's padled held it in play (node 2 pixel 0 and 95 and their outer
    # strip copies, node 7 speakers L1 and R1)
    fr = ST.frames(elf, got, row[110], "original")[325 * 288:326 * 288]
    assert (fr[0:3], fr[285:288]) == (bytes((0, 0, 41)), bytes((0, 0, 94)))
    assert (fr[3 * SPEAKERS[0]:3 * SPEAKERS[0] + 3], fr[3 * SPEAKERS[20]:3 * SPEAKERS[20] + 3]) == \
        (bytes((0, 0, 12)), bytes((0, 0, 27)))
    assert ST.frames(elf, got, row[110], "remix") != ST.frames(elf, got, row[110], "original")
    assert len(ST.songs(got)) == 21


def test_the_card_names_each_songs_first_record():
    slots = ST.request_slots_a64(_card(), [90, 107, 110])
    assert slots == {90: -65537, 107: 1094, 110: -1245185}       # bank 1's song 0, image.bin's 1094, bank 19's 0


def test_a_spike3_title_without_its_own_shows_reads_none():
    # a 64-bit header with nothing behind it (the eight other programs read None the same way: no row table)
    import struct
    hdr = b"\x7fELF\x02\x01\x01" + bytes(9) + struct.pack("<HHIQQQIHHHHHH", 3, 183, 1, 0, 0, 0, 0, 64, 56, 0, 64, 0, 0)
    assert ST.read(hdr) is None


# ---- the runtime's file and the runtime ----------------------------------------------------------------------------
def test_the_runtimes_file_names_the_64_bit_rows_and_their_requests():
    stock = {"arch": "a64", "table": 0x89b2b8, "ids": 0x752390, "n_ids": 21, "pixels": 96,
             "speakers": [[p] for p in SPEAKERS], "rows": [{"request": 110}]}
    show = CS.norm_show({"name": "Mine", "slot": 5, "blades": [CS.game_step(110, 8000, "remix")],
                         "speakers": [CS.game_step(110, 8000, "remix")]})
    text, skipped = CS.cfg_text([show], {5: [1245184]}, False, stock=stock)
    assert not skipped
    lines = text.splitlines()
    assert "songs 0x89b2b8 1 96 0x752390 21" in lines
    assert "songspk " + " ".join(str(p) for p in SPEAKERS) in lines
    assert "blades game 8000 110 1 0 0" in lines and "show 1245184 0 Mine" in lines


def test_the_runtime_reads_64_bit_rows_by_their_request():
    rt = _read(os.path.join(SDK, "pad_mode_runtime.c"))
    for frag in ("static pm_addr cab_songs, cab_songs_ids;", "#define CAB_SPK_MAX  48",
                 '(str_starts(s, "CABINET L-OUT ") || str_starts(s, "CABINET R-OUT "))',
                 "if (!right && n >= 97 && n <= 120) return (int)n - 97;",
                 "if (right && n >= 121 && n <= 144) return 216 - (int)n;", "(64-bit rows)"):
        assert frag in rt, frag


# ---- one light, one source, in the page, the app and the runtime --------------------------------------------------
NAMES = ["CABINET L-IN UPPER 1", "CABINET L-IN LOWER 48", "CABINET R-IN LOWER 49", "CABINET R-IN UPPER 96",
         "CABINET L-OUT 97", "CABINET L-OUT 120", "CABINET R-OUT 121", "CABINET R-OUT 144", "CABINET L-OUT 130",
         "SPEAKER L 1", "SPEAKER L 20", "SPEAKER R 1", "SPEAKER R 20", "EXPRESSIVE LIGHTING L 7", "LEFT RAMP"]
#: the runtime's cab_src_of with 20 left speakers: a pixel, -2 - speaker, -1 none
WANT = [0, 47, 48, 95, 0, 23, 95, 72, -1, -2, -21, -22, -41, 6, -1]


def test_the_page_and_the_app_give_each_light_the_runtimes_source(tmp_path):
    js = "\n".join([_read(JS).replace("export ", ""), "const names = %s;" % json.dumps(NAMES),
                    "console.log(names.map((n) => srcOf(n, 20)).join('\\n'));", ""])
    assert [int(x) for x in _node_run(tmp_path, js)] == WANT
    py = []
    for n in NAMES:
        got = ST.pixel_of(n)
        py.append(-1 if got is None else got[1] if got[0] == "blade" else -2 - got[1])
    assert py == WANT


# ---- the title ------------------------------------------------------------------------------------------------------
def test_ac_dc_remastered_takes_light_shows_but_not_co_op_or_handicaps():
    from pinball_decryptor.plugins.stern import coop_play as C, handicap as H, mode_project as MP, spike3_games as SG
    prof = MP.profile_from_port(PORT)
    assert (prof.key, prof.label) == ("ac_dc_remastered_0_87_spike3", "AC/DC Remastered 0.87 (Spike 3)")
    assert CS.title_refusal(prof) == "" and len(CS.layout_from_port(MP.read_port(PORT))) == 184
    assert H.title_refusal(prof) and C.title_refusal(prof)
    port = _read(PORT)
    assert "coop_player" not in port and "coop_add_player" not in port
    assert SG.SPIKE3_DB["ac_dc_remastered"]["supported"]
