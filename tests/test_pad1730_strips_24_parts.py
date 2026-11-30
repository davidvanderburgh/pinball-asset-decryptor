"""PAD-1730: the cabinet light strips to DOF, up to 24 parts a side.

"Currently PAD sends 8 segments to each side, but Spike 2 Expression sends 24
individually controlled lights, so the effects are truncated. Is 24 segments
possible to each side?" (Mike St P, 2026-11-30). The Expression Lighting
blades are 48 RGB pixels a side; at 24 parts each part is one pair of them,
so a light running up the blade runs up the DOF strip a pair at a time.
"""
import os

from tests.test_pad1571_cabinet_strips_dof import _level, _tables, padcabinet

HERE = os.path.dirname(os.path.abspath(__file__))


def test_24_parts_a_side_is_allowed():
    assert padcabinet.STRIP_PARTS_MAX == 24
    kit = padcabinet.update({}, dof_strips=200, strip_parts=24)
    assert padcabinet.settings(kit)["strip_parts"] == 24
    assert padcabinet.settings(padcabinet.update(kit, strip_parts=48))["strip_parts"] == 24


def test_each_blade_pair_is_its_own_part(tmp_path):
    st = padcabinet.cabinet_strips(_tables(tmp_path))
    nums = padcabinet.strip_numbers(200, 24)
    assert min(nums.values()) == 200 and max(nums.values()) == 200 + 2 * 24 * 8 - 1
    for k in range(24):                                # light ONE pair of the left blade, red
        lit = {(2, (2 * k + i) * 3 + 1): 255 for i in (0, 1)}
        ev = dict(padcabinet.strip_events(200, 24, st, _level(lit)))
        assert len(ev) == 2 * 24 * 8
        assert {n: v for n, v in ev.items() if v} == {nums[(0, k, 0)]: 255}
    # the right blade's top pair, blue
    lit = {(2, (48 + 46 + i) * 3 + 2): 255 for i in (0, 1)}
    ev = dict(padcabinet.strip_events(200, 24, st, _level(lit)))
    assert {n: v for n, v in ev.items() if v} == {nums[(1, 23, 5)]: 255}


def test_more_parts_than_speaker_lights_leaves_no_part_dark(tmp_path):
    st = padcabinet.cabinet_strips(_tables(tmp_path, blades=False))    # a ring of 23
    lit = {(7, n * 3 + 1): 255 for n in range(23)}                     # all red
    ev = dict(padcabinet.strip_events(300, 24, st, _level(lit)))
    nums = padcabinet.strip_numbers(300, 24)
    assert all(ev[nums[(side, k, 0)]] == 255 for side in (0, 1) for k in range(24))
    # parts no wider than the pixels keep the cuts they always had
    assert padcabinet._parts(48, 8) == [(6 * k, 6 * k + 6) for k in range(8)]
    assert padcabinet._parts(23, 24)[-1] == (22, 23) and padcabinet._parts(0, 3) == [(0, 0)] * 3


def test_dof_lines_for_24_parts_cover_the_strip_bottom_to_top():
    lines = padcabinet.strip_dof_lines(200, 24)
    left = lines["left"].split("/")
    assert len(left) == 24 * 8
    assert left[0] == "E200 #FF0000 AT96 AH4 NOBOOL"          # bottom part
    assert left[-1].startswith("E391 #FFFFFF AT0 ")           # top part, white
    assert lines["right"].split("/")[0].startswith("E392 ")
    covered = 0
    for b in left[::8]:
        at, ah = (int(w[2:]) for w in b.split()[2:4])
        assert at >= 0 and ah >= 4 and at + ah <= 100
        covered += ah
    assert covered == 100


def test_the_parts_menu_offers_24():
    js = open(os.path.join(os.path.dirname(HERE), "pinball_decryptor", "webui", "static", "js", "tabs", "vpx.js"),
              encoding="utf-8").read()
    assert "[1, 2, 3, 4, 6, 8, 12, 16, 24].map" in js
