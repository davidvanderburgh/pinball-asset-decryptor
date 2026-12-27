"""PAD-2543: Alice's Adventures in Wonderland writes its games down (plugins/dp/aaiw_trace.h), built alone in a small
program that plays a game, and the replay card on Dutch Pinball's Emulate tab takes them.

The recorder's own tests need gcc on Linux; on Windows they skip (run them in WSL)."""
import os
import shutil
import subprocess
import sys

import pytest

from pinball_decryptor.core import machine_replay as MRP
from pinball_decryptor.webui import emulate_replay as ER
from pinball_decryptor.webui import emulate_replay_makers as M
from tests.webui_harness import web_app

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DP = os.path.join(ROOT, "pinball_decryptor", "plugins", "dp")
EXAMPLE = os.path.join(ROOT, "tools", "dp_emu", "modes", "examples", "AAIW")
needs_gcc = pytest.mark.skipif(not sys.platform.startswith("linux") or not shutil.which("gcc"),
                               reason="needs gcc on Linux")

HARNESS = r"""
#define _GNU_SOURCE
#include <fcntl.h>
#include <pthread.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>
#include "aaiw_trace.h"
static void at_say(const char *f, ...) { va_list a; va_start(a, f); vprintf(f, a); va_end(a); putchar('\n'); }
static uint32_t real(void) { static uint32_t n; return 1000 + (uint32_t)getpid() * 7919u + n++; }
static struct at_now G;
static void draws(const char *what, int in_game)
{
    int i;
    printf("%s", what);
    for (i = 0; i < 4; i++) printf(" %u", at_luck(in_game, 0x100, real()));
    printf(" / %u\n", at_luck(in_game, 0x200, real()));
}
static void tick(void) { at_tick(&G, real); }
static void start(int up, int ball) { G.up = up; G.ball = ball; G.plunge = 1; G.in_play = G.closing = 0; tick(); }
static void play(void) { G.plunge = 0; G.in_play = 1; tick(); }
static void over(uint64_t bonus) { G.in_play = 0; G.closing = 1; tick(); G.score[G.up - 1] += bonus; tick(); }
int main(int c, char **v)
{
    int i;
    (void)c;
    at_init(v[1], "aaiw 1.05", v[2], v[3]);
    for (i = 0; i < 256; i++) at_switch(i, i == 2 || i == 3);      /* two balls in the trough */
    tick();
    draws("attract", 0);
    at_switch(68, 1); at_switch(68, 0);                            /* Start, before the game is one */
    at_line("not in a game");
    G.in_game = 1;
    draws("game", 1);                                              /* a rule draws before the first tick */
    start(1, 1); at_kick("trough"); at_switch(0, 1); at_switch(0, 0); play();
    at_switch(20, 1); at_switch(20, 1); at_switch(20, 0);
    at_line("eat_me: started");
    G.score[0] = 1200; tick();
    over(300);
    start(2, 1); play(); G.score[1] = 50; over(0);
    start(1, 2); play(); G.score[0] = 1600; tick();
    G.in_game = G.in_play = 0; memset(G.score, 0, sizeof G.score); tick();
    draws("after", 0);
    at_kick("saucer");
    usleep(300000);                                                /* the settings go on a thread of their own */
    at_flush();
    return 0;
}
"""


@pytest.fixture(scope="module")
def exe(tmp_path_factory):
    d = tmp_path_factory.mktemp("aaiwtrace")
    (d / "h.c").write_text(HARNESS)
    out = str(d / "h")
    r = subprocess.run(["gcc", "-O1", "-Wall", "-Wno-unused-function", '-DAT_STICK="/no/stick"', "-I", DP, "-o", out,
                        str(d / "h.c"), "-lpthread"], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return out


@pytest.fixture
def play(exe, tmp_path):
    settings, pad = tmp_path / "eeprom", tmp_path / "pad_logs"
    settings.mkdir()
    (settings / "volume").write_bytes(b"as it began")
    (pad / "settings" / "eeprom").mkdir(parents=True)
    (pad / "settings" / "eeprom" / "gone").write_bytes(b"the last game's")

    def run(**env):
        return subprocess.run([exe, str(pad), str(settings), str(tmp_path / "modes.log")], check=True,
                              capture_output=True, text=True, env=dict(os.environ, **env)).stdout
    run.pad, run.trace = pad, pad / "pad_input_trace"
    return run


@needs_gcc
def test_a_game_is_written_as_the_app_reads_it(play):
    play()
    text = play.trace.read_text()
    game, = MRP.games_in(text)
    assert (game.maker, game.title, game.version, game.runtime) == ("dp", "aaiw", "1.05", "rules")
    assert game.complete and list(game.scores[:2]) == [1600, 50]
    lead = text.split("[trace]")[0]
    assert "+68h" in lead and "-68h" in lead                       # the Start press came before the game
    assert " closed 2,3\n" in text and "[rand]" in text
    assert text.count("+20h") == 1                                 # read twice, closed once
    assert "eat_me: started" in text and "not in a game" not in text
    assert "game event trough" in text and "saucer" not in text
    assert text.count("game event ball_start") == 3
    ends = [x.split("ms ")[1] for x in text.splitlines() if "ball_end" in x]
    assert ends == ["ball_end 1 player 1 scores 1500 0 0 0", "ball_end 2 player 2 scores 1500 50 0 0",
                    "ball_end 3 player 1 scores 1600 50 0 0"]      # with the bonus, and the last ball's too
    assert os.listdir(str(play.pad / "settings" / "eeprom")) == ["volume"]
    assert "[score]" not in text


@needs_gcc
def test_a_replay_given_the_seed_draws_the_same_luck(play):
    def rows(out):
        return dict(x.split(" ", 1) for x in out.splitlines() if x.split(" ")[0] in ("attract", "game", "after"))
    first = rows(play())
    seed = play.trace.read_text().split(" seed ")[1].split()[0]
    again = rows(play(PAD_REPLAY_SEED=seed))
    other = rows(play(PAD_REPLAY_SEED="5"))
    assert first["game"] == again["game"] != other["game"]
    assert len(set(first["game"].replace("/", "").split())) == 5
    assert first["attract"] != again["attract"]                    # outside a game it stays the machine's own
    assert " seed %s\n" % seed in play.trace.read_text().split("[rand]")[2]


@needs_gcc
def test_scores_are_written_for_a_video(play):
    play(PAD_TRACE_SCORES="1")
    assert "player 1 1200\n" in play.trace.read_text()


@needs_gcc
def test_a_file_switches_it_off(play):
    (play.pad / "no_input_trace").write_text("")
    out = play()
    assert "input trace: off" in out and not play.trace.exists()


@needs_gcc
def test_a_long_file_is_set_aside_as_a_game_starts(play):
    play.trace.write_text("x" * (2 * 1024 * 1024 + 1))
    play()
    assert (play.pad / "pad_input_trace.1").stat().st_size == 2 * 1024 * 1024 + 1
    assert len(MRP.games_in(play.trace.read_text())) == 1


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="needs named pipes")
@pytest.mark.parametrize("kind, pipe", [("aaiw\n", "input"), (None, "switches")])
def test_the_feeder_writes_to_the_pipe_its_game_reads(tmp_path, monkeypatch, kind, pipe):
    """The Big Lebowski's rig has an "input" too: its keys."""
    monkeypatch.syspath_prepend(os.path.join(ROOT, "tools", "dp_emu"))
    import dpreplay
    ends = {}
    for n in ("input", "switches"):
        os.mkfifo(str(tmp_path / n))
        ends[n] = os.open(str(tmp_path / n), os.O_RDWR | os.O_NONBLOCK)
    if kind:
        (tmp_path / "kind").write_text(kind)
    dpreplay.Rig(str(tmp_path)).ask("rsw 5 1")
    assert os.read(ends[pipe], 99) == b"rsw 5 1\n"
    for fd in ends.values():
        os.close(fd)


# ---------------------------------------------------------------------- the app -- #

TRACE = """\
[sw] 41000 ms +68h
[trace] 42000 ms game 1 start at 1766800000 - aaiw 1.05, switches 0..255, dp rules
[swstate] 42000 ms closed 2,3,4,5
[rand] 42000 ms seed 77
[mode] 42010 ms game event ball_start
[sw] 45000 ms +20h
[sw] 45100 ms -20h
[trace] 60000 ms ball_end 1 player 1 scores 1200 0 0 0
[trace] 61000 ms game 1 over scores 1200 0 0 0
"""


@pytest.fixture
def stick(tmp_path):
    d = tmp_path / "stick" / "pad_logs"
    (d / "settings" / "eeprom").mkdir(parents=True)
    (d / "settings" / "eeprom" / "volume").write_bytes(b"7")
    (d / "info.txt").write_text("title aaiw\nversion 1.05\nruntime rules\nmaker dp\n")
    (d / "pad_input_trace").write_text(TRACE)
    return d


@pytest.mark.parametrize("name", ["info.txt", "pad_input_trace"])
def test_a_sticks_game_makes_a_recording(stick, tmp_path, name):
    logs = MRP.read_logs(str(stick / name))
    assert logs.maker == "dp" and not MRP.why_no_games(logs)
    game, = logs.games
    assert "Alice" in M.play_stats.title_name(game.title)
    files = [tmp_path / n for n in ("TBL-v1.15.zip", "AAIW_1.05_full_image.img")]
    for f in files:
        f.write_bytes(b"x")
    assert MRP.card_candidates(logs, game, [str(f) for f in files]) == [str(files[1])]
    dest, _what = M.modes_stage("dp", game, str(tmp_path / "stage"))
    rec = tmp_path / "rec"
    MRP.build_recording(logs, game, str(rec), "/mnt/x/AAIW_1.05_full_image.img", 1, dest)
    assert (rec / "nvram" / "eeprom" / "volume").read_bytes() == b"7"
    assert (rec / "pad" / "modes" / "replay_seed").read_text() == "77\n"


def test_the_modes_a_replay_boots_with(tmp_path):
    game = type("Game", (), dict(title="aaiw", version="1.05"))
    dest, what = M.modes_stage("dp", game, str(tmp_path / "stage"), str(tmp_path / "none"))
    assert what == M.NO_MODES and os.listdir(os.path.join(dest, "modes")) == []
    dest, what = M.modes_stage("dp", game, str(tmp_path / "stage"), EXAMPLE)
    assert what == M.WITH_MODES and sorted(os.listdir(os.path.join(dest, "modes"))) == sorted(os.listdir(EXAMPLE))
    game.version = "0.99"
    with pytest.raises(MRP.ReplayError, match="no modes for"):
        M.modes_stage("dp", game, str(tmp_path / "stage"))


def test_the_card_takes_a_stick_and_needs_the_disk_image(stick, tmp_path, monkeypatch):
    from tests.test_webui_emulate_mreplay import _wait
    monkeypatch.setattr(ER, "replay_dir", lambda: str(tmp_path / "replays"))
    image = tmp_path / "AAIW_1.05_full_image.img"
    image.write_bytes(b"x")
    ns = "emulate_dp"
    with web_app(tmp_path, mfr="dp") as w:
        monkeypatch.setattr(ER.sys, "platform", "win32")          # the card refuses on a Mac
        svc = w.window.service(ns)

        def st():
            return w.state(ns).get("mreplay") or {}

        def pick():
            w.answers[:] = [str(stick / "info.txt")]
            w.call(ns + ".mreplay_pick")
            _wait(w, lambda: not st().get("busy") and st().get("games"))
        w.run(lambda: svc.dp_emulate_img_var.set(""))
        pick()
        assert st()["kind"] == "either"
        if not st()["cards"]:                      # none in this computer's own library either
            assert w.call(ns + ".mreplay_start") is False
            assert "Pick the disk image of Alice" in st()["why"]
        w.run(lambda: svc.dp_emulate_img_var.set(str(image)))
        pick()
        _wait(w, lambda: str(image) in st().get("cards", []))
