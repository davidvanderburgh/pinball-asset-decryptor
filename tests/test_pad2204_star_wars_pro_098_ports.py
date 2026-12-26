"""PAD-2204: Star Wars Pro 0.98's Spike 3 port.

Pro 0.98 runs LE 0.98's code: s3port.py paired 14,485 of its functions with the LE 0.98 port's program (10,891 with
Pro 0.84's), every hand-placed site matched at 32 of 32 words, and the start menu's frame and the challenge scores
gate are word for word LE 0.98's. So the port's sites, data and values are LE 0.98's at Pro 0.98's own addresses, its
events are LE 0.98's, and its switches and lamps are Pro 0.84's (a rig census gave 0.84's ids for all 27 lines). The
rig proofs (docs/plans/spike3_modes.md, "Star Wars 2025 Pro 0.98") are recorded in mode_project's tables; these tests
keep the port and those tables in step. The checks against the program run when PAD_S3_PROGRAMS names a folder
holding star_wars_2025_pro-0.98.game.
"""
import os
import pathlib
import struct

import pytest

from pinball_decryptor.plugins.stern import mode_project as MP
from pinball_decryptor.plugins.stern import prolonged_comp as PC
from pinball_decryptor.plugins.stern import stock_reader

from tests.spike3_mode_lines import carried

ROOT = pathlib.Path(__file__).resolve().parents[1]
PORTS = ROOT / "tools" / "spike2_emu" / "modes" / "sdk" / "ports" / "spike3"
TITLES = ROOT / "tools" / "spike3_emu" / "proofs" / "titles"
PROGS = os.environ.get("PAD_S3_PROGRAMS", "")
TITLE = "star_wars_2025_pro"
SHA1 = "7baea3b49f598d860abc983a94f43393e987bdbb"


def _read(name):
    return carried(MP.read_port(str(PORTS / name)))   # PAD-2506: without its mode start rules


def _lines(name, kind):
    text = (PORTS / name).read_text(encoding="utf-8")
    return [ln.split("#")[0].split() for ln in text.splitlines() if ln.startswith(kind + " ")]


PRO, OLD, LE = "star_wars_2025_pro-0.98.port", "star_wars_2025_pro-0.84.port", "star_wars_2025_le-0.98.port"


def test_the_code_lines_are_le_0_98s():
    new, le, old = _read(PRO), _read(LE), _read(OLD)
    for kind in ("site", "data", "value"):
        assert set(new[kind]) == set(le[kind]), kind
    assert new["value"] == le["value"]
    # PAD-2371: 0.98 has the start menu's countdown too (0.84 has no whole program to find it in)
    assert set(old["site"]) == {k for k in new["site"] if not k.startswith("start_menu_")}
    assert [k for k in old["site"] if new["site"][k][0] == old["site"][k][0]] == []   # every site at 0.98's own address
    assert [k for k in le["site"] if new["site"][k][0] == le["site"][k][0]] == []     # and not the LE program's
    assert _lines(PRO, "event") == _lines(LE, "event")


def test_switches_are_pro_0_84s_and_so_are_the_lamps_but_for_their_numbers():
    """PAD-2505: 0.98 put 276 topper lights ahead of the inserts, so the lamps are the same under new light numbers"""
    assert _lines(OLD, "switch") == _lines(PRO, "switch")
    for kind in ("lamp", "cablamp"):
        old, new = _lines(OLD, kind), _lines(PRO, kind)
        assert [ln[:1] + ln[2:] for ln in old] == [ln[:1] + ln[2:] for ln in new], kind
        for a, b in zip(old, new):
            a, b = ([int(i) for i in ln[1].split(",")] for ln in (a, b))
            assert b == [i + 276 if i >= 129 else i for i in a]


def test_the_head_names_the_program_and_the_rig_runs_it():
    head = (PORTS / PRO).read_text(encoding="utf-8")
    assert SHA1 in head and "PAD-2204" in head
    assert "\ngame           %s\nversion        0.98\n" % TITLE in head
    assert stock_reader.KNOWN_STOCK[SHA1] == TITLE + " 0.98.0"
    env = (TITLES / ("%s.env" % TITLE)).read_text(encoding="utf-8")
    assert "star_wars_2025_pro-0_98_0_spike3" in env and PRO in env


def test_the_app_offers_on_0_98_what_the_rig_proved():
    b = MP.profile_from_port(str(PORTS / PRO))
    for part in ("multiball", "ball_save", "challenge", "clip"):
        assert b.can(part), dict(b.cannot).get(part)
    assert PC.port_ready(_read(PRO))
    old, key = TITLE + "-0.84/spike3", TITLE + "-0.98/spike3"
    for table in (MP.MULTIBALL_PROVEN, MP.BALL_SAVE_PROVEN, MP.CHALLENGE_MENU_FRAME_PROVEN, MP.SPARE_IO_PROVEN,
                  MP.SWITCH_SHOTS_PROVEN, MP.VIDEO_PROVEN_SPIKE3):
        assert key in table and old in table
    # 0.98 kept 0.84's video bank: the same md5, and the clip proven on it
    assert MP.TITLE_SCENES[key] == MP.TITLE_SCENES[old] == dict(bank="4b0834ccf5aac497528a805d5f6b35a4",
                                                                  clip_proven=True)


def _program():
    path = os.path.join(PROGS, "%s-0.98.game" % TITLE)
    if not PROGS or not os.path.isfile(path):
        pytest.skip("PAD_S3_PROGRAMS has no %s-0.98.game" % TITLE)
    from pinball_decryptor.plugins.stern import spike3_requests as S3R
    return S3R.Program(open(path, "rb").read())


def test_the_sites_are_the_programs_own_words():
    prog = _program()
    for name, rec in _read(PRO)["site"].items():
        va, w0, w1 = rec[:3]
        assert struct.unpack_from("<2I", prog.raw, prog.off(va)) == (w0, w1), name


def test_the_message_table_is_the_one_measured():
    prog = _program()
    from pinball_decryptor.plugins.stern import portcoop
    assert portcoop.message_lines_a64(prog.raw) == ["data message_table          0x%08x" % _read(PRO)["data"]["message_table"],
                                                    "value coop_ball_msg          1256"]


def test_editions_and_music_mode_on_0_98_not_0_84():
    # the rig walk (edmusproof.sh, 2026-12-19) set MUSIC MODE 3, 1, 2 and EDITION 2, each read back from the store;
    # 0.84's menu has no setting to spare, 0.98's (the LE 0.98's) has one
    from pinball_decryptor.plugins.stern import editions as Ed
    from pinball_decryptor.plugins.stern import spike3_music as S3MU
    key = TITLE + "-0.98"
    assert key in S3MU.PROVEN and key not in S3MU.NO_ROW
    assert key in Ed.SPIKE3_PROVEN and key not in Ed.SPIKE3_FULL
    assert Ed.spike3_refusal(TITLE, "0.98.0") == ""
    assert TITLE + "-0.84" in Ed.SPIKE3_FULL and TITLE + "-0.84" in S3MU.NO_ROW


def test_the_sound_carriers_are_the_rig_census():
    # the census on Pro 0.98 found the LE 0.98's carriers: the two run the one code
    from pinball_decryptor.plugins.stern import accessibility as Acc
    assert Acc.carrier_calls(MP.profiles()["star_wars_2025_pro_0_98_spike3"]) == (233, 282, 624, 703, 99)
    assert Acc.carrier_calls(MP.profiles()["star_wars_2025_pro_0_98_spike3"]) == Acc.carrier_calls(MP.profiles()["star_wars_2025_le_0_98_spike3"])
