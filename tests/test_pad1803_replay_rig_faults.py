"""PAD-1803: the first replay of a real machine's game, and what kept it from playing.

Every fault was the rig's, never the recording's:

* JJP's display script cleared its own screen with ``pkill -f "Xvfb :1"``. pkill
  matches a pattern anywhere in the command line, so that also matched every Spike 2
  rig's hidden screen (``Xvfb :1071`` .. ``:1075``): each JJP run on the PC took the
  replay's display, and the game with it.
* The switch block outlives a run, and so did the last run's speed request: a sweep's
  x4 made the whole replay run at x4.
* replayrun fed the record into a game that never came up, never reached attract, or
  had died mid-feed (swreplay's clock is the host's, so a dead game looks alive to it).
* status.sh reads the first boot's Guided Setup as techalerts on some boots, so the
  wait for attract never ended.
"""

import os
import re
import subprocess

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
JJP = os.path.join(ROOT, "tools", "jjp_emu")
RIG = os.path.join(ROOT, "tools", "spike2_emu")


def _text(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf8", newline="") as f:
        return f.read()


# ---- JJP's display kill is its own display only ---------------------------------------------------------------

X_PATTERN = re.compile(r'(?:pkill|pgrep)\b[^\n]*?-f\w*\s+"((?:Xvfb|Xephyr) \$(?:\{JJP_NESTED[^}]*\}|JJP_NESTED|NEST)[^"]*)"')


@pytest.mark.parametrize("script", ["display.sh", "stop.sh", "status.sh"])
def test_jjp_x_server_patterns_are_anchored(script):
    found = X_PATTERN.findall(_text("tools", "jjp_emu", script))
    assert found, "no X server pattern found in %s" % script
    for pat in found:
        assert pat.endswith("( |$)"), "%s: %r also matches :10, :1071 ..." % (script, pat)


def test_the_anchored_pattern_spares_the_spike_rigs_screens():
    """pgrep/pkill -f take an extended regex over the whole command line; Python's re agrees on this one."""
    pat = re.compile("Xvfb :1( |$)")
    assert pat.search("Xvfb :1 -screen 0 1360x768x24 +extension GLX -nolisten tcp -ac")
    assert pat.search("Xvfb :1")
    for other in ("Xvfb :1071 -screen 0 1920x1080x24 -nolisten tcp -ac -displayfd 3",
                  "Xvfb :1075 -screen 0 1920x1080x24", "Xvfb :10 -screen 0 800x600x24"):
        assert not pat.search(other), other
    assert re.search("Xvfb :1", "Xvfb :1072 -screen 0")        # what the old pattern did


@pytest.mark.skipif(subprocess.run(["bash", "-c", "command -v pgrep"], capture_output=True).returncode != 0,
                    reason="no pgrep")
def test_pgrep_agrees_on_the_anchor(tmp_path):
    """The real pgrep, on a real process whose command line looks like a Spike rig's Xvfb."""
    script = (
        'exec -a "Xvfb :1074 -screen 0 1920x1080x24" sleep 30 & P=$!; sleep 0.3; '
        'pgrep -f "Xvfb :1( |$)" | grep -qx "$P" && echo HIT || echo MISS; '
        'pgrep -f "Xvfb :1" | grep -qx "$P" && echo OLDHIT || echo OLDMISS; kill $P')
    out = subprocess.run(["bash", "-c", script], capture_output=True, text=True, timeout=20).stdout
    if "OLDMISS" in out:
        pytest.skip("this bash cannot set a process's command line (exec -a)")
    assert "MISS" in out.split()


# ---- replayrun.sh --------------------------------------------------------------------------------------------

def test_replayrun_clears_the_last_runs_speed_request():
    src = _text("tools", "spike2_emu", "replayrun.sh")
    reset = src.index("padsw.OFF_SPEED_REQ, 1000")
    assert reset < src.index('setsid bash "$RIG/watch.sh"')


def test_replayrun_stops_on_every_way_watch_says_the_run_died():
    src = _text("tools", "spike2_emu", "replayrun.sh")
    watch = _text("tools", "spike2_emu", "watch.sh")
    dead = re.search(r"\nDEAD='([^']*)'", src).group(1)
    alts = [a.lstrip("^") for a in dead.split(r"\|")]
    for said in ("[watch] the renderer died while the game was starting:",
                 "[watch] the game never started. Last lines of its log:"):
        assert said in watch                                    # watch still says it this way
        assert any(re.search(a.replace(r"\[", "[").replace(r"\]", "]").replace("[", r"\[").replace("]", r"\]"),
                             said) for a in alts), said
    # the up wait, the attract wait and the feed all look
    assert src.count("    dead\n") >= 2
    assert '! pad_guest_up || grep -aq "$DEAD"' in src


def test_replayrun_does_not_feed_without_a_game_in_attract():
    src = _text("tools", "spike2_emu", "replayrun.sh")
    feed = src.index('python3 -u "$RIG/swreplay.py"')
    assert src.index('[ -n "${UP:-}" ] ||') < feed
    no_attract = src.index('if [ -z "${ATTRACT:-}" ]; then')
    assert no_attract < feed and "exit 1" in src[no_attract:feed]


def test_replayrun_leaves_guided_setup_while_waiting_for_attract():
    """status.sh says techalerts under Guided Setup on some boots: the wait itself has to leave the menu."""
    src = _text("tools", "spike2_emu", "replayrun.sh")
    loop = src[src.index("UP0=$(date +%s) NEXT=30"):src.index('if [ -z "${ATTRACT:-}" ]; then')]
    assert "job_guided_setup 2" in loop and "state=attract" in loop
    assert src.index('. "$RIG/rigjob.sh"') < src.index("UP0=$(date +%s) NEXT=30")


def test_replayrun_stops_the_feed_through_the_control_file_swreplay_reads():
    src = _text("tools", "spike2_emu", "replayrun.sh")
    assert 'CTL=${XOPT[i + 1]}' in src                       # the app's own --ctl, when it names one
    assert '--ctl "$CTL"' in src and 'echo stop >> "$CTL"' in src
    rep = _text("tools", "spike2_emu", "swreplay.py")
    assert 'what == "stop"' in rep



# ---- the divergence check on a game played on the machine -----------------------------------------------------

def _machine_game(tmp_path):
    from tests.test_machine_replay import _zip
    from pinball_decryptor.core import machine_replay as mr
    logs = mr.read_logs(_zip(tmp_path)[0])
    g = logs.games[0]
    return mr, g, mr.mode_log_part(logs.mode_log, g)


def test_the_saved_tile_counts_at_the_start_are_not_compared(tmp_path):
    """The replay boots on settings grabbed after the game: KING CAESAR's count was up on it, not on the machine."""
    mr, g, mine = _machine_game(tmp_path)
    tile = (g.start_ms, "pad", "roster: KING CAESAR's tile counts 0/5 for player 1")
    assert mr.divergence(mine, g, [tile] + mine, g)["parted"] is None
    late = (g.start_ms + 5000, "pad", "roster: KING CAESAR's tile counts 1/5 for player 1")
    assert mr.divergence(mine, g, mine + [late], g)["parted"] is not None       # a count the game made is compared


def test_what_the_machine_alone_does_is_not_compared(tmp_path):
    mr, g, mine = _machine_game(tmp_path)
    t = g.start_ms + 100
    machine = [(t, "pad", "insider: /api/v3/game/session_start is not sent to Insider Connected (the game logs ...)"),
               (t, "pad", 'co-op intro: the game\'s start film "intro2" asked for - not a co-op Start'),
               (t, "pad", 'clip variants: "intro2" asked for (1 time(s)) - "intro2" plays, 1 of 2'),
               (t + 9, "pad", "backdrop: taken away (the mode ended it) after 1 play(s), 4 frame(s)")]
    replay = [(t, "pad", 'co-op intro: the game\'s start film "intro1" asked for - not a co-op Start'),
              (t, "pad", 'clip variants: "intro1" asked for (1 time(s)) - "intro1" plays, 1 of 2'),
              (t + 9, "pad", "backdrop: taken away (the mode ended it) after 1 play(s), 11 frame(s)")]
    assert mr.divergence(machine + mine, g, replay + mine, g)["parted"] is None


def test_a_random_award_is_named_where_the_games_part(tmp_path):
    mr, g, mine = _machine_game(tmp_path)
    at = g.start_ms + 64477
    pick = "MYSTERY VIDEO: a mystery award plays %s"
    d = mr.divergence(mine + [(at, "MYSTERY VIDEO", pick % "gz_torpedo_bay")], g,
                      mine + [(at, "MYSTERY VIDEO", pick % "gz_tokyo_twilight")], g)
    assert d["random"] == dict(what="Mystery Video's award", at_ms=64477, machine="gz_torpedo_bay",
                               replay="gz_tokyo_twilight", recorded=False)
    s = mr.summary(d)
    assert ("At 64.5 s Mystery Video's award came out differently: gz_torpedo_bay on the machine, gz_tokyo_twilight "
            "on the replay. The machine's mode runtime is older than the one that records") in s
    assert "In all, %d of the machine's lines are in the replay." % len(mine) in s
    same = mr.divergence(mine + [(at, "MYSTERY VIDEO", pick % "a")], g, mine + [(at, "MYSTERY VIDEO", pick % "a")], g)
    assert same["random"] is None and "random" not in mr.summary(same)
