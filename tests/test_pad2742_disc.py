"""PAD-2742: the spinning disc in the playfield (The Beatles' record, the Turtles' pizza) and the magnet under it, turned by
a mode (pm_disc) and by the Spin the disc block.

The runtime's section lifted verbatim and run on the host against a stub of each game's disc; the pulsed hold's limits; the
four ports' lines; the block, its checks and its code."""
import pathlib
import re

import pytest

from pinball_decryptor.plugins.stern import block_modes as BM
from pinball_decryptor.plugins.stern import mode_project as MP
from tests.test_spike2_mode_roster import _host_run, _lift

ROOT = pathlib.Path(__file__).resolve().parents[1]
SDK = ROOT / "tools" / "spike2_emu" / "modes" / "sdk"
RUNTIME = SDK / "pad_mode_runtime.c"
PORTS = sorted((SDK / "ports").glob("*.port"))
DISC = {"beatles-1.29": 1, "turtles_le-1.59": 2, "turtles_pro-1.58": 1, "turtles_pro-1.59": 1}


def _section(src):
    a = src.index("/* ---- PAD-2742: the spinning disc")
    return src[a:src.index("/* ---- PAD-1406: the flippers, for a mode that is the whole game", a)]


def test_the_motor_goes_through_the_games_own_call():
    src = RUNTIME.read_text(encoding="utf-8")
    sec = re.sub(r"/\*.*?\*/", "", _section(src), flags=re.S)
    for call in ("coil_fire", "magnet_send", "spare_drive"):          # no coil command of its own
        assert call not in sec, call
    assert "    disc_tick();" in src and 'disc_off("the ball ended");' in src
    hdr = (SDK / "pad_mode.h").read_text(encoding="utf-8")
    for f in ("int pm_disc_stop(const char *what);", "int pm_disc_known(void);", "int pm_disc(const char *what, "):
        assert f in hdr


HOST = r"""#include <stdio.h>
#include <string.h>
#include <stdarg.h>
#define MAP_R 1
struct pm_mode { const char *name; int runs; };
static struct pm_mode one = { "ONE", 1 };
static const struct pm_mode *current = &one;
static struct { int tilted; } og;
static unsigned long now = 1000;
static int in_game = 1, tilted, beatles, dirs = 2, program_on, adj_value, holding, spawned, no_spawn;
static unsigned char obj[0x60];
static char said[400];
static void say(const char *f, ...) { va_list ap; va_start(ap, f); vsnprintf(said, sizeof said, f, ap); va_end(ap); }
static unsigned long pm_ms(void) { return now; }
static int pm_in_game(void) { return in_game; }
static int ball_tilted(void) { return tilted; }
static int runs_now(const struct pm_mode *m) { return m && m->runs; }
static int maps_has(pm_addr a, unsigned n, int f) { return a != 0; }
static void maps_read(void) {}
static unsigned *word(void) { return (unsigned *)(obj + (beatles ? 0x44 : 8)); }
static int proc_alive(unsigned id) { return id == 337 ? program_on : id == 185 ? spawned : 0; }
static pm_addr g_get(unsigned i) { return i == 1 ? (pm_addr)(unsigned long)obj : 0; }
static int calls;
static void g_state(pm_addr o, unsigned s) { *word() = s; calls++; now += 3; }     /* a call takes its time */
static unsigned g_spawn(unsigned id, unsigned long e, unsigned fl) { if (no_spawn || fl != 0x1801) return 0; spawned = 1; return 1; }
static unsigned g_adj(unsigned i) { return i == 172 ? !adj_value : adj_value; }
static pm_addr fn(const char *n)
{
    if (!strcmp(n, "proc_exists")) return 1;
    if (!strcmp(n, "adjustment")) return (pm_addr)(unsigned long)g_adj;
    if (!beatles) return !strcmp(n, "disc_get") ? (pm_addr)(unsigned long)g_get
                       : !strcmp(n, "disc_state") ? (pm_addr)(unsigned long)g_state : 0;
    return !strcmp(n, "disc_spawn") ? (pm_addr)(unsigned long)g_spawn : !strcmp(n, "disc_proc") ? 1 : 0;
}
static pm_addr data(const char *n) { return beatles && !strcmp(n, "disc_motor") ? (pm_addr)(unsigned long)obj : 0; }
static long pm_port_value(const char *n, long d)
{
    if (!strcmp(n, "disc_dirs")) return beatles ? 1 : dirs;
    if (!strcmp(n, "disc_cw")) return 2;
    if (!strcmp(n, "disc_ccw")) return 3;
    if (!strcmp(n, "disc_on_adj")) return beatles ? d : 172;
    if (!strcmp(n, "disc_off_adj")) return beatles ? 182 : d;
    if (!strcmp(n, "disc_proc_id")) return beatles ? 185 : d;
    if (!strcmp(n, "disc_proc_flags")) return beatles ? 0x1801 : d;
    return d;
}
static const char *pm_port_text(const char *n) { return !strcmp(n, "disc_magnet") ? "mag" : beatles ? 0
                                                       : !strcmp(n, "disc_still") ? "3 4" : "337"; }
struct held_coil { const char *name; };
static struct held_coil mag = { "mag" };
static struct held_coil *coil_named(const char *n) { return n && !strcmp(n, "mag") ? &mag : 0; }
static void coil_let_go(struct held_coil *c, const char *w) { holding = 0; }
static int pm_coil_holding(const char *n) { return holding; }
static unsigned train_part(unsigned ms) { return ms < 100u ? 100u : ms > 5000u ? 5000u : ms; }
#define TRAIN_PART_MS 5000u
static unsigned m_ms, m_on, m_off;
static int coil_ask(const char *n, unsigned ms, unsigned on, unsigned off)
{ m_ms = ms; m_on = on; m_off = off; holding = 1; return 1; }
"""

MAIN = r"""
static void show(const char *t) { printf("%s: s%u m%d %s\n", t, *word(), holding, said); said[0] = 0; }
static void later(unsigned long d)
{
    while (d) {                                   /* 16 ms at a time, the Beatles' process counting down beside us */
        unsigned long n = d < 16 ? d : 16;
        now += n; d -= n;
        if (beatles && spawned) { if (*word()) --*word(); if (!*word()) spawned = 0; }
        disc_tick();
    }
}
static unsigned long turning(unsigned long most)          /* ms until the motor is off */
{ unsigned long t = 0; while (t < most && *word() > !beatles) { later(16); t += 16; } return t; }
int main(void)
{
    *word() = 1;
    pm_disc("disc", "cw", 2000, 0, 0); show("cw");
    printf("ran %lu\n", turning(9000)); show("time up");
    later(1000);
    pm_disc("disc", "ccw", 2000, 0, 0); show("ccw"); later(500);
    pm_disc("disc", "cw", 1000, 0, 0); show("turned round"); later(200); show("resting"); later(300); show("other way");
    pm_disc_stop("disc"); show("stopped"); later(60000);
    pm_disc("magnet", "", 3000, 300, 200); show("magnet only"); printf("magnet %u %u %u\n", m_ms, m_on, m_off);
    pm_disc_stop("both"); show("magnet stopped");
    pm_disc("both", "", 4000, 0, 0); show("both"); pm_disc_stop("magnet"); show("magnet off, disc on");
    one.runs = 0; later(16); show("mode ended"); one.runs = 1; later(60000);
    pm_disc("disc", "cw", 1000, 300, 200); { int n = 0, was = 1, i; calls = 0;
        for (i = 0; i < 100; i++) { later(16); if ((int)(*word() > 1) != was) n++; was = *word() > 1; }
        printf("pulses %d\n", n); } show("pulses over"); later(60000);
    pm_disc("disc", "cw", 99999, 0, 0); printf("longest %lu\n", turning(99999)); show("30 s");
    printf("needs rest %d\n", pm_disc("disc", "cw", 1000, 0, 0)); show("rests"); later(31000);
    pm_disc("disc", "cw", 5000, 0, 0); later(100); program_on = 1; *word() = 3; later(16); show("game takes it");
    later(1000); program_on = 0; *word() = 1; later(16); show("after the game's other way"); later(450); show("goes on");
    printf("left %lu\n", turning(9000)); show("over"); later(9000); program_on = 1; *word() = 3;
    printf("while game has it %d\n", pm_disc("disc", "cw", 1000, 0, 0)); show("waits"); later(1100); show("kept");
    program_on = 0; *word() = 1; later(50); show("not later");
    later(1000); pm_disc("both", "cw", 5000, 0, 0); tilted = 1; later(16); show("tilt"); tilted = 0; later(9000);
    pm_disc("both", "cw", 5000, 0, 0); disc_off("the ball ended"); show("ball"); later(9000);
    program_on = 1; *(unsigned *)(obj + 0x14) = 3;       /* the program that holds it still, all through a game */
    printf("while it is held still %d\n", pm_disc("disc", "cw", 1000, 0, 0)); later(500); show("still program");
    *(unsigned *)(obj + 0x14) = 5; *word() = 1; later(16); show("another program"); *word() = 1;
    program_on = 0; *(unsigned *)(obj + 0x14) = 0; later(9000);
    pm_disc("both", "cw", 5000, 0, 0); in_game = 0; later(16); show("game over"); in_game = 1; later(9000);
    adj_value = 1; printf("operator off %d\n", pm_disc("disc", "cw", 1000, 0, 0)); show("menu"); adj_value = 0;

    beatles = 1; memset(&disc, 0, sizeof disc); memset(obj, 0, sizeof obj); now += 60000;
    printf("known %d\n", pm_disc_known());
    pm_disc("disc", "cw", 2000, 0, 0); show("b spin"); printf("b ran %lu\n", turning(9000)); show("b time up"); later(9000);
    pm_disc("disc", "", 5000, 0, 0); later(500); *word() += 90; later(16); show("b game adds");
    printf("b left %d\n", *word() > 80 && *word() <= 90); later(64); show("b still the game's");
    printf("b counted %d\n", *word() > 80 && *word() <= 86); later(1360); show("b goes on"); while (*word()) later(16); later(9000);
    *word() = 200; spawned = 1; printf("b game has it %d\n", pm_disc("disc", "", 1000, 0, 0)); show("b refused");
    *word() = 0; spawned = 0; later(9000); no_spawn = 1; printf("b no process %d\n", pm_disc("disc", "", 1000, 0, 0));
    printf("b word %u\n", *word());
    adj_value = 1; printf("b operator off %d\n", pm_disc("disc", "", 1000, 0, 0));
    return 0;
}
"""


def test_the_section_on_the_host(tmp_path):
    out = _host_run(tmp_path, HOST + _section(RUNTIME.read_text(encoding="utf-8")) + MAIN, flags=("-no-pie",))
    lines = out.splitlines()
    got = dict(ln.split(": ", 1) for ln in lines if ": s" in ln)
    val = {ln.rsplit(" ", 1)[0]: int(ln.rsplit(" ", 1)[1]) for ln in lines if re.match(r"[a-z0-9 ]+ -?\d+$", ln)}
    assert got["cw"].startswith("s2 m0") and "2000 ms, clockwise" in got["cw"]
    assert 1980 <= val["ran"] <= 2032
    assert got["time up"].startswith("s1") and "its time is up" in got["time up"]
    assert got["ccw"].startswith("s3") and "counterclockwise" in got["ccw"]
    assert got["turned round"].startswith("s1") and got["resting"].startswith("s1") and got["other way"].startswith("s2")
    assert got["stopped"].startswith("s1")
    assert got["magnet only"].startswith("s1 m1") and "magnet 3000 300 200" in lines
    assert got["magnet stopped"].startswith("s1 m0")
    assert got["both"].startswith("s2 m1") and got["magnet off, disc on"].startswith("s2 m0")
    assert got["mode ended"].startswith("s1 m0")
    assert val["pulses"] == 3 and got["pulses over"].startswith("s1")      # off, on, off inside one second
    assert 29900 <= val["longest"] <= 30100
    assert val["needs rest"] == 0 and "rests" in got["rests"]
    assert got["game takes it"].startswith("s3") and "ONE waits" in got["game takes it"]
    assert val["while game has it"] == 1 and got["waits"].startswith("s3") and "ONE waits" in got["waits"]
    assert got["kept"].startswith("s3") and "all that time" in got["kept"] and got["not later"].startswith("s1")
    assert got["after the game's other way"].startswith("s1") and got["goes on"].startswith("s2")
    assert 3200 <= val["left"] <= 3500 and got["over"].startswith("s1")      # what was left of its 5 s
    for t in ("tilt", "ball", "game over"):
        assert got[t].startswith("s1 m0"), t
    assert val["while it is held still"] == 1 and got["still program"].startswith("s2")     # it leaves the disc free
    assert got["another program"].startswith("s1") and "ONE waits" in got["another program"]
    assert val["operator off"] == 0 and "switched off" in got["menu"]
    assert val["known"] == 1 and 1950 <= val["b ran"] <= 2032 and got["b time up"].startswith("s0")
    assert "ONE waits" in got["b game adds"] and val["b left"] == 1
    assert got["b still the game's"].endswith("m0 ") and val["b counted"] == 1 and "the game let go" in got["b goes on"]
    assert val["b game has it"] == 1 and val["b no process"] == 0 and val["b word"] == 0 and val["b operator off"] == 0


def test_a_pulsed_magnet_spends_no_more_than_its_longest_hold(tmp_path):
    src = RUNTIME.read_text(encoding="utf-8")
    out = _host_run(tmp_path, "#include <stdio.h>\n" + "\n".join(re.findall(r"^#define (?:MAGNET|TRAIN)_.*$", src, re.M)) + "\n"
                    + re.search(r"^struct magnet_cmd \{.*?\};", src, re.M | re.S).group(0) + "\n"
                    + "".join(_lift(src, "static unsigned %s(" % f) + "\n" for f in ("train_part", "train_ms")) + r"""
int main(void)
{
    struct magnet_cmd top = { 255, 48, 50, 4952 }, one = { 255, 48, 50, 252 }, all = { 255, 300, 0, 0 };
    printf("%u %u %u\n", train_part(1), train_part(300), train_part(99999));
    printf("%u %u %u %u\n", train_ms(3000, 300, 200, &one, &top), train_ms(99999, 300, 300, &one, &top),
           train_ms(30000, 300, 100, &all, &top), train_ms(30000, 100, 5000, &all, &top));
    return 0;
}
""")
    a, b = (list(map(int, ln.split())) for ln in out.splitlines())
    assert a == [100, 300, 5000]
    assert b[0] == 3000 and all(v <= 30000 for v in b)
    heat = 255 * 48 + 50 * 4952
    assert (b[2] // 400 + 1) * 255 * 300 <= heat + 255 * 300


@pytest.mark.parametrize("path", PORTS, ids=lambda p: p.stem)
def test_only_the_machines_with_a_disc_say_so(path):
    text = path.read_text(encoding="utf-8")
    assert bool(re.search(r"^(?:site|data|value|text) disc_", text, re.M)) == (path.stem in DISC)
    if path.stem not in DISC:
        return
    coil = re.search(r"^text disc_magnet\s+(\S+)", text, re.M).group(1)
    assert re.search(r"^text held_coils\s+.*\b%s\b" % coil, text, re.M)
    assert bool(re.search(r"^value disc_dirs\s+2\b", text, re.M)) == (DISC[path.stem] == 2)
    assert len(re.findall(r"^value disc_(?:on|off)_adj\s+\d+", text, re.M)) == 1
    if path.stem.startswith("turtles"):                 # one of its programs runs all through a game: the still ones
        assert re.search(r"^text disc_procs\s+\d+\s*$", text, re.M) and re.search(r"^text disc_still\s+3 4\s*$", text, re.M)
    else:                                               # its RECORD MAGNET is 0 to 2, and 0 is off
        assert re.search(r"^value record_magnet_on_adj\s+183\b", text, re.M)
    for site in ("proc_exists", "proc_create", "proc_sleep", "adjustment", "coil_fire"):
        assert re.search(r"^site %s\s" % site, text, re.M), site


def _program(*blocks, hat=None):
    p = BM.normalize({"name": "X", "scripts": []})
    p["scripts"] = [{"hat": hat or {"kind": "mode_start"}, "do": list(blocks)}]
    return p


def _spin(**kw):
    n = lambda v: {"k": "num", "v": v}                                                     # noqa: E731
    b = {"op": "disc", "to": "run", "what": "both", "dir": "", "ms": n(5000), "pulse": "steady", "on": n(500), "off": n(500)}
    b.update({k: n(v) if isinstance(v, int) else v for k, v in kw.items()})
    return b


def _said(program, disc=True):
    return [t for t in BM.problems(program, disc=disc) if "disc" in t]


def test_the_block():
    stop = {"op": "disc", "to": "stop", "what": "magnet"}
    assert _said(_program(_spin(), stop)) == []
    assert "has not got" in _said(_program(_spin()), disc=False)[0]
    assert "100 to 30000 ms" in _said(_program(_spin(ms=40000)))[0]
    assert _said(_program(_spin(on=20))) == []                                             # not used while steady
    assert "pulses on for 100 to 5000 ms" in _said(_program(_spin(pulse="pulses", on=20)))[0]
    assert _said(_program(_spin(what="all"))) and _said(_program(_spin(dir="up")))
    assert any("only while the mode runs" in str(x) for x in BM._note_pairs(_program(_spin(), hat={"kind": "mode_end"})))
    c = BM.to_c(_program(_spin(), _spin(what="disc", dir="ccw", pulse="pulses", on=300), stop), "x")
    assert 'if (run.on && !pm_disc("both", "", (5000LL), 0, 0))' in c
    assert '!pm_disc("disc", "ccw", (5000LL), (300LL), (500LL))' in c
    assert 'if (run.on) pm_disc_stop("magnet");' in c


def test_a_profile_knows_its_disc():
    P = MP.profiles()
    assert {k: p.disc_dirs for k, p in P.items() if p.disc_dirs} == {
        re.sub(r"[-.]", "_", k): v for k, v in DISC.items()}
    assert BM.card_checks(P["turtles_le_1_59"])["disc"] is True
    assert BM.card_checks(P["foo_fighters_le_1_05"])["disc"] is False
