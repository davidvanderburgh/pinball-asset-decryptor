"""PAD-2204: The Walking Dead Remastered LE 0.95's Spike 3 port, carried from the emulator-proven 0.92 port.

0.95 is the same title one build on: every line of the 0.92 port is in the 0.95 port at 0.95's own addresses, and
only what 0.95 changed is different - the message ids (four more messages before the start menu's: STANDARD 1917,
COMPETITION 1922, CHALLENGE 1924, BALL %d 1258) and the attract table (51 pages). The rig proofs
(docs/plans/spike3_modes.md, "The Walking Dead Remastered LE 0.95") are recorded in mode_project's tables; these tests
keep the port and those tables in step. The checks against the program run when PAD_S3_PROGRAMS names a folder holding
walking_dead_remastered_le-0.95.game.
"""
import os
import pathlib
import struct

import pytest

from pinball_decryptor.plugins.stern import mode_project as MP
from pinball_decryptor.plugins.stern import prolonged_comp as PC
from pinball_decryptor.plugins.stern import stock_reader

from tests.spike3_mode_lines import cannot, carried

ROOT = pathlib.Path(__file__).resolve().parents[1]
PORTS = ROOT / "tools" / "spike2_emu" / "modes" / "sdk" / "ports" / "spike3"
PROGS = os.environ.get("PAD_S3_PROGRAMS", "")
TITLE = "walking_dead_remastered_le"
SHA1 = "4cd92d072a97e5dacf5aea2a7195327497a894ae"
BANK = "f76026959e64d43e0223035b79a83bdf"      # 71e39c43's scene.radium on the 0.95 card (the in-play bank)

#: the values 0.95 changed, and what they are now
CHANGED = {"challenge_menu_caption": 1924, "coop_ball_msg": 1258, "attract_count": 51}


def _port(version):
    return carried(MP.read_port(str(PORTS / ("%s-%s.port" % (TITLE, version)))))   # PAD-2506: without its mode start rules


def test_every_line_of_the_proven_port_is_carried():
    old, new = _port("0.92"), _port("0.95")
    # PAD-2379: each version lists its own modes (0.95 has one more, All Out War), numbered in its own order
    names = [{v for k, v in p["value"].items() if k.startswith("gmode_name_")} for p in (old, new)]
    assert names[1] >= names[0]
    for p in (old, new):
        for kind in ("site", "data", "value"):
            p[kind] = {k: v for k, v in p[kind].items() if not k.startswith("gmode_")}
    for kind in ("site", "data", "value", "scene", "switch", "lamp", "cablamp", "event"):
        assert set(old[kind]) == set(new[kind]), kind
    for k, v in old["value"].items():
        assert new["value"][k] == CHANGED.get(k, v), k
    for kind in ("switch", "lamp", "cablamp", "event", "scene"):
        assert old[kind] == new[kind], kind          # the device table, the lights and the bank scene are 0.92's
    moved = [k for k in old["site"] if new["site"][k][0] == old["site"][k][0]]
    assert moved == [], moved                        # every site at 0.95's own address


def test_the_head_names_the_program():
    head = (PORTS / ("%s-0.95.port" % TITLE)).read_text(encoding="utf-8")
    assert SHA1 in head and "PAD-2204" in head
    assert "\ngame           %s\nversion        0.95\n" % TITLE in head
    assert stock_reader.KNOWN_STOCK[SHA1] == TITLE + " 0.95.0"


def test_the_app_offers_on_0_95_what_it_offers_on_0_92():
    a = MP.profile_from_port(str(PORTS / ("%s-0.92.port" % TITLE)))
    b = MP.profile_from_port(str(PORTS / ("%s-0.95.port" % TITLE)))
    # PAD-2505: a mode's own sounds, lights and wait are proven on the newest build
    assert sorted(set(cannot(a)) - {"own_sound", "lights", "stack"}) == sorted(cannot(b))
    for part in ("ball_save", "multiball", "challenge", "clip"):
        assert b.can(part), dict(b.cannot).get(part)
    assert PC.port_ready(_port("0.95"))
    key = TITLE + "-0.95/spike3"
    for table in (MP.MULTIBALL_PROVEN, MP.BALL_SAVE_PROVEN, MP.SWITCH_SHOTS_PROVEN, MP.SWITCH_EDGE_PROVEN,
                  MP.VIDEO_PROVEN_SPIKE3, MP.SPARE_IO_PROVEN):
        assert key in table
    assert MP.CHALLENGE_MENU_PROVEN[key] == MP.CHALLENGE_MENU_PROVEN[TITLE + "-0.92/spike3"]
    assert MP.TITLE_SCENES[key] == dict(bank=BANK, clip_proven=True)


def _program():
    path = os.path.join(PROGS, "%s-0.95.game" % TITLE)
    if not PROGS or not os.path.isfile(path):
        pytest.skip("PAD_S3_PROGRAMS has no %s-0.95.game" % TITLE)
    from pinball_decryptor.plugins.stern import spike3_requests as S3R
    return S3R.Program(open(path, "rb").read())


def test_the_sites_are_the_programs_own_words():
    prog = _program()
    for name, rec in _port("0.95")["site"].items():
        va, w0, w1 = rec[:3]
        assert struct.unpack_from("<2I", prog.raw, prog.off(va)) == (w0, w1), name


def test_the_start_menu_messages_are_the_ones_measured():
    prog = _program()
    port = _port("0.95")
    assert PC.card_lines(prog.raw) == (17, 1922, 1917)
    from pinball_decryptor.plugins.stern import portcoop
    assert portcoop.message_lines_a64(prog.raw) == ["data message_table          0x%08x" % port["data"]["message_table"],
                                                    "value coop_ball_msg          1258"]
