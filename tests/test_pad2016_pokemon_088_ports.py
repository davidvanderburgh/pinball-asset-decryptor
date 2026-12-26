"""PAD-2016: Pokemon LE and Pro 0.88's Spike 3 ports, carried from the emulator-proven 0.87 ports.

0.88 is the same title one build on: every line of each 0.87 port is in its 0.88 port at 0.88's own addresses, and
only what 0.88 changed is different - the message ids (two more messages before the start menu's: STANDARD 1917,
COMPETITION 1922, CHALLENGE 1924, BALL %d 1258) and the attract table (64 pages). surface_set_video takes a third
argument on 0.88 (0 from the game's own calls), which the runtime now passes on every build. The rig proofs
(docs/plans/spike3_modes.md, "Pokemon LE and Pro 0.88") are recorded in mode_project's tables; these tests keep the
ports and those tables in step. The checks against the programs run when PAD_S3_PROGRAMS names a folder holding
pokemon_le-0.88.game / pokemon_pro-0.88.game (and the 0.87 programs for the lamp check).
"""
import os
import pathlib
import struct
import sys

import pytest

from pinball_decryptor.plugins.stern import mode_project as MP
from pinball_decryptor.plugins.stern import prolonged_comp as PC

from tests.spike3_mode_lines import cannot, carried

ROOT = pathlib.Path(__file__).resolve().parents[1]
PORTS = ROOT / "tools" / "spike2_emu" / "modes" / "sdk" / "ports" / "spike3"
RUNTIME = ROOT / "tools" / "spike2_emu" / "modes" / "sdk" / "pad_mode_runtime.c"
PROGS = os.environ.get("PAD_S3_PROGRAMS", "")
SHA1 = {"pokemon_le": "0dce21f0e6720e49050bb77f34d79a6857e7485f", "pokemon_pro": "6e1578979be96c0dcea3e300642465c1a69a433b"}
BANK = "ff9a569d6051d790a26da3ca1174e493"      # 60ed7e50's scene.radium on both 0.88 cards

#: the values 0.88 changed, and what they are now
CHANGED = {
    "comp_menu_index_msg": 1923, "comp_menu_end_msg": 1918, "challenge_menu_frame_caption_msg": 1917,
    "challenge_menu_frame_name_msg": 1918, "challenge_menu_caption": 1924, "coop_ball_msg": 1258, "attract_count": 64,
}
TITLES = ("pokemon_le", "pokemon_pro")
#: PAD-2074 gave 0.88 (the latest build) the Pikachu post, the Meowth balloon and the shaker; 0.87 stays as it was
ADDED = ("shake", "drive_left", "meowth_balloon_", "pikachu_post_", "coil_rec_size", "magnet_proc",
         "wifi_qr_store")                     # PAD-2143: the phone Wi-Fi QR line, placed on 0.88 only
ADDED_PARTS = ("coils", "shaker",
               "own_sound", "lights", "stack")   # PAD-2505: proven on each title's newest build


def _ours(names):
    return {k for k in names if not (isinstance(k, str) and k.startswith(ADDED))}


def _port(name):
    return carried(MP.read_port(str(PORTS / (name + ".port"))))   # PAD-2506: without its mode start rules


@pytest.mark.parametrize("title", TITLES)
def test_every_line_of_the_proven_port_is_carried(title):
    old, new = _port(title + "-0.87"), _port(title + "-0.88")
    for kind in ("site", "data", "value", "scene", "switch", "lamp", "cablamp", "event"):
        assert set(old[kind]) == _ours(new[kind]), kind
    for k, v in old["value"].items():
        assert new["value"][k] == CHANGED.get(k, v), k
    for kind in ("switch", "lamp", "cablamp", "event", "scene"):
        assert old[kind] == new[kind], kind          # the device table, the lights and the bank scene are 0.87's
    moved = [k for k in old["site"] if new["site"][k][0] == old["site"][k][0]]
    assert moved == [], moved                        # every site at 0.88's own address


@pytest.mark.parametrize("title", TITLES)
def test_the_head_names_the_program(title):
    head = (PORTS / (title + "-0.88.port")).read_text(encoding="utf-8")
    assert SHA1[title] in head and "PAD-2016" in head
    assert "\ngame           %s\nversion        0.88\n" % title in head


@pytest.mark.parametrize("title", TITLES)
def test_the_app_offers_on_0_88_what_it_offers_on_0_87(title):
    a = MP.profile_from_port(str(PORTS / (title + "-0.87.port")))
    b = MP.profile_from_port(str(PORTS / (title + "-0.88.port")))
    assert sorted(set(cannot(a)) - set(ADDED_PARTS)) == sorted(cannot(b))
    for part in ("ball_save", "multiball", "challenge", "clip"):
        assert b.can(part), dict(b.cannot).get(part)
    assert PC.port_ready(_port(title + "-0.88"))
    key = title + "-0.88/spike3"
    for table in (MP.MULTIBALL_PROVEN, MP.BALL_SAVE_PROVEN, MP.SWITCH_SHOTS_PROVEN, MP.VIDEO_PROVEN_SPIKE3,
                  MP.SPARE_IO_PROVEN):
        assert key in table
    assert "PENDING" not in MP.CHALLENGE_MENU_FRAME_PROVEN[key]
    assert MP.TITLE_SCENES[key] == dict(bank=BANK, clip_proven=True)


def test_the_runtime_passes_surface_set_videos_third_argument():
    src = RUNTIME.read_text(encoding="utf-8")
    body = src[src.index("static int sv_call(void *surf, void *name)"):]
    body = body[:body.index("\n}\n")]
    assert '(int (*)(void *, void *, int))(unsigned long)fn("surface_set_video"))(surf, name, 0)' in body
    assert "(int (*)(void *, void *))(unsigned long)fn(\"surface_set_video\")" not in src   # every call goes through it


def _program(title, version="0.88"):
    path = os.path.join(PROGS, "%s-%s.game" % (title, version))
    if not PROGS or not os.path.isfile(path):
        pytest.skip("PAD_S3_PROGRAMS has no %s-%s.game" % (title, version))
    from pinball_decryptor.plugins.stern import spike3_requests as S3R
    return S3R.Program(open(path, "rb").read())


@pytest.mark.parametrize("title", TITLES)
def test_the_sites_are_the_programs_own_words(title):
    prog = _program(title)
    for name, rec in _port(title + "-0.88")["site"].items():
        va, w0, w1 = rec[:3]
        assert struct.unpack_from("<2I", prog.raw, prog.off(va)) == (w0, w1), name


@pytest.mark.parametrize("title", TITLES)
def test_the_start_menu_and_messages_are_the_ones_measured(title):
    prog = _program(title)
    port = _port(title + "-0.88")
    va = port["site"]["comp_menu_frame"][0]

    def w(at, n=1):
        return struct.unpack_from("<%dI" % n, prog.raw, prog.off(at))

    assert w(va) == (0xB874DAFA,)                  # ldr w26, [x23, w20, sxtw #2]: the index under cursor w20
    assert 0xB9008FE1 in w(va - 0x70, 8)           # str w1, [sp, #0x8c]: the count - 1, once, before the loop
    assert w(va - 0x14) == (0xB9408FE1,)           # ldr w1, [sp, #0x8c]: the right press wraps at the last index
    assert PC.card_lines(prog.raw) == (17, 1922, 1917)
    from pinball_decryptor.plugins.stern import portcoop
    assert portcoop.message_lines_a64(prog.raw) == ["data message_table          0x%08x" % port["data"]["message_table"],
                                                    "value coop_ball_msg          1258"]


@pytest.mark.parametrize("title", TITLES)
def test_surface_set_video_is_the_three_argument_one(title):
    prog = _program(title)
    va = _port(title + "-0.88")["site"]["surface_set_video"][0]
    assert 0x2A0203F6 in struct.unpack_from("<12I", prog.raw, prog.off(va))   # mov w22, w2: the third argument kept


@pytest.mark.parametrize("title", TITLES)
def test_s3port_reads_the_lamps_past_the_other_table(title):
    """PAD-2016: on 0.88 a table the light setter also loads is pointers-or-zero all the way too; s3port took it and
    read no lamps on the LE. Only a table whose ids are all lights is the light table: 0.88's lamps are 0.87's."""
    old, new = (os.path.join(PROGS, "%s-%s.game" % (title, v)) for v in ("0.87", "0.88"))
    if not PROGS or not (os.path.isfile(old) and os.path.isfile(new)):
        pytest.skip("PAD_S3_PROGRAMS has no %s 0.87 and 0.88 programs" % title)
    sys.path.insert(0, str(ROOT / "tools" / "spike3_emu"))
    import s3port

    def lamps(path, version):
        t = s3port.Elf(path)
        s3port.scan(t)
        placed = {k: v[0] for k, v in _port("%s-%s" % (title, version))["site"].items()}
        return [ln for ln in s3port.lamp_lines_a64(t, placed) if ln.startswith("lamp ")]

    got = lamps(new, "0.88")
    assert len(got) == 90 and got == lamps(old, "0.87")


def test_the_spoken_scores_carriers_of_0_88():
    """PAD-2016: the census (s3soundcensus.sh) heard 494 of the candidates on both 0.88 builds: the LE and Pro share
    five carriers. Request 50 is not one: its record is priority 251 (the runtime cannot lower it for the words)."""
    from pinball_decryptor.plugins.stern import accessibility as AC
    le, pro = (AC.carrier_calls(MP.profiles()["%s_0_88_spike3" % t]) for t in TITLES)
    assert le == pro == (495, 492, 521, 659, 550)
    assert AC.carrier_calls(MP.profiles()["pokemon_le_0_88_spike3"]) == le


@pytest.mark.parametrize("title", TITLES)
def test_every_carrier_takes_the_runtimes_priority(title):
    """s3carriers.py leaves out a request whose record pm_sound_priority refuses (priority past 9, check byte set)."""
    from pinball_decryptor.plugins.stern import accessibility as AC
    prog = _program(title)
    sys.path.insert(0, str(ROOT / "tools" / "spike3_emu" / "proofs"))
    import s3carriers
    reg = next(a for a, t in prog.rel.items() if t == _port(title + "-0.88")["data"]["sound_requests"]
               and prog.u64(a + 16) == 32)
    table = prog.rel[reg]
    for req in AC.carrier_calls(MP.profiles()["%s_0_88_spike3" % title]):
        assert s3carriers._takes_priority(prog, table, reg, req), req
    assert not s3carriers._takes_priority(prog, table, reg, 50)
