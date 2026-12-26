"""PAD-2204: Star Wars LE 0.98's Spike 3 port, carried from the emulator-proven 0.96 port.

0.98 is the same title one build on: every line of the 0.96 port is in the 0.98 port at 0.98's own addresses (s3port.py
paired the functions; coil_off, the challenge gate and ball end, flipper_query_call, device_fire_0-3, the message table
and the challenge scores table were placed by hand). What 0.98 changed is its start menu: TOURNAMENT joined it (the
list moved to sp+440 and holds 12 entries, COMPETITION is index 3) and the message ids moved (BALL %d 1256, STANDARD
1915, NORMAL PLAY 1916, COMPETITION 1920, CHALLENGE 1922). Its switches, lamps and events are 0.96's, its video bank is
0.96's, and unlike 0.96 its menu has a spare setting, so it takes Editions and Music Mode. The rig proofs
(docs/plans/spike3_modes.md, "Star Wars LE 0.98") are recorded in mode_project's tables; these tests keep the port and
those tables in step. The checks against the program run when PAD_S3_PROGRAMS names a folder holding
star_wars_2025_le-0.98.game.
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
from pinball_decryptor.plugins.stern import accessibility as Acc

from tests.spike3_mode_lines import carried

ROOT = pathlib.Path(__file__).resolve().parents[1]
PORTS = ROOT / "tools" / "spike2_emu" / "modes" / "sdk" / "ports" / "spike3"
TITLES = ROOT / "tools" / "spike3_emu" / "proofs" / "titles"
PROGS = os.environ.get("PAD_S3_PROGRAMS", "")
TITLE = "star_wars_2025_le"
SHA1 = "61ab788cc875c7b9357128ba79e8a28deb022861"

#: the values 0.98 changed, and what they are now
CHANGED = {"coop_ball_msg": 1256, "comp_menu_frame_list_at": 440, "comp_menu_frame_cap": 12, "comp_menu_index": 3,
           "comp_menu_index_msg": 1921, "comp_menu_end_msg": 1916, "attract_count": 192, "challenge_on_flag": 18,
           "challenge_menu_frame_list_at": 440, "challenge_menu_frame_cap": 12,
           "challenge_menu_frame_caption_msg": 1915, "challenge_menu_frame_name_msg": 1916,
           "challenge_menu_caption": 1922,
           "stock_rule_count": 78}                    # PAD-2379: 0.98 has one more mode of its own


def _port(version):
    return carried(MP.read_port(str(PORTS / ("%s-%s.port" % (TITLE, version)))))   # PAD-2506: without its mode start rules


def _lines(version, kind):
    text = (PORTS / ("%s-%s.port" % (TITLE, version))).read_text(encoding="utf-8")
    return [ln.split("#")[0].split() for ln in text.splitlines() if ln.startswith(kind + " ")]


def test_every_line_of_the_proven_port_is_carried():
    old, new = _port("0.96"), _port("0.98")
    for kind in ("site", "data", "value"):
        assert set(old[kind]) == set(new[kind]), kind
    for k, v in old["value"].items():
        assert new["value"][k] == CHANGED.get(k, v), k
    moved = [k for k in old["site"] if new["site"][k][0] == old["site"][k][0]]
    assert moved == [], moved                        # every site at 0.98's own address


def test_switches_lamps_and_events_are_0_96s():
    for kind in ("switch", "lamp", "cablamp", "event"):
        assert _lines("0.96", kind) == _lines("0.98", kind), kind


def test_the_head_names_the_program_and_the_rig_runs_it():
    head = (PORTS / ("%s-0.98.port" % TITLE)).read_text(encoding="utf-8")
    assert SHA1 in head and "PAD-2204" in head
    assert "\ngame           %s\nversion        0.98\n" % TITLE in head
    assert stock_reader.KNOWN_STOCK[SHA1] == TITLE + " 0.98.0"
    env = (TITLES / ("%s.env" % TITLE)).read_text(encoding="utf-8")
    assert "star_wars_2025_le-0_98_0_spike3" in env and "star_wars_2025_le-0.98.port" in env


def test_the_app_offers_on_0_98_what_the_rig_proved():
    b = MP.profile_from_port(str(PORTS / ("%s-0.98.port" % TITLE)))
    for part in ("multiball", "ball_save", "challenge", "clip"):
        assert b.can(part), dict(b.cannot).get(part)
    assert PC.port_ready(_port("0.98"))
    old, key = TITLE + "-0.96/spike3", TITLE + "-0.98/spike3"
    for table in (MP.MULTIBALL_PROVEN, MP.BALL_SAVE_PROVEN, MP.CHALLENGE_MENU_FRAME_PROVEN, MP.SPARE_IO_PROVEN,
                  MP.SWITCH_SHOTS_PROVEN, MP.VIDEO_PROVEN_SPIKE3):
        assert key in table and old in table
    # 0.98 kept 0.96's video bank: the same md5, and the clip proven on it
    assert MP.TITLE_SCENES[key] == MP.TITLE_SCENES[old] == dict(bank="f4eba4baa564300f00bd2a6c0b484ce7",
                                                                  clip_proven=True)


def test_the_sound_carriers_are_the_rig_census():
    assert Acc.carrier_calls(MP.profiles()["star_wars_2025_le_0_98_spike3"]) == (233, 282, 624, 703, 99)
    old = Acc.SPEAK_CARRIERS_A64["star_wars_2025_le_0_96_spike3"]
    assert all(0 < n - o <= 2 for n, o in zip(Acc.carrier_calls(MP.profiles()["star_wars_2025_le_0_98_spike3"]), old))


def _program():
    path = os.path.join(PROGS, "%s-0.98.game" % TITLE)
    if not PROGS or not os.path.isfile(path):
        pytest.skip("PAD_S3_PROGRAMS has no %s-0.98.game" % TITLE)
    from pinball_decryptor.plugins.stern import spike3_requests as S3R
    return S3R.Program(open(path, "rb").read())


def test_the_sites_are_the_programs_own_words():
    prog = _program()
    for name, rec in _port("0.98")["site"].items():
        va, w0, w1 = rec[:3]
        assert struct.unpack_from("<2I", prog.raw, prog.off(va)) == (w0, w1), name


def test_the_message_table_is_the_one_measured():
    prog = _program()
    port = _port("0.98")
    from pinball_decryptor.plugins.stern import portcoop
    assert portcoop.message_lines_a64(prog.raw) == ["data message_table          0x%08x" % port["data"]["message_table"],
                                                    "value coop_ball_msg          1256"]


def test_editions_and_music_mode_on_0_98_not_0_96():
    # the rig walk (edmusproof.sh, 2026-12-19) set MUSIC MODE 3, 1, 2 and EDITION 2, each read back from the store;
    # 0.96's menu has no setting to spare, 0.98's has one
    key = "star_wars_2025_le-0.98"
    assert key in S3MU.PROVEN and key not in S3MU.NO_ROW
    assert key in Ed.SPIKE3_PROVEN and key not in Ed.SPIKE3_FULL
    assert Ed.spike3_refusal(TITLE, "0.98.0") == ""
    assert "star_wars_2025_le-0.96" in Ed.SPIKE3_FULL and "star_wars_2025_le-0.96" in S3MU.NO_ROW
