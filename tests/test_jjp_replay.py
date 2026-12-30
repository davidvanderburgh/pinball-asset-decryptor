"""PAD-1805: a game played on a Jersey Jack machine, played again on the JJP rig.

The converter's JJP side (machine_replay: read_logs on a JJP logs zip, build_jjp_recording,
jjp_iso_candidates) and the rig's feeder (tools/jjp_emu/jjpreplay.py) against a fake
shared memory.  The recorder itself: test_jjp_input_trace.py."""
import io
import json
import os
import sys
import tarfile
import types
import zipfile

import pytest

from pinball_decryptor.core import machine_replay as R

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EMU = os.path.join(ROOT, "tools", "jjp_emu")

SWMAP = ("[swmap] 30000 ms 1=0.1.dswitch_eos_l_flipper,9=1.1.dswitch_l_flipper_lo,17=2.1.dswitch_coin_1,"
         "22=2.32i.dswitch_ticket_notch,25=3.1.dswitch_start,40=5.1.switch_trough_1,41=5.2.switch_trough_2,"
         "60=7.16.switch_l_slingshot")
TRACE = "\n".join([
    "[sw] 27000 ms +17", "[sw] 27100 ms -17", "[sw] 29700 ms +25", "[sw] 29800 ms -25",
    "[trace] 30000 ms game 1 start at 1796176494 - Wonka 03.03, switches 0..296",
    SWMAP,
    "[swstate] 30000 ms closed 22,40,41",
    "[sw] 33000 ms -40", "[sw] 35000 ms +60", "[sw] 35040 ms -60",
    "[trace] 40000 ms ball_end 1 player 1 scores 1000 0 0 0",
    "[sw] 40010 ms +40",
    "[trace] 52000 ms game 1 over scores 2500 0 0 0",
]) + "\n"
MODE_LOG = "\n".join([
    "[jjpmodes 12.000] loaded into pid 812",
    "[jjpmodes 20.500] input trace: every switch edge of every game to /jjpe/temp/pad_input_trace.log",
    "[jjpmodes 31.250] ball in play",
    "[jjpmodes 35.010] shot switch_l_slingshot",
    "[jjpmodes 40.100] game state 5 -> 6",
]) + "\n"


def _tar(files):
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w") as t:
        for name, data in files.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            t.addfile(info, io.BytesIO(data))
    return out.getvalue()


def jjp_zip(path, trace=TRACE, settings=True, mode_log=MODE_LOG):
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("README.txt", "logs")
        z.writestr("jjpe/temp/game.log", "game")
        z.writestr("jjpe/temp/pad_input_trace.log", trace)
        z.writestr("jjpe/temp/jjpmodes.log", mode_log)
        z.writestr("jjpe/gen1/padmodes/build.json", json.dumps(dict(title="Wonka", game_version="03.03",
                                                                    source_iso="Wonka-v03.03.iso")))
        z.writestr("padmode.txt", "1024 abc ./jjpmodes.so\n")
        if settings:
            z.writestr("pad-machine-settings.json", json.dumps(dict(kind="pad-machine-settings", root="perm")))
            z.writestr("perm.tar", _tar({"perm/vf/hiscores.dat": b"DAV 9", "perm/vf/settings/adj.cfg": b"BALLS 3"}))
    return str(path)


def test_a_jjp_logs_zip_reads_as_games(tmp_path):
    logs = R.read_logs(jjp_zip(tmp_path / "logs.zip"))
    assert logs.maker == "jjp" and logs.machine_title == "Wonka" and logs.build["game_version"] == "03.03"
    [g] = logs.games
    assert (g.title, g.version, g.start_ms, g.end_ms, g.scores, g.balls, g.complete) == (
        "Wonka", "03.03", 30000, 52000, (2500, 0, 0, 0), 1, True)
    assert g.lines[:4] == ["[sw] 27000 ms +17", "[sw] 27100 ms -17", "[sw] 29700 ms +25", "[sw] 29800 ms -25"]
    assert R.swmap_of(g)[22] == (2, 32, True, "dswitch_ticket_notch")
    # jjpmodes.log in mode.log's form: the same clock as the trace
    part = R.mode_log_part(logs.mode_log, g)
    assert part[0] == (31250, "jjpmodes", "ball in play") and part[-1][0] == 40100
    assert R.why_no_games(logs) == ""


def test_a_jjp_zip_without_games_says_what_records_them(tmp_path):
    logs = R.read_logs(jjp_zip(tmp_path / "logs.zip", trace=""))
    assert "none was played" in R.why_no_games(logs)
    logs = logs._replace(mode_log="")
    assert "Modes tab's USB stick" in R.why_no_games(logs)


def test_a_spike2_zip_is_still_a_stern_one(tmp_path):
    p = tmp_path / "s.zip"
    with zipfile.ZipFile(p, "w") as z:
        z.writestr("dump/pad_input_trace", "[trace] 1 ms game 1 start at 5 - godzilla_le 1.16, switches 1..98\n"
                                          "[trace] 9 ms game 1 over scores 1 0 0 0\n")
    logs = R.read_logs(str(p))
    assert logs.maker == "stern" and len(logs.games) == 1 and logs.games[0].title == "godzilla_le"


def test_the_stock_iso_is_found_by_title_and_version(tmp_path):
    lib = tmp_path / "JJP"
    lib.mkdir()
    for n in ("Wonka-v03.03.iso", "Wonka-v03.02.iso", "Wonka-v03.03.modes.iso", "Hobbit-v04.02.iso"):
        (lib / n).write_bytes(b"x")
    logs = R.read_logs(jjp_zip(tmp_path / "logs.zip"))
    assert R.jjp_iso_candidates(logs, logs.games[0], [str(lib)]) == [str(lib / "Wonka-v03.03.iso")]


def test_a_recording_carries_the_trace_settings_and_mode_log(tmp_path):
    logs = R.read_logs(jjp_zip(tmp_path / "logs.zip"))
    dest = tmp_path / "rec"
    R.build_jjp_recording(logs, logs.games[0], str(dest), "/mnt/d/Pinball/images/JJP/Wonka-v03.03.iso",
                          modes=("/var/tmp/rt.so", "/mnt/c/modes/Wonka"))
    info = json.loads((dest / "run.json").read_text())
    assert info["maker"] == "jjp" and info["iso"].endswith("Wonka-v03.03.iso")
    assert info["modes"] == ["/var/tmp/rt.so", "/mnt/c/modes/Wonka"]
    assert info["perm"] == ["vf/hiscores.dat", "vf/settings/adj.cfg"]
    assert info["machine"]["scores"] == [2500, 0, 0, 0] and info["machine"]["settings"] is True
    assert (dest / "perm" / "vf" / "hiscores.dat").read_bytes() == b"DAV 9"
    assert (dest / "switches.log").read_text().splitlines()[5] == SWMAP
    assert "ball in play" in (dest / "machine_mode.log").read_text()


def test_a_stern_trace_is_refused_as_a_jjp_recording(tmp_path):
    logs = R.read_logs(jjp_zip(tmp_path / "logs.zip", trace=TRACE.replace(SWMAP + "\n", "")))
    with pytest.raises(R.ReplayError, match="switch map"):
        R.build_jjp_recording(logs, logs.games[0], str(tmp_path / "rec"), "/x.iso")


# ------------------------------------------------------------------ the feeder
@pytest.fixture
def feeder(monkeypatch):
    sys.path.insert(0, EMU)
    try:
        import jjpreplay
    finally:
        sys.path.remove(EMU)
    return jjpreplay


def test_the_trace_gives_the_start_state_and_what_is_fed(feeder):
    t = feeder.Trace(TRACE)
    assert (t.title, t.version, t.start_ms, t.over_ms) == ("Wonka", "03.03", 30000, 52000)
    assert len(t.swmap) == 8 and t.closed == {22, 40, 41}
    first = t.first_fed_ms()
    assert first == 28000                    # 2 s of lead fed; the coin 3 s before the start is not
    assert t.state_before(first) == {22, 40, 41}
    assert t.state_before(27050) == {17, 22, 40, 41}
    assert [e[0] for e in t.fed(first)][:2] == [29700, 29800]
    assert t.start_presses() == 1 and t.coin_switch() == 17


def test_the_feeder_lays_down_the_state_then_feeds_in_time(feeder, tmp_path, monkeypatch):
    calls = []
    # the feeder's own clock, run as a virtual one: the schedule is what is checked, not how promptly a busy
    # CI runner wakes a sleeping thread (a loaded macOS runner was 80 ms late)
    now = [1000.0]
    monkeypatch.setattr(feeder, "time", types.SimpleNamespace(
        monotonic=lambda: now[0], sleep=lambda s: now.__setitem__(0, now[0] + max(0.0, s))))
    # feed() takes its clock as arguments, bound when the module loads (PAD-1828): hand it the virtual one too
    real_feed = feeder.feed
    monkeypatch.setattr(feeder, "feed", lambda *a, **kw: real_feed(
        *a, clock=feeder.time.monotonic, sleep=feeder.time.sleep, **kw))

    class Shm:
        inverted = frozenset([(9, 9)])

        def set_switch(self, fb, mask, on):
            calls.append((round(feeder.time.monotonic(), 3), fb, mask, on))
    monkeypatch.setitem(sys.modules, "jjpsw", types.SimpleNamespace(SwitchShm=Shm))
    # a short game: edges 200 ms apart
    trace = TRACE.replace("33000", "30200").replace("35000", "30400").replace("35040", "30440")
    trace = "\n".join(ln for ln in trace.splitlines() if "40010" not in ln and "40000" not in ln)
    trace = trace.replace("52000", "30500")
    (tmp_path / "switches.log").write_text(trace + "\n")
    log = tmp_path / "jjpmodes.log"
    log.write_text("[jjpmodes 9.000] input trace: attract is state 4\n[jjpmodes 99.000] input trace: game 1 over\n")
    state = tmp_path / "state.json"
    rc = feeder.main([str(tmp_path / "switches.log"), "--log", str(log), "--state", str(state), "--settle", "0",
                      "--coins", "2"])
    assert rc == 0
    assert json.loads(state.read_text())["phase"] == "done"
    lay = calls[:8]                           # every mapped switch, as it was before the first fed edge
    assert {(fb, m): on for _t, fb, m, on in lay} == {
        (0, 1): False, (1, 1): False, (2, 1): False, (2, 32): True, (3, 1): False, (5, 1): True, (5, 2): True,
        (7, 16): False}
    coins = calls[8:12]
    assert [(fb, m, on) for _t, fb, m, on in coins] == [(2, 1, True), (2, 1, False)] * 2
    fed = calls[12:]
    assert [(fb, m, on) for _t, fb, m, on in fed] == [
        (3, 1, True), (3, 1, False), (5, 1, False), (7, 16, True), (7, 16, False)]
    t0 = fed[0][0]
    for (t, *_), want in zip(fed, (0, 0.1, 0.5, 0.7, 0.74)):
        assert abs((t - t0) - want) < 0.06, (t - t0, want)


def test_the_feeder_stops_when_told(feeder, tmp_path, monkeypatch):
    class Shm:
        def set_switch(self, fb, mask, on):
            pass
    monkeypatch.setitem(sys.modules, "jjpsw", types.SimpleNamespace(SwitchShm=Shm))
    (tmp_path / "switches.log").write_text(TRACE)
    (tmp_path / "ctl").write_text("stop")
    rc = feeder.main([str(tmp_path / "switches.log"), "--log", str(tmp_path / "none.log"), "--ctl",
                      str(tmp_path / "ctl"), "--attract-timeout", "5"])
    assert rc == 4


def test_the_runner_boots_hidden_muted_and_puts_the_rigs_settings_back():
    sh = open(os.path.join(EMU, "jjpreplayrun.sh"), encoding="utf-8").read()
    assert "PAD_HIDDEN=1 PAD_AUDIO=0" in sh and "JJP_PERM_SEED=$REC/perm" in sh
    assert sh.index("$HERE/jjpreplay.py") < sh.rindex("\nput_back\n") < sh.rindex("exit $rc")
    rg = open(os.path.join(EMU, "run_game.sh"), encoding="utf-8").read()
    assert "JJP_PERM_SEED" in rg and '[ -f "$PERM_SAVE" ] || tar cf' in rg
    assert 'pad_input_trace.log"' in rg          # a replay's trace is its own


def test_a_title_with_no_modes_still_logs_the_games_events():
    """PAD-1816: with no mode files the runtime still logs the game's state, balls and balls in play (the lines a
    replay compares), read off the game's getters each frame and nothing installed in the game."""
    src = open(os.path.join(EMU, "jjpmodes.c"), encoding="utf-8").read()
    assert "if (!npm && !nst && !lsh && !pr_on && !ac_wanted() && !play_wanted()) { watch_only(); return NULL; }" in src   # PAD-2132: practice installs
    at = src.index("static void watch_only(void)")
    body = src[at:src.index("\n}\n", at)]
    assert "at_install();" in body       # PAD-2136: hooks attract only when the card carries attract items
    for touch in ("hook_add", "install_hold", "install_rules", "wrappers", "installed = 1", "resolve_coils"):
        assert touch not in body, touch
    assert "watching = 1;" in body and "state_get = " in body and "balls_in_play = " in body
    flip = src[src.index("void al_flip_display(void)"):src.index("static void hook_crashes(int chain);")]
    assert "} else if (watching) {" in flip and "per_frame();" in flip.split("} else if (watching) {")[1]


# ------------------------------------------------ PAD-1828: a press is never lost
class _Clock:
    def __init__(self):
        self.t = 100.0

    def __call__(self):
        return self.t

    def sleep(self, s):
        self.t += max(s, 0.0005)


class _Side:
    def __init__(self):
        import threading
        self.stop = threading.Event()

    def put(self, **kw):
        pass


def _feed(feeder, edges, stall=None, counts=True, reads_per_ms=1.0):
    """Feed *edges* through a fake game that reads the frame *reads_per_ms*; *stall* =
    (edge number, seconds) stalls the feeder just as it sets that edge, as a busy PC did."""
    clock = _Clock()
    log = []

    class Shm:
        def set_switch(self, fb, mask, on):
            n = len(log)
            if stall and n == stall[0]:
                clock.t += stall[1]
            log.append((round(clock.t, 4), fb, on))

    if counts:
        Shm.counters = lambda self: (int(clock.t * 1000 * reads_per_ms) & 0xFFFFFFFF, 0, 1)
    trace = types.SimpleNamespace(swmap={71: (12, 64, False, "Standup G(U)M"), 70: (12, 32, False, "GU(M)"),
                                         51: (6, 4, False, "Spinner")})
    out = feeder.feed(Shm(), trace, edges, edges[0][0], _Side(), clock=clock, sleep=clock.sleep)
    return out, log


# the ball-2 standups of the PAD-1816 Wonka game: U pressed 409 ms, M a second later
GUM = [(73490, 71, True), (73899, 71, False), (74501, 70, True), (74830, 70, False)]


def test_on_time_edges_are_fed_in_the_machines_time(feeder):
    out, log = _feed(feeder, GUM)
    assert out.fed == 4 and out.held == 0 and out.late == 0
    starts = [t - log[0][0] for t, *_ in log]
    for got, want in zip(starts, (0, 0.409, 1.011, 1.340)):
        assert abs(got - want) < 0.003, (got, want)


def test_a_stalled_press_is_held_until_the_game_has_read_it(feeder):
    # the feeder stalls 600 ms as it presses U: its release is overdue by then. Before
    # PAD-1828 the release went straight after, the game never read U closed and the
    # replay lost 10 points (and the GUM award of 3,000 a ball later)
    out, log = _feed(feeder, GUM, stall=(0, 0.6))
    press, release = log[0][0], log[1][0]
    assert (log[0][1:], log[1][1:]) == ((12, True), (12, False))
    assert release - press >= feeder.HOLD_MAX_S - feeder.HOLD_SLACK_S   # kept down as on the machine (capped)
    assert out.held == 1 and out.fed == 4
    assert "1 held until the game had read the one before" in out.text()


def test_a_held_switch_does_not_hold_back_the_others(feeder):
    edges = [(1000, 71, True), (1050, 71, False), (1100, 51, True), (1130, 51, False)]
    out, log = _feed(feeder, edges, stall=(0, 0.06))
    order = [fb for _t, fb, _on in log]
    assert order == [12, 6, 12, 6] or order == [12, 6, 6, 12]   # the spinner goes in its time
    spin = [t for t, fb, on in log if fb == 6 and on][0]
    assert abs(spin - (log[0][0] - 0.06 + 0.1)) < 0.003
    assert out.fed == 4


def test_the_game_must_read_the_frame_before_the_next_edge(feeder):
    # a game reading slowly (one frame in 50 ms, i.e. 12 reads in 600 ms): a short press waits for them
    out, log = _feed(feeder, [(1000, 70, True), (1010, 70, False)], reads_per_ms=0.02)
    assert log[1][0] - log[0][0] >= 0.55
    assert out.held == 1


def test_a_rig_that_counts_no_reads_still_keeps_the_machines_hold(feeder):
    out, log = _feed(feeder, GUM, stall=(0, 0.6), counts=False)
    assert log[1][0] - log[0][0] >= feeder.HOLD_MAX_S - feeder.HOLD_SLACK_S
    assert out.fed == 4


def test_the_feeder_never_touches_the_state_or_ctl_files_between_edges(feeder):
    import inspect
    src = inspect.getsource(feeder.feed)
    assert "read_ctl" not in src and "st.put" not in src and "open(" not in src


def test_a_video_on_the_first_rig_names_the_games_window():
    # PAD-2376: padpath.sh names the nested display on the other rigs only, and `set -u` ended the recorder.
    sh = open(os.path.join(EMU, "jjpreplayrun.sh"), encoding="utf-8").read()
    assert 0 < sh.index("JJP_NESTED=${JJP_NESTED:-:1}") < sh.index('--x11 "$JJP_NESTED"')
