"""PAD-2741: the slingshots softer or harder while a mode runs (pm_sling_power): the pop bumpers' section (PAD-2682) over
the framework's table of slings as well. The runtime's section run on the host with both tables, every port's lines (and
against the game programs when they are here) and the Slingshots block."""
import pathlib
import re

import pytest

from pinball_decryptor.plugins.stern import block_modes as BM
from pinball_decryptor.plugins.stern import mode_project as MP
from pinball_decryptor.plugins.stern import portpops
from tests import test_pad2682_pop_power as POPS
from tests.test_spike2_mode_roster import _host_run

PORTS, PORTS64 = POPS.PORTS, POPS.PORTS64
#: the builds whose program has neither pair, the pops' nor the slings'
NEITHER = {"aerosmith_le-1.15", "avengers_infinity_le-1.09", "batman-1.13", "guardians_le-1.14", "iron_maiden_le-1.16",
           "mando_le-1.44", "rush_le-1.18", "stranger_things_le-1.12", "sword_of_rage_le-1.18", "turtles_pro-1.58"}
#: its program was not at hand: the calls come off the card at Write
NAMES_ONLY = {"pokemon_le-0.87"}

HOST = POPS.HOST[:POPS.HOST.index("static unsigned ms_of")] + r"""
static unsigned sling_ms[4] = { 0, 24, 24 }, pop_ms[4] = { 0, 32, 32, 32 }, power = 204;
static void sg(unsigned i, unsigned char *p, unsigned short *m) { *p = power; *m = sling_ms[i]; }
static void ss(unsigned i, unsigned p, unsigned m) { power = p; sling_ms[i] = m; }
static void pg(unsigned i, unsigned char *p, unsigned short *m) { *p = 255; *m = pop_ms[i]; }
static void ps(unsigned i, unsigned p, unsigned m) { (void)p; pop_ms[i] = m; }
static unsigned long fn(const char *n)
{ return !strcmp(n, "sling_get") ? has_sites ? (unsigned long)sg : 0 : !strcmp(n, "sling_set") ? (unsigned long)ss :
         !strcmp(n, "pop_get") ? (unsigned long)pg : !strcmp(n, "pop_set") ? (unsigned long)ps : 0; }
static long pm_port_value(const char *n, long d) { return !strcmp(n, "sling_rows") ? 2 : !strcmp(n, "pop_rows") ? 3 : d; }
static const char *pm_port_text(const char *n)          /* Star Wars: its third sling is row 3 of the pops' table */
{ return !strcmp(n, "slingshots") ? "0x2=Left slingshot, 0x4=Right slingshot, 0x80000=Top slingshot" :
         !strcmp(n, "pop_bumpers") ? "0x2=Left pop bumper, 0x4=Right pop bumper" : 0; }
static void show(const char *t)
{ printf("%s: %u %u | %u %u %u p%u\n", t, sling_ms[1], sling_ms[2], pop_ms[1], pop_ms[2], pop_ms[3], power); }
static void kick_tick(void);
static void later(unsigned long d) { now += d; kick_tick(); }
"""

MAIN = r"""
int main(void)
{
    printf("known %d\n", pm_sling_known());
    pm_sling_power("all", 150); show("all");
    later(300); pm_sling_power("Right slingshot", 25); show("right");
    later(300); pm_sling_power("Top slingshot", 50); show("top");
    later(300); pm_pop_power("all", 25); show("pops too");
    later(300); pm_sling_normal("all"); show("slings normal");
    later(300); pm_pop_normal("all"); show("pops normal");
    sling_ms[1] = 50; later(300); pm_sling_power("Left slingshot", 150); show("operator 50");
    kick_done("the ball ended"); show("ball");
    now += 300; sling_ms[1] = 80; pm_sling_power("Left slingshot", 150); show("operator 80");
    one.runs = 0; later(300); show("mode ended"); one.runs = 1;
    now += 300; pm_sling_power("all", 25); tilted = 1; later(1); show("tilt"); tilted = 0;
    printf("a pop %d\n", pm_sling_power("Left pop bumper", 50));
    printf("a sling %d\n", pm_pop_power("Top slingshot", 50));
    has_sites = 0; printf("no sites %d %d\n", pm_sling_power("all", 50), pm_sling_known());
    return 0;
}
"""


def test_the_two_tables_on_the_host(tmp_path):
    out = _host_run(tmp_path, HOST + POPS._section(POPS.RUNTIME.read_text(encoding="utf-8")) + MAIN)
    got = dict(ln.split(": ", 1) for ln in out.splitlines() if " | " in ln)
    assert "known 1" in out
    assert got["all"] == "36 36 | 32 32 48 p204"                     # the third sling too; the pops and the power alone
    assert got["right"] == "36 8 | 32 32 48 p204"
    assert got["top"] == "36 8 | 32 32 16 p204"
    assert got["pops too"] == "36 8 | 8 8 16 p204"
    assert got["slings normal"] == "24 24 | 8 8 32 p204"
    assert got["pops normal"] == "24 24 | 32 32 32 p204"
    assert got["operator 50"].startswith("64 24")                    # 75 ms wanted: 64 is the most
    assert got["ball"].startswith("50 24")
    assert got["operator 80"].startswith("80 24")                    # an operator's own longer one stays
    assert got["mode ended"] == "80 24 | 32 32 32 p204"
    assert got["tilt"] == "80 24 | 32 32 32 p204"
    for ln in ("a pop 0", "a sling 0", "no sites 0 0"):
        assert ln in out, ln
    assert "slings: slingshot 1 to 36 ms (150% of the game's 24 ms)" in out
    assert "slings: slingshot 3 back to 32 ms" in out and "pops: pop bumper 1 to 8 ms" in out
    assert out.count("slings: slingshot 1 stays at 80 ms (150% asked)") == 1      # AC/DC ships at the top: told, and once


def test_the_api():
    hdr = (POPS.SDK / "pad_mode.h").read_text(encoding="utf-8")
    for fn in ("int pm_sling_power(const char *which, long long percent);", "int pm_sling_normal(const char *which);",
               "int pm_sling_known(void);"):
        assert fn in hdr


@pytest.mark.parametrize("path", PORTS + PORTS64, ids=lambda p: p.stem)
def test_every_port_says_what_slings_it_has(path):
    text = path.read_text(encoding="utf-8")
    rows = re.findall(r"^value sling_rows\s+(\d+)\s*$", text, re.M)
    if path in PORTS and path.stem in NEITHER:
        assert not rows and "slingshots 0x" not in text and "pop_rows" not in text      # nor a pop block that does nothing
        return
    assert len(rows) == 1
    names = portpops.parse_names("".join(re.findall(r"^text slingshots\s+(.*)$", text, re.M)))
    assert names and all("lingshot" in n and n[0].isupper() for _m, n in names)
    pop_rows = int(re.search(r"^value pop_rows\s+(\d+)", text, re.M)[1])
    pops = sum(m for m, _n in portpops.parse_names("".join(re.findall(r"^text pop_bumpers\s+(.*)$", text, re.M))))
    seen = 0
    for mask, name in names:
        assert mask and not mask & 0x10001 and not mask & seen, name
        assert not (mask & 0xFFFF) >> (int(rows[0]) + 1) and not mask >> 16 >> (pop_rows + 1), name
        assert not mask >> 16 & pops, name                           # a pop or a sling, not both
        seen |= mask
    assert (seen >> 16 != 0) == (path in PORTS and path.stem.startswith(("star_wars_le-", "star_wars_pro-")))
    for site in ("site sling_get", "site sling_set"):
        assert (site in text) == (path.stem not in NAMES_ONLY)


def test_the_lines_come_from_the_programs():
    n = 0
    for p in sorted(POPS.ELF_DIR.glob("*-*.Release.*.sdcard.elf")) + sorted(POPS.ELF64_DIR.glob("*.elf")):
        m = re.match(r"(.+)-(\d+)_(\d+)_0(?:_spike2)?\.Release", p.name)
        port = POPS.SDK / "ports" / ("%s-%s.%s.port" % m.groups() if m else "spike3/%s.port" % p.stem)
        if not port.exists():
            continue
        lines, _why = portpops.sling_lines(p.read_bytes())
        assert bool(lines) == (port.stem not in NEITHER), p.name
        text = port.read_text(encoding="utf-8").splitlines()
        assert not [ln for ln in lines if ln not in text], p.name
        n += 1
    if not n:
        pytest.skip("no game programs here")


def _set(which="all", v=150, to="set"):
    return {"op": "sling_power", "which": which, "to": to, "percent": {"k": "num", "v": v}}


def _said(program, slings):
    return [t for t in BM.problems(program, slings=slings) if "slingshot" in t]


def test_the_block():
    assert "sling_power" in BM.STATEMENTS
    names, prog = ["Left slingshot"], POPS._program
    assert _said(prog(_set(), _set(to="normal")), names) == [] and _said(prog(_set("Left slingshot", 25)), names) == []
    assert "has not got" in _said(prog(_set("Top slingshot")), names)[0]
    assert "cannot do" in _said(prog(_set()), [])[0]
    for v in (24, 151, 0):
        assert "sets the slingshots from 25 to 150 percent" in _said(prog(_set(v=v)), names)[0]
    said = BM._note_pairs(prog(_set(), hat={"kind": "mode_end"}))
    assert any("slingshots change only while the mode runs" in str(x) for x in said)
    c = BM.to_c(prog(_set("Left slingshot", 50), _set(to="normal")), "x")
    assert 'if (run.on && !pm_sling_power("Left slingshot", (50LL))' in c and '!pm_sling_normal("all")' in c


def test_a_profile_knows_its_slings():
    P = MP.profiles()
    assert P["godzilla_pro_1_17"].slingshots == ("Left slingshot", "Right slingshot")
    assert BM.card_checks(P["godzilla_pro_1_17"])["slings"] == ["Left slingshot", "Right slingshot"]
    assert P["star_wars_le_1_31"].slingshots[2] == "Upper slingshot"
    assert P["john_wick_le_1_02"].slingshots[2] == "Top slingshot"
    old = P["turtles_pro_1_58"]
    assert not old.slingshots and not old.pop_bumpers and not old.no_pops
