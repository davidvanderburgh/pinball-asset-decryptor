"""PAD-2709: a Spike 2 game's video is filmed at 4x by the game's own clock, and drawn without the screen going through
Python (tools/spike2_emu/clipcap.py, core/game_clip.py, core/video_paint.py)."""
import mmap
import os
import struct
import sys
import types

import numpy as np
import pytest

RIG = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools", "spike2_emu")
sys.path.insert(0, RIG)

import clipcap  # noqa: E402
import padsw  # noqa: E402
from pinball_decryptor.core import game_clip as GC  # noqa: E402
from pinball_decryptor.webui.emulate_jjp_replay import JJPReplayMixin  # noqa: E402
from pinball_decryptor.webui.emulate_replay import MachineReplayMixin  # noqa: E402
from pinball_decryptor.webui.emulate_replay_makers import BoFMachineReplayMixin  # noqa: E402


def _spool(states):
    return types.SimpleNamespace(states=states, lamps=[(20, 20), (34, 24), (70, 60), (99, 79)], base=(100, 80), art="",
                                 glow=8.0, radius=8.0)


def _full(panel, row):
    """The panel painted from nothing with *row*'s lights, in their order."""
    pic = panel.back.copy()
    for i in range(len(row)):
        light = panel._light(i, row[i])
        if light:
            (x0, y0, x1, y1), stays, adds = light
            pic[y0:y1, x0:x1] = pic[y0:y1, x0:x1] * stays + adds
    return np.clip(pic, 0, 255).astype(np.uint8)


def test_painting_only_what_changed_gives_the_whole_picture():
    rng = np.random.default_rng(1)
    states = np.zeros((60, 4, 5), np.uint8)
    for t in range(1, 60):                      # one or two lights change at a time: colour, size, on and off
        states[t] = states[t - 1]
        for i in rng.integers(0, 4, rng.integers(0, 3)):
            states[t, i] = (*rng.integers(0, 256, 3), rng.choice([0, 128, 255]), rng.choice([8, 12]))
    p = GC.LightPanel(_spool(states), (0, 0, 200, 160))
    for t in range(60):
        p.draw(t)
        assert np.array_equal(p.pic, _full(p, states[t])), t


def test_nothing_is_painted_when_no_light_changed():
    states = np.zeros((3, 4, 5), np.uint8)
    states[1:, 0] = (255, 0, 0, 255, 8)
    p = GC.LightPanel(_spool(states), (0, 0, 200, 160))
    assert [p.draw(t) for t in range(3)] == [False, True, False]


def test_patches_that_touch_are_made_one():
    assert GC._joined([(0, 0, 10, 10), (20, 0, 30, 10)], (5, 5, 25, 8)) == [(0, 0, 30, 10)]
    assert len(GC._joined([(0, 0, 10, 10)], (50, 50, 60, 60))) == 2


# ---- whether the game keeps up ----------------------------------------------------------------
@pytest.fixture
def pace(monkeypatch):
    m = mmap.mmap(-1, padsw.SIZE)
    monkeypatch.setattr(padsw, "open_block", lambda path: m)
    now = [100.0]
    monkeypatch.setattr(clipcap.time, "monotonic", lambda: now[0])
    return clipcap.Pace("block"), m, now


def test_late_pictures_are_counted_over_seconds_of_the_game(pace):
    p, m, now = pace
    p.film(True)
    assert struct.unpack_from("<I", m, padsw.OFF_FILM)[0] == 1
    struct.pack_into("<II", m, padsw.OFF_FILM + 4, 45, 9)
    now[0] += 0.5                               # two seconds of the game at 4x: too few to say
    assert p.late(4.0) is None
    now[0] += 0.25
    assert p.late(4.0) == pytest.approx(0.2)
    assert p.rate == pytest.approx(15.0)
    assert p.total == [45, 9]


def test_a_game_that_draws_nothing_is_behind_and_the_count_may_wrap(pace):
    p, m, now = pace
    struct.pack_into("<II", m, padsw.OFF_FILM + 4, 0xFFFFFFF0, 0xFFFFFFFF)
    p.film(True)
    now[0] += 1.0
    assert p.late(4.0) == 1.0
    struct.pack_into("<II", m, padsw.OFF_FILM + 4, 0x10, 0x3)
    now[0] += 1.0
    assert p.late(4.0) == pytest.approx(4 / 32)


@pytest.mark.parametrize("rates, slow", [
    ([14.3, 10.4, 15.0], False),                # a lull while a scene loads
    ([7.7, 10.4], True),                        # a busy PC: few of these pictures counted as late
    ([15.0], False), ([5.0], False)])           # too little played to say
def test_a_game_that_draws_too_few_pictures_is_behind(pace, rates, slow):
    p, m, now = pace
    p.film(True)
    drawn, said = 0, []
    for rate in rates:
        drawn += round(rate * 4)
        struct.pack_into("<II", m, padsw.OFF_FILM + 4, drawn, 0)
        now[0] += 1.0
        assert p.late(4.0) == 0
        said.append(p.slow(*clipcap.SLOW_BEFORE))
    assert any(said) == slow
    p.film(True)                                # a new speed: judged afresh
    assert not p.slow(*clipcap.SLOW_BEFORE)


def test_the_replay_films_at_4x_and_starts_over_slowly_when_the_pc_fell_behind():
    with open(os.path.join(RIG, "replayrun.sh"), encoding="utf-8") as f:
        sh = f.read()
    assert '--speed "${PAD_CLIP_SPEED:-4}"' in sh
    assert '"${CRC:-0}" = %d' % clipcap.BEHIND in sh
    assert "PAD_CLIP_SPEED=1" in sh


# ---- the time the app says ---------------------------------------------------------------------
@pytest.mark.parametrize("card, most", [(MachineReplayMixin, 360), (BoFMachineReplayMixin, 360), (JJPReplayMixin, 900)])
def test_a_ten_minute_video_is_said_to_be_quick_where_the_game_keeps_up(card, most):
    assert most / 2 < card._CLIP_BOOT + 600 * card._CLIP_PACE < most


def test_a_spike_3_video_s_time_is_what_double_speed_takes():
    """Measured on Star Wars: 45 s of game in 115 s."""
    card = MachineReplayMixin
    assert 110 < card._CLIP_BOOT + 45 * card._CLIP_PACE_S3 < 130
