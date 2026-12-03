"""PAD-1829: a Jersey Jack game played on a PAD mode stick from before v1.700.0, with no modes.

That runtime logged "no modes to run" and nothing about the game (PAD-1816 made it watch the game instead), so a
replay of it can compare only the scores. The replay card now says so when the game is picked, and the report says
why the machine's side is empty and what brings the lines back: writing the mode stick again."""
import json

from pinball_decryptor.core import machine_replay as R
from pinball_decryptor.webui import emulate_jjp_replay as EJR
from tests.test_jjp_replay import TRACE, jjp_zip
from tests.test_webui_emulate_jjp_mreplay import NS, _mr, _wait, lib  # noqa: F401  (lib: the fixture)
from tests.webui_harness import web_app

#: what the pre-v1.700.0 runtime logs at boot with no modes (tools/jjp_emu/jjpmodes.c before PAD-1816)
OLD = "\n".join([
    "[jjpmodes 12.000] loaded into pid 812",
    "[jjpmodes 12.010] PAD JJP mode SDK 3, modes from /tmp/padmodes/modes",
    "[jjpmodes 12.900] al_flip_display interposed (first frame)",
    "[jjpmodes 12.910] no modes to run",
    "[jjpmodes 15.000] input trace: every switch edge of every game to /jjpe/temp/pad_input_trace.log",
    "[jjpmodes 30.000] input trace: game 1 recorded from its start (297 switches) to /jjpe/temp/pad_input_trace.log",
]) + "\n"
#: the same boot on v1.700.0 and later: it goes on watching the game
NEW = OLD.replace("no modes to run\n", "no modes to run; logging the game's events only (ball-in-play state 5, now 2)\n"
                  ) + "[jjpmodes 31.250] ball in play\n[jjpmodes 40.100] game state 5 -> 6\n"


def _game():
    return R.games_in(TRACE)[0]


def test_an_old_stick_with_no_modes_is_told_apart():
    g = _game()
    assert R.old_jjp_runtime(R.jjp_mode_log(OLD), g) is True
    assert R.old_jjp_runtime(R.jjp_mode_log(NEW), g) is False
    from tests.test_jjp_replay import MODE_LOG        # a stick with modes logs the game either way
    assert R.old_jjp_runtime(R.jjp_mode_log(MODE_LOG), g) is False
    assert R.old_jjp_runtime("", g) is False


def test_the_boot_the_game_was_played_in_decides():
    g = _game()                              # starts 30 s into its boot
    # an old boot, then the stick written again and the machine rebooted (the clock starts over): the newer boot's
    assert R.old_jjp_runtime(R.jjp_mode_log(OLD.replace("[jjpmodes 30.000]", "[jjpmodes 25.000]") + NEW), g) is False
    # an old boot whose last line is long before the game is still the game's when no boot covers it
    assert R.old_jjp_runtime(R.jjp_mode_log("".join(OLD.splitlines(True)[:5])), g) is True


def test_the_recording_and_its_report_say_the_stick_is_old(tmp_path):
    logs = R.read_logs(jjp_zip(tmp_path / "logs.zip", mode_log=OLD))
    rec = tmp_path / "rec"
    R.build_jjp_recording(logs, logs.games[0], str(rec), "/mnt/d/Pinball/images/JJP/Wonka-v03.03.iso")
    info = json.loads((rec / "run.json").read_text())
    assert info["machine"]["old_runtime"] is True
    out = tmp_path / "out"                   # the replay ran v1.700.0's runtime: it logged the game's events
    out.mkdir()
    (out / "pad_input_trace.log").write_text(TRACE)
    (out / "jjpmodes.log").write_text(NEW)
    rep = EJR.jjp_report(str(rec), str(out))
    assert rep["machine_lines"] == 0 and rep["replay_lines"] > 0
    assert rep["text"].startswith("The machine's PAD mode stick is from before v1.700.0. With no modes, that "
                                  "version logs nothing about the game, so only the scores are compared. Write the "
                                  "mode stick again and the machine logs the game's events too.")
    assert "The machine's mode log has no lines from the game" not in rep["text"]


def test_a_new_sticks_recording_is_not_called_old(tmp_path):
    logs = R.read_logs(jjp_zip(tmp_path / "logs.zip", mode_log=NEW))
    rec = tmp_path / "rec"
    R.build_jjp_recording(logs, logs.games[0], str(rec), "/x.iso")
    assert json.loads((rec / "run.json").read_text())["machine"]["old_runtime"] is False
    out = tmp_path / "out"
    out.mkdir()
    (out / "pad_input_trace.log").write_text(TRACE)
    (out / "jjpmodes.log").write_text(NEW)
    assert "before v1.700.0" not in EJR.jjp_report(str(rec), str(out))["text"]


def test_a_recording_from_before_this_still_reports(tmp_path):
    """run.json written by an earlier PAD has no old_runtime: the report goes on as it did."""
    div = R.divergence([], _game(), [], _game())
    assert R.summary(div).startswith("Neither mode log has lines from the game")


def test_picking_an_old_sticks_game_says_so_before_the_run(tmp_path, lib):  # noqa: F811
    path = jjp_zip(tmp_path / "logs.zip", mode_log=OLD)
    with web_app(tmp_path, mfr="jjp") as w:
        w.answers[:] = [path]
        w.call(NS + ".mreplay_pick")
        _wait(w, lambda: len(_mr(w)["games"]) == 1 and _mr(w)["sel"] == 0)
        r = _mr(w)
        assert r["why"] == R.OLD_RUNTIME_NOTE and r["iso"]           # a note, not a stop: the replay can start
    path = jjp_zip(tmp_path / "new.zip", mode_log=NEW)
    with web_app(tmp_path / "b", mfr="jjp") as w:
        w.answers[:] = [path]
        w.call(NS + ".mreplay_pick")
        _wait(w, lambda: len(_mr(w)["games"]) == 1 and _mr(w)["sel"] == 0)
        assert _mr(w)["why"] == ""


def test_the_note_is_plain_and_short():
    assert len(R.OLD_RUNTIME_NOTE) < 260 and ";" not in R.OLD_RUNTIME_NOTE
