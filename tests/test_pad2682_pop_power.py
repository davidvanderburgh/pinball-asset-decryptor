"""PAD-2682: the pop bumpers softer or harder while a mode runs (pm_pop_power), through the framework's own table of pops
and the pair of calls the operator's POP BUMPER POWER goes through (`site pop_get` / `pop_set`, portpops.py).

The runtime's section lifted verbatim and run on the host against a stub of the game's table; every port's lines (and
against the game programs when they are here); the Pop bumpers block; an older build's port getting its lines at Write."""
import os
import pathlib
import re

import pytest

from pinball_decryptor.plugins.stern import block_modes as BM
from pinball_decryptor.plugins.stern import mode_project as MP
from pinball_decryptor.plugins.stern import mode_write as MW
from pinball_decryptor.plugins.stern import portpops
from tests.test_spike2_mode_roster import _host_run

ROOT = pathlib.Path(__file__).resolve().parents[1]
SDK = ROOT / "tools" / "spike2_emu" / "modes" / "sdk"
RUNTIME = SDK / "pad_mode_runtime.c"
PORTS = sorted((SDK / "ports").glob("*.port"))
ELF_DIR = pathlib.Path(os.environ.get("PAD_SPIKE2_ELF_DIR", r"C:\tmp\PAD-2655\elfs"))
NO_POPS = ("dungeons_and_dragons_", "foo_fighters_", "king_kong_")


def _section(src):
    a = src.index("/* ---- PAD-2682: the pop bumpers, softer or harder")
    return src[a:src.index("/* ---- PAD-1406: the flippers, for a mode that is the whole game", a)]


def test_it_changes_the_rule_and_never_fires_a_coil():
    src = RUNTIME.read_text(encoding="utf-8")
    sec = re.sub(r"/\*.*?\*/", "", _section(src), flags=re.S)
    for call in ("coil_fire", "proc_create", "coil_off", "spare_drive"):
        assert call not in sec, call
    assert "    pop_tick();" in src and 'pop_done("the ball ended");' in src
    hdr = (SDK / "pad_mode.h").read_text(encoding="utf-8")
    for fn in ("int pm_pop_power(const char *which, long long percent);", "int pm_pop_normal(const char *which);",
               "int pm_pop_known(void);"):
        assert fn in hdr


HOST = r"""#include <stdio.h>
#include <string.h>
#include <stdarg.h>
#define LAYERS_MAX 8
struct pm_mode { const char *name; int runs; };
static struct pm_mode one = { "ONE", 1 }, two = { "TWO", 1 };
static const struct pm_mode *current = &one;
static struct { int tilted; } og;
static unsigned long now = 1000;
static int in_game = 1, tilted, has_sites = 1;
static void say(const char *f, ...) { va_list ap; va_start(ap, f); vprintf(f, ap); va_end(ap); putchar('\n'); }
static unsigned long pm_ms(void) { return now; }
static int pm_in_game(void) { return in_game; }
static int ball_tilted(void) { return tilted; }
static int runs_now(const struct pm_mode *m) { return m && m->runs; }
static unsigned ms_of[8] = { 0, 32, 32, 32, 32 }, power_of[8] = { 0, 255, 235, 255, 255 }, writes;
static void g_get(unsigned i, unsigned char *p, unsigned short *m) { *p = power_of[i]; *m = ms_of[i]; }
static void g_set(unsigned i, unsigned p, unsigned m) { power_of[i] = p; ms_of[i] = m; writes++; }
static unsigned long fn(const char *n)
{ return !has_sites ? 0 : !strcmp(n, "pop_get") ? (unsigned long)g_get : !strcmp(n, "pop_set") ? (unsigned long)g_set : 0; }
static long pm_port_value(const char *n, long d) { return strcmp(n, "pop_rows") ? d : 4; }
static const char *pm_port_text(const char *n)
{ return strcmp(n, "pop_bumpers") ? 0 : "0x2=Left pop bumper, 0xc=Top and bottom pop bumpers"; }   /* row 4 has no name... */
"""

MAIN = r"""
static void show(const char *t)
{ printf("%s: %u %u %u %u p%u w%u\n", t, ms_of[1], ms_of[2], ms_of[3], ms_of[4], power_of[2], writes); writes = 0; }
static void later(unsigned long d) { now += d; pop_tick(); }
int main(void)
{
    printf("ms %u %u %u %u %u %u\n", pop_ms_for(32, 25), pop_ms_for(32, 100), pop_ms_for(32, 150), pop_ms_for(32, 9999),
           pop_ms_for(64, 150), pop_ms_for(8, 25));
    printf("known %d\n", pm_pop_known());
    pm_pop_power("all", 150); show("all150");
    for (int i = 0; i < 50; i++) later(10);
    show("held");
    pm_pop_power("Left pop bumper", -5); show("left");
    pm_pop_power("Left pop bumper", 100); show("too soon");
    pm_pop_power("Left pop bumper", 50); later(250); show("last asked");
    printf("bad name %d\n", pm_pop_power("Left pop", 50));
    current = &two; later(300); pm_pop_power("all", 25); show("two");
    two.runs = 0; later(300); show("two ended");
    ms_of[1] = 20; later(300); show("operator set 20");
    current = &one; pm_pop_normal("Left pop bumper"); show("left normal");
    one.runs = 0; later(1); show("one ended");
    later(1000); show("quiet");
    printf("not running %d\n", pm_pop_power("all", 50));
    one.runs = 1; pm_pop_power("all", 50); pop_done("the ball ended"); show("ball");
    now += 500; pm_pop_power("all", 50); tilted = 1; later(1); show("tilt");
    printf("tilted %d\n", pm_pop_power("all", 50)); tilted = 0;
    now += 500; pm_pop_power("all", 50); in_game = 0; later(1); show("game over");
    printf("no game %d\n", pm_pop_power("all", 50)); in_game = 1;
    has_sites = 0; printf("no sites %d %d\n", pm_pop_power("all", 50), pm_pop_known());
    return 0;
}
"""


def test_the_section_on_the_host(tmp_path):
    out = _host_run(tmp_path, HOST + _section(RUNTIME.read_text(encoding="utf-8")) + MAIN)
    got = dict(line.split(": ", 1) for line in out.splitlines() if re.match(r"[a-z0-9 ]+: \d+ \d+ \d+ \d+ p", line))
    lines = out.splitlines()
    assert lines[0] == "ms 8 32 48 48 64 8"
    assert "known 1" in lines
    assert got["all150"] == "48 48 48 32 p235 w3"                    # a row without a name is left alone; power kept
    assert got["held"] == "48 48 48 32 p235 w0"                      # no repeats while nothing changes
    assert got["left"] == "8 48 48 32 p235 w1"
    assert got["too soon"] == "8 48 48 32 p235 w0"
    assert got["last asked"] == "16 48 48 32 p235 w1"
    assert got["two"] == "8 8 8 32 p235 w3"
    assert got["two ended"] == "16 48 48 32 p235 w3"                 # the other mode's strength is back
    assert got["operator set 20"].startswith("10 48 48 32")          # 50 % of the operator's new setting
    assert got["left normal"].startswith("20 48 48 32")
    assert got["one ended"].startswith("20 32 32 32")
    assert got["quiet"] == "20 32 32 32 p235 w0"
    for t in ("ball", "tilt", "game over"):
        assert got[t].startswith("20 32 32 32"), t
    for t in ("bad name 0", "not running 0", "tilted 0", "no game 0", "no sites 0 0"):
        assert t in lines, t


@pytest.mark.parametrize("path", PORTS, ids=lambda p: p.stem)
def test_every_port_says_what_pops_it_has(path):
    text = path.read_text(encoding="utf-8")
    rows = re.findall(r"^value pop_rows\s+(\d+)\s*$", text, re.M)
    if not rows:
        pytest.skip("not a port with pop lines")
    names = portpops.parse_names("".join(re.findall(r"^text pop_bumpers\s+(.*)$", text, re.M)))
    assert len(rows) == 1
    if path.stem.startswith(NO_POPS):
        assert rows == ["0"] and not names and "pop_set" not in text
        return
    n = int(rows[0])
    assert names and n < 16
    seen = 0
    for mask, name in names:
        assert mask and not mask & 1 and not mask >> (n + 1) and not mask & seen, name
        seen |= mask
        assert name[0].isupper() and "," not in name and "=" not in name
    assert len({n for _m, n in names}) == len(names)
    assert ("site pop_get" in text) == ("site pop_set" in text)


def test_the_lines_come_from_the_programs():
    elfs = sorted(ELF_DIR.glob("*-*.Release.*.sdcard.elf"))
    if not elfs:
        pytest.skip("no game programs here")
    n = 0
    for p in elfs:
        m = re.match(r"(.+)-(\d+)_(\d+)_0\.Release", p.name)
        port = m and SDK / "ports" / ("%s-%s.%s.port" % m.groups())
        if not port or not port.exists():
            continue
        lines, why = portpops.lines(p.read_bytes())
        assert lines, (p.name, why)
        text = [" ".join(ln.split()) for ln in port.read_text(encoding="utf-8").splitlines()]
        for ln in lines:
            assert " ".join(ln.split()) in text, (p.name, ln)
        n += 1
    assert n > 40


def test_an_older_build_gets_the_calls_at_write(tmp_path):
    elf = ELF_DIR / "godzilla_pro-1_17_0.Release.8G.sdcard.elf"
    if not elf.exists():
        pytest.skip("no game program here")
    port = tmp_path / "old.port"
    port.write_text("game old\nvalue pop_rows 1\ntext pop_bumpers 0x2=Old name\nvalue other 3\n", encoding="utf-8")
    out = pathlib.Path(MW.with_pops(str(port), str(elf), str(tmp_path / "s")))
    text = out.read_text(encoding="utf-8")
    assert out != port and "site pop_set" in text and "Old name" not in text and "value other 3" in text
    assert text.count("value pop_rows") == 1
    assert MW.with_pops(str(out), str(elf), str(tmp_path / "s2")) == str(out)      # has them: as it is
    port.write_text("value pop_rows 0\n", encoding="utf-8")
    assert MW.with_pops(str(port), str(elf), str(tmp_path / "s3")) == str(port)    # none: as it is


def _program(*blocks, hat=None):
    p = BM.normalize({"name": "X", "scripts": []})
    p["scripts"] = [{"hat": hat or {"kind": "mode_start"}, "do": list(blocks)}]
    return p


def _pops_said(program, pops):
    return [t for t in BM.problems(program, pops=pops) if "pop bumper" in t]


def _set(which="all", v=150):
    return {"op": "pop_power", "which": which, "to": "set", "percent": {"k": "num", "v": v}}


def test_the_block():
    assert "pop_power" in BM.STATEMENTS
    names = ["Left pop bumper"]
    assert _pops_said(_program(_set(), {"op": "pop_power", "which": "all", "to": "normal"}), names) == []
    assert _pops_said(_program(_set("Left pop bumper", 25)), names) == []
    assert "has not got" in _pops_said(_program(_set("Top pop bumper")), names)[0]
    assert "cannot do" in _pops_said(_program(_set()), [])[0]
    for v in (24, 151, 0):
        assert "25 to 150 percent" in _pops_said(_program(_set(v=v)), names)[0]
    said = BM._note_pairs(_program(_set(), hat={"kind": "mode_end"}))
    assert any("pop bumpers change only while the mode runs" in str(x) for x in said)
    c = BM.to_c(_program(_set("Left pop bumper", 50), {"op": "pop_power", "which": "all", "to": "normal"}), "x")
    assert 'if (run.on && !pm_pop_power("Left pop bumper", (50LL))' in c and '!pm_pop_normal("all")' in c


def test_a_profile_knows_its_pops():
    P = MP.profiles()
    pro = P["godzilla_pro_1_17"]
    assert pro.pop_bumpers == ("Pop bumper",) and not pro.no_pops
    assert BM.card_checks(pro)["pops"] == ["Pop bumper"]
    old = next(p for k, p in P.items() if k.startswith("godzilla_pro_1_15"))
    assert old.pop_bumpers == ("Pop bumper",)
    none = P["foo_fighters_le_1_05"]
    assert none.no_pops and not none.pop_bumpers
