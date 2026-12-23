"""PAD-2000: the Video tab's "Played in" on a Spike 3 card - the 64-bit program analyser
(:mod:`stock_scan64`) and the mode-clip reader on top of it.

The decoder is checked against capstone on random words; the library titles (skipped when
``D:/Pinball/images/Stern/spike3`` is not here) prove clips land on the modes their names say.
"""

import glob
import os
import random
import struct

import pytest

from pinball_decryptor.plugins.stern import clip_modes as CM
from pinball_decryptor.plugins.stern import stock_scan64 as S64
from tests.test_pad444_clip_modes import FOLLOW, GIGAN, SHARED, SOLO, OTHER, MAIN, TAG, _ready, _stub_reading
from tests.test_webui_video import _project, _row, _rels, _scan
from tests.webui_harness import web_app

LIB = "D:/Pinball/images/Stern/spike3"


# ---- the decoder ------------------------------------------------------------------------------
def _cs():
    capstone = pytest.importorskip("capstone")
    return capstone.Cs(capstone.CS_ARCH_ARM64, capstone.CS_MODE_ARM)


def _imm(op_str):
    return int(op_str.rsplit("#", 1)[1], 0)


def test_branches_and_page_addresses_decode_as_capstone_reads_them():
    md = _cs()
    rnd = random.Random(2000)
    va = 0x412340
    seen = {"bl": 0, "b": 0, "adrp": 0, "adr": 0, "bcc": 0}
    for top, mask in ((0x94000000, 0x03FFFFFF), (0x14000000, 0x03FFFFFF),
                      (0x90000000, 0x60FFFFFF), (0x10000000, 0x60FFFFFF),
                      (0x54000000, 0x00FFFFEF), (0x34000000, 0x01FFFFFF)):
        for _ in range(300):
            w = top | (rnd.getrandbits(32) & mask)
            got = S64.decode(w, va)
            ins = next(md.disasm(struct.pack("<I", w), va), None)
            if ins is None or got[0] not in seen:
                continue
            seen[got[0]] += 1
            want = _imm(ins.op_str)                    # capstone wraps a target below 0
            if got[0] in ("adrp", "adr"):
                assert got[1] == w & 31 and got[2] % (1 << 64) == want, (hex(w), ins.op_str, got)
            else:
                assert got[1] % (1 << 64) == want, (hex(w), ins.mnemonic, ins.op_str, got)
    assert all(n >= 100 for n in seen.values()), seen


def test_a_logical_immediate_is_the_value_capstone_moves():
    md = _cs()
    rnd = random.Random(7)
    checked = 0
    for _ in range(4000):
        sf, n = rnd.getrandbits(1), rnd.getrandbits(1)
        if not sf and n:
            continue
        w = (sf << 31) | 0x32000000 | (n << 22) | (rnd.getrandbits(12) << 10) | (31 << 5) | 3
        got = S64.decode(w, 0)
        ins = next(md.disasm(struct.pack("<I", w), 0), None)
        if got[0] != "movi" or ins is None or "#" not in ins.op_str:
            continue
        assert got[2] == _imm(ins.op_str) & (0xFFFFFFFFFFFFFFFF if sf else 0xFFFFFFFF), \
            (hex(w), ins.op_str, got)
        checked += 1
    assert checked > 500


def test_uleb_reads_the_unwind_table_numbers():
    assert S64._uleb(bytes([0xE5, 0x8E, 0x26]), 0) == (624485, 3)
    assert S64._uleb(bytes([0, 0x7F]), 1) == (127, 2)


# ---- the Video tab ----------------------------------------------------------------------------
def test_a_spike3_cards_shared_clip_stays_one_row_played_by_both_modes(tmp_path, monkeypatch):
    """A card whose Write can't give one mode of a shared clip its own copy (``own_clips``
    False) shows the clip as one row whose Played in names both modes, and offers no follower
    row."""
    proj = _project(tmp_path, names=(SHARED, SOLO, OTHER, MAIN))
    _stub_reading(monkeypatch, tmp_path, proj)
    stub = CM.read_card

    def spike3(card, rows, cancel=None):
        got = stub(card, rows, cancel)
        got.own_clips = False
        return got
    monkeypatch.setattr(CM, "read_card", spike3)
    with web_app(tmp_path, mfr="stern") as w:
        _scan(w, proj)
        st = _ready(w)
        assert FOLLOW not in _rels(st)
        row = _row(st, SHARED)
        assert row["modes"] == ["Battle vs Ghidorah and Gigan", "Battle vs Gigan"]
        assert not row["pair"] and not row["follow"]
        assert {m["id"]: m["n"] for m in st["modes"]["list"]}[GIGAN] == 2
        assert w.call("video.set_mode_filter", TAG) is True
        assert _rels(w.state("video")) == [SHARED]


def test_the_cards_reading_keeps_whether_it_can_own_clips():
    got = CM.CardClips(card="c", own_clips=False)
    assert CM.CardClips.from_json(got.to_json()).own_clips is False
    old = got.to_json()
    del old["own_clips"]                            # a reading cached before PAD-2000
    assert CM.CardClips.from_json(old).own_clips is True


# ---- the library's Spike 3 titles -------------------------------------------------------------
def _card(prefix):
    got = sorted(glob.glob(os.path.join(LIB, prefix + "*.raw")))
    if not got:
        pytest.skip("no %s card in the library" % prefix)
    return got[-1]


def _read(prefix):
    """(game program, every clip name its banks hold, the banks' directories) of the
    library card, read as the harness did."""
    from pinball_decryptor.plugins.stern import spike3_card, spike3_modes
    from pinball_decryptor.plugins.stern import video_bank as VB
    from pinball_decryptor.plugins.stern.ext4 import Ext4Reader
    card = _card(prefix)
    try:
        vol = spike3_card.open_games(card)
    except Exception as e:                                  # noqa: BLE001 - no key here
        pytest.skip("the card could not be opened: %s" % e)
    try:
        reader = Ext4Reader(vol, 0, vol.size)
        _st, target = spike3_modes.card_state(reader)
        elf = bytes(reader.read_file_bytes(spike3_modes.game_program(reader, target)))
        names, dirs = set(), []
        for path, _k, _i, node in reader.iter_tree():
            if path.endswith("/scene.radium") and "/lcd/" in path and node["size"] <= 64 << 20:
                try:
                    bank = VB.parse(bytes(reader.read_file_bytes(node)))
                except Exception:                           # noqa: BLE001 - a scene, no bank
                    continue
                names.update(c.name for c in bank.library.entries)
                dirs.append(path[:-len("/scene.radium")])
    finally:
        vol.close()
    return elf, names, dirs


@pytest.mark.parametrize("prefix,want", [
    ("walking_dead_remastered_le", {"Arena_Completed": "ARENA", "Siege_Award3": "SIEGE",
                                    "Crossbow_Background": "CROSSBOW_SEQUENCE"}),
    ("ac_dc_remastered", {"Thunderstruck_Start": "THUNDERSTRUCK_MODE"}),
    ("fallout_le", {"Gulper_phase1_loop12": "cmode_gulper",
                    "The_Kings_award2": "cmode_the_kings_multiball"}),
    ("pokemon_le", {"PK_Magikarp_Award1": "cmode_magikarp_multiball"}),
    ("star_wars_2025_le", {"hoth_multiball_loop": "cmode_hoth_multiball",
                           "ESB_Luke_Yoda_Tree_13": "cmode_luke_4"}),
    ("transformers_mtmte_le", {"TF_PRIME_TARGET_MODE_TOTAL_FAILED": "cmode_mission_prime_target"}),
])
def test_a_spike3_titles_clips_are_owned_by_the_modes_their_names_say(prefix, want):
    elf, names, _d = _read(prefix)
    reading = CM.analyse(elf, names)
    for clip, mode in want.items():
        assert reading.modes_of(clip) == [mode], (clip, reading.modes_of(clip))


def test_walking_dead_audit_ids_come_from_its_64_bit_descriptors():
    """Its audit ids skip numbers: the 100th audit name is id 89, so its place is no id."""
    from pinball_decryptor.plugins.stern import stock_scan as S, stock_scan_c as SC
    elf, _n, _d = _read("walking_dead_remastered_le")
    names, by_id, rec = SC.audit_ids(S.program(elf))
    assert rec is not None and rec[2] == 48
    assert by_id[89] == "AUD_SCORE_HISTO_2" == names[100]


def test_read_card_reads_a_spike3_card(monkeypatch):
    card = _card("ac_dc_remastered")
    _elf, names, dirs = _read("ac_dc_remastered")
    rows = {"video/%d.mp4" % i: "/" + d.lstrip("/") + "/scene.assets/0.asset"
            for i, d in enumerate(dirs)}
    monkeypatch.setattr(CM, "_cache_path", lambda *a: None)
    got = CM.read_card(card, rows)
    assert got.note == "" and got.game == "ac_dc_remastered" and got.version == "0.87.0"
    assert set(got.bank_of) == names
    assert got.own_clips is True and got.unplayed == []          # PAD-2000: copies on Spike 3 too
    assert got.reading.modes_of("Thunderstruck_Start") == ["THUNDERSTRUCK_MODE"]
    assert len(got.reading.labels) >= 20
    assert got.sounds["note"] == "" and got.sounds["count"] == 456     # PAD-2000: its sounds too
    assert len(got.sounds["pairs"]) >= 15 and got.sounds["calls"] >= 200


# ---- a Spike 3 card's sounds ------------------------------------------------------------------
@pytest.mark.parametrize("word,want", [
    (0x2A0003E1, (1, 0)),        # mov w1, w0
    (0x12003C00, (0, 0)),        # and w0, w0, #0xffff: a request stays whole
    (0x53003E62, (2, 19)),       # uxth w2, w19
    (0x91000003, (3, 0)),        # mov x3, x0 (add #0)
    (0x910003E3, None),          # mov x3, sp: no argument
    (0x12001C00 | (28 << 16), None),   # and w0, w0, #0xff0: cuts the request
])
def test_which_instructions_carry_a_request_on(word, want):
    from pinball_decryptor.plugins.stern import clip_sounds64 as C64
    assert C64._copy_of(word, S64.decode(word, 0x1000)) == want


def test_fallout_clips_are_paired_with_the_sounds_their_names_say():
    from pinball_decryptor.plugins.stern import clip_sounds64 as C64, spike3_card, spike3_modes
    from pinball_decryptor.plugins.stern.ext4 import Ext4Reader
    elf, names, _d = _read("fallout_le")
    vol = spike3_card.open_games(_card("fallout_le"))
    try:
        frags = C64.card_sound_ids(Ext4Reader(vol, 0, vol.size), "fallout_le")
    finally:
        vol.close()
    assert frags > 2000
    ctx = {}
    reading = CM.analyse(elf, names, ctx=ctx)
    got = C64.analyse(elf, names, frags, refs=reading.refs, ctx=ctx)
    assert got.note == "" and got.origin == "located" and got.calls >= 250
    sure = [c for c, ps in got.pairs.items() if any(p[1] in ("record", "next", "name") for p in ps)]
    assert len(sure) >= 400
    # by name, not number: each build renumbers its sounds (0.82 had CapStash_Lit at 273, 0.83 at 303)
    sid, kind = got.pairs["CapStash_Lit"][0][:2]
    assert kind == "record" and got.names[sid] == "SE FO CAPSTASH LIT"
    assert "next" in [p[1] for p in got.pairs["GameOver_Ghoul"]]
    assert got.modes                                        # the modes' own sound calls


# ---- a mode's own copy on a Spike 3 card --------------------------------------------------------
def _adrp(rd, pages):
    return 0x90000000 | ((pages & 3) << 29) | (((pages >> 2) & 0x7FFFF) << 5) | rd


def _add(rd, rn, imm):
    return 0x91000000 | (imm << 10) | (rn << 5) | rd


def test_an_adrp_add_pair_is_moved_to_a_far_new_name():
    at = 0x412340
    raw = bytearray(struct.pack("<III", _adrp(1, 0x10), 0xD503201F, _add(1, 1, 0x234)))
    ref = {"kind": S64.KIND_ADRP, "offs": [0, 8], "at": at}
    assert S64.reference_value(bytes(raw), ref) == 0x422234
    for new in (0x9F0A3C8, 0x5000, 0x412FFF):
        buf = bytearray(raw)
        for off, b in S64.retarget_writes(bytes(raw), ref, new):
            buf[off:off + len(b)] = b
        assert S64.reference_value(bytes(buf), ref) == new
        md = _cs()
        ins = list(md.disasm(bytes(buf), at))
        assert _imm(ins[0].op_str) + _imm(ins[2].op_str) == new, [i.op_str for i in ins]


@pytest.mark.parametrize("words,offs,why", [
    ((0x10000001,), [0], "adr"),                                  # adr x1: 1 MB reach
    ((_adrp(1, 1), _add(2, 1, 8)), [0, 4], "can't move"),         # add x2, x1: the page lives on
    ((_adrp(1, 1), 0xAA0103E3, _add(1, 1, 8)), [0, 8], "something else"),   # mov x3, x1 between
])
def test_a_reference_that_cannot_move_is_refused_with_why(words, offs, why):
    raw = struct.pack("<%dI" % len(words), *words)
    got = S64.retarget_check(raw, {"kind": S64.KIND_ADRP, "offs": offs, "at": 0x400000})
    assert why in got
    with pytest.raises(ValueError):
        S64.retarget_writes(raw, {"kind": S64.KIND_ADRP, "offs": offs, "at": 0x400000}, 0x9000000)


@pytest.mark.parametrize("prefix,done,kinds", [
    ("ac_dc_remastered", 9, {"adrp_a64"}),
    ("fallout_le", 13, {"adrp_a64", "rel_a64"}),       # a relocated pointer too; PAD-2001: +Vault Multiball's clips
])
def test_each_shared_clips_mode_can_get_its_own_copy(prefix, done, kinds):
    elf, names, _d = _read(prefix)
    reading = CM.analyse(elf, names)
    recs = [{"name": CM.own_name(c, m, names), "clip": c, "mode": m}
            for c in sorted(names) for m in reading.modes_of(c) if len(reading.modes_of(c)) > 1]
    loads, _r = S64._elf64(elf)
    base = (max(v + n for _o, v, n in loads) + 0xFFFF) & ~0xFFFF
    plan = CM.program_plan(elf, recs, names, base, reading=reading)
    assert CM.check_program(elf, plan)
    assert len(plan.done) == done and len(plan.done) + len(plan.skipped) == len(recs)
    assert {r.kind for r, _v in plan.moves} == kinds
    assert all(why for _r, why in plan.skipped)


def test_a_spike3_write_gives_a_mode_its_own_copy(tmp_path):
    """The Write step on the library's Pokemon card: the game program (its Generic mode now
    naming the copy, the name in a segment of its own), the bank with the copy added, and the
    copy's file at the path the bank gives it."""
    from pinball_decryptor.core import staged_changes
    from pinball_decryptor.plugins.stern import mode_write as MW, spike3_card, spike3_write, video_bank as VB
    from pinball_decryptor.plugins.stern.ext4 import Ext4Reader
    clip, mode = "PK_BGPattern_PokeBallGrey", "cmode_generic"
    elf, names, _d = _read("pokemon_le")
    vol = spike3_card.open_games(_card("pokemon_le"))
    try:
        reader = Ext4Reader(vol, 0, vol.size)
        d = "/pokemon_le/assets/lcd/auto_loaded/60ed7e5036b8ce09d35a3e101ea6fc1380b37d97"
        bank = VB.parse(bytes(reader.read_file_bytes(MW.lookup(reader, d + "/scene.radium"))))
        path = next(c.path for c in bank.library.entries if c.name == clip)
        proj = str(tmp_path / "proj")
        os.makedirs(os.path.join(proj, "video"))
        with open(os.path.join(proj, "video", "manifest.txt"), "w") as f:
            f.write("%s.mp4\t%s/scene.assets/%s\n" % (clip, d, path))
        name = CM.own_name(clip, mode, names)
        with open(os.path.join(proj, "video", name + ".mp4"), "wb") as f:
            f.write(b"\0" * 4096)
        staged_changes.save(proj, {CM.KEY: [{"name": name, "clip": clip, "mode": mode, "state": "own",
                                             "rel": "video/%s.mp4" % name, "of": "video/%s.mp4" % clip}]})
        lines = []
        jobs = spike3_write.own_clip_jobs(reader, proj, CM.records(proj), None, None, [],
                                          str(tmp_path / "work"), lambda m, *a: lines.append(m))
    finally:
        vol.close()
    rels = [r for r, _s in jobs]
    assert rels[0] == "pokemon_le/game" and rels[1] == d.lstrip("/") + "/scene.radium"
    assert rels[2].startswith(d.lstrip("/") + "/scene.assets/") and len(jobs) == 3
    with open(jobs[0][1], "rb") as f:
        prog = f.read()
    got = CM.analyse(prog, names | {name})
    assert got.modes_of(name) == [mode]
    assert mode not in got.modes_of(clip) and len(got.modes_of(clip)) == 7
    with open(jobs[1][1], "rb") as f:
        assert name in {c.name for c in VB.parse(f.read()).library.entries}
    assert any("plays a clip of its own" in m for m in lines)
