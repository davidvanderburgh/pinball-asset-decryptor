"""PAD-2714: a phone's music through the game's own sound cards (pad_mode_runtime.c "the machine as a speaker"). The whole
section but its arming is lifted verbatim and run against two pretend cards, a pretend phone and a pretend game, each on
a clock of its own; a nap of the section's thread is what makes their time pass."""
import pathlib

import pytest

from tests import test_spike2_mode_roster as R

ROOT = pathlib.Path(__file__).resolve().parents[1]
RUNTIME = ROOT / "tools" / "spike2_emu" / "modes" / "sdk" / "pad_mode_runtime.c"

MAIN = r"""
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <setjmp.h>
#define O_WRONLY 1
#define O_CREAT 0100
#define open w_open
#define read w_read
#define write w_write
#define close w_close
#define dlsym w_dlsym
int w_open(const char *, int, ...);
long w_read(int, void *, unsigned long);
long w_write(int, const void *, unsigned long);
int w_close(int);
struct mset_ts { long s, ns; };
typedef int (*mset_nap_fn)(const struct mset_ts *, struct mset_ts *);
static mset_nap_fn mset_nap;
static struct { int on, only; unsigned start; char fifo[64], state[64]; int screen; } mspk = { 1, 1, 7, "FIFO", "STATE" };
static unsigned long now_ms = 1000;
static unsigned player;
static int held_start;
static int menu;                                /* the operator menu is open, over attract */
static unsigned long pm_ms(void) { return now_ms; }
/* the game's word for what it is doing: 0x10 attract, 0 in play */
static int pm_port_value(const char *n, int d) { (void)n; return d; }
extern void *mmap(void *, unsigned long, int, int, int, long);
static pm_addr data(const char *n)
{
    static unsigned short *mask;                /* low in memory: an address of the game's has 32 bits */
    (void)n;
    if (!mask) mask = mmap(0, 4096, 3, 0x02 | 0x20 | 0x40, -1, 0);
    *mask = (player ? 0 : 0x10) | (menu ? 0x100 : 0);
    return (pm_addr)(unsigned long)mask;
}
static int switch_held(unsigned id) { return id == 7 && held_start; }
static void note_thread(const char *n, int *said) { (void)n; (void)said; }
static int str_starts(const char *s, const char *p) { return !strncmp(s, p, strlen(p)); }
#define say(...) (printf("# %lu ", now_ms), printf(__VA_ARGS__), printf("\n"))
void *dlsym(void *h, const char *n) { (void)h; (void)n; return 0; }

/* the cards */
#define BUF 3528
#define KEPT 4000000
struct card { short q[BUF * 2]; unsigned n; int state; double owed, rate; short *out; unsigned outn; int dry; };
static struct card card[2];                     /* state: 0 closed, 1 prepared, 2 runs, 3 ran dry */
static unsigned rate_said = 44100;
static int unlocked, wide, blocked;
#define LOCKED() do { if (!mspk_lock_word) unlocked++; } while (0)
static long c_writei(void *p, const void *b, unsigned long n);
static long c_avail(void *p);
static long (*hl_next_writei)(void *, const void *, unsigned long) = c_writei;
static long (*hl_next_avail)(void *) = c_avail;
static void *nm_lib(const char *n);
static int followed;                            /* times the music screen was told where the card is */

@SECTION@

static long c_avail(void *p)
{
    struct card *c = p;
    LOCKED();
    return c->state == 3 ? -32 : (long)(BUF - c->n);
}
static long c_writei(void *p, const void *b, unsigned long n)
{
    struct card *c = p;
    LOCKED();
    if (c->state == 3) return -32;
    if (n > BUF - c->n) { blocked++; n = BUF - c->n; }
    memcpy(c->q + 2 * c->n, b, n * 4);
    c->n += (unsigned)n;
    if (n) c->state = 2;
    return (long)n;
}
static int c_prepare(void *p) { LOCKED(); ((struct card *)p)->state = 1; ((struct card *)p)->n = 0; return 0; }
static int c_close(void *p) { LOCKED(); ((struct card *)p)->state = 0; return 0; }
static int c_open(void **p, const char *n, int s, int m)
{ (void)s; (void)m; *p = &card[strstr(n, "center") != 0]; ((struct card *)*p)->state = 1; return 0; }
static int p_now(void *p, void *q) { (void)p; (void)q; return 0; }
static int p_rate(const void *q, unsigned *v, int *d) { (void)q; (void)d; *v = rate_said; return 0; }
static int p_ch(const void *q, unsigned *v) { (void)q; *v = 2; return 0; }
static int p_fmt(const void *q, int *v) { (void)q; *v = 2; return 0; }
static int p_buf(const void *q, unsigned long *v) { (void)q; *v = BUF; return 0; }
static void *nm_lib(const char *n)
{
    return strstr(n, "current") ? (void *)p_now : strstr(n, "rate") ? (void *)p_rate : strstr(n, "channels") ? (void *)p_ch
         : strstr(n, "format") ? (void *)p_fmt : (void *)p_buf;
}

/* the phone: a tone, handed over in packets that are cut anywhere */
static unsigned char pipe_b[1 << 20];
static unsigned pipe_n;
static int phone, fifo_there = 1, fifo_opened, cut;
static double phone_rate = 44100, phone_owed;
static unsigned long phone_t;
/* a tone of 441 Hz, so it repeats every 100 frames */
static short tone(unsigned t)
{
    double x = ((int)(t % 100) - 50) * 6.283185307179586 / 100, y = x, sum = x;
    int i;
    for (i = 1; i < 14; i++) sum += y *= -x * x / (2 * i * (2 * i + 1));
    return (short)(-16000 * sum);
}
static void phone_sends(void)
{
    for (phone_owed += phone ? phone_rate / 100 : 0; phone_owed >= 352; phone_owed -= 352) {
        int i;
        for (i = 0; i < 352; i++, phone_t++) {
            short v[2];
            v[0] = v[1] = tone((unsigned)phone_t);
            if (pipe_n + 4 <= sizeof pipe_b) { memcpy(pipe_b + pipe_n, v, 4); pipe_n += 4; }
        }
    }
}
int w_open(const char *n, int f, ...)
{
    (void)f;
    if (!strcmp(n, "FIFO")) { if (!fifo_there) return -1; fifo_opened++; return 5; }
    return 6;
}
int w_close(int fd) { (void)fd; return 0; }
long w_read(int fd, void *b, unsigned long n)
{
    unsigned long m = pipe_n;
    if (fd != 5 || !m) return -1;
    if (m > n) m = n;
    if (cut && m > 7) m -= (unsigned)(cut++ % 4);
    memcpy(b, pipe_b, m);
    memmove(pipe_b, pipe_b + m, pipe_n - m);
    pipe_n -= (unsigned)m;
    return (long)m;
}
static char state_file[64];
long w_write(int fd, const void *b, unsigned long n)
{ if (fd == 6 && n < sizeof state_file) { memcpy(state_file, b, n); state_file[n] = 0; } return (long)n; }

/* the game: its thread writes blocks of 200 to both cards while something sounds, and nothing else */
static int game, game_level = 3000, game_bad;
static unsigned game_t;
static void game_writes(void)
{
    int turns;
    for (turns = 0; game && turns < 40; turns++) {
        short b[400];
        long r;
        int i, k;
        mspk_lock(); r = hl_next_avail(&card[1]); mspk_unlock();
        if (r >= 0 && r < 200) return;
        for (i = 0; i < 200; i++, game_t++) b[2 * i] = b[2 * i + 1] = (short)(game_level + game_t % 8);
        for (k = 1; k >= 0; k--) {
            for (;;) {
                unsigned before = card[k].n;
                mspk_lock(); r = mspk_write(&card[k], b, 200); mspk_unlock();
                if (r != -32) {
                    if (r > 0 && mspk_held && !mspk_play && memcmp(card[k].q + 2 * before, b, (unsigned long)r * 4)) game_bad++;
                    break;
                }
                mspk_prepare(&card[k]);
            }
        }
    }
}

static void cards_play(void)
{
    int k;
    for (k = 0; k < 2; k++) {
        struct card *c = &card[k];
        unsigned n;
        c->owed += c->rate / 100;
        n = (unsigned)c->owed;
        c->owed -= n;
        if (c->state == 2) {
            unsigned m = n < c->n ? n : c->n;
            memcpy(c->out + 2 * c->outn, c->q, m * 4);
            memmove(c->q, c->q + 2 * m, (c->n - m) * 4);
            c->n -= m;
            if (m < n) { c->state = 3; c->dry++; memset(c->out + 2 * (c->outn + m), 0, (n - m) * 4); }
        } else memset(c->out + 2 * c->outn, 0, n * 4);
        c->outn += n;
    }
}

static jmp_buf over;
static unsigned long until;
static void (*script)(unsigned long t);
static int greedy, kept_out;                    /* the game sits in a write, the lock its own, whenever the thread looks */
static int w_nap(const struct mset_ts *a, struct mset_ts *b)
{
    (void)a; (void)b;
    if (kept_out) { mspk_unlock(); kept_out = 0; }
    now_ms += 10;
    if (script) script(now_ms - 1000);
    phone_sends();
    game_writes();
    cards_play();
    if (now_ms >= until) longjmp(over, 1);
    if (greedy && mspk_play) { mspk_lock(); kept_out = 1; }
    return 0;
}

static void begin(void)
{
    void *p;
    int k;
    mspk_next_open = c_open; mspk_next_close = c_close; mspk_next_prepare = c_prepare; mspk_next_drain = c_prepare;
    mset_nap = w_nap;
    for (k = 0; k < 2; k++) { card[k].out = calloc(KEPT, 4); if (!card[k].rate) card[k].rate = 44100; }
    mspk_open(&p, "sysdefault:CARD=sgtl5000main", 0, 0); mspk_prepare(p);
    mspk_open(&p, "sysdefault:CARD=sgtl5000center", 0, 0); mspk_prepare(p);
}
static void run_to(unsigned long ms) { until = 1000 + ms; if (!setjmp(over)) mspk_loop(0); }

static int peak(int k, unsigned a_ms, unsigned b_ms)
{
    unsigned i;
    int p = 0;
    for (i = a_ms * 441 / 10; i < b_ms * 441 / 10; i++) if (abs(card[k].out[2 * i]) > p) p = abs(card[k].out[2 * i]);
    return p;
}
static int jump(int k, unsigned a_ms, unsigned b_ms)      /* the largest step between two samples: a click is one */
{
    unsigned i;
    int p = 0;
    for (i = a_ms * 441 / 10; i < b_ms * 441 / 10; i++) {
        int d = abs(card[k].out[2 * i + 2] - card[k].out[2 * i]);
        if (d > p) p = d;
    }
    return p;
}
static unsigned last_sound(int k)                          /* ms */
{
    unsigned i = card[k].outn;
    while (i && !card[k].out[2 * i - 2]) i--;
    return i * 10 / 441;
}
char s_mid[64], s_a[64], s_b[64];
@SCRIPT@
int main(void)
{
    @RUN@
    printf("faults %d %d\n", unlocked, blocked);
    return 0;
}
"""


def _run(tmp_path, script, run):
    src = RUNTIME.read_text(encoding="utf-8")
    a = src.index("#define MSPK_RING ")
    section = src[a:src.index("static void mspk_arm(void)\n{", a)]
    b = section.index("/* ---- PAD-2802: the music screen")     # its picture: tests/test_pad2802_bluetooth_speaker.py
    section = (section[:b] + "static int gfx_armed;\nstatic int gfx_arm(void) { return 1; }\n"
               "static void mvz_follow(unsigned long ms) { (void)ms; followed++; }\n\n" + section[section.index("static void *mspk_loop(", b):])
    out = R._host_run(tmp_path, MAIN.replace("@SECTION@", section).replace("@SCRIPT@", script).replace("@RUN@", run),
                      flags=("-g", "-O1", "-fsanitize=address,undefined", "-fno-sanitize-recover=all",
                             "-Wno-builtin-declaration-mismatch"))
    assert "faults 0 0" in out, out                 # no call on a card without the lock, none that would have waited
    return out


def _vals(out, tag):
    return [int(v) for v in next(ln for ln in out.splitlines() if ln.startswith(tag + " ")).split()[1:]]


@pytest.mark.parametrize("phone,main,centre", [(44100, 44100, 44100), (44113, 44100, 44091), (44087, 44096, 44109)])
def test_music_plays_whole_on_three_clocks_that_disagree(tmp_path, phone, main, centre):
    out = _run(tmp_path, "static void s(unsigned long t) { phone = t >= 500; }", f"""
        card[0].rate = {main}; card[1].rate = {centre}; phone_rate = {phone}; cut = 1; script = s;
        begin(); run_to(80000);
        printf("dry %d %d\\n", card[0].dry, card[1].dry);
        printf("early %d\\n", peak(0, 0, 500));
        printf("peak %d %d\\n", peak(0, 2000, 79000), peak(1, 2000, 79000));
        printf("jump %d %d\\n", jump(0, 1000, 79000), jump(1, 1000, 79000));
        printf("fill %d\\n", (int)(mspk_wr - mspk_card[0].pos));
        printf("apart %d\\n", abs((int)(mspk_card[0].pos - card[0].n) - (int)(mspk_card[1].pos - card[1].n)));
        printf("state %c\\n", state_file[0]);""")
    assert _vals(out, "dry") == [0, 0]                          # never a gap
    assert _vals(out, "early") == [0]
    assert all(15800 < p <= 16000 for p in _vals(out, "peak"))
    assert all(j < 1100 for j in _vals(out, "jump")), out       # the tone's own steepest step is 1005: no click
    assert 10000 < _vals(out, "fill")[0] < 17000
    assert _vals(out, "apart")[0] < 250, out                    # the two speakers are within 6 ms
    assert "state 1" in out


def test_start_stops_the_music_and_the_game_is_left_alone(tmp_path):
    out = _run(tmp_path, """
        static void s(unsigned long t)
        {
            phone = t >= 500 && t < 12000;
            held_start = t >= 5000 && t < 5100;
            if (t == 5300) game = 1;
            if (t == 6000) player = 1;
            if (t == 4990) strcpy(s_a, state_file);
            if (t == 5010) strcpy(s_mid, state_file);
            if (t == 20000) { player = 0; game = 0; }
            if (t == 24900) strcpy(s_b, state_file);
        }""", """
        script = s; begin(); run_to(5290);
        printf("quiet %d %d\\n", peak(0, 5160, 5280), peak(1, 5160, 5280));
        printf("jump %d %d\\n", jump(0, 4500, 5280), jump(1, 4500, 5280));
        run_to(26000);
        printf("game %d %d %d\\n", peak(0, 5400, 19900), peak(1, 5400, 19900), game_bad);
        printf("after %d\\n", peak(0, 20200, 25900));
        printf("states %c %c %c %c\\n", s_a[0], s_mid[0], s_b[0], state_file[0]);""")
    assert _vals(out, "quiet") == [0, 0]                        # gone 160 ms after the press
    assert all(j < 1100 for j in _vals(out, "jump")), out       # and faded, not cut
    assert _vals(out, "game") == [3007, 3007, 0]                # the game's own samples and nothing on top
    assert _vals(out, "after") == [0]                           # what the phone sent meanwhile is not played later
    assert "states 1 0 0 1" in out                              # on offer, not in a game, again 5 s after it


def test_a_press_that_starts_no_game_gives_the_speaker_back(tmp_path):
    out = _run(tmp_path, "static void s(unsigned long t) { held_start = t >= 2000 && t < 2100;"
                         " if (t == 31000) strcpy(s_a, state_file); }",
               'script = s; begin(); run_to(33000); printf("states %c %c\\n", s_a[0], state_file[0]);')
    assert "states 0 1" in out


def test_the_operator_menu_stops_the_music(tmp_path):
    """Spike 3's Guided Setup and operator menu sat unseen under the music screen: Start then did nothing (PAD-2799)."""
    out = _run(tmp_path, "static void s(unsigned long t) { menu = t >= 5000 && t < 9000; phone = t >= 500; }", """
        script = s; begin(); run_to(18000);
        printf("playing %d\\n", peak(0, 2000, 4900));
        printf("menu %d\\n", peak(0, 5200, 13500));
        printf("back %d\\n", peak(0, 15000, 17900));""")
    assert _vals(out, "playing")[0] > 15000
    assert _vals(out, "menu") == [0]
    assert _vals(out, "back")[0] > 15000


def test_spike_3_hooks_the_switch_it_watches():
    """switch_held reads only records the drain's hook has seen: without the hook a press of Start went unnoticed."""
    src = RUNTIME.read_text(encoding="utf-8")
    arm = src[src.index("static void mspk_arm(void)\n{"):]
    arm = arm[:arm.index("\n}\n")]
    assert "edge_hook(e)" in arm and "!edge_hooked" in arm


def test_a_sound_of_the_games_in_attract_is_heard_over_the_music(tmp_path):
    out = _run(tmp_path, "static void s(unsigned long t) { phone = t >= 500; game = t >= 4000 && t < 6000; }", """
        game_level = 8000; script = s; begin(); run_to(9000);
        printf("under %d %d\\n", peak(0, 4300, 5900), peak(1, 4300, 5900));
        printf("alone %d %d\\n", peak(0, 2000, 3900), peak(0, 6500, 8900));
        printf("dry %d %d\\n", card[0].dry, card[1].dry);""")
    assert all(15500 < p < 16100 for p in _vals(out, "under")), out     # 8000 of the game's and half of the music's 16000
    assert all(15800 < p <= 16000 for p in _vals(out, "alone")), out
    assert _vals(out, "dry") == [0, 0]


def test_the_music_screen_hears_while_the_game_never_stops_writing(tmp_path):
    """PAD-2799: on Spike 3 the game sat in its writes, the lock its own, and the speaker's thread came to nothing for 8 s:
    the screen was told of no card, showed no bars and went away"""
    out = _run(tmp_path, "static void s(unsigned long t) { phone = t >= 500; greedy = 1; }", """
        script = s; game = 1; begin(); run_to(4000);
        printf("followed %d\\n", followed);
        printf("heard %d\\n", peak(0, 2000, 3900));""")
    assert _vals(out, "followed")[0] > 100, out
    assert 10500 < _vals(out, "heard")[0] < 11500, out          # half of the music under the 3000 of the game's


def test_a_write_waits_for_room_with_the_lock_free(tmp_path):
    """PAD-2799: a Spike 3 game's write sleeps until the card has room; asleep inside the lock it kept the thread out"""
    out = _run(tmp_path, """static int naps, locked;
        static int drain_nap(const struct mset_ts *a, struct mset_ts *b)
        { (void)a; (void)b; naps++; locked += mspk_lock_word; now_ms += 2; card[0].n -= 88; return 0; }""", """
        begin(); mset_nap = drain_nap; card[0].n = BUF; card[0].state = 2;
        mspk_room(&card[0], 1764); printf("waited %d %d %u\\n", naps, locked, BUF - card[0].n);
        naps = 0; mspk_room(&card[0], 100); printf("fits %d\\n", naps);
        mspk_card[0].waits = 0; mspk_room(&card[0], 3000); printf("never %d\\n", naps);""")
    assert _vals(out, "waited") == [21, 0, 1848], out           # 21 naps of 88 frames make room for 1764
    assert _vals(out, "fits") == [0] and _vals(out, "never") == [0], out


def test_a_pause_fades_and_the_music_comes_back_fresh(tmp_path):
    out = _run(tmp_path, "static void s(unsigned long t) { phone = (t >= 500 && t < 4000) || t >= 8000; }", """
        script = s; begin(); run_to(7000);
        printf("last %u\\n", last_sound(0));
        printf("pause %d %d\\n", jump(0, 1000, 6900), jump(1, 1000, 6900));
        run_to(12000);
        printf("again %d %d\\n", peak(0, 7000, 8000), peak(0, 9000, 11900));
        printf("clean %d\\n", jump(0, 7900, 11900));""")
    assert 4000 < _vals(out, "last")[0] < 4600
    assert all(j < 1100 for j in _vals(out, "pause")), out
    assert _vals(out, "again")[0] == 0 and _vals(out, "again")[1] > 15800
    assert _vals(out, "clean")[0] < 1100


def test_a_silent_phone_touches_no_card(tmp_path):
    out = _run(tmp_path, "static void s(unsigned long t) { (void)t; }",
               'script = s; begin(); run_to(5000); printf("cards %d %d %c\\n", card[0].state, card[1].state, state_file[0]);')
    assert "cards 1 1 1" in out


def test_no_receiver_or_a_card_of_another_kind_is_not_offered(tmp_path):
    a = tmp_path / "a"
    b = tmp_path / "b"
    a.mkdir()
    b.mkdir()
    script = "static void s(unsigned long t) { if (t == 5000) fifo_there = 1; }"
    out = _run(a, script, 'fifo_there = 0; script = s; begin(); run_to(4000); printf("before %c\\n", state_file[0]);'
                          ' run_to(8000); printf("then %c\\n", state_file[0]);')
    assert "before 0" in out and "then 1" in out
    out = _run(b, "static void s(unsigned long t) { phone = t > 500; }",
               'rate_said = 48000; script = s; begin(); run_to(4000);'
               ' printf("state %c %d\\n", state_file[0], peak(0, 0, 3900));')
    assert "state 0 0" in out and "not one the music can go to" in out
