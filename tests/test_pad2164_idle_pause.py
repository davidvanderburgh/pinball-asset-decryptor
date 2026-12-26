"""PAD-2164: Inactivity Pauses Timers on JJP, Spooky (Godot, P-ROC, Unity) and Pinball Brothers. title.cfg's
``idle_pause = on`` row (On by default), each runtime's hold and release, pinHeck left out with its reason, the
prebuilt Unity DLLs and the PB shim, and MODES.md."""
import os
import sys
from types import SimpleNamespace

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
for _d in (("tools", "jjp_emu"), ("tools", "spooky_emu", "modes"), ("tools", "pb_modes")):
    sys.path.insert(0, os.path.join(ROOT, *_d))
UNITY = os.path.join(ROOT, "tools", "spooky_emu", "modes", "unity")
TITLES = ["scooby_doo", "beetlejuice", "halloween_78", "ultraman", "texas_chainsaw", "evil_dead"]
HELP = "Timers wait after 6 seconds with no play."
LOG_PAUSE, LOG_RESUME = "idle_pause: no switch for ", "idle_pause: timers resume ("

from pinball_decryptor.core import idle_pause as I      # noqa: E402
import mkjjpmodes as MJ                                  # noqa: E402


def _src(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8", errors="replace") as f:
        return f.read().replace("\r\n", "\n")


def test_core_offers_it_to_the_mode_file_makers():
    assert I.SECONDS == 6 == MJ.IDLE_SECONDS
    for k in ("jjp", "spooky", "pb", "bof", "ap", "dp", "cgc", "pedretti"):
        assert I.offered(SimpleNamespace(key=k)), k
    assert I.offered(SimpleNamespace(key="stern", _era="spike2"))
    assert I.offered(SimpleNamespace(key="stern", _era="spike1"))                # PAD-2513
    assert not I.offered(SimpleNamespace(key="stern", _era="spike3"))
    assert not I.offered(None)


def test_the_row_is_on_by_default_and_only_when_asked():
    assert MJ.idle_rows({}) == [] and MJ.idle_rows({"idle_pause": "off"}) == []
    (row,) = MJ.idle_rows({"idle_pause": "On"})
    assert row["label"] == "Inactivity Pauses Timers" and row["values"] == ["Off", "On"] and row["default"] == "On"
    assert row["help"].startswith(HELP)


@pytest.mark.parametrize("path,help_line", [
    (("tools", "jjp_emu", "jjpmodes.c"), '#define IP_HELP "%s"' % HELP),
    (("tools", "spooky_emu", "modes", "godot", "pad_modes.gd"), 'const IP_HELP := "%s On by default."' % HELP),
    (("tools", "spooky_emu", "modes", "proc", "padmodes_proc.py"), 'IP_HELP = "%s On by default."' % HELP),
    (("tools", "spooky_emu", "modes", "unity", "PadModes.cs"), 'IpHelp = "%s On by default."' % HELP),
    (("tools", "padvm", "pbmodes.h"), '#define IP_HELP "%s On by default."' % HELP),
])
def test_every_runtime_has_the_row_and_the_same_log_lines(path, help_line):
    s = _src(*path)
    assert help_line in s
    assert len(HELP + " On by default.") <= 63                 # a service-menu help line on the machine
    assert "Inactivity Pauses Timers".lower() in s.lower()
    assert LOG_PAUSE in s and LOG_RESUME in s
    assert "timers resumed" not in s


def test_jjp_declares_the_row_with_on_by_default():
    s = _src("tools", "jjp_emu", "jjpmodes.c")
    assert 'cc_declare("", "idle | Inactivity Pauses Timers | Off, On | On | " IP_HELP " On by default.");' in s


def test_pinheck_is_left_out_with_a_reason():
    import mkspkmodes as M
    assert "pinheck" not in M.IDLE_ENGINES
    for e in ("proc", "freewpc", "unity", "godot", "padrules"):
        assert e in M.IDLE_ENGINES
    assert "idle_pause" in M.keys_not_here({"engine": "pinheck"})
    assert "idle_pause" not in M.keys_not_here({"engine": "godot"})
    s = _src("tools", "spooky_emu", "modes", "mkspkmodes.py")
    assert "# parity: pinHeck has no operator page of PAD's for the row" in s


@pytest.mark.parametrize("name,play", [
    ("left_slingshot", True), ("pop_bumper_1", True), ("ramp_made", True), ("target_lock_1", True),
    ("trough_1", False), ("shooter_lane", False), ("left_flipper", False), ("start_button", False),
    ("coin_1", False), ("tilt", False), ("enter", False), ("outhole", False), ("left_flipper_eos", False),
    ("tongue_micro", False), ("toy_left", False), ("toy_in_progress", False), ("tongue_opto", True),
])
def test_pb_playfield_switches(name, play):
    import mkpbmodes as P
    assert P.is_playfield(name) is play


def test_pb_runtime_holds_timer_lock_count_and_its_own_clocks():
    s = _src("tools", "padvm", "pbmodes.h")
    assert '"timer_lock"' in s and "PL.ip_lock = (volatile uint8_t *)AT(31);" in s
    for k in ("static void ip_hold(", "static void ip_saw(", "static void ip_tick(", "ip_saw(sw);", "ip_tick(live);",
              "INACTIVITY PAUSES TIMERS", 'fprintf(f, "idle_pause = %s\\n"'):
        assert k in s, k
    p = _src("tools", "pb_modes", "mkpbmodes.py")
    assert "_idle_places(prog, addr)" in p and 'addr["timer_lock"] = got' in p


def test_pb_shim_is_rebuilt():
    so = os.path.join(ROOT, "tools", "padvm", "padvm_pbio.so")
    with open(so, "rb") as f:
        data = f.read()
    assert data[:4] == b"\x7fELF" and b"INACTIVITY PAUSES TIMERS" in data and b"idle_pause" in data


def test_unity_runtime_holds_only_timer_like_delays():
    s = _src("tools", "spooky_emu", "modes", "unity", "PadModes.cs")
    for k in ("public static class IdlePause", "IdlePause.Tick(this, Playing())", "IdlePause.Saw(sw)",
              "Glue.TimersHold(", "Glue.BallsInPlay() > 1"):
        assert k in s, k
    i = s.index("public static class IdlePause")
    sec = s[i:i + 6000]
    for w in ('"hurry"', '"ballsave"', '"timeout"'):
        assert w in sec, w
    for w in ('"eject"', '"kick"', '"search"', '"release"'):     # ball handling never waits
        assert w in sec, w


@pytest.mark.parametrize("glue", ["glue_scooby.cs", "glue_bj.cs", "glue_pc.cs", "glue_ed.cs"])
def test_every_unity_glue_can_hold_the_timers(glue):
    assert "TimersHold(bool on)" in _src("tools", "spooky_emu", "modes", "unity", glue)


@pytest.mark.parametrize("title", TITLES)
def test_every_prebuilt_dll_carries_it(title):
    with open(os.path.join(UNITY, "prebuilt", title, "PadModes.dll"), "rb") as f:
        flat = f.read().replace(b"\x00", b"")
    for s in (b"Inactivity Pauses Timers", b"idle_pause", b"timers paused"):
        assert s in flat, (title, s)


def test_godot_and_proc_pause_the_game_and_leave_its_own_pause_alone():
    g = _src("tools", "spooky_emu", "modes", "godot", "pad_modes.gd")
    assert "pause_timers" in g and "resume_timers" in g and "timers_paused" in g
    p = _src("tools", "spooky_emu", "modes", "proc", "padmodes_proc.py")
    assert "pause_timers" in p


def test_dutch_pinball_join_reads_the_row_before_the_runtime():
    # The Big Lebowski joins through padmodes_dp.py, not padmodes_proc.attach: without load_idle there the runtime
    # watches only the modes' own switches and never pauses (rig, 2026-12-20)
    d = _src("tools", "proc_modes", "padmodes_dp.py")
    join = d[d.index("def _join("):d.index("def _stock(")]
    assert "pm.load_idle(title)" in join
    assert join.index("pm.load_idle(title)") < join.index("make_runtime(")
    assert "page = pm.page_wanted()" in join                            # the page opens for the row alone
    p = _src("tools", "spooky_emu", "modes", "proc", "padmodes_proc.py")
    assert 'IDLE["on"]' in p[p.index("def page_wanted("):p.index("def join(")]


def test_modes_md_documents_it():
    s = _src("tools", "jjp_emu", "MODES.md")
    i = s.index("## Inactivity pauses timers (PAD-2164)")
    sec = s[i:s.index("\n## ", i + 5)]
    for k in ("`idle_pause = on`", "Inactivity Pauses Timers", "pinHeck", "timer_lock_count", LOG_RESUME.strip("(")):
        assert k in sec, k


def test_unity_flipper_buttons_are_not_play():
    # H78 names its flipper buttons lflip / LeftFlipper: holding them must not resume the timers
    src = open(os.path.join(ROOT, "tools/spooky_emu/modes/unity/PadModes.cs"), encoding="utf-8").read()
    assert 'if (w.Contains("flip")) return false;' in src
    assert '"([a-z0-9])([A-Z])", "$1 $2"' in src
    assert '"a playfield switch: " + Glue.SwitchName(sw)' in src
    for t in ("halloween_78", "scooby_doo", "beetlejuice", "ultraman", "texas_chainsaw", "evil_dead"):
        with open(os.path.join(ROOT, "tools/spooky_emu/modes/unity/prebuilt", t, "PadModes.dll"), "rb") as f:
            dll = f.read()
        assert "a playfield switch: ".encode("utf-16-le") in dll, t


def test_unity_page_opens_after_a_game():
    # Beetlejuice and Scooby-Doo keep their players in attract: the page goes by PAD's own game-over, so the
    # operator can still reach Inactivity Pauses Timers after a game
    src = open(os.path.join(ROOT, "tools/spooky_emu/modes/unity/PadModes.cs"), encoding="utf-8").read()
    assert "bool Attract { get { return !Glue.HasPlayers() || GameIsOver; } }" in src
    assert src.count("GameIsOver = false;") == 1 and src.count("GameIsOver = true;") == 1
    for t in ("halloween_78", "scooby_doo", "beetlejuice", "ultraman", "texas_chainsaw", "evil_dead"):
        with open(os.path.join(ROOT, "tools/spooky_emu/modes/unity/prebuilt", t, "PadModes.dll"), "rb") as f:
            assert b"GameIsOver" in f.read(), t
