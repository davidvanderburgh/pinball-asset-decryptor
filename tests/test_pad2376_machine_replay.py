"""PAD-2376: a game PAD's modes recorded on an American Pinball, Barrels of Fun, Dutch Pinball or Pinball Brothers
machine, read from its Grab logs zip and written as the recording tools/replay/replayrun.sh plays."""
import io
import json
import tarfile
import zipfile

import pytest

from pinball_decryptor.core import machine_replay as MRP

TRACE = """[sw] 41000 ms +3h
[trace] 42000 ms game 1 start at 1798300000 - {title} {version}, switches 0..255, {maker} {runtime}
[swstate] 42000 ms closed 1,2,3
[rand] 42000 ms seed 77
[mode] 42010 ms game event ball_start
[sw] 45000 ms +9h
[sw] 45100 ms -9h
[trace] 60000 ms ball_end 1 player 1 scores 1200 0 0 0
[trace] 61000 ms game 1 over scores 1200 0 0 0
"""
#: maker, port title, version, runtime, where the trace is in the zip, settings folder, an update of it, not of it
CASES = [
    ("ap", "hot_wheels", "21.10.24", "proc", "game/logs/", "local_config", "hotwheels-gamecode_21.10.24.pkg",
     "houdini-gamecode_21.10.25.pkg"),
    ("ap", "galactic_tank_force", "26.07.27B", "proc", "game/logs/", "local_config", "tank-gamecode_26.07.27B.pkg",
     "tank-gamecode_25.08.28.pkg"),
    ("bof", "dune", "2026.11.10", "godot", "home/pinball/.local/share/godot/app_userdata/Dune/pad/", "app_userdata",
     "dune.fun", "winchester.fun"),
    ("dp", "big_lebowski", "1.15", "proc", "home/dp/game/logs/", "database", "TBL-v1.15.zip", "TBL-v1.10.zip"),
    ("pb", "predator", "1.0.1", "fast", "pad/vm/", "nvram", "pbpp_predator_game_1_0_1.upd",
     "pbpp_predator_game_1_0.upd"),
    ("pb", "queen", "2.1G", "io", "pad/vm/", "nvram", "pbq0210G.upd", "pbq0200G.upd"),
]


def tar_of(files):
    b = io.BytesIO()
    with tarfile.open(fileobj=b, mode="w") as t:
        for name, data in files.items():
            m = tarfile.TarInfo(name)
            m.size = len(data)
            t.addfile(m, io.BytesIO(data))
    return b.getvalue()


def logs_zip(path, case, began=True, trace=True):
    maker, title, version, runtime, at, folder, _yes, _no = case
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("report.txt", "== when\n")
        z.writestr(folder + ".tar", tar_of({folder + "/a/settings.yaml": b"now"}))
        if trace:
            z.writestr(at + "pad_input_trace", TRACE.format(maker=maker, title=title, version=version,
                                                            runtime=runtime))
            if began:
                z.writestr(at + "pad_game_settings/" + folder + "/a/settings.yaml", "began")
    return str(path)


@pytest.mark.parametrize("case", CASES, ids=[c[0] + "-" + c[1] for c in CASES])
def test_a_zip_makes_a_recording(tmp_path, case):
    maker, title, version, runtime, _at, folder, yes, no = case
    logs = MRP.read_logs(logs_zip(tmp_path / "logs.zip", case))
    assert logs.maker == maker and not MRP.why_no_games(logs)
    game, = logs.games
    assert (game.title, game.version, game.maker, game.runtime) == (title, version, maker, runtime)
    assert game.complete and game.scores[0] == 1200
    for n in (yes, no):
        (tmp_path / n).write_bytes(b"x")
    assert MRP.card_candidates(logs, game, [str(tmp_path / no), str(tmp_path / yes)]) == [str(tmp_path / yes)]
    pad = tmp_path / "pad"
    (pad / "modes").mkdir(parents=True)
    rec = tmp_path / "rec"
    MRP.build_recording(logs, game, str(rec), "/mnt/x/" + yes, 1, str(pad))
    info = json.loads((rec / "run.json").read_text(encoding="utf-8"))
    assert (info["maker"], info["game"], info["update"]) == (maker, title, "/mnt/x/" + yes)
    assert (rec / "nvram" / folder / "a" / "settings.yaml").read_bytes() == b"began"
    assert (rec / "pad" / "modes" / "replay_seed").read_text() == "77\n"
    assert "ball_start" in (rec / "machine_mode.log").read_text()


@pytest.mark.parametrize("case", CASES, ids=[c[0] + "-" + c[1] for c in CASES])
def test_settings_as_the_logs_were_taken_when_none_were_kept(tmp_path, case):
    logs = MRP.read_logs(logs_zip(tmp_path / "logs.zip", case, began=False))
    assert logs.settings == {case[5] + "/a/settings.yaml": b"now"}


@pytest.mark.parametrize("case", CASES, ids=[c[0] + "-" + c[1] for c in CASES])
def test_a_machine_that_recorded_nothing_says_what_to_do(tmp_path, case):
    logs = MRP.read_logs(logs_zip(tmp_path / "logs.zip", case, trace=False))
    assert logs.maker == case[0] and not logs.games
    assert "Put the modes on the machine again" in MRP.why_no_games(logs)


def test_an_old_spooky_line_is_still_spooky():
    game, = MRP.games_in(TRACE.format(maker="spooky", title="looney", version="2025.10.08", runtime="godot"))
    assert (game.maker, game.runtime) == ("spooky", "godot")


def test_one_update_named_two_ways_is_offered_once(tmp_path):
    case = next(c for c in CASES if c[1] == "predator")
    logs = MRP.read_logs(logs_zip(tmp_path / "logs.zip", case))
    f = tmp_path / case[6]
    f.write_bytes(b"x")
    also = [str(tmp_path) + "/./" + case[6], str(f)]
    assert MRP.card_candidates(logs, logs.games[0], also) == also[:1]


def test_a_replay_that_logged_nothing_is_not_called_a_mismatch():
    div = dict(machine_lines=22, replay_lines=0, same_lines=0, scores=[],
               parted=dict(machine_index=0, at_ms=100, machine="x", replay=None))
    said = MRP.summary(div)
    assert "no lines from the game, so only the scores are compared" in said and "match for 0" not in said
