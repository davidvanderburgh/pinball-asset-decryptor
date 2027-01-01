"""PAD-2717: Duel over the internet. The runtime's own C on a pretend far line with a pretend clock, the same C over real
sockets against the relay a person can run, the Cloudflare one's rules, and the app's code and address."""
import asyncio
import ctypes
import os
import random
import shutil
import socket
import struct
import subprocess
import sys
import threading
import time

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import test_pad2600_duel as T  # noqa: E402
from pinball_decryptor import duel_relay as DR  # noqa: E402
from pinball_decryptor.plugins.stern import duel as DU  # noqa: E402

ROOT, SDK = T.ROOT, T.SDK
IDLE, OPEN, ON, FINAL = range(4)
EV_ON, EV_THEIRS, EV_RESULT, EV_LEFT, EV_QUIT = 1, 2, 3, 4, 5

#: PAD-2600's pretend network, and a relay every machine is on: 80 ms away, each machine's line cut on its own
FAR = T.HARNESS + r"""
static struct fp { int to; unsigned long due; unsigned char b[DU_LEN]; } fbox[4096];
static unsigned fh, ft, fars[M];
static int fcut[M];
static unsigned long delay = 80;
static void far_send(const unsigned char *b)
{
    int m;
    fars[who]++;
    for (m = 0; m < M; m++) if (m != who && !fcut[who] && !fcut[m]) {
        fbox[fh % 4096].to = m; fbox[fh % 4096].due = now + delay;
        memcpy(fbox[fh++ % 4096].b, b, DU_LEN);
    }
}
void f_on(int m) { d[m].far = far_send; }
void f_cut(int m, int on) { fcut[m] = on; }
void f_delay(unsigned ms) { delay = ms; }
unsigned f_sent(int m) { unsigned n = fars[m]; fars[m] = 0; return n; }
int f_quiet(int m) { return du_quiet(&d[m], now); }
int f_far(int m) { return DU_IS_FAR(d[m].rival.sa); }
void f_reset(void) { fh = ft = 0; memset(fars, 0, sizeof fars); memset(fcut, 0, sizeof fcut); delay = 80; }
void f_run(unsigned ms)
{
    static const unsigned char none[16];
    unsigned long end = now + ms;
    while (now < end) {
        while (ft != fh && fbox[ft % 4096].due <= now) {
            struct fp *p = &fbox[ft++ % 4096];
            if (d[p->to].up && !fcut[p->to]) { who = p->to; du_heard(&d[who], p->b, DU_LEN, none, now); }
        }
        t_run(20);
    }
}
"""

#: the runtime's two headers over real sockets. Nothing goes out at home, and port 53 is the test's
REAL = r"""
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <errno.h>
#include <unistd.h>
extern int socket(int, int, int);
extern int connect(int, const void *, unsigned);
extern long send(int, const void *, __SIZE_TYPE__, int);
static unsigned dns_port;
static char resolv[256], said[4096];
static int t_connect(int fd, const void *to, unsigned n)
{
    unsigned char sa[16];
    memcpy(sa, to, 16);
    if (!sa[2] && sa[3] == 53) { sa[2] = (unsigned char)(dns_port >> 8); sa[3] = (unsigned char)dns_port; }
    return connect(fd, sa, n);
}
long t_sendto(int a, const void *b, __SIZE_TYPE__ c, int e, const void *f, unsigned g) { (void)a; (void)b; (void)c; (void)e; (void)f; (void)g; return -1; }
#define DU_SAY(...) (snprintf(said + strlen(said), sizeof said - strlen(said), __VA_ARGS__), strncat(said, "\n", sizeof said - strlen(said) - 1))
#define sendto t_sendto
#include "duel.h"
#define DF_ERRNO() errno
static long t_resolv(char *b, unsigned long n) { strncpy(b, resolv, n); return (long)strlen(resolv); }
#define DF_RESOLV(b, n) t_resolv(b, n)
#define connect t_connect
#include "duel_far.h"
static struct duel_net d[2];
static struct du_far f[2];
static void s0(const unsigned char *b) { df_send(&f[0], b); }
static void s1(const unsigned char *b) { df_send(&f[1], b); }
int r_new(int m, uint64_t id, const char *name, const char *code, const char *host, unsigned port)
{
    du_init(&d[m], id, "godzilla", name);
    d[m].far = m ? s1 : s0;
    return df_init(&f[m], id, id * 77u + 5u, code, host, port) && du_start(&d[m]);
}
void r_tick(int m, unsigned ms) { df_tick(&f[m], &d[m], ms, d[m].state != DU_IDLE); du_tick(&d[m], ms); }
void r_stop(int m) { du_stop(&d[m], 1); df_stop(&f[m]); }
void r_dns(const char *text, unsigned port) { strncpy(resolv, text, sizeof resolv - 1); dns_port = port; }
void r_open(int m) { du_open(&d[m]); }
void r_score(int m, uint64_t s, unsigned b) { du_score(&d[m], s, b); }
void r_over(int m, uint64_t s) { du_over(&d[m], s); }
int r_event(int m) { return du_event(&d[m]); }
int r_state(int m) { return d[m].state; }
int r_link(int m) { return f[m].state; }
unsigned r_ups(int m) { return f[m].ups; }
int r_quiet(int m, unsigned ms) { return du_quiet(&d[m], ms); }
uint64_t r_theirs(int m) { return d[m].rival.score; }
const char *r_said(void) { return said; }
void r_hush(void) { said[0] = 0; }
void r_raw(int m, const unsigned char *b, unsigned n) { send(f[m].fd, b, n, 0x4040); }
/* a reader on its own: what the relay said, byte by byte */
int r_bytes(const unsigned char *b, unsigned n)
{
    unsigned i;
    memset(&f[0], 0, sizeof f[0]);
    f[0].fd = -1;
    f[0].state = DF_HELLO;
    for (i = 0; i < n; i++) if (df_byte(&f[0], &d[0], b[i], 1)) return -(int)i - 1;
    return f[0].state;
}
int r_answer(unsigned id, const unsigned char *b, unsigned n, unsigned char *ip)
{
    int r;
    f[0].dns_id = id;
    r = df_answer(&f[0], b, n);
    memcpy(ip, f[0].ip, 4);
    return r;
}
void r_unused(void) { (void)du_around(&d[0], 1); (void)du_waiting(&d[0], 1); (void)du_name(&d[0], ""); (void)du_close; (void)du_score; }
"""


def compiled(folder, text):
    cc = shutil.which("gcc") or shutil.which("cc")
    if not cc or os.name == "nt":
        pytest.skip("needs a C compiler")
    (folder / "t.c").write_text(text, encoding="utf-8")
    subprocess.run([cc, "-O1", "-Wall", "-Wextra", "-Werror", "-Wno-address", "-Wno-ignored-attributes",
                    "-fsanitize=undefined", "-fno-sanitize-recover=all", "-shared", "-fPIC", "-I", SDK, "-o", str(folder / "t.so"),
                    str(folder / "t.c")], check=True)
    return ctypes.CDLL(str(folder / "t.so"))


# ---- the duel itself, on a pretend line ------------------------------------------------------------------------------

@pytest.fixture(scope="module")
def far_so(tmp_path_factory):
    so = compiled(tmp_path_factory.mktemp("far"), FAR)
    for n in ("t_rival", "t_theirs", "t_last"):
        getattr(so, n).restype = ctypes.c_uint64
    for n in ("t_name", "t_waiting"):
        getattr(so, n).restype = ctypes.c_char_p
    so.t_new.argtypes = [ctypes.c_int, ctypes.c_uint64, ctypes.c_char_p, ctypes.c_char_p]
    so.t_score.argtypes = [ctypes.c_int, ctypes.c_uint64, ctypes.c_uint]
    so.t_over.argtypes = [ctypes.c_int, ctypes.c_uint64]
    return so


@pytest.fixture
def far(far_so):
    far_so.t_reset(), far_so.f_reset()

    def machines(*names, home=False, lines=True):
        far_so.t_net(0 if home else 100, 0, 1)                              # not at home: everything there is lost
        for m, name in enumerate(names):
            far_so.t_new(m, 101 + m, b"godzilla", name)
            assert far_so.t_start(m) == 1
            if lines:
                far_so.f_on(m)
        far_so.f_run(2500)
    far_so.machines = machines
    return far_so


def far_pair(so):
    so.machines(b"ANN", b"BOB")
    so.t_open(0), so.t_open(1)
    so.f_run(2000)
    assert [so.t_state(m) for m in (0, 1)] == [ON, ON] and [T.events(so, m) for m in (0, 1)] == [[EV_ON], [EV_ON]]


def test_two_networks_without_a_relay_never_meet(far):
    far.machines(b"ANN", b"BOB", lines=False)
    far.t_open(0), far.t_open(1), far.f_run(20_000)
    assert [far.t_state(m) for m in (0, 1)] == [OPEN, OPEN]


@pytest.mark.parametrize("delay", [20, 80, 400, 900])
def test_a_whole_duel_through_the_relay(far, delay):
    far.f_delay(delay)
    far.machines(b"ANN", b"BOB")
    far.t_open(0), far.f_run(6000)
    assert far.t_waiting(1) == b"ANN"                                       # the other machine can invite its player
    far.t_open(1), far.f_run(6000)
    assert [far.t_state(m) for m in (0, 1)] == [ON, ON] and [T.events(far, m) for m in (0, 1)] == [[EV_ON], [EV_ON]]
    for n in range(1, 30):
        far.t_score(0, n * 1000, 1), far.t_score(1, n * 1500, 1)
        far.f_run(500 + delay + 60)
        assert far.t_theirs(0) == n * 1500 and far.t_theirs(1) == n * 1000  # a score is half a second and the line's delay old
        assert not far.f_quiet(0) and not far.f_quiet(1)
    far.t_over(0, 31_000), far.f_run(3000)
    assert T.events(far, 1) == [EV_THEIRS]
    far.f_run(120_000)                                                      # the other one plays on for two minutes
    far.t_over(1, 30_500), far.f_run(4000)
    assert T.events(far, 0) == T.events(far, 1) == [EV_RESULT]
    assert [(far.t_last(m, 0), far.t_last(m, 1)) for m in (0, 1)] == [(31_000, 30_500), (30_500, 31_000)]
    assert [far.t_state(m) for m in (0, 1)] == [IDLE, IDLE]


@pytest.mark.parametrize("gap", [8_000, 35_000])
def test_a_line_that_comes_back_goes_on_with_the_duel(far, gap):
    far_pair(far)
    far.t_score(0, 10, 1), far.t_score(1, 20, 1), far.f_run(2500)
    far.f_cut(1, 1), far.f_run(gap)
    far.t_score(0, 700, 2), far.t_score(1, 900, 2)
    assert far.t_theirs(0) == 20 and far.f_quiet(0) and far.f_quiet(1)      # the rival's score stands still, the duel is on
    assert T.events(far, 0) == T.events(far, 1) == []
    far.f_cut(1, 0), far.f_run(2500)
    assert (far.t_theirs(0), far.t_theirs(1)) == (900, 700) and not far.f_quiet(0) and not far.f_quiet(1)
    far.t_over(0, 1), far.t_over(1, 2), far.f_run(3000)
    assert EV_RESULT in T.events(far, 0) and EV_RESULT in T.events(far, 1)


def test_a_line_that_stays_away_ends_it_on_both(far):
    far_pair(far)
    far.f_cut(1, 1), far.f_run(48_000)
    assert T.events(far, 0) == [EV_LEFT] == T.events(far, 1)
    far.f_cut(1, 0), far.f_run(10_000)
    assert T.events(far, 0) == T.events(far, 1) == [] and [far.t_state(m) for m in (0, 1)] == [IDLE, IDLE]
    far.t_open(0), far.t_open(1), far.f_run(3000)                           # and the next game can be one again
    assert [far.t_state(m) for m in (0, 1)] == [ON, ON]


def test_an_idle_machine_costs_the_relay_nothing_and_a_duel_little(far):
    far.machines(b"ANN", b"BOB")
    far.f_sent(0), far.f_run(600_000)
    assert far.f_sent(0) == 0
    far_pair(far)
    far.f_run(3000), far.f_sent(0), far.f_run(60_000)
    assert far.f_sent(0) <= 31                                              # a score that stands still: every 2 s
    for n in range(600):
        far.t_score(0, n, 1), far.f_run(100)
    assert far.f_sent(0) <= 122                                             # one that always moves: twice a second


def test_machines_that_hear_each_other_at_home_talk_there(far):
    far.machines(b"ANN", b"BOB", home=True)
    far.t_open(0), far.t_open(1), far.f_run(3000)
    assert [far.t_state(m) for m in (0, 1)] == [ON, ON] and not far.f_far(0) and not far.f_far(1)
    far.f_sent(0), far.f_run(20_000)
    assert far.f_sent(0) == 0
    far.t_net(100, 0, 1), far.f_run(5000)
    assert T.events(far, 0) == [EV_ON]


def test_a_third_machine_with_the_code_is_left_out(far):
    far.machines(b"ANN", b"BOB", b"CAT")
    for m in range(3):
        far.t_open(m)
    far.f_run(8000)
    assert sorted(far.t_state(m) for m in range(3)) == [OPEN, ON, ON]


# ---- over real sockets, against the relay ----------------------------------------------------------------------------

class Live:
    """The relay in a thread; ``stop`` kills it with every line it has."""

    def __init__(self, port=0):
        self.loop, self.relay, ready = asyncio.new_event_loop(), DR.Relay(), threading.Event()

        def run():
            asyncio.set_event_loop(self.loop)
            self.server = self.loop.run_until_complete(self.relay.serve("127.0.0.1", port))
            self.port = self.server.sockets[0].getsockname()[1]
            ready.set()
            self.loop.run_forever()
        self.thread = threading.Thread(target=run, daemon=True)
        self.thread.start()
        assert ready.wait(10)

    def stop(self):
        async def end():
            self.server.close()
            for t in asyncio.all_tasks():
                if t is not asyncio.current_task():
                    t.cancel()
            await asyncio.sleep(0.05)
        asyncio.run_coroutine_threadsafe(end(), self.loop).result(10)
        self.loop.call_soon_threadsafe(self.loop.stop)
        self.thread.join(10)
        self.loop.close()


class Cable:
    """A cable between a machine and the relay: ``out`` holds every byte, as a line without a signal does."""

    def __init__(self, port):
        self.to, self.out = port, False
        self.s = socket.create_server(("127.0.0.1", 0))
        self.port = self.s.getsockname()[1]
        threading.Thread(target=self._take, daemon=True).start()

    def _take(self):
        while True:
            try:
                a, _ = self.s.accept()
                b = socket.create_connection(("127.0.0.1", self.to))
            except OSError:
                return
            for x, y in ((a, b), (b, a)):
                threading.Thread(target=self._pump, args=(x, y), daemon=True).start()

    def _pump(self, x, y):
        try:
            while True:
                data = x.recv(4096)
                while self.out:
                    time.sleep(0.02)
                if not data:
                    break
                y.sendall(data)
        except OSError:
            pass
        for s in (x, y):
            try:
                s.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass


@pytest.fixture(scope="module")
def real_so(tmp_path_factory):
    if not sys.platform.startswith("linux"):
        pytest.skip("the machine's socket numbers are Linux's")
    so = compiled(tmp_path_factory.mktemp("real"), REAL)
    so.r_new.argtypes = [ctypes.c_int, ctypes.c_uint64, ctypes.c_char_p, ctypes.c_char_p, ctypes.c_char_p, ctypes.c_uint]
    so.r_score.argtypes = [ctypes.c_int, ctypes.c_uint64, ctypes.c_uint]
    so.r_over.argtypes = [ctypes.c_int, ctypes.c_uint64]
    so.r_theirs.restype, so.r_said.restype = ctypes.c_uint64, ctypes.c_char_p
    return so


@pytest.fixture
def real(real_so):
    real_so.r_hush()
    t0, slowest = time.monotonic(), [0.0]

    def run(seconds, until=None):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            for m in (0, 1):
                a = time.perf_counter()
                real_so.r_tick(m, int((time.monotonic() - t0) * 1000) + 5)
                slowest[0] = max(slowest[0], time.perf_counter() - a)
            if until and until():
                return True
            time.sleep(0.01)
        return until is None
    real_so.run, real_so.slowest = run, slowest
    real_so.quiet = lambda m: real_so.r_quiet(m, int((time.monotonic() - t0) * 1000) + 5)
    yield real_so
    real_so.r_stop(0), real_so.r_stop(1)


def events(so, m):
    out = []
    while (ev := so.r_event(m)):
        out.append(ev)
    return out


CODE = b"GDZ7K2MN"


def test_two_machines_duel_through_the_relay(real):
    live = Live()
    for m, name in enumerate((b"ANN", b"BOB")):
        assert real.r_new(m, 201 + m, name, CODE, b"127.0.0.1", live.port) == 1
    assert real.run(5, lambda: real.r_ups(0) and real.r_ups(1)), real.r_said()
    real.r_open(0), real.r_open(1)
    assert real.run(5, lambda: real.r_state(0) == real.r_state(1) == ON)
    real.r_score(0, 123_456_789_012, 1), real.r_score(1, 42, 1)
    a = time.monotonic()
    assert real.run(5, lambda: real.r_theirs(1) == 123_456_789_012 and real.r_theirs(0) == 42)
    assert time.monotonic() - a < 1.5
    real.r_over(0, 200_000_000_000), real.r_over(1, 43)
    assert real.run(5, lambda: real.r_state(0) == real.r_state(1) == IDLE)
    assert EV_RESULT in events(real, 0) and EV_RESULT in events(real, 1)
    assert live.relay.passed
    live.stop()


def test_a_line_that_goes_silent_is_noticed_and_taken_up_again(real):
    """No goodbye, as when a cable is pulled: the machine finds out by itself, and the duel goes on when it is back."""
    live = Live()
    cable = Cable(live.port)
    assert real.r_new(0, 201, b"ANN", CODE, b"127.0.0.1", live.port) and real.r_new(1, 202, b"BOB", CODE, b"127.0.0.1", cable.port)
    assert real.run(5, lambda: real.r_ups(0) and real.r_ups(1))
    real.r_open(0), real.r_open(1)
    assert real.run(5, lambda: real.r_state(0) == real.r_state(1) == ON)
    real.r_score(0, 5, 1), real.r_score(1, 6, 1), real.run(1.5)
    cable.out = True
    real.r_score(1, 7, 1)
    real.run(9)
    assert real.quiet(0) and real.quiet(1) and real.r_theirs(0) == 6 and real.r_state(0) == ON
    assert b"the line to the relay is gone (no answer)" in real.r_said()
    cable.out = False
    real.r_score(1, 8, 2)
    assert real.run(8, lambda: real.r_theirs(0) == 8 and not real.quiet(0) and not real.quiet(1)), real.r_said()
    assert real.r_ups(1) >= 2 and real.r_ups(0) == 1
    assert EV_LEFT not in events(real, 0) + events(real, 1)
    assert real.slowest[0] < 0.1                                            # no step of it ever waits
    cable.s.close(), live.stop()


def test_a_relay_that_restarts_is_joined_again(real):
    live = Live()
    for m in (0, 1):
        assert real.r_new(m, 201 + m, b"", CODE, b"127.0.0.1", live.port)
    real.run(5, lambda: real.r_ups(0) and real.r_ups(1))
    real.r_open(0), real.r_open(1)
    assert real.run(5, lambda: real.r_state(0) == real.r_state(1) == ON)
    port = live.port
    live.stop()
    real.run(2.5)
    live = Live(port)
    real.r_score(0, 99, 1)
    assert real.run(8, lambda: real.r_theirs(1) == 99)
    live.stop()


def dns_answer(q, records):
    return q[:2] + b"\x81\x80" + q[4:6] + struct.pack(">H", len(records)) + bytes(4) + q[12:] + b"".join(records)


def test_the_relays_name_is_looked_up(real):
    """The first name server says nothing, the second answers through an alias; then the line comes up."""
    live = Live()
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.bind(("127.0.0.2", 0))
    asked = []

    def serve():
        q, who = s.recvfrom(512)
        asked.append(q)
        s.sendto(dns_answer(q, [b"\xc0\x0c" + struct.pack(">HHIH", 5, 1, 60, 4) + b"\x01a\xc0\x12",
                                b"\x01a\xc0\x12" + struct.pack(">HHIH", 1, 1, 60, 4) + bytes((127, 0, 0, 1))]), who)
    threading.Thread(target=serve, daemon=True).start()
    real.r_dns(b"# made by udhcpc\nsearch lan\nnameserver 127.0.0.3\nnameserver 127.0.0.2\n", s.getsockname()[1])
    assert real.r_new(0, 201, b"ANN", CODE, b"pad-duel.example.com", live.port) and real.r_new(1, 202, b"", CODE, b"127.0.0.1", live.port)
    assert real.run(6, lambda: real.r_ups(0)), real.r_said()
    assert asked[0][2:] == b"\x01\x00\x00\x01" + bytes(6) + b"\x08pad-duel\x07example\x03com\x00\x00\x01\x00\x01"
    s.close(), live.stop()


def test_what_a_name_server_or_a_relay_should_not_say(real_so):
    ip = (ctypes.c_ubyte * 4)()
    q = b"\x12\x34" + b"\x01\x00\x00\x01" + bytes(6) + b"\x01a\x00\x00\x01\x00\x01"
    good = dns_answer(q, [b"\xc0\x0c" + struct.pack(">HHIH", 1, 1, 60, 4) + bytes((9, 8, 7, 6))])
    assert real_so.r_answer(0x1234, good, len(good), ip) == 1 and list(ip) == [9, 8, 7, 6]
    assert real_so.r_answer(0x1235, good, len(good), ip) == 0               # not my question's
    for n in range(len(good)):
        assert real_so.r_answer(0x1234, good[:n], n, ip) != 1               # cut short anywhere
    for seed in range(3000):
        rnd = random.Random(seed)
        bad = bytearray(good)
        for _ in range(rnd.randint(1, 6)):
            bad[rnd.randrange(2, len(bad))] = rnd.randrange(256)
        real_so.r_answer(0x1234, bytes(bad), len(bad), ip)                  # the sanitizer ends the run on a bad read
    hello = b"HTTP/1.1 101 Switching Protocols\r\nA: b\r\n\r\n"
    up = real_so.r_bytes(hello, len(hello))
    assert up == 5                                                          # DF_UP
    for tail in (b"\x82\x7e\x10\x00", b"\x82\xe0", b"\x02\x01a", b"\xc2\x01a", b"\x88\x00"):
        assert real_so.r_bytes(hello + tail, len(hello + tail)) < 0, tail
    for bad in (b"HTTP/1.1 404 Not Found\r\n\r\n", b"SSH-2.0-OpenSSH_9\r\n\r\n", b"\r\n\r\n", b"x" * 5000):
        assert real_so.r_bytes(bad, len(bad)) < 0, bad


# ---- the relay's own rules -------------------------------------------------------------------------------------------

def join(port, code="GDZ7K2MN", me=1, head=""):
    s = socket.create_connection(("127.0.0.1", port), timeout=5)
    s.sendall(("GET /v1/duel/%s?m=%016x HTTP/1.1\r\nHost: x\r\n%s\r\n" % (code, me, head or (
        "Upgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Version: 13\r\nSec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==\r\n"))
               ).encode())
    got = b""
    while b"\r\n\r\n" not in got:
        part = s.recv(1)
        if not part:
            break
        got += part
    return s, got


def gone(s):
    """The relay hung up (with bytes of ours unread, that is an error on some systems)."""
    try:
        return s.recv(10) == b""
    except ConnectionError:
        return True


def frame(op, body):
    return bytes((0x80 | op, 0x80 | len(body), 1, 2, 3, 4)) + bytes(b ^ (1, 2, 3, 4)[i & 3] for i, b in enumerate(body))


PACKET = T.packet(7)


def test_the_relays_rules():
    live = Live()
    a, got = join(live.port, me=1)
    assert got.startswith(b"HTTP/1.1 101 ") and b"Sec-WebSocket-Accept: s3pPLMBiTxaQ9kYGzzhZRbK+xOo=" in got  # the RFC's own
    b, c = join(live.port, me=2)[0], join(live.port, me=3, code="ZZZZZZZZ")[0]
    a.sendall(frame(2, PACKET))
    assert b.recv(200) == b"\x82\x60" + PACKET
    a.sendall(frame(9, b"hi"))
    assert a.recv(200) == b"\x8a\x02hi"                                     # nothing of its own comes back before it
    c.settimeout(0.3)
    with pytest.raises(OSError):
        c.recv(1)                                                           # another code hears nothing
    again = join(live.port, me=1)[0]
    assert a.recv(10) == b""                                                # the same machine back: its old line goes
    again.sendall(frame(2, PACKET))
    assert b.recv(200) == b"\x82\x60" + PACKET
    for bad in (frame(2, b"x" * 96), frame(2, PACKET[:-1]), frame(1, PACKET), b"\x82\x60" + PACKET, b"\x82\xfe\xff\xff"):
        s = join(live.port, me=9)[0]
        s.sendall(bad)
        assert gone(s), bad
    s = join(live.port, me=9)[0]
    s.sendall(frame(2, PACKET) * 40)
    time.sleep(0.2)
    assert gone(s)                                                          # too fast
    assert b"404" in join(live.port, code="GDZ7K2M0")[1] and b"426" in join(live.port, head="A: b\r\n")[1]
    more = [join(live.port, me=20 + n) for n in range(7)]
    assert [b" 101 " in g for _, g in more] == [True] * 6 + [False] and b"503" in more[-1][1]
    live.stop()


def test_the_cloudflare_relay_keeps_the_same_rules():
    node = shutil.which("node")
    if not node or int(subprocess.run([node, "--version"], capture_output=True, text=True).stdout[1:].split(".")[0]) < 20:
        pytest.skip("needs Node 20")
    r = subprocess.run([node, "--test", "worker.test.mjs"], cwd=os.path.join(ROOT, "tools", "duel_worker"), capture_output=True,
                       text=True, encoding="utf-8", errors="replace")
    assert r.returncode == 0, r.stdout[-3000:]
    with open(os.path.join(ROOT, "tools", "duel_worker", "worker.js"), encoding="utf-8") as f:
        js = f.read()
    assert DR.PATH.pattern.split("\\?")[0].split("duel/")[1] in js
    assert "PACKET = %d;" % DR.PACKET in js and "ROOM_MAX = %d;" % DR.ROOM_MAX in js
    assert "RATE = %d, BURST = %d;" % (DR.RATE, DR.BURST) in js


def test_a_code_and_a_relay_are_taken_as_people_type_them():
    assert DU.clean_code(" gdz7-k2mn ") == "GDZ7K2MN" and DU.clean_code("") == ""
    for bad in ("GDZ7K2M", "GDZ7K2MN2", "GDZ7K2M0", "GDZ7K2MI"):
        with pytest.raises(ValueError, match="not a duel code"):
            DU.clean_code(bad)
    assert len({DU.clean_code(DU.new_code()) for _ in range(200)}) == 200
    for text, says in (("", ""), ("Duel.Example.com", "duel.example.com:28527"), ("10.0.0.5:9000", "10.0.0.5:9000"),
                       ("http://duel.example.com/", "duel.example.com:80"), ("ws://a.b:81", "a.b:81")):
        assert DU.clean_relay(text) == says
    with pytest.raises(ValueError, match="https"):
        DU.clean_relay("https://duel.example.com")
    for bad in ("a b", "duel.example.com:0", "duel.example.com:70000", "a..b", "x" * 64, "ftp://a.b", "a/b"):
        with pytest.raises(ValueError, match="relay's address"):
            DU.clean_relay(bad)
    assert DU.OWN_PORT == DR.PORT


def test_the_card_gets_the_code_and_the_relay_only_with_a_code():
    lines = ["players 0x1 0x2"]
    assert "code" not in DU.cfg_text(0x2000, "jaws", lines, "GARAGE", relay="a.b:81")
    said = DU.cfg_text(0x2000, "jaws", lines, "GARAGE", code="GDZ7K2MN", relay="a.b:81").splitlines()
    assert "code GDZ7K2MN" in said and "relay a.b 81" in said
    said = DU.cfg_text(0x2000, "jaws", lines, code="GDZ7K2MN").splitlines()
    assert "relay " + DU.RELAY.replace(":", " ") in said


def test_the_duel_card_keeps_the_code_and_says_what_is_wrong(tmp_path, monkeypatch):
    from tests.test_webui_network import ready
    from tests.webui_harness import web_app
    with web_app(tmp_path, mfr="stern") as w:
        w.window.current_mfr._era = "spike2"
        project, net = ready(w, tmp_path, monkeypatch)
        project = str(project)
        monkeypatch.setattr(net, "shown", lambda: True)

        def card():
            return w.state("network")["duel"]
        w.call("network.duel_name", "garage")
        w.call("network.duel_new_code")
        code = DU.load(project)["code"]
        assert len(code) == DU.CODE_LEN and card()["code"] == code
        w.call("network.duel_code", "nope")
        assert "not a duel code" in card()["note"] and DU.load(project)["code"] == code
        w.call("network.duel_relay", "duel.example.com")
        assert DU.load(project) == {"name": "GARAGE", "code": code, "relay": "duel.example.com:28527"}
        w.call("network.duel_code", "")
        assert DU.load(project)["code"] == "" and card()["note"] == ""


def test_a_shared_project_leaves_the_code_behind(tmp_path):
    from pinball_decryptor.core import project_bundle as PB, staged_changes
    DU.save(str(tmp_path), name="GARAGE", code="GDZ7K2MN", relay="a.b:81")
    raw = PB._sidecar_bytes(str(tmp_path / staged_changes.SIDE_CAR), str(tmp_path), {})
    assert b"GDZ7K2MN" not in raw and b"a.b" not in raw and b"GARAGE" in raw


def test_the_lost_line_words_fit_the_runtime_and_its_letters():
    said = "NO LINE  %s HAD 999,999,999,999" % ("W" * DU.NAME_MAX)
    assert len(said) < 64 and not set(said) - set(DU.CHARS)
