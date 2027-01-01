"""PAD-2755: the score feed on Dutch Pinball's Alice's Adventures in Wonderland: the sender inside her rules library
(plugins/dp/aaiw_feed.h), its settings in the update Write builds, and what the app says where she can't take part."""
import ctypes
import http.server
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import threading
import time
import zipfile

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_pad2516_alice as A  # noqa: E402
from test_pad2516_alice import add_modes, home, program, project, write  # noqa: E402,F401

from pinball_decryptor.core import staged_modes, trophies  # noqa: E402
from pinball_decryptor.plugins import proc_modes  # noqa: E402

MK, LABEL, DP = A.MK, A.LABEL, os.path.join(A.ROOT, "pinball_decryptor", "plugins", "dp")
FEED = proc_modes.score_feed("dp")
LIB, CFG = "update/pinball/pad_rules.so", "update/pinball/pad_feed/scorefeed.cfg"
URL = "http://192.168.1.60:8765/scores"


# ------------------------------------------------------------------------------------------------------- the update
def members(path):
    with zipfile.ZipFile(path) as z:
        return {n: z.read(n) for n in z.namelist()}


def test_the_feed_alone_is_reason_enough_for_the_library(home, program, project, tmp_path):
    FEED.save(LABEL, True, URL)
    FEED.save_live(LABEL, True)
    r = write(project, tmp_path / "a.zip")
    assert r.success, r.summary
    got = members(tmp_path / "a.zip")
    assert got[CFG].decode().splitlines()[1:] == [
        "feed " + URL, "title Alice's Adventures in Wonderland 1.05", "port AAIW 1.05", "live"]
    assert got[LIB][:4] == b"\x7fELF" and b"LD_PRELOAD=/opt/pad_rules.so" in got["update/pinball/run.sh"]
    assert "the score feed" in r.summary and "custom mode" not in r.summary.lower()


def test_an_update_says_off_when_the_feed_is_off(home, program, project, tmp_path):
    """An update never deletes a file, so the settings an earlier one left are written over."""
    add_modes(home)
    assert write(project, tmp_path / "a.zip").success
    assert members(tmp_path / "a.zip")[CFG] == b"off\n"
    FEED.save(LABEL, True, URL)
    FEED.save(LABEL, False)
    assert write(project, tmp_path / "b.zip").success
    assert b"\noff\n" in members(tmp_path / "b.zip")[CFG]


def test_a_feed_switched_off_is_no_reason(home, program, project, tmp_path):
    FEED.save(LABEL, True, URL)
    FEED.save(LABEL, False)
    r = write(project, tmp_path / "a.zip")
    assert r.success and set(members(tmp_path / "a.zip")) == {"update/pinball/run.sh"}


def test_room_lights_alone_are_a_reason_too(home, program, project, tmp_path):
    FEED._F.lights_save(LABEL, {"on": True, "lights": [{"kind": "wled", "address": "192.168.1.61"}]})
    r = write(project, tmp_path / "a.zip")
    cfg = members(tmp_path / "a.zip")[CFG].decode()
    assert "room lights" in r.summary and "light 1 wled http://192.168.1.61" in cfg
    assert cfg.count("jackpot sound ") == 6                  # every jackpot sound of hers


def test_options_that_need_a_mode_are_still_named(home, tmp_path):
    FEED.save(LABEL, True, URL)
    folder = proc_modes.maker("dp").title_dir(LABEL, seed=False)
    for fn in os.listdir(folder):
        if fn.endswith((".mode", "title.cfg")):
            os.remove(os.path.join(folder, fn))
    assert not staged_modes.beside_feed(folder)
    with open(os.path.join(folder, "title.cfg"), "w", encoding="utf-8") as f:
        f.write("game = Alice\nhandicap = on\n")
    assert staged_modes.beside_feed(folder)


# ------------------------------------------------------------------------------------------------------- the gates
def test_only_alice_says_what_is_hers():
    assert FEED.title_refusal(LABEL) == "" and FEED._F.knows_weeks(LABEL)
    assert "network with a cable" in FEED.note(LABEL) and "It goes" in FEED.note(LABEL)
    assert "can't vote" in FEED.no_votes(LABEL)
    lebowski = next(t for t in ("TBL-1.15", "tbl-1.15", "TBL") if not proc_modes.rules_title("dp", t))
    assert FEED.note(lebowski) == FEED.NOTE and FEED.no_votes(lebowski) == ""
    assert not hasattr(proc_modes.score_feed("ap"), "no_votes")


# ------------------------------------------------------------------------------------------- the sender, in a made-up game
HARNESS = r"""
#define _GNU_SOURCE
#include <pthread.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>
#define PR_MAX_MODES 32
enum { AW_ST_PLUNGE = 3, AW_ST_INGAME = 4, AW_ST_BONUS = 5, AW_ST_TILT = 10, AAIW_TROUGH = 0 };
struct shared { uint8_t *p; void *count; };
struct vec { struct shared *at, *end, *cap; };
static struct { struct vec list; int32_t up, count, max, a; int32_t ball; } game, *aw_game = &game;
struct pr_mode { char name[32]; int8_t needs; };
static struct pr_mode PRD[2] = {{"WON", -1}, {"LOST", -1}};
static struct { int count; } data = {2};
static struct { struct { int count; } *d; int active, up; uint32_t started; } PR = {(void *)&data, -1, 0, 0};
static struct { int8_t start[7]; } aw_page = {{0, 0, 0, 0, 2, 0, 0}};
static long long aw_scores[5];
static int aw_most, aw_shared;
static uint32_t aw_now = 1000;
static uint8_t trough[64];
#define AW_AT(a) (trough + (a))
static int aw_up(void) { return game.up; }
static int prh_balls(void) { return 2; }
#include "aaiw_feed.h"

static uint64_t score[4];
static struct shared list[5];
static void tick(int st, int ms)
{
    for (; ms > 0; ms -= 10) {
        aw_now += 10;
        for (int n = 1; n <= aw_most; n++) aw_scores[n] = (long long)score[n - 1];
        af_tick(st, st == AW_ST_INGAME, st == AW_ST_PLUNGE);
    }
}
static void ball(int up, int n) { game.up = up; game.ball = n; tick(AW_ST_PLUNGE, 400); tick(AW_ST_INGAME, 100); }
static void mode(int m, int won, unsigned points)
{
    PR.active = m; PR.started = aw_now; tick(AW_ST_INGAME, 300);
    af_ended(m, game.up, won, points); PR.active = -1; tick(AW_ST_INGAME, 50);
}
static void over(void) { af_over(); usleep(400000); }

int main(int argc, char **argv)
{
    const char *what = argc > 1 ? argv[1] : "";
    for (int n = 1; n < 5; n++) list[n].p = (uint8_t *)&score[n - 1];
    game.list.at = list; game.list.end = list + 5;
    af_load(); af_arm();
    if (!strcmp(what, "off")) { aw_most = 1; ball(0, 1); mode(0, 1, 5); over(); printf("%d", AF.on); return 0; }
    if (!strcmp(what, "jackpot")) {
        int a, b;
        af_loaded(&a, "/opt/assets/alice/audio/fx/fx_JackPot.wav"); af_loaded(&b, "/opt/assets/fx_bumper.wav");
        printf("%d", af_njackpots); af_loaded(&a, "/opt/assets/fx_bumper.wav"); printf("%d", af_njackpots);
        return 0;
    }
    aw_most = 2;
    ball(0, 1); score[0] = 5000; mode(0, 1, 5000);
    tick(AW_ST_BONUS, 300);
    game.up = 1; game.ball = 1; tick(AW_ST_BONUS, 50);             /* the next player's turn is not one until the ball waits */
    ball(1, 1); score[1] = 700; mode(1, 0, 700);
    tick(AW_ST_TILT, 100);
    if (!strcmp(what, "left")) { over(); goto out; }
    if (!strcmp(what, "again")) {
        ball(0, 2); score[0] = score[1] = 0; aw_most = 1; ball(0, 1); score[0] = 9; tick(AW_ST_INGAME, 20);
        ball(0, 2); score[0] = 10; tick(AW_ST_BONUS, 20); over(); goto out;
    }
    ball(0, 2); tick(AW_ST_BONUS, 20); ball(1, 2); tick(AW_ST_BONUS, 20);
    score[1] += 50000;                                             /* a bonus after the last tick */
    over();
out:
    usleep(600000);
    return 0;
}
"""
needs_gcc = pytest.mark.skipif(sys.platform != "linux" or not shutil.which("gcc"), reason="needs gcc on Linux")


@pytest.fixture(scope="module")
def exe(tmp_path_factory):
    d = tmp_path_factory.mktemp("alicefeed")
    (d / "h.c").write_text(HARNESS)
    r = subprocess.run(["gcc", "-O1", "-w", '-DAF_LOG="%s"' % (d / "feed.log"), "-I", DP, "-o", str(d / "h"),
                        str(d / "h.c"), "-lpthread"], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr[-3000:]
    return d


@pytest.fixture
def play(exe, tmp_path):
    posts = []

    class H(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            posts.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
            self.send_response(200)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def log_message(self, *a):
            pass
    s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=s.serve_forever, daemon=True).start()

    def run(what="", cfg=None):
        (tmp_path / "scorefeed.cfg").write_text(
            "feed http://127.0.0.1:%d/scores\ntitle Alice 1.05\nport AAIW 1.05\nlive\n" % s.server_port if cfg is None else cfg)
        r = subprocess.run([str(exe / "h"), what], env=dict(os.environ, PAD_FEED_DIR=str(tmp_path)), timeout=60,
                           capture_output=True, text=True)
        assert r.returncode == 0, r.stderr
        return posts, r.stdout
    yield run
    s.shutdown()


@needs_gcc
def test_a_game_is_told_as_it_was_played(play, tmp_path):
    posts, _ = play()
    told = [(p["event"], p["player"], p["ball"]) for p in posts if p.get("event", "").startswith("ball_")]
    assert told == [(e, p, b) for b in (1, 2) for p in (1, 2) for e in ("ball_start", "ball_end")]
    runs = [(p["event"], p["mode"], p["player"], p.get("won"), p.get("points")) for p in posts
            if p.get("event", "").startswith("mode_")]
    assert runs == [("mode_start", "WON", 1, None, None), ("mode_result", "WON", 1, True, 5000), ("mode_end", "WON", 1, None, None),
                    ("mode_start", "LOST", 2, None, None), ("mode_result", "LOST", 2, False, 700), ("mode_end", "LOST", 2, None, None)]
    final, = [p for p in posts if "event" not in p]
    assert final["scores"] == [5000, 50700] and final["players"] == 2 and final["game_type"] == "standard"

    t = trophies.Trophies(str(tmp_path / "t.json"), str(tmp_path / "t"), list, time.time)
    for name, rule in (("won", {"kind": "mode", "mode": "WON"}), ("lost", {"kind": "mode", "mode": "LOST"}),
                       ("run", {"kind": "board", "mode": "LOST", "points": 700})):
        assert t.put("", name, rule)[0]
    names = {v["id"]: v["name"] for v in t.view()}
    got = [(names[a["trophy"]], a["name"]) for p in posts for a in t.heard("10.0.0.9", p, ["Ann", "Bob"])]
    assert sorted(set(got)) == [("run", "Bob"), ("won", "Ann")]


@needs_gcc
def test_a_game_left_early_is_not_reported(play):
    posts, _ = play("left")
    assert [p["event"] for p in posts].count("game_start") == 1                     # every post is an event


@needs_gcc
def test_a_game_started_over_is_a_new_game(play):
    posts, _ = play("again")
    assert [p.get("event") for p in posts].count("game_start") == 2
    final, = [p for p in posts if "event" not in p]
    assert final["players"] == 1 and final["scores"] == [10]


@needs_gcc
@pytest.mark.parametrize("cfg", ["off\n", ""])
def test_off_runs_nothing(play, cfg):
    assert play("off", cfg) == ([], "0")


@needs_gcc
def test_a_jackpots_sound_is_known_until_its_place_is_another_sounds(play):
    cfg = "off\njackpot sound fx_jackpot\nlight 1 wled http://127.0.0.1:9/json/state\nlook 1 jackpot 700 {}\n"
    assert play("jackpot", cfg)[1] == "10"


def test_the_settings_are_packed_as_the_library_reads_them():
    """One byte too few for the rows put every value in its neighbour's place: no run of a mode counted on a board."""
    from pinball_decryptor.core import padrules
    with open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools", "padvm", "padrules.h"), encoding="utf-8") as f:
        text = re.sub(r"/\*.*?\*/", "", f.read(), flags=re.S)
    keys = int(re.search(r"#define PR_PAGE_KEYS (\d+)", text).group(1))
    kinds = {"uint8_t": ctypes.c_uint8, "int8_t": ctypes.c_int8, "uint16_t": ctypes.c_uint16, "int16_t": ctypes.c_int16,
             "uint32_t": ctypes.c_uint32}
    fields = []
    for kind, names in re.findall(r"(\w+) ([^;]+);", re.search(r"struct pr_page \{(.*?)\};", text, re.S).group(1)):
        for name in names.split(","):
            name, size = re.match(r"\s*(\w+)(?:\[(\w+)\])?", name).groups()
            fields.append((name, kinds[kind] * (keys if size == "PR_PAGE_KEYS" else int(size)) if size else kinds[kind]))
    page = type("Page", (ctypes.LittleEndianStructure,), {"_fields_": fields})
    raw = struct.pack(padrules.PAGE_LAYOUT, 0x102, 1, 0, 0, -2, 2, 1, 0, 0, 0, 30, 31, 5, *range(70, 77))
    assert len(raw) == ctypes.sizeof(page)
    got = page.from_buffer_copy(raw)
    assert (got.rows, list(got.start), got.left, got.right, got.takes) == (0x102, [1, 0, 0, -2, 2, 1, 0, 0, 0], 30, 31, 5)
    assert list(got.share) == list(range(70, 77))


def test_the_network_panels_get_the_feeds_state():
    """The Online co-op and Mode boards panels leave out the "Send to machine" mark for a game whose feed goes with its modes."""
    with open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "pinball_decryptor", "webui", "static",
                           "js", "tabs", "network.js"), encoding="utf-8") as f:
        js = f.read()
    assert js.count('${s.feed_modes ? null : html`<${Ways} n=${n} panel="score_feed" />`}') == 2
    for name in ("OnlineCoop", "ModeBoards"):
        assert "function %s({ n, s })" % name in js
        assert js.count("<${%s} " % name) == js.count("<${%s} s=${s} " % name) > 0
