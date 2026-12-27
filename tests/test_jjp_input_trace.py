"""PAD-1805: the JJP input trace (tools/jjp_emu/jjp_trace.c).

The recorder is built alone around a fake game (tests/jjp_trace_harness.c) and
fed event scripts: it must write Spike 2's trace lines (PAD-1786) for a game,
keep 15 s of lead, and leave out what is not a game.  Needs gcc: Linux CI runs
it; on Windows it skips (run it in WSL)."""
import os
import re
import shutil
import subprocess
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HARNESS = os.path.join(ROOT, "tests", "jjp_trace_harness.c")
SRC = os.path.join(ROOT, "tools", "jjp_emu", "jjp_trace.c")
MODES_C = os.path.join(ROOT, "tools", "jjp_emu", "jjpmodes.c")

needs_gcc = pytest.mark.skipif(not sys.platform.startswith("linux") or not shutil.which("gcc"),
                               reason="needs gcc on Linux")  # the machines' own preload code: glibc, link.h, ucontext


@pytest.fixture(scope="module")
def harness(tmp_path_factory):
    out = str(tmp_path_factory.mktemp("jjptrace") / "harness")
    r = subprocess.run(["gcc", "-O1", "-Wall", "-Wno-unused-function", "-o", out, HARNESS, "-ldl"],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return out


def run(harness, tmp_path, events):
    script = tmp_path / "events.txt"
    script.write_text("\n".join(events) + "\n")
    trace = tmp_path / "pad_input_trace.log"
    r = subprocess.run([harness, str(script), str(trace)], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    return (trace.read_text() if trace.exists() else ""), r.stderr


def a_game(t0=30000):
    """Boot, attract, coin + Start, two balls, back to attract."""
    return [
        "0 sw 10 1", "0 sw 11 1",                   # trough
        "0 state 2", "8000 state 4",                # boot, attract
        "%d sw 3 1" % (t0 - 20000), "%d sw 3 0" % (t0 - 19900),   # 20 s before the start: not in the lead
        "%d sw 17 1" % (t0 - 2000), "%d sw 17 0" % (t0 - 1900),   # coin
        "%d sw 25 1" % (t0 - 300), "%d sw 25 0" % (t0 - 200),     # Start
        "%d state 3" % t0,
        "%d ball 1" % (t0 + 3000), "%d state 5" % (t0 + 3000), "%d sw 10 0" % (t0 + 3000),
        "%d sw 30 1" % (t0 + 5000), "%d sw 30 0" % (t0 + 5040),
        "%d score 1 1000" % (t0 + 9000), "%d ball 0" % (t0 + 10000), "%d state 6" % (t0 + 10000),
        "%d sw 10 1" % (t0 + 10010),
        "%d ball 1" % (t0 + 13000), "%d state 5" % (t0 + 13000), "%d sw 10 0" % (t0 + 13020),
        "%d score 1 2500" % (t0 + 19000), "%d ball 0" % (t0 + 20000), "%d state 6" % (t0 + 20000),
        "%d sw 10 1" % (t0 + 20010), "%d state 4" % (t0 + 22000),
    ]


@needs_gcc
def test_a_game_is_written_as_spike2_writes_it(harness, tmp_path):
    trace, log = run(harness, tmp_path, a_game() + ["60000 end"])
    lines = trace.splitlines()
    start = next(i for i, ln in enumerate(lines) if ln.startswith("[trace]"))
    # the lead: coin and Start before the start line, the edge 20 s before it left out
    assert lines[:start] == ["[sw] 28000 ms +17", "[sw] 28100 ms -17", "[sw] 29700 ms +25", "[sw] 29800 ms -25"]
    assert re.match(r"\[trace\] 30000 ms game 1 start at \d+ - Wonka 03\.03, switches 0\.\.39$", lines[start])
    swmap = lines[start + 1]
    assert swmap.startswith("[swmap] 30000 ms 1=0.2.sw_01,")
    assert ",5=0.32i.sw_05," in swmap and ",25=3.2.sw_25," in swmap
    assert lines[start + 2] == "[swstate] 30000 ms closed 10,11"
    rest = lines[start + 3:]
    assert rest == [
        "[sw] 33000 ms -10", "[sw] 35000 ms +30", "[sw] 35040 ms -30",
        "[trace] 40000 ms ball_end 1 player 1 scores 1000 0 0 0",
        "[sw] 40010 ms +10", "[sw] 43020 ms -10",
        "[trace] 50000 ms ball_end 2 player 1 scores 2500 0 0 0",
        "[sw] 50010 ms +10",
        "[trace] 52000 ms game 1 over scores 2500 0 0 0",
    ]
    assert "input trace: attract is state 4" in log
    assert "input trace: game 1 over" in log


@needs_gcc
def test_a_ball_ends_when_the_state_leaves_play_though_the_flag_stays_set(harness, tmp_path):
    # Wonka 03.03 on the rig: the ball-in-play flag holds from the first ball to the last
    events = [ln for ln in a_game() if not re.match(r"\d+ ball 0$", ln)] + ["60000 end"]
    trace, log = run(harness, tmp_path, events)
    ends = [ln for ln in trace.splitlines() if "ball_end" in ln or " over " in ln]
    assert ends == ["[trace] 40000 ms ball_end 1 player 1 scores 1000 0 0 0",
                    "[trace] 50000 ms ball_end 2 player 1 scores 2500 0 0 0",
                    "[trace] 52000 ms game 1 over scores 2500 0 0 0"]


@needs_gcc
def test_a_long_boot_is_not_taken_for_attract(harness, tmp_path):
    # Wonka 03.03 on the rig holds its boot state 25 s; the replay waits on "attract is state"
    events = [ln.replace("8000 state 4", "25000 state 4") for ln in a_game(t0=60000)] + ["90000 end"]
    trace, log = run(harness, tmp_path, events)
    assert "attract is state 2" not in log
    assert "input trace: attract is state 4" in log
    assert "game 1 start" in trace and " over scores 2500 " in trace


@needs_gcc
def test_the_games_attract_hook_names_attract(harness, tmp_path):
    events = ["0 state 2", "3000 state 4", "3000 hook 4"] + [ln for ln in a_game() if " state 2" not in ln and "8000 state 4" not in ln]
    events.sort(key=lambda ln: int(ln.split()[0]))
    trace, log = run(harness, tmp_path, events + ["60000 end"])
    assert log.count("attract is state") == 1 and "attract is state 4" in log
    assert re.search(r"\[jjpmodes 3\.\d+\] input trace: attract is state 4", log)
    assert "game 1 start" in trace


@needs_gcc
def test_the_service_menu_is_not_a_game(harness, tmp_path):
    events = ["0 state 2", "1000 state 4", "20000 state 9", "20500 sw 13 1", "20600 sw 13 0",
              "30000 state 4", "45000 end"]
    trace, log = run(harness, tmp_path, events)
    assert trace == ""
    assert "with no ball in play: not a game" in log


@needs_gcc
def test_two_games_number_on_and_the_second_has_its_own_lead(harness, tmp_path):
    second = [ln for ln in a_game(t0=90000) if not re.match(r"\d+ (sw 1[01]|state 2)\b|8000 state 4", ln)]
    trace, _ = run(harness, tmp_path, a_game() + second + ["130000 end"])
    starts = re.findall(r"game (\d+) start", trace)
    assert starts == ["1", "2"]
    assert trace.count(" over scores ") == 2
    # game 2's lead starts after game 1's over, 15 s before its start
    lead2 = trace.split("game 1 over")[1].split("[trace]")[0]
    assert "+17" in lead2 and "+3\n" not in lead2


def test_the_runtime_starts_the_recorder_with_or_without_modes():
    src = open(MODES_C, encoding="utf-8").read()
    assert '#include "jjp_trace.c"' in src
    init = src[src.index("static void jjpmodes_init(void)"):]
    assert "pthread_create(&t, NULL, tr_thread, NULL)" in init
    # title.cfg's input_trace key is known to the parser (no "unknown key" line)
    assert 'strcmp(k, "input_trace")' in src
    tr = open(SRC, encoding="utf-8").read()
    assert '"/jjpe/temp/pad_input_trace.log"' in tr    # Grab logs takes /jjpe/temp/*.log*
    assert "TR_LEAD_MS   15000" in tr and "TR_RING      8192" in tr


@needs_gcc
def test_what_the_recorder_writes_the_converter_and_feeder_read(harness, tmp_path):
    import sys
    from pinball_decryptor.core import machine_replay as R
    trace, _ = run(harness, tmp_path, a_game() + ["60000 end"])
    [g] = R.games_in(trace)
    assert (g.title, g.version, g.start_ms, g.end_ms, g.scores[0], g.balls, g.complete) == (
        "Wonka", "03.03", 30000, 52000, 2500, 2, True)
    assert R.swmap_of(g)[5] == (0, 32, True, "sw_05")
    sys.path.insert(0, os.path.join(ROOT, "tools", "jjp_emu"))
    try:
        import jjpreplay
    finally:
        sys.path.pop(0)
    t = jjpreplay.Trace("\n".join(g.lines))
    assert t.closed == {10, 11} and t.start_presses() == 0 and len(t.swmap) == 39
    assert t.state_before(t.first_fed_ms()) == {10, 11}


@needs_gcc
def test_the_edges_are_in_the_file_while_the_ball_is_played(harness, tmp_path):
    """PAD-2573: Machine health follows the file, so a press may not wait for the ball's end. With the ball just gone only
    the edges up to that moment are written: a ball end's line comes before the edges after it."""
    trace, _ = run(harness, tmp_path, a_game()[:-10] + ["37100 end"])
    assert trace.splitlines()[-3:] == ["[sw] 33000 ms -10", "[sw] 35000 ms +30", "[sw] 35040 ms -30"]
    whole, _ = run(harness, tmp_path, a_game() + ["60000 end"])
    ends = [i for i, ln in enumerate(whole.splitlines()) if "ball_end 1" in ln]
    assert whole.splitlines()[ends[0] + 1] == "[sw] 40010 ms +10"


# PAD-1796: health numbers and crash records (tools/jjp_emu/jjp_health.c), on the same thread

@needs_gcc
def test_health_counts_switches_coils_games_and_balls(harness, tmp_path):
    coils = ["31000 coil 2 3", "31030 coil 2 0", "36000 coil 2 3", "36030 coil 2 0",   # two pulses
             "37000 coil 5 4", "37500 coil 5 0", "38000 coil 5 2", "38900 coil 5 0",   # two holds
             "39000 coil 7 3", "39020 coil 7 4", "39400 coil 7 0",                     # a pulse that turns to a hold: one fire
             "39500 coil 6 3", "39510 coil 6 0", "39520 coil 6 3", "39530 coil 6 0"]   # a stepper drive: not a coil
    events = sorted(a_game() + coils, key=lambda e: int(e.split()[0])) + ["60000 end"]
    _, log = run(harness, tmp_path, events)
    lines = (tmp_path / "pad_health.log").read_text().splitlines()
    assert re.match(r"\[health\] .* Wonka 03\.03 pid \d+, up 60 s, games 1, balls 2, switch edges 14, coil fires 5, ", lines[0])
    assert "[sw] 10 sw_10 on 3 off 2 last 50010 ms" in lines
    assert "[sw] 25 sw_25 on 1 off 1 last 29800 ms" in lines
    assert "[coil] 2 coil_2 byte 1 bit 0x04 pulses 2 holds 0 last 36000 ms" in lines
    assert "[coil] 5 coil_5 byte 1 bit 0x20 pulses 0 holds 2 last 38000 ms" in lines
    assert "[coil] 7 coil_7 byte 1 bit 0x80 pulses 1 holds 0 last 39000 ms" in lines
    assert not any(ln.startswith(("[coil] 0 ", "[coil] 6 ")) for ln in lines)    # never fired, or a stepper: no line
    assert "crash guard looks: 30" in log                      # every 2 s of the 60


@needs_gcc
def test_a_crash_record_says_who_and_where(harness, tmp_path):
    events = a_game()[:14] + ["33500 crash 0", "33600 crash 1", "33700 crash 2", "40000 end"]
    run(harness, tmp_path, events)
    rec = (tmp_path / "pad_crash.log").read_text()
    blocks = rec.split("[crash] ")[1:]
    assert len(blocks) == 3
    assert "SIGSEGV, up 33 s" in blocks[0] and "a fault in the game: address 0x" in blocks[0] and "at 0x1234 (f+0x4)" in blocks[0]
    assert "game state 5, ball in play, game 1 of this run" in blocks[0]
    assert "last switch edges: 0 +sw_10 0 +sw_11 10000 +sw_03 10100 -sw_03 28000 +sw_17 28100 -sw_17 29700 +sw_25 29800 -sw_25 33000 -sw_10" in blocks[0]
    assert "sent by another program, pid 4242" in blocks[1]
    assert "SIGABRT" in blocks[2] and "the game stopped itself on purpose" in blocks[2]
    assert "crashes 3 (this run 3)" in (tmp_path / "pad_health.log").read_text()


def test_health_rides_the_trace_thread_and_the_crash_handler():
    tr = open(SRC, encoding="utf-8").read()
    modes = open(MODES_C, encoding="utf-8").read()
    assert '#include "jjp_health.c"' in tr and "hl_tick(ms);" in tr and "hl_setup();" in tr
    assert "hl_crash(sig, si, rip, rn," in modes and modes.count("hl_went_on(sig)") == 2


def version_of_trace(harness, tmp_path, moddir, env):
    script = tmp_path / "events.txt"
    script.write_text("\n".join(a_game() + ["60000 end"]) + "\n")
    trace = tmp_path / "pad_input_trace.log"
    if trace.exists():
        trace.unlink()                          # the recorder appends
    e = {k: v for k, v in os.environ.items() if k not in ("GAMENAME", "PAD_GAME_VERSION")}
    e.update(env)
    r = subprocess.run([harness, str(script), str(trace), str(moddir)], capture_output=True, text=True,
                       timeout=60, env=e)
    assert r.returncode == 0, r.stderr
    from pinball_decryptor.core import machine_replay as R
    [g] = R.games_in(trace.read_text())
    return g.title, g.version


@needs_gcc
def test_on_the_rig_the_trace_names_the_images_version(harness, tmp_path):
    """PAD-1817: the rig's modes folder has no build.json beside it; run_game.sh passes the version."""
    mods = tmp_path / "padmodes" / "modes"
    mods.mkdir(parents=True)
    assert version_of_trace(harness, tmp_path, mods, {"GAMENAME": "Wonka"}) == ("Wonka", "?")
    assert version_of_trace(harness, tmp_path, mods,
                            {"GAMENAME": "Wonka", "PAD_GAME_VERSION": "03.03"}) == ("Wonka", "03.03")


@needs_gcc
def test_a_mode_cards_build_json_names_the_version(harness, tmp_path):
    mods = tmp_path / "padmodes" / "modes"
    mods.mkdir(parents=True)
    (mods.parent / "build.json").write_text('{"title": "Wonka", "game_version": "03.02", "modes": []}')
    assert version_of_trace(harness, tmp_path, mods, {"GAMENAME": "Wonka"}) == ("Wonka", "03.02")
    assert version_of_trace(harness, tmp_path, mods,
                            {"GAMENAME": "Wonka", "PAD_GAME_VERSION": "03.03"}) == ("Wonka", "03.02")


@pytest.mark.skipif(os.name == "nt" or not shutil.which("bash"), reason="needs bash on Linux")
def test_the_rig_reads_the_version_off_the_mounted_iso(tmp_path):
    iso = tmp_path / "iso"
    iso.mkdir()
    (iso / "version_info.txt").write_text("#####\r\n# Copyright\r\nTitle: Willy Wonka\r\nName: Wonka\r\n"
                                          "Version: 03.03\r\nType: iso\r\n")
    pp = os.path.join(ROOT, "tools", "jjp_emu", "padpath.sh")

    def ask(base):
        r = subprocess.run(["bash", "-c", '. "$1"; jjp_version', "x", pp], capture_output=True, text=True,
                           env=dict(os.environ, JJP_BASE=str(base)))
        return r.stdout.strip()
    assert ask(tmp_path) == "03.03"
    assert ask(tmp_path / "nothing") == ""
    src = open(os.path.join(ROOT, "tools", "jjp_emu", "run_game.sh"), encoding="utf-8").read()
    assert "export PAD_GAME_VERSION='$GAMEVER'" in src
