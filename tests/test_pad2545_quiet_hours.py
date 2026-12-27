"""PAD-2545: quiet hours on Stern Spike 1, Chicago Gaming and Pedretti Gaming: the shared rules engine's clock, volume cap
and hold (tools/padvm/padrules.h), driven through the Spike 1 host with its settings page.  Needs gcc: Linux CI runs it;
on Windows those tests skip (run them in WSL)."""
import os

import pytest

from pinball_decryptor.core import machine_page as MP, padrules as PR, quiet_hours as Q, title_options as TO
from pinball_decryptor.plugins import title_store as TS

from tests.test_pad2450_s1_page import CHANGE, NEXT, OPEN, SAVE, Rig, needs_gcc

HOURS = "quiet_hours = 22:00 08:00 10\n"


def _on(tmp_path, title=HOURS):
    """The harness with the operator's row saved On."""
    rig = Rig(tmp_path, title)
    assert rig(OPEN, CHANGE, "show", SAVE, "show")[0] == "OPEN QUIET HOURS  1/1 = ON"
    return rig


# ---------------------------------------------------------------- the machine
@needs_gcc
def test_the_row_is_off_until_the_operator_turns_it_on(tmp_path):
    rig = Rig(tmp_path, HOURS)
    assert rig("vol=30", "clock=23:00", "t2000", "amp", "bang", "amp") == [
        "main 30 center 30 knocks 0 shakes 0", "main 30 center 30 knocks 1 shakes 1"]
    assert rig(OPEN, "show") == ["OPEN QUIET HOURS  1/1 = OFF"]


@needs_gcc
def test_night_turns_it_down_and_the_morning_gives_it_back(tmp_path):
    rig = _on(tmp_path)
    assert rig("vol=30", "clock=21:59", "t2000", "amp", "clock=22:00", "t1000", "amp", "bang", "amp",
               "clock=07:59", "t1000", "amp", "clock=08:00", "t1000", "amp", "bang", "amp") == [
        "main 30 center 30 knocks 0 shakes 0", "main 10 center 10 knocks 0 shakes 0",
        "main 10 center 10 knocks 0 shakes 0", "main 10 center 10 knocks 0 shakes 0",
        "main 30 center 30 knocks 0 shakes 0", "main 30 center 30 knocks 1 shakes 1"]
    for line in ("quiet hours: on (22:00, volume 10)", "quiet hours: knocker not fired", "quiet hours: shaker not fired",
                 "quiet hours: off (08:00)"):
        assert line in rig.log, rig.log


@needs_gcc
def test_a_volume_set_at_night_is_capped_then_and_kept_for_the_morning(tmp_path):
    rig = _on(tmp_path)
    assert rig("vol=30", "clock=23:00", "t1000", "vol=6", "amp", "vol=40", "center=25", "amp", "clock=08:00", "t1000",
               "amp") == ["main 6 center 6 knocks 0 shakes 0", "main 10 center 10 knocks 0 shakes 0",
                          "main 40 center 25 knocks 0 shakes 0"]


@needs_gcc
def test_with_no_volume_it_is_half_of_what_the_machine_is_set_to(tmp_path):
    rig = _on(tmp_path, "quiet_hours = on\n")
    assert rig("vol=30", "clock=23:00", "t1000", "amp") == ["main 15 center 15 knocks 0 shakes 0"]


@needs_gcc
def test_a_clock_that_was_never_set_is_never_quiet(tmp_path):
    rig = _on(tmp_path)
    assert rig("vol=30", "year=1970", "clock=23:00", "t2000", "amp") == ["main 30 center 30 knocks 0 shakes 0"]
    assert "clock was never set" in rig.log


@needs_gcc
def test_turning_the_row_off_at_night_ends_it_at_once(tmp_path):
    rig = _on(tmp_path)
    assert rig("vol=30", "clock=23:00", "t1000", "amp", OPEN, CHANGE, SAVE, "t1000", "amp") == [
        "main 10 center 10 knocks 0 shakes 0", "main 30 center 30 knocks 0 shakes 0"]


@needs_gcc
def test_the_row_comes_last_on_a_page_with_others(tmp_path):
    rig = Rig(tmp_path, "difficulty = medium\n" + HOURS)
    assert rig(OPEN, NEXT, "show") == ["OPEN QUIET HOURS  2/2 = OFF"]


# ---------------------------------------------------------------- the app
OFFERED = [("s1m", label) for label in (
    "GOT_LE-1_37", "KISS_LE-1_41_0", "WN-1_55", "WWE_LE-1_35", "can_crusher-1_01_0", "ghostbusters_le-1_17",
    "primus-1_03_0")] + [(key, fn[:-5]) for key in ("cgm", "pgm") for fn in sorted(os.listdir(TS.store(key).ports_dir()))
                         if fn.endswith(".json") and not fn.endswith(".live.json")]


@pytest.mark.parametrize("key,label", OFFERED)
def test_the_title_is_offered_it(key, label):
    got = TS.quiet_volume(key, label)
    assert got and got[0] >= got[1] >= got[2] > 0
    MJ = TS.checker()
    opt = [o for o in TO.offered(MJ, TS.form(key, label), {}, volume=got) if o["key"] == "quiet_hours"]
    assert len(opt) == 1 and opt[0]["quiet"]["percent"] == (got[:2] == MJ.QUIET_PERCENT)


def test_the_maker_is_offered_it_by_era():
    class M:
        key, _era = "stern", "spike1"
    assert Q.offered(M)
    for key in ("cgc", "pedretti"):
        M.key = key
        assert Q.offered(M)
    M.key, M._era = "stern", "sam"
    assert not Q.offered(M)


@pytest.mark.parametrize("engine", ["spike1", "cgc", "pedretti"])
def test_the_page_picture_has_the_row_last(engine):
    order = MP.LOOKS[engine]["order"]
    assert order[-1] == "quiet" and ("access" in order) == (engine != "cgc")


def test_the_hours_reach_the_machine_s_data():
    port = TS.store("s1m").load_port("GOT_LE-1_37")
    assert PR.quiet_values({"quiet_hours": "21:30 07:15 12"}, port)[:4] == (1, 21 * 60 + 30, 7 * 60 + 15, 12)
    assert PR.quiet_values({"quiet_hours": "on"}, port)[:4] == (1, 22 * 60, 8 * 60, -1)
    assert PR.quiet_values({}, port)[0] == 0
    pin = TS.store("s1m").load_port("transformers_pin-1_0_18")
    assert PR.quiet_values({"quiet_hours": "on"}, pin)[0] == 0
