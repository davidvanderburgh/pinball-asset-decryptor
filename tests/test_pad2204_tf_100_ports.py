"""PAD-2204: Transformers LE 1.00's Spike 3 port, carried from the emulator-proven 0.96 port.

1.00 is the same title one build on: every line of the 0.96 port is in the 1.00 port at 1.00's own addresses, and
only what 1.00 changed is different - the message ids (two more messages before the start menu's: BALL %d 1258,
STANDARD 1917, NORMAL PLAY 1918, CHALLENGE 1924), the bus events (each 2 up: ball end 0x36) and the attract table
(64 pages). The switch census on the rig gave 0.96's switch ids for all 37 switch lines, and the program's light
table gives 0.96's 89 lamps. The rig proofs (docs/plans/spike3_modes.md, "Transformers LE 1.00") are recorded in
mode_project's tables; these tests keep the port and those tables in step. The checks against the program run when
PAD_S3_PROGRAMS names a folder holding transformers_mtmte_le-1.00.game.
"""
import os
import pathlib
import struct

import pytest

from pinball_decryptor.plugins.stern import mode_project as MP
from pinball_decryptor.plugins.stern import prolonged_comp as PC
from pinball_decryptor.plugins.stern import stock_reader
from pinball_decryptor.plugins.stern import editions as Ed
from pinball_decryptor.plugins.stern import spike3_music as S3MU

from tests.spike3_mode_lines import cannot, carried

ROOT = pathlib.Path(__file__).resolve().parents[1]
PORTS = ROOT / "tools" / "spike2_emu" / "modes" / "sdk" / "ports" / "spike3"
TITLES = ROOT / "tools" / "spike3_emu" / "proofs" / "titles"
PROGS = os.environ.get("PAD_S3_PROGRAMS", "")
TITLE = "transformers_mtmte_le"
SHA1 = "a7343255a4aee1da2ba4c94f8cd2b331e00025bb"

#: the values 1.00 changed, and what they are now
CHANGED = {"coop_ball_msg": 1258, "comp_menu_index_msg": 1923, "comp_menu_end_msg": 1918,
           "challenge_menu_frame_caption_msg": 1917, "challenge_menu_frame_name_msg": 1918,
           "challenge_menu_caption": 1924, "ball_end_event": 0x36, "attract_count": 64,
           "stock_field": 0x30}                       # PAD-2379: where a mode keeps its running state


def _port(version):
    return carried(MP.read_port(str(PORTS / ("%s-%s.port" % (TITLE, version)))))   # PAD-2506: without its mode start rules


def _lines(version, kind):
    text = (PORTS / ("%s-%s.port" % (TITLE, version))).read_text(encoding="utf-8")
    return [ln.split("#")[0].split() for ln in text.splitlines() if ln.startswith(kind + " ")]


def test_every_line_of_the_proven_port_is_carried():
    old, new = _port("0.96"), _port("1.00")
    for kind in ("site", "data", "value"):
        # PAD-2371: 1.00 has the start menu's countdown and its frame at the loop's head (0.96 has no whole program to find
        # them in: it keeps the frame after the cursor moved)
        extra = {k for k in new[kind] if k.startswith("start_menu_") or k.endswith("_menu_frame_buttons_reg")}
        gone = {k for k in old[kind] if k.endswith("_menu_frame_moved")}
        assert set(old[kind]) - gone == set(new[kind]) - extra, kind
    for k, v in old["value"].items():
        if not k.endswith("_menu_frame_moved"):
            assert new["value"][k] == CHANGED.get(k, v), k
    moved = [k for k in old["site"] if new["site"][k][0] == old["site"][k][0]]
    assert moved == [], moved                        # every site at 1.00's own address


def test_switches_and_lamps_are_0_96s_and_the_events_moved_up_2():
    for kind in ("switch", "lamp", "cablamp"):
        assert _lines("0.96", kind) == _lines("1.00", kind), kind
    ev = {a[1]: int(a[2], 16) for a in _lines("0.96", "event")}
    assert {a[1]: int(a[2], 16) for a in _lines("1.00", "event")} == {k: v + 2 for k, v in ev.items()}
    ids = [ln for ln in (TITLES / ("%s-1.00.switch_ids" % TITLE)).read_text().splitlines() if not ln.startswith("#")]
    old = [ln for ln in (TITLES / ("%s-0.96.switch_ids" % TITLE)).read_text().splitlines() if not ln.startswith("#")]
    assert ids == old and len(ids) == 37


def test_the_head_names_the_program():
    head = (PORTS / ("%s-1.00.port" % TITLE)).read_text(encoding="utf-8")
    assert SHA1 in head and "PAD-2204" in head
    assert "\ngame           %s\nversion        1.00\n" % TITLE in head
    assert stock_reader.KNOWN_STOCK[SHA1] == TITLE + " 1.00.0"


def test_the_app_offers_on_1_00_what_it_offers_on_0_96():
    a = MP.profile_from_port(str(PORTS / ("%s-0.96.port" % TITLE)))
    b = MP.profile_from_port(str(PORTS / ("%s-1.00.port" % TITLE)))
    # all but the ball save: 1.00's own save never ran out in the rig, so its control could not end a ball (greyed)
    assert sorted(set(cannot(b)) - set(cannot(a))) == ["ball_save"]
    for part in ("multiball", "challenge", "clip"):
        assert b.can(part), dict(b.cannot).get(part)
    assert PC.port_ready(_port("1.00"))
    old, key = TITLE + "-0.96/spike3", TITLE + "-1.00/spike3"
    for table in (MP.MULTIBALL_PROVEN, MP.SWITCH_SHOTS_PROVEN, MP.SWITCH_EDGE_PROVEN,
                  MP.SPARE_IO_PROVEN):
        assert key in table
    assert key not in MP.BALL_SAVE_PROVEN and old in MP.BALL_SAVE_PROVEN
    assert key in MP.CHALLENGE_MENU_FRAME_PROVEN
    # 1.00 rewrote its one video bank (60ed7e50): the same scene, a new md5, and the clip proven on it
    assert MP.TITLE_SCENES[key] == dict(bank="af6607879614762af86c0ab83651a167", clip_proven=True)
    assert MP.TITLE_SCENES[old]["bank"] != MP.TITLE_SCENES[key]["bank"]


def _program():
    path = os.path.join(PROGS, "%s-1.00.game" % TITLE)
    if not PROGS or not os.path.isfile(path):
        pytest.skip("PAD_S3_PROGRAMS has no %s-1.00.game" % TITLE)
    from pinball_decryptor.plugins.stern import spike3_requests as S3R
    return S3R.Program(open(path, "rb").read())


def test_the_sites_are_the_programs_own_words():
    prog = _program()
    for name, rec in _port("1.00")["site"].items():
        va, w0, w1 = rec[:3]
        assert struct.unpack_from("<2I", prog.raw, prog.off(va)) == (w0, w1), name


def test_the_message_table_is_the_one_measured():
    prog = _program()
    port = _port("1.00")
    from pinball_decryptor.plugins.stern import portcoop
    assert portcoop.message_lines_a64(prog.raw) == ["data message_table          0x%08x" % port["data"]["message_table"],
                                                    "value coop_ball_msg          1258"]


def test_editions_and_music_mode_as_on_0_96():
    # the rig walk (edmusproof.sh, 2026-12-18) set MUSIC MODE 3, 1, 2 and EDITION 2, each read back from the store
    key = "transformers_mtmte_le-1.00"
    assert key in S3MU.PROVEN and key not in S3MU.NO_ROW
    assert key in Ed.SPIKE3_PROVEN and key not in Ed.SPIKE3_FULL
    assert Ed.spike3_refusal("transformers_mtmte_le", "1.00.0") == ""
