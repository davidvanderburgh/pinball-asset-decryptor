"""PAD-1786: a game played on the machine, read from a Grab logs zip and turned into a rig recording."""
import io
import json
import os
import tarfile
import zipfile

import pytest

from pinball_decryptor.core import machine_replay as mr

TRACE_OLD = """[trace] 1000 ms game 1 start at 1796176000 - godzilla_le 1.16, switches 1..98
[swstate] 1000 ms closed 33,66
[sw] 900 ms +26h
[sw] 950 ms -26h
[sw] 2000 ms +40h
[trace] 5000 ms ball_end 1 player 1 scores 1000 0 0 0
[trace] 9000 ms game 1 over scores 2000 0 0 0
"""
TRACE_NEW = """[trace] 20000 ms game 2 start at 1796176100 - godzilla_le 1.16, switches 1..98
[swstate] 20000 ms closed 33
[sw] 21000 ms +40h
[sw] 21100 ms -40h
[trace] 30000 ms ball_end 1 player 1 scores 500 700 0 0
"""
MODE_LOG = """       0 [pad] port /dump/game.port: godzilla_le 1.16, 217 sites, 27 shots
      31 [pad] input trace: every switch edge of a game goes to /dump/pad_input_trace
    1200 [mymode] started
    3000 [mymode] shot 3 lit
   20500 [mymode] started
   22000 [mymode] shot 5 lit
"""


def _zip(tmp_path, settings=True, traces=True, mode_log=MODE_LOG):
    p = tmp_path / "logs.zip"
    tb = io.BytesIO()
    with tarfile.open(fileobj=tb, mode="w") as t:
        for n, d in (("nv/godzilla_le/settings.bin", b"\1" * 8), ("nv/other/x.bin", b"\2"),
                     ("nv/godzilla_le/../../evil", b"\3")):
            ti = tarfile.TarInfo(n)
            ti.size = len(d)
            t.addfile(ti, io.BytesIO(d))
    card = tmp_path / "godzilla_le-1_16_0_spike2.Release.8G.sdcard.raw"
    card.write_bytes(b"")
    with zipfile.ZipFile(p, "w") as z:
        if traces:
            z.writestr("dump/pad_input_trace.1", TRACE_OLD)
            z.writestr("dump/pad_input_trace", TRACE_NEW)
        z.writestr("dump/mode.log", mode_log)
        z.writestr("padmode.txt", "10 abc ./pad_mode.so\n")
        z.writestr("usr/local/codeselect/build.json", json.dumps({"images": [{"source": str(card)}]}))
        if settings:
            z.writestr("nv.tar", tb.getvalue())
            z.writestr("pad-machine-settings.json", json.dumps({"files": []}))
    return str(p), str(card)


def test_games_oldest_first(tmp_path):
    logs = mr.read_logs(_zip(tmp_path)[0])
    assert [g.index for g in logs.games] == [0, 1]
    g1, g2 = logs.games
    assert (g1.title, g1.version, g1.complete, g1.scores, g1.balls) == ("godzilla_le", "1.16", True, (2000, 0, 0, 0), 1)
    assert g1.edges == 3 and g1.seconds == 8
    assert not g2.complete and g2.scores == (500, 700, 0, 0) and g2.players == 2
    assert "(cut short)" in g2.label() and "2 players" in g2.label() and "500, 700" in g2.label()
    assert logs.machine_title == "godzilla_le"


def test_mode_log_older_parts_come_first(tmp_path):
    """PAD-1788: mode.log rotates into mode.log.1 to .3; the replay reads them oldest first, then mode.log."""
    lines = MODE_LOG.splitlines(True)
    p, _card = _zip(tmp_path, mode_log="".join(lines[4:]))
    with zipfile.ZipFile(p, "a") as z:
        z.writestr("dump/mode.log.2", "".join(lines[:2]))
        z.writestr("dump/mode.log.1", "".join(lines[2:4]))
    logs = mr.read_logs(p)
    assert logs.mode_log == MODE_LOG
    assert logs.machine_title == "godzilla_le"


def test_card_from_what_pad_wrote(tmp_path):
    path, card = _zip(tmp_path)
    logs = mr.read_logs(path)
    assert mr.card_candidates(logs, logs.games[0]) == [card]
    assert mr.card_candidates(logs, logs.games[0]._replace(version="1.17")) == []


def test_recording_holds_the_game_and_settings(tmp_path):
    path, card = _zip(tmp_path)
    logs = mr.read_logs(path)
    dest = str(tmp_path / "rec")
    modes = tmp_path / "stage"
    modes.mkdir()
    (modes / "pad_mode.so").write_bytes(b"so")
    mr.build_recording(logs, logs.games[0], dest, "/mnt/x/card.raw", modes_dir=str(modes))
    info = json.load(open(os.path.join(dest, "run.json")))
    assert info["env"]["PAD_CARD"] == "/mnt/x/card.raw" and info["env"]["PAD_MODE_SO"] == "/lib/pad_mode.so"
    assert info["machine"]["game"] == 0 and info["modes"] == ["pad_mode.so"]
    assert list(info["nvram"]) == ["nv/godzilla_le"]
    assert open(os.path.join(dest, "nvram", "nv", "godzilla_le", "settings.bin"), "rb").read() == b"\1" * 8
    assert not os.path.exists(os.path.join(dest, "evil")) and not os.path.exists(str(tmp_path / "evil"))
    sw = open(os.path.join(dest, "switches.log")).read()
    assert "+40h" in sw and "game 2" not in sw and "[swstate]" in sw
    ml = open(os.path.join(dest, "machine_mode.log")).read()
    assert "shot 3 lit" in ml and "shot 5 lit" not in ml


def test_recording_without_settings(tmp_path):
    logs = mr.read_logs(_zip(tmp_path, settings=False)[0])
    dest = str(tmp_path / "rec")
    mr.build_recording(logs, logs.games[1], dest, "/c.raw")
    info = json.load(open(os.path.join(dest, "run.json")))
    assert info["nvram"] == {} and info["machine"]["settings"] is False


def test_why_no_games(tmp_path):
    assert "none was played" in mr.why_no_games(mr.read_logs(_zip(tmp_path, traces=False)[0]))
    old = mr.read_logs(_zip(tmp_path, traces=False, mode_log="0 [pad] port x\n")[0])
    assert "older than the game recorder" in mr.why_no_games(old)
    bad = tmp_path / "bad.zip"
    bad.write_bytes(b"nope")
    with pytest.raises(mr.ReplayError):
        mr.read_logs(str(bad))


def test_divergence_finds_where_they_part(tmp_path):
    logs = mr.read_logs(_zip(tmp_path)[0])
    g = logs.games[0]
    mine = mr.mode_log_part(logs.mode_log, g)
    same = mr.divergence(mine, g, mine, g)
    assert same["parted"] is None and all(s["same"] for s in same["scores"])
    assert "matches" in mr.summary(same)
    # the replay's clock is its own: the same lines at other times still match
    shifted = [(ms + 777, tag, text) for ms, tag, text in mine]
    assert mr.divergence(mine, g, shifted, g._replace(start_ms=g.start_ms + 777))["parted"] is None
    other = [mine[0], (3000, "mymode", "shot 4 lit")]
    rg = g._replace(lines=[ln.replace("scores 2000", "scores 1500") for ln in g.lines])
    d = mr.divergence(mine, g, other, rg)
    assert d["parted"]["at_ms"] == 2000 and d["parted"]["machine"] == ["[mymode] shot 3 lit"]
    s = mr.summary(d)
    assert "part 2.0 s into the game" in s and "game over: machine 2,000, replay 1,500" in s
    assert mr.divergence(mine, g, [], None)["scores"][0]["replay"] is None
    # PAD-1806: whether a callout got a turn on the game's voice channel is sound timing, not the play
    played = mine + [(2500, "pad", "callout danger_1 played on the game's voice channel")]
    dropped = mine + [(2600, "pad", "callout danger_1 never played: the game dropped its voice queue")]
    assert mr.divergence(played, g, dropped, g)["parted"] is None


def test_an_extra_ball_end_and_a_random_start_film(tmp_path):
    # PAD-1786's first full replay: the rig logged one ball end more before game over (same score), the game
    # picked another start film, and the replay's log went on past the machine's
    logs = mr.read_logs(_zip(tmp_path)[0])
    g = logs.games[0]
    mine = mr.mode_log_part(logs.mode_log, g)
    balls = [ln for ln in g.lines if mr.BALL.match(ln)]
    over = next(i for i, ln in enumerate(g.lines) if mr.OVER.match(ln))
    extra = balls[-1].replace("ball_end %s " % mr.BALL.match(balls[-1]).group(2), "ball_end 99 ")
    rg = g._replace(lines=g.lines[:over] + [extra] + g.lines[over:])
    film = [(g.start_ms + 20, "pad", 'start film: "intro6" asked for 20 ms into the game')]
    later = [(g.start_ms + 60000, "pad", "backdrop: tilt_warning kept")]
    d = mr.divergence([(g.start_ms + 130, "pad", 'start film: "intro4" asked')] + mine, g, film + mine + later, rg)
    assert all(s["same"] for s in d["scores"]) and d["scores"][-1]["what"] == "game over"
    s = mr.summary(d)
    assert "The scores match at every ball's end." in s
    assert "The machine logged %d ball ends, the replay %d." % (len(balls), len(balls) + 1) in s
    assert "has all %d of the machine's lines, then 1 more from 60.0 s" % len(mine) in s


# ---------------------------------------------------------------- PAD-1806: a Spooky machine's stick
SPK_TRACE = """[sw] 21439 ms +90h
[sw] 21941 ms -90h
[trace] 23499 ms game 1 start at 1796212197 - looney 2025.10.08, switches 0..127, spooky godot
[swstate] 23499 ms closed 1,2,3,49
[mode] 23874 ms ball_started (ball 1 of 3, player 1, shoot again false)
[sw] 23955 ms -1h
[sw] 24456 ms +7h
[mode] 30000 ms shot carrot lit
[trace] 63196 ms ball_end 1 player 1 scores 1303410 0 0 0
[trace] 90000 ms game 1 over scores 2500000 0 0 0
"""


def _stick(tmp_path):
    d = tmp_path / "stick" / "pad_logs"
    (d / "settings" / "audits").mkdir(parents=True)
    (d / "settings" / "config").mkdir()
    (d / "pad_input_trace").write_text(SPK_TRACE)
    (d / "pad_modes.log").write_text("0 [pad] PadModes joined the game\n")
    (d / "info.txt").write_text("title looney\nversion 2025.10.08\nruntime godot\n")
    (d / "settings" / "audits" / "audits.json").write_bytes(b'{"games": 4}')
    (d / "settings" / "config" / "settings.cfg").write_bytes(b"[x]\nballs=3\n")
    (d / "settings" / "user" / "GDToons").mkdir(parents=True)
    (d / "settings" / "user" / "GDToons" / "user_settings.cfg").write_bytes(b"[game]\nballs=5\n")
    return d


def test_spooky_stick_folder_zip_and_file(tmp_path):
    d = _stick(tmp_path)
    z = tmp_path / "stick.zip"
    with zipfile.ZipFile(z, "w") as zf:
        for p in d.rglob("*"):
            if p.is_file():
                zf.write(p, "pad_logs/" + p.relative_to(d).as_posix())
    for where in (d, d.parent, d / "pad_input_trace", z):
        logs = mr.read_logs(str(where))
        assert mr.is_spooky(logs)
        assert [g.title for g in logs.games] == ["looney"]
        g = logs.games[0]
        assert (g.runtime, g.version, g.complete, g.scores[0]) == ("godot", "2025.10.08", True, 2500000)
        assert logs.settings == {"audits/audits.json": b'{"games": 4}', "code/config/settings.cfg": b"[x]\nballs=3\n",
                                 "@user/GDToons/user_settings.cfg": b"[game]\nballs=5\n"}
        assert logs.machine_title == "looney"
    # a Stern zip still reads as one
    assert not mr.is_spooky(mr.read_logs(_zip(tmp_path)[0]))


def test_spooky_mode_lines_come_from_the_trace(tmp_path):
    logs = mr.read_logs(str(_stick(tmp_path)))
    part = mr.mode_log_part(logs.mode_log, logs.games[0])
    assert part == [(23874, "pad", "ball_started (ball 1 of 3, player 1, shoot again false)"),
                    (30000, "pad", "shot carrot lit")]


def test_spooky_update_and_recording(tmp_path):
    logs = mr.read_logs(str(_stick(tmp_path)))
    g = logs.games[0]
    lib = tmp_path / "lib"
    lib.mkdir()
    for n in ("2025.10.08.looney", "2025.03.01.looney", "code_H78.pkg", "2025.10.08.ed"):
        (lib / n).write_bytes(b"x")
    picks = mr.card_candidates(logs, g, also=[str(p) for p in sorted(lib.iterdir())])
    assert [os.path.basename(p) for p in picks] == ["2025.10.08.looney"]
    modes = tmp_path / "modes"
    modes.mkdir()
    (modes / "pad_modes.gd").write_text("extends Node\n")
    dest = mr.build_recording(logs, g, str(tmp_path / "rec"), "/mnt/d/2025.10.08.looney", modes_dir=str(modes))
    run = json.load(open(os.path.join(dest, "run.json")))
    assert (run["maker"], run["game"], run["update"]) == ("spooky", "looney", "/mnt/d/2025.10.08.looney")
    assert run["machine"]["runtime"] == "godot"
    assert open(os.path.join(dest, "nvram", "game", "audits", "audits.json"), "rb").read() == b'{"games": 4}'
    # a Godot game's user:// settings go to its home on the rig, by the game's folder name
    assert (open(os.path.join(dest, "nvram", "user", "GDToons", "user_settings.cfg"), "rb").read()
            == b"[game]\nballs=5\n")
    assert os.path.isfile(os.path.join(dest, "pad", "pad_modes.gd"))
    sw = open(os.path.join(dest, "switches.log")).read()
    assert "spooky godot" in sw and "[sw] 24456 ms +7h" in sw
    assert "shot carrot lit" in open(os.path.join(dest, "machine_mode.log")).read()


def test_spooky_no_games_says_leave_the_stick_in(tmp_path):
    d = _stick(tmp_path)
    (d / "pad_input_trace").write_text("[sw] 100 ms +90h\n")
    logs = mr.read_logs(str(d))
    assert "stick" in mr.why_no_games(logs)


def test_live_shows_both_logs_so_far_and_waits_to_call_a_parting():
    """PAD-1807: while a replay plays, both mode logs up to now; a difference only counts once it has settled."""
    machine = [(1200, "mymode", "started"), (3000, "mymode", "shot 3 lit"), (8000, "mymode", "later")]
    replay = [(10, "pad", "port /dump/game.port"), (49000, "mymode", "before the game"),
              (50200, "mymode", "started"), (52000, "mymode", "shot 4 lit")]
    v = mr.live(machine, 1000, replay[:3], 50000, 1000)
    assert v["machine"] == [(200, "[mymode] started")] and v["replay"] == [(200, "[mymode] started")]
    assert v["parted"] is None and v["text"] == "So far the two mode logs match, 1 line."
    v = mr.live(machine, 1000, replay, 50000, 2500)          # shot 3 vs shot 4 is 0.5 s old: not yet
    assert v["parted"] is None and len(v["machine"]) == 2 and len(v["replay"]) == 2
    v = mr.live(machine, 1000, replay, 50000, 4000)
    assert v["parted"]["machine_index"] == 1 and v["parted"]["replay"] == ["[mymode] shot 4 lit"]
    assert v["text"] == "The mode logs match for 1 line, then part 2.0 s into the game."
    assert all(t <= 4000 for t, _ in v["machine"])          # the machine's later line is not shown yet
    assert mr.live([], 1000, [], 50000, 500)["text"] == "Nothing to compare yet."
    assert mr.live([], 1000, replay, 50000, 1500)["text"] == "Nothing to compare yet."   # 0.3 s old: not yet
    assert mr.live([], 1000, replay, 50000, 4000)["text"] == "So far only the replay has logged, from 0.2 s into the game."
    v = mr.live(machine[:1], 1000, replay, 50000, 4000)
    assert v["text"].startswith("So far the replay has all 1 of the machine's lines, and more from 2.0 s")


def test_summary_when_the_machine_logged_nothing_in_the_game():
    g = mr.games_in(TRACE_OLD)[0]
    d = mr.divergence([], g, [(1200, "mymode", "started")], g)
    assert mr.summary(d).startswith("The machine's mode log has no lines from the game; the replay's has 1, "
                                    "from 0.2 s into it.")


def test_summary_when_neither_log_has_game_lines():
    """PAD-1816: logs from a runtime that logged nothing with no modes: say only the scores are compared, never
    "matches, all 0 lines"."""
    g = mr.games_in(TRACE_OLD)[0]
    s = mr.summary(mr.divergence([], g, [], g))
    assert s.startswith("Neither mode log has lines from the game, so only the scores are compared.")
    assert "all 0 lines" not in s


def _chip_copy(known):
    """The runtime's /dump/pad_nvram: 65536 chip bytes, then one bit per byte saying it is known."""
    mem, bits = bytearray(b"\xff" * mr.CHIP_SIZE), bytearray(mr.CHIP_SIZE // 8)
    for a, v in known.items():
        mem[a] = v
        bits[a >> 3] |= 1 << (a & 7)
    return bytes(mem + bits)


def test_chip_image_keeps_only_known_bytes():
    """PAD-1808: bytes the machine's game read or wrote are kept; the rest read as an erased chip (0xff)."""
    raw = bytearray(_chip_copy({0x1a8: 4, 0x1a9: 0xfb, 0: 0}))
    raw[5] = 0x12                                  # never seen by the game: not trusted
    img = mr.chip_image(bytes(raw))
    assert len(img) == mr.CHIP_SIZE and img[0x1a8] == 4 and img[0x1a9] == 0xfb and img[0] == 0 and img[5] == 0xff
    assert mr.chip_image(_chip_copy({})) is None   # nothing known
    assert mr.chip_image(b"\0" * 100) is None      # not a copy


def test_recording_carries_the_chip(tmp_path):
    """PAD-1808: a zip with the chip copy makes a recording that boots with it, so no Guided Setup walk."""
    path, _card = _zip(tmp_path)
    with zipfile.ZipFile(path, "a") as z:
        z.writestr("dump/pad_nvram", _chip_copy({0x1a8: 4}))
    logs = mr.read_logs(path)
    dest = str(tmp_path / "rec")
    mr.build_recording(logs, logs.games[0], dest, "/c.raw")
    info = json.load(open(os.path.join(dest, "run.json")))
    chip = open(os.path.join(dest, "nvram", "nvram-godzilla_le.bin"), "rb").read()
    assert len(chip) == mr.CHIP_SIZE and chip[0x1a8] == 4 and chip[0x1a9] == 0xff
    assert sorted(info["nvram"]) == ["nv/godzilla_le", "nvram-godzilla_le.bin"] and info["machine"]["chip"] is True


def test_recording_without_the_chip(tmp_path):
    """Logs from before PAD-1808 have no chip copy: the recording has none, and the replay walks Guided Setup."""
    logs = mr.read_logs(_zip(tmp_path)[0])
    assert logs.chip is None
    dest = str(tmp_path / "rec")
    mr.build_recording(logs, logs.games[0], dest, "/c.raw")
    info = json.load(open(os.path.join(dest, "run.json")))
    assert "nvram-godzilla_le.bin" not in info["nvram"] and info["machine"]["chip"] is False


def _flight_zip(tmp_path, traces=False, **kw):
    from tests.test_flight_record import flight_game
    path, card = _zip(tmp_path, traces=traces)
    with zipfile.ZipFile(path, "a") as z:
        z.writestr("dump/pad_flight", flight_game(**kw))
    return path


def test_a_game_from_the_flight_record_alone(tmp_path):
    logs = mr.read_logs(_flight_zip(tmp_path))
    (g,) = logs.games
    assert g.source == "flight" and g.complete and tuple(g.scores[:2]) == (2500, 7) and g.started == 1796176100
    assert logs.flight == dict(marked=1, mapped=1)
    dest = str(tmp_path / "rec")
    mr.build_recording(logs, g, dest, "/c.raw")
    info = json.load(open(os.path.join(dest, "run.json")))
    assert info["machine"]["record"] == "flight"
    sw = open(os.path.join(dest, "switches.log")).read()
    assert "[swstate] 6000 ms closed 26" in sw and "+40h" in sw and "+26h" in sw


def test_the_flight_record_stands_in_for_the_trace_of_the_same_game(tmp_path):
    games = mr.read_logs(_flight_zip(tmp_path, traces=True)).games
    assert [(g.index, g.source) for g in games] == [(0, "trace"), (1, "flight")]
    assert games[1].started == 1796176100


def test_why_no_games_names_a_record_the_modes_could_not_map(tmp_path):
    logs = mr.read_logs(_flight_zip(tmp_path, mapped=False))
    assert logs.games == [] and "older than replays from the record" in mr.why_no_games(logs)


def test_the_runs_own_counts_and_the_recorders_map_line_are_not_compared(tmp_path):
    # PAD-1813's rig replays: the NVRAM chip's read counts differ run to run, and only the machine runs the recorder
    logs = mr.read_logs(_zip(tmp_path)[0])
    g = logs.games[0]
    mine = mr.mode_log_part(logs.mode_log, g)
    machine = [(g.start_ms + 7, "pad", "flight recorder: 97 switches mapped to their board and bit, for a replay "
                                       "from the record"),
               (g.start_ms + 9, "pad", "NVRAM chip: 10355 of 65536 bytes known (1080 reads and 23 writes of the "
                                       "game's so far), copied to /dump/pad_nvram")] + mine
    replay = [(g.start_ms + 9, "pad", "NVRAM chip: 10355 of 65536 bytes known (267 reads and 14 writes of the game's "
                                      "so far), copied to /dump/pad_nvram")] + mine
    assert mr.divergence(machine, g, replay, g)["parted"] is None


def test_a_swap_in_the_same_moment_is_no_parting_but_a_line_seconds_late_is():
    """PAD-1846, the PAD-1824 proof: the replay logged a flipper release 17 ms after the machine's, on the other side
    of a hud line; matching words alone called that release the parting, and missed that the hud line itself came
    3.1 s late (the game's own display held the screen longer)."""
    flip = "button shot: Right flipper button released (0x0002000000000000, release)"
    machine = [(1000, "pad", "start"), (34309, "GODZILLA ANGRY", "hud godzilla_angry: its words are back"),
               (35276, "pad", flip), (40000, "pad", "after")]
    replay = [(1000, "pad", "start"), (35293, "pad", flip),
              (37400, "GODZILLA ANGRY", "hud godzilla_angry: its words are back"), (40010, "pad", "after")]
    c = mr._compare(mr._events(machine, 0), mr._events(replay, 0))
    assert c["same_lines"] == 4
    p = c["parted"]
    assert p["at_ms"] == 34309 and p["late_ms"] == 3091 and (p["machine_index"], p["replay_index"]) == (1, 2)
    assert p["machine"] == p["replay"] == ["[GODZILLA ANGRY] hud godzilla_angry: its words are back"]
    v = mr.live(machine, 0, replay, 0, 45000)
    assert v["text"] == ("The mode logs match for 1 line, then part 34.3 s into the game. The replay logged "
                         "\"[GODZILLA ANGRY] hud godzilla_angry: its words are back\" 3.1 s later than the machine did.")
    # the swap alone, the hud line on time: no parting at all
    replay = [(1000, "pad", "start"), (35260, "pad", flip),
              (35300, "GODZILLA ANGRY", "hud godzilla_angry: its words are back"), (40010, "pad", "after")]
    machine[1] = (35280, "GODZILLA ANGRY", "hud godzilla_angry: its words are back")
    assert mr._compare(mr._events(machine, 0), mr._events(replay, 0))["parted"] is None
    # a line seconds apart that is not the same is still a parting by its words, as before
    replay[1] = (35260, "pad", "button shot: Left flipper button released (0x0004000000000000, release)")
    p = mr._compare(mr._events(machine, 0), mr._events(replay, 0))["parted"]
    assert p is not None and "late_ms" not in p
