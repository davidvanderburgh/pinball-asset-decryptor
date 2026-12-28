"""PAD-2545: quiet hours on Stern Spike 1, Chicago Gaming and Pedretti Gaming: the shared rules engine's clock, volume cap
and hold (tools/padvm/padrules.h), driven through the Spike 1 host with its settings page.  Needs gcc: Linux CI runs it;
on Windows those tests skip (run them in WSL)."""
import os
import shutil
import time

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
    """Last but for Spike 1's captions (PAD-2489)."""
    order = MP.LOOKS[engine]["order"]
    assert order[-2 if engine == "spike1" else -1] == "quiet" and ("access" in order) == (engine != "cgc")


def test_the_hours_reach_the_machine_s_data():
    port = TS.store("s1m").load_port("GOT_LE-1_37")
    assert PR.quiet_values({"quiet_hours": "21:30 07:15 12"}, port)[:4] == (1, 21 * 60 + 30, 7 * 60 + 15, 12)
    assert PR.quiet_values({"quiet_hours": "on"}, port)[:4] == (1, 22 * 60, 8 * 60, -1)
    assert PR.quiet_values({}, port)[0] == 0
    pin = TS.store("s1m").load_port("transformers_pin-1_0_18")
    assert PR.quiet_values({"quiet_hours": "on"}, pin)[0] == 0


# ------------------------------------------------------------------ Alice's Adventures in Wonderland (Dutch Pinball)


def _alice():
    from pinball_decryptor.plugins.dp import alice
    return alice._mk()


START = b"#!/bin/sh\ncd /opt\n./pinterface >> log 2>&1\nsleep 1\n./pinterface >> log 2>&1\n"


def test_alice_is_offered_it_in_this_computers_time_zone():
    got = TS.quiet_volume("dp", "AAIW")
    assert got == TS.checker().QUIET_PERCENT + (50,) and TS.quiet_zoned("dp", "AAIW")
    opt = [o for o in TO.offered(TS.checker(), TS.form("dp", "AAIW"), {}, False, "padrules", got, True)
           if o["key"] == "quiet_hours"]
    assert "this computer's time zone" in opt[0]["does"] and "online" in opt[0]["does"]
    assert not TS.quiet_zoned("s1m", "GOT_LE-1_37")


def test_the_alice_library_checks_the_clock():
    """The host has to ask by itself: the engine does not do it from pr_tick."""
    with open(_alice().HOST_C, encoding="utf-8") as f:
        assert "    pr_tick();\n    if (aw_in_game) ac_save_tick();\n    pq_tick();\n" in f.read().replace("\r\n", "\n")


def test_alices_start_script_takes_the_zone_and_gives_it_back():
    MK = _alice()
    tz = "PAD5PADD4,M3.2.0/2,M11.1.0/2"
    new = MK.run_sh(START, tz=tz)
    assert new.count(b"TZ='%s' LD_PRELOAD=/opt/pad_rules.so ./pinterface >>" % tz.encode()) == 2
    assert MK.run_sh(new, tz=tz) == new
    assert MK.run_sh(new, modes=False) == START
    assert MK.run_sh(new) == MK.run_sh(START) and b"TZ=" not in MK.run_sh(START)


def test_alice_gets_a_zone_only_with_quiet_hours(tmp_path):
    from pinball_decryptor.core import clock_zone
    MK = _alice()
    examples = os.path.join(os.path.dirname(MK.__file__), "examples", "AAIW")
    for name in os.listdir(examples):
        shutil.copy(os.path.join(examples, name), tmp_path)
    (tmp_path / "title.cfg").write_text("game = AAIW\n", encoding="utf-8")
    assert MK.zone(str(tmp_path)) == ""
    (tmp_path / "title.cfg").write_text("game = AAIW\nquiet_hours = 22:00 08:00 40\n", encoding="utf-8")
    assert MK.zone(str(tmp_path)) == clock_zone.posix_zone()


def test_a_time_zone_as_a_machine_reads_it():
    from pinball_decryptor.core import clock_zone as Z
    us = Z.rule(300, (11, 1, 0, 2, 0), (3, 2, 0, 2, 0))
    assert us == "PAD5PADD4,M3.2.0/2,M11.1.0/2"
    cases = {
        us: ((1767250800, 2), (1783000800, 10)),                     # 2026-01-01 07:00Z -> 02h, 2026-07-02 14:00Z -> 10h
        Z.rule(-60, (10, 5, 0, 3, 0), (3, 5, 0, 2, 0)): ((1767265200, 12), (1783000800, 16)),
        Z.rule(-330): ((1767250800, 12), (1783000800, 19)),          # India: a half hour, no change
        Z.rule(-600, (4, 1, 0, 3, 0), (10, 1, 0, 2, 0)): ((1767265200, 22), (1783000800, 0)),    # Sydney: summer in January
    }
    for line in cases:
        assert Z.RULE.fullmatch(line), line
    assert Z.rule(-330) == "PAD-5:30"
    assert Z.RULE.fullmatch(Z.posix_zone())
    for bad in ("PAD5'; reboot '", "PAD5 x", ""):
        assert not Z.RULE.fullmatch(bad)
    if not hasattr(time, "tzset"):                                    # Windows' Python has no TZ: the lines alone
        return
    was = os.environ.get("TZ")
    try:
        for line, times in cases.items():
            os.environ["TZ"] = line
            time.tzset()
            for at, hour in times:
                assert time.localtime(at).tm_hour == hour, (line, at)
    finally:
        os.environ.pop("TZ") if was is None else os.environ.__setitem__("TZ", was)
        time.tzset()
