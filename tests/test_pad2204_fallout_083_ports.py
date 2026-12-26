"""PAD-2204: Fallout LE 0.83's Spike 3 port, carried from the emulator-proven 0.82 port.

0.83 is the same title one build on: every line of the 0.82 port is in the 0.83 port at 0.83's own addresses (s3port.py
paired the functions; switch_hit2, challenge_scores_gate, flipper_query_call, the message table and the challenge
scores table were placed by hand), and only what 0.83 changed is different - the message ids (two more messages before
the start menu's: BALL %d 1258, STANDARD 1917, NORMAL PLAY 1918, CHALLENGE 1924) and the bus events (each 2 up: ball
end 0x36). Its one video bank was rewritten (60ed7e50, a new md5) and its sound carriers are 0.82's + 40. The rig
proofs (docs/plans/spike3_modes.md, "Fallout LE 0.83") are recorded in mode_project's tables; these tests keep the port
and those tables in step. The checks against the program run when PAD_S3_PROGRAMS names a folder holding
fallout_le-0.83.game.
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
TITLE = "fallout_le"
SHA1 = "47f13be3893e5990d10532df9909860d612f43a0"

#: the values 0.83 changed, and what they are now
CHANGED = {"coop_ball_msg": 1258, "comp_menu_index_msg": 1923, "comp_menu_end_msg": 1918,
           "challenge_menu_frame_caption_msg": 1917, "challenge_menu_frame_name_msg": 1918,
           "challenge_menu_caption": 1924, "ball_end_event": 0x36}


def _port(version):
    return carried(MP.read_port(str(PORTS / ("%s-%s.port" % (TITLE, version)))))   # PAD-2506: without its mode start rules


def _lines(version, kind):
    text = (PORTS / ("%s-%s.port" % (TITLE, version))).read_text(encoding="utf-8")
    return [ln.split("#")[0].split() for ln in text.splitlines() if ln.startswith(kind + " ")]


def test_every_line_of_the_proven_port_is_carried():
    old, new = _port("0.82"), _port("0.83")
    for kind in ("site", "data", "value"):
        assert set(old[kind]) == set(new[kind]), kind
    for k, v in old["value"].items():
        assert new["value"][k] == CHANGED.get(k, v), k
    moved = [k for k in old["site"] if new["site"][k][0] == old["site"][k][0]]
    assert moved == [], moved                        # every site at 0.83's own address


def test_switches_and_lamps_are_0_82s_and_the_events_moved_up_2():
    for kind in ("switch", "lamp", "cablamp"):
        assert _lines("0.82", kind) == _lines("0.83", kind), kind
    ev = {a[1]: int(a[2], 16) for a in _lines("0.82", "event")}
    assert {a[1]: int(a[2], 16) for a in _lines("0.83", "event")} == {k: v + 2 for k, v in ev.items()}


def test_the_head_names_the_program_and_the_rig_runs_it():
    head = (PORTS / ("%s-0.83.port" % TITLE)).read_text(encoding="utf-8")
    assert SHA1 in head and "PAD-2204" in head
    assert "\ngame           %s\nversion        0.83\n" % TITLE in head
    assert stock_reader.KNOWN_STOCK[SHA1] == TITLE + " 0.83.0"
    env = (TITLES / ("%s.env" % TITLE)).read_text(encoding="utf-8")
    assert "fallout_le-0_83_0_spike3" in env and "fallout_le-0.83.port" in env


def test_the_app_offers_on_0_83_what_the_rig_proved():
    b = MP.profile_from_port(str(PORTS / ("%s-0.83.port" % TITLE)))
    for part in ("multiball", "ball_save", "challenge", "clip"):
        assert b.can(part), dict(b.cannot).get(part)
    assert PC.port_ready(_port("0.83"))
    old, key = TITLE + "-0.82/spike3", TITLE + "-0.83/spike3"
    for table in (MP.MULTIBALL_PROVEN, MP.BALL_SAVE_PROVEN, MP.CHALLENGE_MENU_FRAME_PROVEN, MP.SPARE_IO_PROVEN):
        assert key in table
    # 0.83 rewrote its one video bank (60ed7e50): the same scene, a new md5, and the clip proven on it
    assert MP.TITLE_SCENES[key] == dict(bank="c1e465960f9bf365b3831e6150ecaba4", clip_proven=True)
    assert MP.TITLE_SCENES[old]["bank"] != MP.TITLE_SCENES[key]["bank"]


def test_the_sound_carriers_are_0_82s_moved_up_40():
    assert Acc.carrier_calls(MP.profiles()["fallout_le_0_83_spike3"]) == tuple(
        n + 40 for n in Acc.SPEAK_CARRIERS_A64["fallout_le_0_82_spike3"])


def _program():
    path = os.path.join(PROGS, "%s-0.83.game" % TITLE)
    if not PROGS or not os.path.isfile(path):
        pytest.skip("PAD_S3_PROGRAMS has no %s-0.83.game" % TITLE)
    from pinball_decryptor.plugins.stern import spike3_requests as S3R
    return S3R.Program(open(path, "rb").read())


def test_the_sites_are_the_programs_own_words():
    prog = _program()
    for name, rec in _port("0.83")["site"].items():
        va, w0, w1 = rec[:3]
        assert struct.unpack_from("<2I", prog.raw, prog.off(va)) == (w0, w1), name


def test_the_message_table_is_the_one_measured():
    prog = _program()
    port = _port("0.83")
    from pinball_decryptor.plugins.stern import portcoop
    assert portcoop.message_lines_a64(prog.raw) == ["data message_table          0x%08x" % port["data"]["message_table"],
                                                    "value coop_ball_msg          1258"]


def test_editions_and_music_mode_as_on_0_82():
    # the rig walk (edmusproof.sh, 2026-12-18) set MUSIC MODE 3, 1, 2 and EDITION 2, each read back from the store
    key = "fallout_le-0.83"
    assert key in S3MU.PROVEN and key not in S3MU.NO_ROW
    assert key in Ed.SPIKE3_PROVEN and key not in Ed.SPIKE3_FULL
    assert Ed.spike3_refusal("fallout_le", "0.83.0") == ""


def test_video_mode_offered_like_082():
    # PAD-2204: the screen game 15/15 on 0.83, as on 0.82
    from pinball_decryptor.plugins.stern import mode_project as mp
    assert "fallout_le-0.83/spike3" in mp.VIDEO_PROVEN_SPIKE3
    assert "fallout_le-0.82/spike3" in mp.VIDEO_PROVEN_SPIKE3
