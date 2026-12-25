"""PAD-2378: AC/DC Remastered 0.87 (Spike 3) takes what the other current Spike 3 titles take: co-op and team games,
handicaps, the MODE CHALLENGE, clips, a mode's own sounds, music modes, editions, spoken scores, colour-blind inserts,
attract items and flipper sounds, spare switches and coils, and video modes. Its port's sites, and the three things it
needed of the runtime: a handicap pick that comes before the game's own song select, a pick's own line on the score
panel, and a concert film that waits while a mode's clip plays."""
import os
import re
from pathlib import Path

import pytest

from pinball_decryptor.plugins.stern import accessibility as AC
from pinball_decryptor.plugins.stern import attract_items as AI
from pinball_decryptor.plugins.stern import coop_play as CP
from pinball_decryptor.plugins.stern import editions as ED
from pinball_decryptor.plugins.stern import handicap as H
from pinball_decryptor.plugins.stern import mode_project as MP
from pinball_decryptor.plugins.stern import sound_modes as MS
from pinball_decryptor.plugins.stern import prolonged_comp as PCo
from pinball_decryptor.plugins.stern import spike3_music as S3M

ROOT = Path(__file__).resolve().parents[1]
SDK = ROOT / "tools" / "spike2_emu" / "modes" / "sdk"
PORT = SDK / "ports" / "spike3" / "ac_dc_remastered-0.87.port"
KEY = "ac_dc_remastered_0_87_spike3"
TITLE = "ac_dc_remastered-0.87"
PROGS = os.environ.get("PAD_S3_PROGRAMS", "")


def _src():
    return (SDK / "pad_mode_runtime.c").read_text(encoding="utf-8")


def _func(src, head):
    """A C function's text, from its first line to the brace that closes it in column 0."""
    i = src.index(head + "\n{")
    return src[i:src.index("\n}", i)]


def _sites():
    out = {}
    for m in re.finditer(r"^site\s+(\w+)\s+0x([0-9a-f]+)\s+0x([0-9a-f]+)\s+0x([0-9a-f]+)",
                         PORT.read_text(encoding="utf-8"), re.M):
        out[m.group(1)] = tuple(int(x, 16) for x in m.groups()[1:])
    return out


def test_the_app_offers_what_the_port_carries():
    prof = MP.profiles()[KEY]
    assert CP.title_refusal(prof) == "" and H.title_refusal(prof) == ""
    assert PCo.title_refusal(prof) == "" and AI.title_refusal(prof) == ""
    for part in ("cvd", "spoken"):
        assert AC.title_refusal(prof, part) == "", part
    assert MS.attract_refusal(prof) == ""


@pytest.mark.parametrize("table", ["MULTIBALL_PROVEN", "BALL_SAVE_PROVEN", "CHALLENGE_MENU_PROVEN", "SWITCH_SHOTS_PROVEN",
                                   "SWITCH_EDGE_PROVEN", "SPARE_IO_PROVEN", "VIDEO_PROVEN_SPIKE3"])
def test_each_rig_proof_is_on_its_table(table):
    assert TITLE + "/spike3" in getattr(MP, table)


def test_editions_and_music_modes_are_proven():
    assert TITLE in ED.SPIKE3_PROVEN and TITLE in S3M.PROVEN
    assert "AC/DC Remastered 0.87" in ED.SPIKE3_NOT_PROVEN


def test_a_clip_plays_in_the_concert_films_bank():
    assert MP.TITLE_SCENES[TITLE + "/spike3"]["clip_proven"]


def test_its_own_sounds_ride_five_requests_and_the_music_a_sixth():
    calls = AC.carrier_calls(MP.profiles()[KEY])
    assert calls == (324, 332, 423, 355, 385) and 107 not in calls


def test_the_port_asks_for_the_pick_first_and_letters_the_score_panel():
    port = PORT.read_text(encoding="utf-8")
    assert re.search(r"^value hand_pick_first 1$", port, re.M)
    assert re.search(r"^text hand_label PLAYER$", port, re.M)
    others = [p.name for p in PORT.parent.glob("*.port")
              if p != PORT and "hand_pick_first" in p.read_text(encoding="utf-8")]
    assert others == []                                           # every other title's pick is as it was


def test_the_pick_has_the_flippers_and_action_until_it_closes():
    src = _src()
    tick = _func(src, "static void hand_tick(void)")
    assert tick.index("hand_pick_tick();") < tick.index("if (!hand.first) return;") < tick.index("hand_hide.on = 1;")
    assert "hand_hide.eat |= 1u << k;" in tick                    # a button still held at the close is not the game's
    hides = _func(src, "static int hand_hides(unsigned id)")
    assert "hand_hide.start && switch_held(hand_hide.start)" in hides   # Start + a flipper: the game's own reset


def test_the_concert_film_waits_for_a_modes_clip():
    port, src = PORT.read_text(encoding="utf-8"), _src()
    assert re.search(r"^value film_reask 1$", port, re.M)
    assert {"film_stop_call", "film_play_call"} <= set(_sites())
    assert "clip.on" in _func(src, "static int film_ours(const void *surf)")
    for head in ("static int film_stop_wrap(void *surf)", "static int film_play_wrap(void *surf, int loop, int count)"):
        assert "return film_ours(surf) ? 1 :" in _func(src, head)
    # a port with no such lines keeps the calls as they are
    assert 'if (!site("film_stop_call") || !site("film_play_call")) return;' in _func(src, "static void film_calls(void)")


def test_the_two_film_sites_are_calls():
    sites = _sites()
    for name in ("film_stop_call", "film_play_call"):
        assert sites[name][1] >> 26 == 0x25, name                 # bl


def test_every_site_is_in_the_program():
    path = os.path.join(PROGS, "ac_dc_remastered.game")
    if not PROGS or not os.path.exists(path):
        pytest.skip("PAD_S3_PROGRAMS has no ac_dc_remastered.game")
    from tests.test_pad1329_spike3_spare_io import _elf_u32
    u = _elf_u32(path)
    bad = [n for n, (a, w0, w1) in _sites().items() if (u(a), u(a + 4)) != (w0, w1)]
    assert bad == []
