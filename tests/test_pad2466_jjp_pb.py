"""PAD-2466: photos beside high scores on Jersey Jack's and Pinball Brothers' games.

What both runtimes share (tools/jjp_emu/pad_photos.h) runs with its waits cut short against a stand-in for the app; how
each finds whose high score is new (jjp_photos.c, padvm/pb_photos.h) runs on made-up lists."""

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

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SHARED = os.path.join(ROOT, "tools", "jjp_emu", "pad_photos.h")
JJP = os.path.join(ROOT, "tools", "jjp_emu", "jjp_photos.c")
PB = os.path.join(ROOT, "tools", "padvm", "pb_photos.h")
SPIKE = os.path.join(ROOT, "tools", "spike2_emu", "modes", "sdk", "pad_mode_runtime.c")

needs_gcc = pytest.mark.skipif(not sys.platform.startswith("linux") or not shutil.which("gcc"),
                               reason="the harness builds with gcc on Linux")


def _text(path):
    with open(path, encoding="utf-8") as f:
        return f.read().replace("\r\n", "\n")


def _func(text, name):
    m = re.search(r"^static [^\n;=]*\b%s\([^;{]*\)\n\{.*?^\}" % name, text, re.S | re.M)
    assert m, name
    return m.group(0)


def test_the_list_reader_is_the_spike_runtimes_own():
    for name in ("ph_escape", "ph_read"):
        assert _func(_text(SHARED), name) == _func(_text(SPIKE), name), name


def test_every_build_knows_the_new_files():
    from pinball_decryptor.plugins.jjp import custom_modes
    names = {os.path.basename(p) for p in custom_modes.runtime_sources()}
    assert {"pad_photos.h", "jjp_photos.c"} <= names
    build = _text(os.path.join(ROOT, "tools", "padvm", "build.py"))
    assert "pad_photos.h" in build and "pb_photos.h" in build


def test_chicago_gaming_builds_without_photos():
    """Its runtime shares the feed; the photos are not in the feed's file, and the shared file says why not."""
    assert "pad_photos.h" not in _text(os.path.join(ROOT, "tools", "jjp_emu", "jjp_feed.c"))
    assert "pad_photos.h" not in _text(os.path.join(ROOT, "tools", "cgc_emu", "build_feed.py"))
    assert re.search(r"parity: Chicago Gaming", _text(SHARED))


MAIN = r"""
#define main feed_main
#include "%(root)s/tests/jjp_feed_harness.c"
#undef main
#include "pad_photos.h"
static volatile int t_attract, t_busy, t_ok = 1;
static volatile unsigned t_presses;
static void *ticks(void *x)
{
    int up = 0;
    for (;;) {
        unsigned char *b; unsigned n, s; int png;
        float a = ph_tick(t_attract, t_busy, t_presses);
        if ((s = ph_take(&b, &n, &png))) { printf("GOT %%u %%s\n", n, png ? "png" : "jpg"); free(b); ph_loaded(s, t_ok); }
        if ((a >= 0) != up) { up = a >= 0; printf("%%s %%s\n", up ? "UP" : "DOWN", up ? ph.id : ""); }
        fflush(stdout);
        usleep(5000);
    }
    return x;
}
int main(int argc, char **argv)
{
    if (argc == 3 && !strcmp(argv[1], "escape")) { char o[64]; unsigned n = ph_escape(o, sizeof o, argv[2]); printf("%%u %%s\n", n, o); return 0; }
    if (argc == 3 && !strcmp(argv[1], "read")) {
        static char b[8192]; char rev[24] = "", ids[4][13];
        FILE *f = fopen(argv[2], "rb"); unsigned n = (unsigned)fread(b, 1, sizeof b, f); fclose(f);
        int k = ph_read(b, n, rev, sizeof rev, ids, 4);
        printf("%%d %%s", k, k < 0 ? "" : rev);
        for (int i = 0; i < k; i++) printf(" %%s", ids[i]);
        printf("\n");
        return 0;
    }
    char ln[128], w[32]; long long a; char name[32]; int p;
    pthread_t t;
    feed_install(argv[1]);
    ph_size(1366, 768);
    printf("ARM %%d\n", ph_arm(atoi(argv[2]))); fflush(stdout);
    pthread_create(&t, NULL, ticks, NULL);
    while (fgets(ln, sizeof ln, stdin)) {
        a = 0;
        if (sscanf(ln, "%%31s %%lld", w, &a) < 1) continue;
        if (!strcmp(w, "attract")) t_attract = (int)a;
        else if (!strcmp(w, "busy")) t_busy = (int)a;
        else if (!strcmp(w, "ok")) t_ok = (int)a;
        else if (!strcmp(w, "press")) t_presses++;
        else if (!strcmp(w, "high") && sscanf(ln, "high %%d %%lld %%31[^\n]", &p, &a, name) == 3) ph_high(p, name, a, 7);
    }
    return 0;
}
"""

SHORT = {"PH_LIST_MS": 300, "PH_SHOW_MS": 600, "PH_EVERY_MS": 1500, "PH_QUIET_MS": 700, "PH_FADE_MS": 60}


@pytest.fixture(scope="module")
def prog(tmp_path_factory):
    d = tmp_path_factory.mktemp("h")
    head = _text(SHARED)
    for name, ms in SHORT.items():
        head, n = re.subn(r"(#define %s\s+)\d+L" % name, r"\g<1>%dL" % ms, head)
        assert n == 1, name
    (d / "pad_photos.h").write_text(head)
    (d / "t.c").write_text(MAIN % {"root": ROOT})
    subprocess.run(["gcc", "-O1", "-Wall", "-Wextra", "-Wno-unused-function", "-I", str(d), "-o", str(d / "t"), str(d / "t.c"),
                    "-lpthread"], check=True)
    return str(d / "t")


class App:
    """The app's side: a list to answer with (None: 404, no such page), a picture for each photo, what was asked."""

    def __init__(self):
        self.photos, self.asked, self.posts = [], [], []
        app = self

        class H(http.server.BaseHTTPRequestHandler):
            def _say(self, code, body=b""):
                self.send_response(code)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                app.asked.append(self.path)
                if app.photos is None:
                    return self._say(404)
                if self.path.startswith("/champions?"):
                    n = len(app.photos)
                    return self._say(200, ("PADPHOTOS1 r%d %d\n%s" % (len(app.asked), n, "".join(p + "\n" for p in app.photos))).encode())
                one = self.path.split("/")[2]
                self._say(200, b"\xff\xd8" + one.encode() * 50) if one in app.photos else self._say(404)

            def do_POST(self):
                app.posts.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
                self._say(200, b"ok")

            def log_message(self, *a):
                pass

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()


class Run:
    def __init__(self, prog, d, port, table=1, path="/scores", title="Guns N' Roses & Zoë"):
        (d / "scorefeed.cfg").write_text("feed http://127.0.0.1:%d%s\ntitle %s\n" % (port, path, title), encoding="utf-8")
        self.out, self.log = [], []
        self.p = subprocess.Popen([prog, str(d), str(table)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE, encoding="utf-8")
        for pipe, to in ((self.p.stdout, self.out), (self.p.stderr, self.log)):
            threading.Thread(target=lambda a=pipe, b=to: b.extend(iter(lambda: (a.readline() or None), None)), daemon=True).start()

    def do(self, line):
        self.p.stdin.write(line + "\n")
        self.p.stdin.flush()

    def wait(self, test, secs=10):
        end = time.time() + secs
        while time.time() < end:
            if test():
                return
            time.sleep(0.01)
        raise AssertionError((self.out, self.log))

    def said(self, text):
        return [x for x in self.log if text in x]

    def ups(self):
        return [x.split()[1] for x in self.out if x.startswith("UP")]


@pytest.fixture
def app():
    a = App()
    yield a
    a.server.shutdown()


@pytest.fixture
def run(prog, tmp_path):
    made = []

    def go(*a, **k):
        made.append(Run(prog, tmp_path, *a, **k))
        return made[-1]
    yield go
    for r in made:
        r.p.kill()


A, B = "a" * 12, "b" * 12


@needs_gcc
def test_a_title_is_escaped_as_the_app_reads_it(prog):
    from urllib.parse import unquote
    for title in ("Queen 2.1G", "Guns N' Roses", "a&b=c?d#e%f+g", "Zoë"):
        out = subprocess.run([prog, "escape", title], capture_output=True, encoding="utf-8").stdout.split()
        assert unquote(out[1]) == title and int(out[0]) == len(out[1]) and re.fullmatch(r"[A-Za-z0-9._~%-]+", out[1])


@needs_gcc
@pytest.mark.parametrize("answer, want", [
    ("PADPHOTOS1 r5 0\n", "0 r5"),
    ("PADPHOTOS1 r5 2\n%s\n%s\n" % (A, B), "2 r5 %s %s" % (A, B)),
    ("PADPHOTOS1 r5 2\n%s\n" % A, None),                       # cut short: whatever it says, not two photos
    ("<html>no such page</html>", "-1"),
    ("PADNAMES1 r5 0\n", "-1"),
    ("", "-1"),
])
def test_the_list_is_read(prog, tmp_path, answer, want):
    (tmp_path / "a").write_text(answer)
    out = subprocess.run([prog, "read", str(tmp_path / "a")], capture_output=True, encoding="utf-8").stdout.strip()
    assert out == want if want else not out.startswith("2")


@needs_gcc
def test_a_photo_is_shown_and_a_press_takes_it_off(app, run):
    app.photos = [A]
    r = run(app.port)
    r.do("attract 1")
    r.wait(lambda: r.ups() == [A])
    assert app.asked[0] == "/champions?game=Guns%20N%27%20Roses%20%26%20Zo%C3%AB&scores=table"
    assert "/champions/%s/1366x768.jpg" % A in app.asked
    t = time.time()
    r.do("press")
    r.wait(lambda: any(x.startswith("DOWN") for x in r.out), 0.3)
    r.wait(lambda: len(r.ups()) == 2)
    assert time.time() - t >= 0.7                               # none for a while after a press


@needs_gcc
def test_a_new_photo_comes_at_once_and_a_removed_one_goes(app, run):
    app.photos = [A]
    r = run(app.port)
    r.do("attract 1")
    r.wait(lambda: r.ups() == [A] and r.out[-1].startswith("DOWN"))
    app.photos = [B, A]
    r.wait(lambda: r.ups()[1:] == [B], 1.4)                     # before the next one's turn
    app.photos = []
    r.wait(lambda: r.said("none now") or r.said("was removed"), 2)
    n = len(r.ups())
    time.sleep(2)
    assert len(r.ups()) == n and r.out[-1].startswith("DOWN")


@needs_gcc
def test_nothing_in_a_game_and_nothing_over_our_own_screen(app, run):
    app.photos = [A]
    r = run(app.port)
    time.sleep(1)
    assert not r.ups() and not app.asked                        # a game: the app is not even asked
    r.do("busy 1")
    r.do("attract 1")
    r.wait(lambda: any(x.startswith("GOT") for x in r.out))
    time.sleep(0.5)
    assert not r.ups()
    r.do("busy 0")
    r.wait(lambda: r.ups() == [A], 1)
    r.do("attract 0")
    r.wait(lambda: r.out[-1].startswith("DOWN"), 0.3)


@needs_gcc
def test_a_jpg_the_game_cannot_load_is_asked_for_as_png(app, run):
    app.photos = [A]
    r = run(app.port)
    r.do("ok 0")
    r.do("attract 1")
    r.wait(lambda: r.said("could not be loaded"))
    assert [x.split()[2] for x in r.out if x.startswith("GOT")][:2] == ["jpg", "png"] and not r.ups()


@needs_gcc
def test_a_new_high_score_is_told_to_the_app(app, run):
    r = run(app.port)
    r.do("high 2 123456789 ZO ")
    time.sleep(0.6)
    assert not app.posts                                        # nothing before the app has said it knows photos
    r.do("attract 1")
    r.wait(lambda: app.posts)
    assert app.posts == [{"source": "PAD score feed", "v": 1, "event": "high_score", "game": "Guns N' Roses & Zoë",
                          "game_number": 7, "player": 2, "initials": "ZO", "score": 123456789}]


@needs_gcc
def test_a_game_that_cannot_be_read_asks_and_tells_nothing(app, run):
    r = run(app.port, table=0)
    r.do("attract 1")
    r.do("high 1 5000 ABC")
    r.wait(lambda: len(app.asked) > 2)
    assert "scores=ask" in app.asked[0] and not app.posts


@needs_gcc
@pytest.mark.parametrize("old_app", [True, False])
def test_no_app_is_nothing_shown_nothing_sent_and_one_line(app, run, old_app):
    app.photos = None
    port = app.port
    if not old_app:
        app.server.shutdown()
        app.server.server_close()
    r = run(port)
    r.do("attract 1")
    r.do("high 1 5000 ABC")
    r.wait(lambda: r.said("photos: none now"))
    time.sleep(2)
    assert len(r.said("photos: ")) == 2 and not r.ups() and not app.posts      # armed, and none now
    assert not old_app or len(app.asked) > 3


@needs_gcc
def test_somebodys_own_server_is_never_asked(app, run):
    r = run(app.port, path="/my/hook")
    r.wait(lambda: r.out)
    r.do("attract 1")
    time.sleep(1)
    assert r.out[0] == "ARM 0\n" and not app.asked


# ---- whose high score is new ----

PB_MAIN = r"""
#include <elf.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define PBP_ROWS 5
#define say(...) ((void)0)
%s
static void hex(uint8_t *to, const char *s) { for (int i = 0; i < 40; i++) { unsigned v; sscanf(s + 2 * i, "%%2x", &v); to[i] = (uint8_t)v; } }
int main(int argc, char **argv)
{
    if (argc == 2) {
        static uint8_t f[65536];
        FILE *h = fopen(argv[1], "rb"); uint32_t n = (uint32_t)fread(f, 1, sizeof f, h); fclose(h);
        printf("%%lx\n", (unsigned long)pbp_find_in(f, n, 0));
        return 0;
    }
    uint8_t a[40], b[40];
    hex(a, argv[1]); hex(b, argv[2]);
    int i = pbp_new(a, b, atoll(argv[3]), atoi(argv[4]));
    printf("%%d %%d\n", i, i < 0 ? -1 : pbp_state(b + 8 * i));
    return 0;
}
"""


@pytest.fixture(scope="module")
def pb(tmp_path_factory):
    d = tmp_path_factory.mktemp("pb")
    src = _text(PB)
    body = "\n".join(re.search(r"^static [^\n;=]*\b%s\(.*?^\}" % f, src, re.S | re.M).group(0)
                     for f in ("pbp_score", "pbp_state", "pbp_new", "pbp_find_in"))
    (d / "t.c").write_text(PB_MAIN % body)
    subprocess.run(["gcc", "-O1", "-Wall", "-o", str(d / "t"), str(d / "t.c")], check=True)
    return lambda *a: subprocess.run([str(d / "t"), *map(str, a)], capture_output=True, encoding="utf-8",
                                     check=True).stdout.strip()


def _rows(*rows):
    return b"".join(bytes.fromhex("%010d" % s) + (i.encode() if isinstance(i, str) else bytes([i, 32, 32])) for s, i in rows).hex()


OLD = [(500, "FM "), (400, "BM "), (300, "RT "), (200, "J D"), (100, "PB ")]


@needs_gcc
def test_a_new_place_is_found_by_its_score(pb):
    was = _rows(*OLD)
    assert pb(was, was, 450, 0) == "-1 -1"
    assert pb(was, _rows(OLD[0], (450, 0), *OLD[1:4]), 450, 0) == "1 0"            # the player's number: not entered yet
    assert pb(was, _rows(OLD[0], (450, "   "), *OLD[1:4]), 450, 0) == "1 1"        # he is at it
    assert pb(was, _rows(OLD[0], (450, "ZOE"), *OLD[1:4]), 450, 0) == "1 2"


@needs_gcc
def test_an_old_place_is_never_taken_for_a_new_one(pb):
    was = _rows(*OLD)
    assert pb(was, was, 300, 0) == "-1 -1"                                         # his score is on it, another's place
    assert pb(was, _rows(*OLD[:3], (300, "ZOE"), OLD[3]), 300, 0) == "3 2"
    assert pb(was, was, 0, 0) == "-1 -1"
    two = _rows((900, "AAA"), (900, "BBB"), *OLD[:3])                              # two players with one score
    assert [pb(was, two, 900, k) for k in (0, 1, 2)] == ["0 2", "1 2", "-1 -1"]


def _program(at, times=1, writable=True):
    """A program with the two writes that put a player's number beside spaces in the list at *at*."""
    code = b"\x90" * 32 + (b"\xc6\x04\xc5" + struct.pack("<I", at + 6) + b" " + b"\xc6\x04\xc5" + struct.pack("<I", at + 7) + b" ") * times
    code += b"\x90" * 32
    off = 64 + 2 * 56
    head = b"\x7fELF\x02\x01\x01" + bytes(9) + struct.pack("<HHIQQQIHHHHHH", 2, 62, 1, 0x401000, 64, 0, 0, 64, 56, 2, 64, 0, 0)
    seg = struct.pack("<IIQQQQQQ", 1, 5, off, 0x401000, 0x401000, len(code), len(code), 4096)
    data = struct.pack("<IIQQQQQQ", 1, 6 if writable else 4, off, 0x600000, 0x600000, 0, 0x10000, 4096)
    return head + seg + data + code


@needs_gcc
def test_the_list_is_found_by_the_code_that_writes_it_or_not_at_all(pb, tmp_path):
    f = tmp_path / "p"
    f.write_bytes(_program(0x601000))
    assert pb(f) == "601000"
    for no in (_program(0x601000, 2), _program(0x601000, 0), _program(0x601000, writable=False), _program(0x900000), b"\x7fELF"):
        f.write_bytes(no)
        assert pb(f) == "0"


JJP_MAIN = r"""
#include <stdio.h>
#include <string.h>
#define FEED_PLAYERS 4
typedef void (*phj_store_t)(void *, int, const char *);
static struct { void *obj; phj_store_t store; int (*winner)(void *, int); unsigned long long (*score)(void *, int); } phj_t[64];
static int phj_nt;
static unsigned phj_told[FEED_PLAYERS + 1];
static struct { unsigned games; long long scores[FEED_PLAYERS + 1]; } feed = { 3, { 0, 1000, 2000, 0, 0 } };
static long long (*feed_score_get)(int);
static void ph_high(int p, const char *n, long long s, unsigned g) { printf("%%d %%s %%lld %%u;", p, n, s, g); }
static void ini_typed(int p, const char *n) { (void)p; (void)n; }       /* PAD-2645 */
%s
static int here;
static unsigned long long place[2] = { 2000, 77 };
static void store(void *o, int p, const char *n) { (void)o; (void)p; (void)n; here++; }
static int winner(void *o, int p) { (void)o; return p == 2 ? 0 : p == 1 ? 1 : -1; }
static unsigned long long score(void *o, int i) { (void)o; return place[i]; }
int main(void)
{
    int t;
    phj_t[0].obj = &t; phj_t[0].store = store; phj_t[0].winner = winner; phj_t[0].score = score; phj_nt = 1;
    phj_store(&t, 2, "ZOE"); phj_store(&t, 2, "ZOE");      /* on two tables: told once */
    phj_store(&t, 1, "ABC");                               /* a mode champion's number is not his score */
    phj_store(&t, 3, "NOP"); phj_store(&t, 9, "NOP");
    printf("%%d\n", here);
    return 0;
}
"""


@needs_gcc
def test_jersey_jacks_own_table_tells_the_players_score_once(tmp_path):
    (tmp_path / "t.c").write_text(JJP_MAIN % _func(_text(JJP), "phj_store"))
    subprocess.run(["gcc", "-O1", "-Wall", "-o", str(tmp_path / "t"), str(tmp_path / "t.c")], check=True)
    assert subprocess.run([str(tmp_path / "t")], capture_output=True, encoding="utf-8").stdout == "2 ZOE 2000 3;5\n"
