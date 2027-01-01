"""PAD-2600: Duel. The runtime's own C (sdk/duel.h) on a pretend network with a pretend clock, the wire against a second
reading of it in Python, the row, duel.cfg, the machine's name and the refusals."""
import ctypes
import inspect
import os
import random
import re
import shutil
import struct
import subprocess

import pytest

from pinball_decryptor.plugins.stern import duel as DU
from pinball_decryptor.plugins.stern import engine as E
from pinball_decryptor.plugins.stern import menu_settings as MS
from pinball_decryptor.plugins.stern import mode_write as MW
from pinball_decryptor.plugins.stern import service_menu as SM

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SDK = os.path.join(ROOT, "tools", "spike2_emu", "modes", "sdk")

#: every socket call of duel.h's goes to a table of posted packets: machine m has sockets 2m (hears the port) and 2m+1,
#: and is 10.0.0.m
HARNESS = r"""
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#define socket t_socket
#define close t_close
#define bind t_bind
#define setsockopt t_setsockopt
#define sendto t_sendto
#define recvfrom t_recvfrom
#define M 12
static int who, loss, twice, cut[M], sent[M];           /* who: whose turn it is */
static unsigned dice = 1;
static unsigned roll(void) { return (dice = dice * 1103515245u + 12345u) >> 16 & 0x7fff; }
static struct post { int to, n; unsigned char from[16], b[200]; } box[4096];
static unsigned head, tail;
int t_socket(int a, int kind, int c) { static int next[M]; (void)a; (void)kind; (void)c; return who * 2 + (next[who]++ & 1); }
int t_close(int fd) { (void)fd; return 0; }
int t_bind(int fd, const void *sa, unsigned n) { (void)sa; (void)n; return fd == who * 2 ? 0 : -1; }
int t_setsockopt(int a, int b, int c, const void *d, unsigned e) { (void)a; (void)b; (void)c; (void)d; (void)e; return 0; }
static void post(int to, const void *b, int n)
{
    int k, copies = twice && roll() % 100 < (unsigned)twice ? 2 : 1;
    if (cut[who] || cut[to / 2] || roll() % 100 < (unsigned)loss) return;
    for (k = 0; k < copies; k++) {
        struct post *p = &box[head++ % 4096];
        memset(p, 0, sizeof *p);
        p->to = to; p->n = n;
        p->from[0] = 2; p->from[2] = 99; p->from[4] = 10; p->from[7] = (unsigned char)who;
        memcpy(p->b, b, (size_t)n);
    }
}
long t_sendto(int fd, const void *b, size_t n, int fl, const void *to, unsigned len)
{
    const unsigned char *sa = to;
    int m;
    (void)fl; (void)len;
    if (fd != who * 2 + 1) return -1;
    sent[who]++;
    if (sa[4] == 10) post(sa[7] * 2 + 1, b, (int)n);
    else if (sa[4] == 239 || sa[4] == 255) for (m = 0; m < M; m++) post(m * 2, b, (int)n);
    return (long)n;
}
long t_recvfrom(int fd, void *b, size_t cap, int fl, void *sa, unsigned *len)
{
    unsigned i;
    (void)fl; (void)cap;
    for (i = tail; i != head; i++) {
        struct post *p = &box[i % 4096];
        if (p->to != fd) continue;
        memcpy(b, p->b, (size_t)p->n); memcpy(sa, p->from, 16); *len = 16;
        p->to = -1;
        while (tail != head && box[tail % 4096].to == -1) tail++;
        return p->n;
    }
    return -1;
}
#define DU_SAY(...) (void)0
#include "duel.h"
static struct duel_net d[M];
static unsigned long now = 1000;
void t_new(int m, uint64_t id, const char *family, const char *name) { who = m; du_init(&d[m], id, family, name); }
int t_start(int m) { who = m; return du_start(&d[m]); }
void t_stop(int m) { who = m; du_stop(&d[m], now); }
void t_net(int l, int t, unsigned s) { loss = l; twice = t; dice = s; }
void t_cut(int m, int on) { cut[m] = on; }
void t_reset(void) { memset(d, 0, sizeof d); memset(cut, 0, sizeof cut); memset(sent, 0, sizeof sent); head = tail = 0; loss = twice = 0; }
void t_run(unsigned ms)
{
    unsigned long end = now + ms;
    for (; now < end; now += 20) {
        unsigned i;
        for (who = 0; who < M; who++) if (d[who].up) du_tick(&d[who], now);
        for (i = tail; i != head; i++) if (!d[box[i % 4096].to < 0 ? 0 : box[i % 4096].to / 2].up) box[i % 4096].to = -1;
        while (tail != head && box[tail % 4096].to == -1) tail++;
    }
}
void t_open(int m) { du_open(&d[m]); }
void t_close_(int m) { du_close(&d[m]); }
void t_score(int m, uint64_t s, unsigned b) { du_score(&d[m], s, b); }
void t_over(int m, uint64_t s) { du_over(&d[m], s); }
void t_quit(int m) { du_quit(&d[m], now); }
int t_event(int m) { return du_event(&d[m]); }
int t_state(int m) { return d[m].state; }
int t_told(int m) { return d[m].told; }
uint64_t t_rival(int m) { return d[m].rival.id; }
uint64_t t_theirs(int m) { return d[m].rival.score; }
uint64_t t_last(int m, int theirs) { return theirs ? d[m].last_theirs : d[m].last_mine; }
int t_sent(int m) { return sent[m]; }
const char *t_name(int m) { return du_name(&d[m], d[m].last_name); }
const char *t_waiting(int m) { const struct du_seen *s = du_waiting(&d[m], now); return s ? du_name(&d[m], s->name) : ""; }
void t_heard(int m, const unsigned char *b, int n) { unsigned char sa[16] = { 2 }; sa[4] = 10; sa[7] = 11; du_heard(&d[m], b, n, sa, now); }
void t_pack(int m, unsigned char *b) { du_pack(&d[m], b); }
int t_seen(int m) { int i, n = 0; for (i = 0; i < DU_SEEN; i++) n += d[m].seen[i].id != 0; return n; }
void t_unused(void) { (void)du_around(&d[0], now); (void)du_quiet(&d[0], now); }
"""
IDLE, OPEN, ON, FINAL = range(4)
EV_ON, EV_THEIRS, EV_RESULT, EV_LEFT, EV_QUIT = 1, 2, 3, 4, 5


def packet(id_, game=1, family=b"godzilla", name=b"BOB", state=OPEN, ball=1, flags=0, rival=0, rival_game=0, score=0,
           seq=1, magic=b"PADDUEL", version=1):
    """The wire, read from duel.h's description alone."""
    return struct.pack("<7sBQI24s24sBBBxQIQI", magic, version, id_, game, family, name, state, ball, flags, rival,
                       rival_game, score, seq)


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    cc = shutil.which("gcc") or shutil.which("cc")
    if not cc or os.name == "nt":
        pytest.skip("needs a C compiler")
    folder = tmp_path_factory.mktemp("duel")
    (folder / "t.c").write_text(HARNESS, encoding="utf-8")
    # clang (a Mac) warns that duel.h's weak marks come after the bodies above; here they mean nothing
    subprocess.run([cc, "-O1", "-Wall", "-Wextra", "-Werror", "-Wno-address", "-Wno-ignored-attributes",
                    "-fsanitize=undefined", "-fno-sanitize-recover=all", "-shared", "-fPIC", "-I", SDK, "-o", str(folder / "t.so"),
                    str(folder / "t.c")], check=True)
    so = ctypes.CDLL(str(folder / "t.so"))
    for n in ("t_rival", "t_theirs", "t_last"):
        getattr(so, n).restype = ctypes.c_uint64
    for n in ("t_name", "t_waiting"):
        getattr(so, n).restype = ctypes.c_char_p
    so.t_new.argtypes = [ctypes.c_int, ctypes.c_uint64, ctypes.c_char_p, ctypes.c_char_p]
    so.t_score.argtypes = [ctypes.c_int, ctypes.c_uint64, ctypes.c_uint]
    so.t_over.argtypes = [ctypes.c_int, ctypes.c_uint64]
    return so


@pytest.fixture
def net(built):
    built.t_reset()

    def machines(*names, family=b"godzilla", ids=None):
        for m, name in enumerate(names):
            built.t_new(m, (ids or range(101, 200))[m], family, name)
            assert built.t_start(m) == 1
        built.t_run(2500)
    built.machines = machines
    return built


def events(so, m):
    out = []
    while True:
        ev = so.t_event(m)
        if not ev:
            return out
        out.append(ev)


def paired(so):
    so.machines(b"ANN", b"Bob's 2nd")
    so.t_open(0), so.t_open(1)
    so.t_run(1000)
    assert [so.t_state(m) for m in (0, 1)] == [ON, ON] and [events(so, m) for m in (0, 1)] == [[EV_ON], [EV_ON]]


def test_a_whole_duel(net):
    paired(net)
    assert net.t_name(0) == b"BOB S 2ND" and net.t_name(1) == b"ANN"
    net.t_score(0, 5_000_000_000, 1), net.t_score(1, 700, 1)
    net.t_run(700)
    assert net.t_theirs(0) == 700 and net.t_theirs(1) == 5_000_000_000      # more than 32 bits
    net.t_close_(0), net.t_close_(1)
    net.t_over(0, 5_000_000_100)
    net.t_run(700)
    assert events(net, 1) == [EV_THEIRS] and events(net, 0) == [] and net.t_state(0) == FINAL
    net.t_score(1, 900, 3)
    net.t_run(60_000)                                                       # the one waiting still sees the other's score
    assert net.t_theirs(0) == 900 and net.t_state(0) == FINAL
    net.t_over(1, 6_000_000_000)
    net.t_run(1500)
    assert events(net, 0) == [EV_RESULT] == events(net, 1)
    assert (net.t_last(0, 0), net.t_last(0, 1)) == (5_000_000_100, 6_000_000_000) == (net.t_last(1, 1), net.t_last(1, 0))
    assert [net.t_state(m) for m in (0, 1)] == [IDLE, IDLE]                 # each holds the other's: settled
    net.t_run(4000)
    net.t_open(0), net.t_open(1)
    net.t_run(4000)
    assert [events(net, m) for m in (0, 1)] == [[EV_ON], [EV_ON]]           # and again


@pytest.mark.parametrize("seed", range(12))
def test_a_bad_network_only_makes_it_later(net, seed):
    net.t_net(40, 30, seed + 1)
    net.machines(b"ANN", b"BOB")
    net.t_open(0), net.t_open(1)
    net.t_run(20_000)
    assert [events(net, m) for m in (0, 1)] == [[EV_ON], [EV_ON]]
    rnd = random.Random(seed)
    a, b = rnd.randrange(10 ** 10), rnd.randrange(10 ** 10)
    net.t_over(0, a)
    net.t_run(rnd.randrange(0, 3000) // 20 * 20)
    net.t_over(1, b)
    net.t_run(20_000)
    assert events(net, 0)[-1:] == [EV_RESULT] == events(net, 1)[-1:]
    assert (net.t_last(0, 0), net.t_last(0, 1), net.t_last(1, 1), net.t_last(1, 0)) == (a, b, a, b)


def test_both_games_over_in_the_same_tick(net):
    paired(net)
    net.t_over(0, 42), net.t_over(1, 42)
    net.t_run(1500)
    assert events(net, 0) == [EV_RESULT] == events(net, 1)
    assert net.t_last(0, 0) == net.t_last(0, 1) == net.t_last(1, 1) == 42    # a tie on both


@pytest.mark.parametrize("ids", [(101, 102, 103), (103, 102, 101), (102, 103, 101)])
def test_three_machines_make_one_duel(net, ids):
    net.machines(b"A", b"B", b"C", ids=ids)
    for m in range(3):
        net.t_open(m)
    net.t_run(12_000)
    on = [m for m in range(3) if net.t_state(m) == ON]
    alone = ({0, 1, 2} - set(on)).pop()
    assert len(on) == 2 and net.t_state(alone) == OPEN and not net.t_rival(alone) and events(net, alone) == []
    assert net.t_rival(on[0]) == ids[on[1]] and net.t_rival(on[1]) == ids[on[0]]


def test_six_machines_all_find_somebody(net):
    net.t_net(20, 10, 5)
    net.machines(*[b"M%d" % m for m in range(6)])
    for m in range(6):
        net.t_open(m)
        net.t_run(140)
    net.t_run(30_000)
    assert [net.t_state(m) for m in range(6)] == [ON] * 6
    assert all(net.t_rival(net.t_rival(m) - 101) == 101 + m for m in range(6))


def test_ball_one_is_over_and_nobody_came(net):
    net.machines(b"ANN", b"BOB")
    net.t_open(0)
    net.t_run(1200)
    assert net.t_waiting(1) == b"ANN" and net.t_waiting(0) == b""           # the call on the other's attract screen
    net.t_close_(0)
    net.t_run(1200)
    assert net.t_waiting(1) == b""
    net.t_open(1)
    net.t_run(5000)
    assert net.t_state(0) == IDLE and net.t_state(1) == OPEN and events(net, 0) == events(net, 1) == []


def test_a_rival_that_drops_off_the_network(net):
    paired(net)
    net.t_cut(1, 1)
    net.t_run(9000)
    assert events(net, 0) == [] and net.t_state(0) == ON                    # a short silence is forgiven
    net.t_run(2000)
    assert events(net, 0) == [EV_LEFT] == events(net, 1) and net.t_name(0) == b"BOB S 2ND"
    net.t_cut(1, 0)
    net.t_run(8000)
    assert events(net, 0) == events(net, 1) == []                           # over is over
    assert [net.t_state(m) for m in (0, 1)] == [IDLE, IDLE]


def test_a_silence_shorter_than_that_is_nothing(net):
    paired(net)
    net.t_cut(1, 1), net.t_run(8000), net.t_cut(1, 0)
    net.t_score(1, 77, 2)
    net.t_run(1500)
    assert net.t_theirs(0) == 77 and events(net, 0) == events(net, 1) == []


def test_a_rival_that_is_done_and_then_turned_off_is_no_result(net):
    paired(net)
    net.t_over(1, 500)
    net.t_run(700)
    assert events(net, 0) == [EV_THEIRS]
    net.t_cut(1, 1)
    net.t_run(11_000)
    assert events(net, 0) == [EV_LEFT] and net.t_state(0) == IDLE


def test_a_game_that_is_left_ends_it_at_once(net):
    paired(net)
    net.t_quit(1)
    net.t_run(200)
    assert events(net, 0) == [EV_LEFT] and events(net, 1) == [EV_QUIT]      # each knows which of them went
    paired_again = net.t_state(0), net.t_state(1)
    assert paired_again == (IDLE, IDLE)


def test_the_row_switched_off_mid_duel_says_goodbye(net):
    paired(net)
    net.t_stop(1)
    n = net.t_sent(1)
    net.t_run(3000)
    assert events(net, 0) == [EV_LEFT] and net.t_sent(1) == n               # Off: nothing more is sent


def test_a_new_game_while_the_last_duel_is_still_settled(net):
    paired(net)
    net.t_over(0, 900)
    net.t_run(700)
    net.t_open(0)                                                           # the next game, before the rival is done
    net.t_score(0, 5, 1)
    net.t_run(700)
    assert net.t_state(0) == FINAL and events(net, 1) == [EV_THEIRS]
    net.t_over(1, 800)
    net.t_run(700)
    assert events(net, 0) == [EV_RESULT] == events(net, 1)
    assert (net.t_last(0, 0), net.t_last(1, 1)) == (900, 900)               # not the new game's 5
    assert net.t_state(0) == OPEN and net.t_state(1) == IDLE                # now it may find one


def test_a_new_game_at_the_other_end_is_not_taken_for_the_old_one(net):
    paired(net)
    net.t_quit(0), net.t_open(0)                                            # restarted within one tick
    net.t_run(600)
    assert events(net, 1) == [EV_LEFT] and events(net, 0) == [EV_QUIT] and net.t_state(1) == IDLE


def test_the_wire(net):
    net.machines(b"ANN")
    net.t_open(0)
    net.t_score(0, 1234567890123, 2)
    b = (ctypes.c_ubyte * 96)()
    net.t_pack(0, b)
    raw = bytes(b)
    game, seq = struct.unpack_from("<I", raw, 16)[0], struct.unpack_from("<I", raw, 92)[0]
    assert raw == packet(101, game, b"godzilla", b"ANN", OPEN, 2, 0, 0, 0, 1234567890123, seq)


def test_what_is_not_a_machine_of_this_title_is_dropped(net):
    net.machines(b"ANN")
    good = packet(7)
    net.t_open(0)
    for bad in (b"", b"x", good[:95], good + b"\0", packet(7, magic=b"PADDUEX"), packet(7, version=2), packet(7, state=9),
                packet(7, family=b"jaws"), packet(7, family=b"g" * 24), packet(0), packet(101), os.urandom(96), b"\xff" * 96):
        net.t_heard(0, bad, len(bad))
    assert net.t_seen(0) == 0 and not net.t_rival(0)
    net.t_heard(0, packet(7, name=b"\x01b%s\xff\xfe" + b"n" * 18), 96)     # a name of 24 bytes with no end, and no letters
    assert net.t_seen(0) == 1 and re.fullmatch(rb"[A-Z0-9. ]{1,23}", net.t_waiting(0))
    net.t_run(400)
    assert net.t_state(0) == OPEN and net.t_rival(0) == 7                   # named, and not a duel until it names back
    net.t_run(3000)
    assert not net.t_rival(0) and events(net, 0) == []


def test_a_flood_of_strangers_does_not_push_the_rival_out(net):
    paired(net)
    for i in range(500):
        net.t_heard(0, packet(1000 + i, state=OPEN), 96)
    net.t_score(1, 4242, 1)
    net.t_run(700)
    assert net.t_seen(0) <= 8 and net.t_theirs(0) == 4242 and events(net, 0) == []


def test_an_old_or_repeated_packet_changes_nothing(net):
    net.machines(b"ANN")
    net.t_open(0)
    net.t_heard(0, packet(7, seq=9, name=b"NEW"), 96)
    net.t_heard(0, packet(7, seq=8, name=b"OLD"), 96), net.t_heard(0, packet(7, seq=9, name=b"OLD"), 96)
    assert net.t_waiting(0) == b"NEW"


def test_two_cards_of_one_project_have_one_name(net):
    net.machines(b"MANCAVE", b"MANCAVE")
    net.t_open(0), net.t_open(1)
    net.t_run(1000)
    assert events(net, 0) == [EV_ON] and net.t_name(0) == b"RIVAL"


# ---- the app's side

def _rt():
    with open(os.path.join(SDK, "pad_mode_runtime.c"), encoding="utf-8") as f:
        return f.read()


def test_the_row():
    assert DU.KEY == MS.DUEL == SM.DUEL_KEY == E._DuelMenu.KEY and DU.KEY in SM.TICK_KEYS
    assert MS.SETTINGS[DU.KEY][1:3] == ("DUEL", "Duel") and DU.KEY in MS.NOT_START_MENU
    assert len(DU.MENU_HELP) <= 63 and DU.MENU_NAMES[DU.MENU_DEFAULT - 1] == "Off"
    _k, count, _n, opts = E._DuelMenu(lambda *a: None).wanted()
    assert count == 2 and opts["onoff"] and opts["default"] == 1


def test_duel_cfg_is_what_the_runtime_reads():
    text = DU.cfg_text(0x1234, "godzilla", ["players 0x00001000 0x00001004", "type 7 challenge", "start 3"], "Dave's cave", True)
    src = _rt()
    read = src[src.index("static int race_read("):]
    read = read[:read.index("\n}\n")]
    lines = [ln for ln in text.splitlines() if not ln.startswith("#")]
    words = {ln.split()[0] for ln in lines}
    assert words == {"row", "gfx", "family", "name", "players", "type", "start", "only"}
    assert all('str_starts(l, "%s ")' % w in read for w in words - {"only"}) and 'str_eq(l, "only")' in read
    assert "name DAVES CAVE" in lines and "family godzilla" in lines and "gfx duel.padgfx" in lines
    assert "name" not in DU.cfg_text(1, "godzilla", [], "")


@pytest.mark.parametrize("typed,shown", [("Dave's Cave", "DAVES CAVE"), ("  lower   room ", "LOWER ROOM"), ("", ""), (None, ""),
                                         ("Kühl & Söhne", "KUHL SOHNE"), ("x" * 40, "X" * 16), ("日本", ""),
                                         ("No. 1", "NO. 1"), ("a\nrow 0x1", "A ROW 0X1")])
def test_a_name_is_what_the_screen_can_show(typed, shown):
    assert DU.clean_name(typed) == shown and len(shown) <= DU.NAME_MAX


def test_the_longest_words_fit_the_runtime_and_its_letters(tmp_path):
    src = _rt()
    part = src[src.index("PAD-2600: the duel's words"):src.index("static void race_tick(void)\n{")]
    part = re.sub(r'\bsay\((?:"[^"]*"|[^;"])*\);', "", part)
    part = part.replace('why = "more than one player"', "")         # the log's only
    feed = part.index("/* PAD-2725: the duel as the score feed says it")                 # posted, never on the screen
    part = part[:feed] + part[part.index("\n}\n", part.index("static void duel_post_tick", feed)):]
    said = "".join(re.sub(r"%\w+", "", w) for w in re.findall(r'"([^"]*)"', part))
    assert "WANTS A DUEL" in said and not set(said) - set(DU.CHARS)
    name = "W" * DU.NAME_MAX
    for text, room in (("WAITING FOR %s" % name, 64), ("WAITING FOR %s  999,999,999,999" % name, 64),
                       ("999,999,999,999 AHEAD OF %s" % name, 64), ("%s HAS 999,999,999,999" % name, 48),
                       ("%s  999,999,999,999" % name, 48), ("%s IS DONE" % name, 48)):
        assert len(text) < room
    DU.write_font(str(tmp_path / DU.FONT_NAME))
    assert (tmp_path / DU.FONT_NAME).stat().st_size < 2 << 20


def test_the_card_gets_the_settings_the_name_and_the_letters(tmp_path, monkeypatch):
    class Setting:
        live, where = 0x2000, "GAME ADJUSTMENTS"

    project = tmp_path / "p"
    project.mkdir()
    DU.save_name(str(project), "Garage")
    assert DU.load_name(str(project)) == "GARAGE"
    menu = E._DuelMenu(lambda *a: None, ("jaws", ["players 0x1 0x2"]), DU.load_name(str(project)))
    menu.setting = Setting
    work = tmp_path / "w"
    work.mkdir()
    cfg = E._duel_cfg(menu, str(work), lambda *a: None)
    text = open(cfg).read()
    assert sorted(os.listdir(work)) == [DU.CFG_NAME, DU.FONT_NAME] and "family jaws\n" in text and "name GARAGE\n" in text
    assert "duel_file" in MW.ModePlan.__dataclass_fields__
    DU.save_name(str(project), "")
    assert DU.load_name(str(project)) == ""


def test_a_pro_and_an_le_are_one_title():
    assert "MP.title_family(" in inspect.getsource(DU.facts)


def test_a_game_that_cannot_be_followed_is_said(monkeypatch):
    with pytest.raises(ValueError, match="does not know this title"):
        DU.facts(b"", None)
    said = []
    monkeypatch.setattr(E, "_game_program_path", lambda r, c: ("", None))
    assert E._duel_job(None, "", lambda: False, lambda m, *a: said.append(m)) is None
    assert "DUEL could not be added to the operator menu (the game's program was not found" in said[0]


def test_every_copier_knows_the_files():
    for rel in ("modes/cardmodes.sh", "modes/tryit.sh"):
        with open(os.path.join(ROOT, "tools", "spike2_emu", rel), encoding="utf-8") as f:
            text = f.read()
        assert text.count("duel.cfg") == text.count("race.cfg") and text.count("duel.padgfx") == text.count("race.padgfx")
    with open(os.path.join(ROOT, "tools", "spike2_emu", "modes", "cardmodes.sh"), encoding="utf-8") as f:
        gate = next(ln for ln in f if ln.startswith('if [ ! -f "$S/game.port" ]'))
    assert '"$DUELROW" = 0' in gate                         # a card with nothing but the row still gets its runtime
    with open(os.path.join(ROOT, "tools", "spike2_emu", "mode_install.py"), encoding="utf-8") as f:
        text = f.read()
    assert text.count('"duel.cfg"') == 2 and '"duel.padgfx"' in text
