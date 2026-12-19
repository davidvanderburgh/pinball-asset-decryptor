"""PAD-1989: Godzilla's Planet X Hurry Up jackpot (the scoop shot while the Planet X hurry-up
runs) gets a clip of its own.

The emulator (artifacts/PAD-1989/emu3, emu4, LE 1.16) showed the hurry-up itself plays
``planetXhurryup`` and the collect plays a random Planet X jackpot clip (``planetx_award1`` to
``planetx_award4``, the stage jackpots' pool), picked by the same code the stage jackpots call.
The build gives the award table a row more and points the collect at it."""

from tests import stern_cards
import json
import os
import struct

import pytest

from pinball_decryptor.plugins.stern import clip_modes as CM
from pinball_decryptor.plugins.stern import clip_moments as MO
from tests.test_pad444_clip_modes import _ready, _stub_reading
from tests.test_webui_video import _project, _row, _rels, _scan, _wait
from tests.webui_harness import web_app

CARDS = os.environ.get("PAD444_CARDS", r"D:\Pinball\images\Stern\spike2")
LE116 = stern_cards.in_library(CARDS, "godzilla_le-1_16_0_spike2.Release.8G.sdcard.raw")
PRO116 = stern_cards.in_library(CARDS, "godzilla_pro-1_16_0_spike2.Release.8G.sdcard.raw")
KEY = CM.MOMENT + MO.PX_COLLECT
PX = "cmode_planet_x_multiball"

# ---- a program with the same code shape --------------------------------------------------------
BASE = 0x10000
PICKER, RAND, AWARD = BASE + 0x100, BASE + 0x180, BASE + 0x190
SITES = (0x200, 0x240, 0x280)          # two stage jackpots (r1 = 1), the collect (r1 = 0)
COLLECT = BASE + 0x290
INIT, LIT, NAMES, TABLE, FREE = 0x300, 0x3f0, 0x400, 0x500, 0x800
ROWS = ["planetx_award1", "planetx_award2", "planetx_award3", "planetx_award4",
        "planetx_victoryaward1", "planetx_victoryaward2"]


def _bl(at, target):
    return 0xEB000000 | (((target - (at + 8)) >> 2) & 0xFFFFFF)


def _put(raw, off, *words):
    struct.pack_into("<%dI" % len(words), raw, off, *words)


def _elf(collects=1):
    """One PT_LOAD (R X) at BASE over 0x1000 bytes: the picker, its three callers, the start-up
    code copying the six-row table, the table and its names; 0x800.. free for a blob."""
    raw = bytearray(0x1000)
    raw[0:4] = b"\x7fELF"
    raw[4], raw[5], raw[6] = 1, 1, 1
    struct.pack_into("<HHIIIIIHHHHHH", raw, 0x10, 2, 40, 1, BASE, 0x34, 0, 0, 0x34, 32, 1,
                     40, 0, 0)
    struct.pack_into("<8I", raw, 0x34, 1, 0, BASE, 0, 0x1000, 0x1000, 5, 0x1000)
    _put(raw, 0x100, 0xE5D03061, 0xE3530000, 0x1A000004, 0xE1A00000, 0xE3A01004,
         _bl(PICKER + 0x14, RAND))
    _put(raw, 0x130, 0xE3A01002, _bl(PICKER + 0x34, RAND), 0xE12FFF1E)
    _put(raw, 0x180, 0xE12FFF1E)
    _put(raw, 0x190, 0xE12FFF1E)
    for n, off in enumerate(SITES):
        r1 = 0 if off == 0x280 or (collects > 1 and n == 0) else 1
        _put(raw, off, 0xE3A01000 | r1, 0xE1A02001, _bl(BASE + off + 8, AWARD), 0xE1A00004,
             _bl(BASE + off + 0x10, PICKER))
    _put(raw, INIT, MO.encode_mov(0, 6 * MO.ROW), 0xE1A00000, 0xE1A00000, 0xE1A00000,
         0xE59F1000 | (LIT - (INIT + 0x10 + 8)), MO.encode_mov(2, 6 * MO.ROW))
    _put(raw, LIT, BASE + TABLE)
    for i, name in enumerate(ROWS):
        raw[NAMES + 0x18 * i:NAMES + 0x18 * i + len(name)] = name.encode()
        _put(raw, TABLE + MO.ROW * i, BASE + NAMES + 0x18 * i, 0x63FA40, 0, 0)
        _put(raw, TABLE + MO.ROW * i + 0x24, 0x32C + i)
    raw[TABLE + 6 * MO.ROW:TABLE + 6 * MO.ROW + 8] = b"NEXTDATA"
    raw[NAMES - 1] = 0
    return bytes(raw)


def _rec(state="own"):
    return {"name": MO.PX_OWN, "clip": "planetx_award1", "mode": KEY,
            "rel": "video/%s.mp4" % MO.PX_OWN, "of": "video/planetx_award1.mp4", "state": state}


def _apply(raw, plan, blob_at=FREE):
    buf = bytearray(raw)
    buf[blob_at:blob_at + len(plan.blob)] = plan.blob
    CM.check_program(bytes(buf), plan)
    for off, b in plan.writes:
        buf[off:off + len(b)] = b
    return bytes(buf)


def test_the_collect_the_picker_and_the_table_are_found_by_their_shape():
    site = MO.find(_elf())
    assert site.names == ROWS and site.rows == 6 and not site.own
    assert site.table_va == site.stock_va == BASE + TABLE
    assert site.picker_va == PICKER
    assert site.collect_off == COLLECT - BASE
    assert site.lit_off == LIT and site.size_offs == [INIT, INIT + 0x14]


def test_two_collects_that_look_alike_are_no_collect():
    with pytest.raises(MO.MomentError, match="hurry-up collect was not found"):
        MO.find(_elf(collects=2))


def test_the_collect_plays_a_new_last_row_naming_its_own_clip_and_the_jackpots_keep_theirs():
    raw = _elf()
    plan = CM.program_plan(raw, [_rec()], set(), BASE + FREE)
    assert plan.done == [_rec()] and not plan.skipped
    assert plan.lines == ["Planet X Hurry Up jackpot plays a clip of its own, "
                          "planetx_hurryup_jackpot, instead of one of the Planet X jackpot clips "
                          "at random"]
    out = _apply(raw, plan)
    site = MO.find(out)
    assert site.rows == 7 and site.names == ROWS + [MO.PX_OWN] and site.own == MO.PX_OWN
    assert site.stock_va == BASE + TABLE and site.table_va != BASE + TABLE
    # the longer table: the stock rows, a clone of the first naming the new clip (award1's
    # sound), then the bytes the start-up code reads past the table's end
    t = site.table_va - BASE
    assert out[t:t + 6 * MO.ROW] == raw[TABLE:TABLE + 6 * MO.ROW]
    assert out[t + 6 * MO.ROW + 4:t + 7 * MO.ROW] == raw[TABLE + 4:TABLE + MO.ROW]
    assert out[t + 7 * MO.ROW:t + 7 * MO.ROW + 8] == b"NEXTDATA"
    # both sizes grow; the collect is "row 6", the stage jackpots still call the picker
    for off in (INIT, INIT + 0x14):
        assert struct.unpack_from("<I", out, off)[0] & 0xFFF == MO.encode_mov(0, 7 * MO.ROW) & 0xFFF
    assert struct.unpack_from("<I", out, COLLECT - BASE)[0] == 0xE3A00006
    for off in SITES[:2]:
        assert out[off + 0x10:off + 0x14] == raw[off + 0x10:off + 0x14]


def test_a_card_a_build_patched_needs_no_write_and_goes_back_to_stock_byte_for_byte():
    raw = _elf()
    out = _apply(raw, CM.program_plan(raw, [_rec()], set(), BASE + FREE))
    again = CM.program_plan(out, [_rec()], set(), BASE + FREE + 0x200)
    assert again.writes == [] and again.done == [_rec()]
    back = CM.program_plan(out, [_rec("shared")], set(), BASE + FREE + 0x200)
    assert back.lines == ["Planet X Hurry Up jackpot plays one of the Planet X jackpot clips at "
                          "random again"]
    stock = _apply(out, back, blob_at=FREE + 0x200)
    assert stock[:FREE] == raw[:FREE]
    assert not MO.find(stock).own


def test_a_program_without_the_moment_skips_it_with_the_reason():
    raw = bytearray(_elf())
    raw[NAMES:NAMES + 14] = b"something_else"
    plan = CM.program_plan(bytes(raw), [_rec()], set(), BASE + FREE)
    assert plan.writes == [] and plan.skipped == [(_rec(), "the game program has no Planet X "
                                                           "award table")]


def test_the_moment_is_named_in_words_and_its_clip_has_a_name_of_its_own():
    assert CM.mode_label(KEY) == "Planet X Hurry Up jackpot"
    assert CM.own_name("planetx_award1", KEY) == "planetx_hurryup_jackpot"
    assert CM.own_name("planetx_award1", KEY, {"planetx_hurryup_jackpot"}) == \
        "planetx_hurryup_jackpot_2"
    assert MO.encode_mov(0, 7 * MO.ROW) == 0xE3A00F4D


# ---- the real programs -----------------------------------------------------------------------
def _program(card):
    if not os.path.isfile(card):
        pytest.skip("no %s on this machine" % os.path.basename(card))
    from pinball_decryptor.plugins.stern.explorer import CardImage
    from pinball_decryptor.plugins.stern.mode_tryit import card_title
    game, _version, part = card_title(card)
    with CardImage(card) as img:
        return img.preview(part, "/%s/game" % game, cap=256 << 20)


@pytest.mark.parametrize("card, at", [(LE116, (0x63F678, 0xF71E8, 0xF83E4)),
                                      (PRO116, (0x635178, 0xF4A80, 0xF5C7C))],
                         ids=["le116", "pro116"])
def test_godzilla_116_collects_through_the_shared_picker_and_patches_in_a_new_segment(card, at):
    """The places the emulator traced on LE 1.16 (and the same shape on Pro), and a build on
    the real program: a new extension segment holds the table, and it reads back."""
    from pinball_decryptor.plugins.stern import engine as E
    from pinball_decryptor.plugins.stern import progreloc as PR
    raw = _program(card)
    site = MO.find(raw)
    _o2v, v2o = PR.seg_maps(PR.load_segments(raw))
    assert (site.table_va, site.picker_va, site.collect_off) == (at[0], at[1], v2o(at[2]))
    assert site.names == ROWS
    first = CM.program_plan(raw, [_rec()], set(), 0x10000000)
    buf = bytearray(raw)
    va, off, _gap = E._append_extension_segment(
        buf, PR.EXT_HEADER_LEN + len(first.blob), 4, near_fn=None, allow_above=False,
        what="test", slots=(E._PT_GNU_STACK, E._PT_NOTE))
    plan = CM.program_plan(bytes(buf), [_rec()], set(), va + PR.EXT_HEADER_LEN)
    buf[off + PR.EXT_HEADER_LEN:off + PR.EXT_HEADER_LEN + len(plan.blob)] = plan.blob
    CM.check_program(bytes(buf), plan)
    for o, b in plan.writes:
        buf[o:o + len(b)] = b
    got = MO.find(bytes(buf))
    assert got.own == MO.PX_OWN and got.rows == 7 and got.stock_va == at[0]


# ---- the Video tab ---------------------------------------------------------------------------
AWARD1, AWARD2 = "video/planetx_award1.mp4", "video/planetx_award2.mp4"
OWN = "video/%s.mp4" % MO.PX_OWN


def _px_reading(extra=None):
    refs = {"planetx_award1": [CM.Ref("lone", [1], 1, PX, "table")],
            "planetx_award2": [CM.Ref("lone", [2], 2, PX, "table")]}
    refs.update(extra or {})
    return CM.Reading(labels={PX: "Planet X Multiball"}, refs=refs)


def _stub(monkeypatch, tmp_path, proj, names, own=""):
    _stub_reading(monkeypatch, tmp_path, proj, reading=_px_reading(), names=names)
    fake = CM.read_card

    def with_moments(card_path, rows, cancel=None):
        got = fake(card_path, rows, cancel)
        got.moments = {KEY: {"clip": "planetx_award1", "own": own}}
        return got
    monkeypatch.setattr(CM, "read_card", with_moments)


def test_the_hurry_up_jackpot_has_a_row_under_the_first_jackpot_clip(tmp_path, monkeypatch):
    proj = _project(tmp_path, names=(AWARD1, AWARD2))
    _stub(monkeypatch, tmp_path, proj, {AWARD1: "planetx_award1", AWARD2: "planetx_award2"})
    mine = tmp_path / "hurryup_jackpot.mp4"
    mine.write_bytes(b"\3" * 40)
    with web_app(tmp_path, mfr="stern") as w:
        _scan(w, proj)
        st = _ready(w)
        lead, row = _row(st, AWARD1), _row(st, OWN)
        assert lead["modes"] == ["Planet X Multiball"] and lead["pair"]      # never led by it
        assert row["modes"] == ["Planet X Hurry Up jackpot"] and row["name"] == "planetx_award1.mp4"
        assert row["rep"] == "One of the Planet X jackpot clips at random"
        assert OWN in _rels(st) and not (proj / OWN).exists()     # no file until it is picked
        assert {"id": KEY, "label": "Planet X Hurry Up jackpot", "n": 1} in st["modes"]["list"]
        w.call("video.select", OWN)
        st = _wait(w, lambda st: ((st.get("preview") or {}).get("modes") or {}).get("rel") == OWN)
        assert st["preview"]["modes"]["text"] == (
            "Planet X Hurry Up jackpot, the scoop shot while the Planet X hurry-up runs, plays "
            "one of the Planet X jackpot clips at random. Choose a replacement in this row and it "
            "plays your clip every time instead. The card gets it as a new clip on an image "
            "build (a direct SD write leaves it out).")
        # a replacement makes it a clip of its own, recorded for the next Write
        w.answers.append(str(mine))
        assert w.call("video.choose", OWN) is True
        st = _ready(w, lambda st: _row(st, OWN)["rep"] == "hurryup_jackpot.mp4")
        assert CM.records(str(proj)) == [{"name": MO.PX_OWN, "clip": "planetx_award1",
                                          "mode": KEY, "rel": OWN, "of": AWARD1, "state": "own"}]
        assert _row(st, OWN)["copy"] is True and _row(st, AWARD1)["pair"] is False
        w.call("video.select", OWN)
        st = _wait(w, lambda st: ((st.get("preview") or {}).get("modes") or {}).get("kind")
                   == "copy")
        assert "Clear the replacement and it plays one of the Planet X jackpot clips" in \
            st["preview"]["modes"]["text"]
        # cleared: it follows again, its file and record gone
        assert w.call("video.clear", [OWN]) == 1
        _ready(w, lambda st: _row(st, OWN)["follow"])
        assert not (proj / OWN).exists() and CM.records(str(proj)) == []


def test_a_hurry_up_jackpot_clip_an_earlier_build_made_can_go_back(tmp_path, monkeypatch):
    proj = _project(tmp_path, names=(AWARD1, OWN))
    _stub(monkeypatch, tmp_path, proj, {AWARD1: "planetx_award1", OWN: MO.PX_OWN},
          own=MO.PX_OWN)
    with web_app(tmp_path, mfr="stern") as w:
        _scan(w, proj)
        st = _ready(w)
        assert _row(st, OWN)["copy"] is True and _row(st, OWN)["modes"] == [
            "Planet X Hurry Up jackpot"]
        assert _row(st, AWARD1)["pair"] is False
        menu = w.call("video.row_menu", [OWN])
        assert menu["back_label"] == "Go back to the random jackpot clips…"
        w.answers.append("yes")
        assert w.call("video.shared_again", OWN) is True
        st = _ready(w, lambda st: _row(st, OWN)["follow"])
        rec, = CM.records(str(proj))
        assert (rec["state"], rec["mode"], rec["name"]) == ("shared", KEY, MO.PX_OWN)
        assert _row(st, OWN)["rep"] == "One of the Planet X jackpot clips at random"
        assert len(st["rows"]) == 2


def test_the_card_reading_keeps_its_moments():
    got = CM.CardClips(moments={KEY: {"clip": "planetx_award1", "own": ""}})
    assert CM.CardClips.from_json(json.loads(json.dumps(got.to_json()))).moments == got.moments
