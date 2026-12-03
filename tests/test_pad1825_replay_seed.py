"""PAD-1825: a replayed machine game draws the machine's random picks - the game's seed is recorded in the input
trace, handed to the rig, and the runtime seeds the Spike 2 framework's own generator from it at the game's start."""
import io
import json
import os
import re
import tarfile
import zipfile

from pinball_decryptor.core import machine_replay as mr

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
RUNTIME = os.path.join(ROOT, "tools", "spike2_emu", "modes", "sdk", "pad_mode_runtime.c")
REPLAYRUN = os.path.join(ROOT, "tools", "spike2_emu", "replayrun.sh")

TRACE = """[trace] 1000 ms game 1 start at 1796176000 - godzilla_le 1.16, switches 1..98
[rand] 1000 ms seed 2946157335
[swstate] 1000 ms closed 33,66
[sw] 2000 ms +40h
[trace] 5000 ms ball_end 1 player 1 scores 1000 0 0 0
[trace] 9000 ms game 1 over scores 2000 0 0 0
"""
MODE_LOG = """       0 [pad] port /dump/game.port: godzilla_le 1.16, 217 sites, 27 shots
      31 [pad] input trace: every switch edge of a game goes to /dump/pad_input_trace
    1000 [pad] random draws: game 1 seed 2946157335 (new) - the game's draws come from it
    1025 [pad] start film: "intro3" asked for 25 ms into the game
    3000 [mymode] shot 3 lit
"""


def _zip(tmp_path, trace=TRACE):
    p = tmp_path / "logs.zip"
    tb = io.BytesIO()
    with tarfile.open(fileobj=tb, mode="w") as t:
        ti = tarfile.TarInfo("nv/godzilla_le/settings.bin")
        ti.size = 8
        t.addfile(ti, io.BytesIO(b"\1" * 8))
    card = tmp_path / "godzilla_le-1_16_0_spike2.Release.8G.sdcard.raw"
    card.write_bytes(b"")
    with zipfile.ZipFile(p, "w") as z:
        z.writestr("dump/pad_input_trace", trace)
        z.writestr("dump/mode.log", MODE_LOG)
        z.writestr("padmode.txt", "10 abc ./pad_mode.so\n")
        z.writestr("usr/local/codeselect/build.json", json.dumps({"images": [{"source": str(card)}]}))
        z.writestr("nv.tar", tb.getvalue())
        z.writestr("pad-machine-settings.json", json.dumps({"files": []}))
    return str(p)


def test_the_games_seed_is_read_from_its_trace(tmp_path):
    g = mr.read_logs(_zip(tmp_path)).games[0]
    assert mr.game_seed(g) == 2946157335
    old = tmp_path / "old"
    old.mkdir()
    g2 = mr.read_logs(_zip(old, TRACE.replace("[rand] 1000 ms seed 2946157335\n", ""))).games[0]
    assert mr.game_seed(g2) is None


def test_the_recording_hands_the_seed_to_the_rig(tmp_path):
    logs = mr.read_logs(_zip(tmp_path))
    dest = str(tmp_path / "rec")
    mr.build_recording(logs, logs.games[0], dest, "/mnt/x/card.raw")
    assert open(os.path.join(dest, "replay_seed")).read() == "2946157335\n"
    assert json.load(open(os.path.join(dest, "run.json")))["seed"] == 2946157335
    old = tmp_path / "old"
    old.mkdir()
    logs = mr.read_logs(_zip(old, TRACE.replace("[rand] 1000 ms seed 2946157335\n", "")))
    dest = str(old / "rec")
    mr.build_recording(logs, logs.games[0], dest, "/mnt/x/card.raw")
    assert not os.path.exists(os.path.join(dest, "replay_seed"))
    assert "seed" not in json.load(open(os.path.join(dest, "run.json")))


def _seeded(g, seed):
    lines = [ln for ln in g.lines if not mr.SEED.match(ln)]
    if seed is not None:
        lines.insert(1, "[rand] %d ms seed %d" % (g.start_ms, seed))
    return g._replace(lines=lines)


def test_picks_the_same_with_the_machines_seed(tmp_path):
    logs = mr.read_logs(_zip(tmp_path))
    g = logs.games[0]
    mine = mr.mode_log_part(logs.mode_log, g)
    clip = [(g.start_ms + 22500, "pad", 'backdrop: the game\'s own looped clip "vs_saucer4" (crop ScoreFrame)')]
    d = mr.divergence(mine + clip, g, mine + clip, g)
    assert d["seed"] == {"machine": 2946157335, "replay": 2946157335}
    assert [(p["what"], p["machine"], p["same"]) for p in d["picks"]] == [
        ("the game's start film", "intro3", True), ("a screen clip", "vs_saucer4", True)]
    assert d["random"] is None and d["parted"] is None
    s = mr.summary(d)
    assert "The replay used the machine's seed, so all 2 picks drawn at random came out the same " \
           "(the game's start film intro3, a screen clip vs_saucer4)." in s
    # the seed lines are not a parting: the draw counts differ on a PC's frames
    other = [(ms, tag, text.replace("(new)", "(the replay's, from /dump/pad_replay_seed)")) for ms, tag, text in mine]
    assert mr.divergence(mine, g, other, g)["parted"] is None


def test_a_differing_pick_says_why(tmp_path):
    logs = mr.read_logs(_zip(tmp_path))
    g = logs.games[0]
    mine = mr.mode_log_part(logs.mode_log, g)
    film6 = [(ms, tag, text.replace("intro3", "intro6")) for ms, tag, text in mine]
    seeded = mr.summary(mr.divergence(mine, g, film6, g))
    assert "At 0.0 s the game's start film was drawn at random: intro3 on the machine, intro6 on the replay. " \
           "The replay used the machine's seed, but one of them drew more random numbers before this pick." in seeded
    unseeded = mr.summary(mr.divergence(mine, g, film6, _seeded(g, 12345)))
    assert "The replay did not use the machine's seed. From there" in unseeded
    old = mr.summary(mr.divergence(mine, _seeded(g, None), film6, _seeded(g, None)))
    assert "The machine's card is too old to record its random seed, so the replay could not use it." in old


def test_only_a_numbered_clip_counts_as_a_pick(tmp_path):
    g = mr.read_logs(_zip(tmp_path)).games[0]
    at = g.start_ms + 5000

    def clip(name):
        return [(at, "pad", 'clip census: "%s" asked for' % name)]
    picks = mr.divergence(clip("vs_saucer4"), g, clip("vs_saucer2"), g)["picks"]
    assert [(p["machine"], p["replay"], p["same"]) for p in picks] == [("vs_saucer4", "vs_saucer2", False)]
    assert mr.divergence(clip("vs_saucer4"), g, clip("tilt_warning"), g)["picks"] == []
    assert mr.divergence(clip("tilt"), g, clip("tilt"), g)["picks"] == []


def test_replayrun_hands_the_seed_to_the_rig():
    s = open(REPLAYRUN, encoding="utf-8").read()
    assert 'rm -f "$ROOT/dump/pad_replay_seed"' in s
    assert re.search(r'\$REC/replay_seed.*\n.*cp "\$REC/replay_seed" "\$ROOT/dump/pad_replay_seed"', s)


def test_the_runtime_seeds_the_frameworks_generator():
    s = open(RUNTIME, encoding="utf-8").read()
    assert '#define RND_SEED_FILE "/dump/pad_replay_seed"' in s
    # the trace's seed line is the one the replay reads
    fmt = re.search(r'trace_line\("(\[rand\] %u ms seed %u)\\n"', s).group(1)
    assert mr.SEED.match(fmt.replace("%u", "123"))
    # TinyMT32's init found by its parameters, and the one global it seeds
    body = s[s.index("static void rnd_tmt_find(void)"):]
    body = body[:body.index("\n}\n")]
    for c in ("0x8f7011eeu", "0xfc78ff1fu", "0xe1a01000u", "1664525u", "inits != 1", "states != 1"):
        assert c in body
    # seeded inside the game_start dispatch, after the count moves, before the game's handlers
    disp = s[s.index("static void on_event_dispatch(pm_reg *r)"):]
    disp = disp[:disp.index("\n}\n")]
    assert disp.index("event_fired[r[0]], 1u)") < disp.index("rnd_event((int)r[0])") < disp.index("og_event(")
    assert "rnd_event(event_names[i].id);" in s
    cur = s[s.index("static unsigned rnd_current(void)"):]
    cur = cur[:cur.index("\n}\n")]
    assert cur.index("rnd_tmt_seed(s);") < cur.index("rnd_epoch = ep;")
    assert 'pm_port_value("random_seeded", 1)' in s
