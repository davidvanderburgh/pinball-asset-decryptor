"""PAD-2744: pop bumper and slingshot power on the older Spike 2 builds, whose framework has no pair of calls for them
(`site pop_get` / `pop_set`): the runtime changes the pulse in the game's own record under the game's own lock and has the
coil service send the rule again.

The runtime's section on the host against made-up tables; the reader against a made-up older program (and the real ones
when they are here); a port without the lines getting them at Write."""
import os
import pathlib
import re
import struct

import pytest

from pinball_decryptor.plugins.stern import mode_write as MW
from pinball_decryptor.plugins.stern import portgen
from pinball_decryptor.plugins.stern import portpops as PP
from tests import test_pad2682_pop_power as POPS
from tests.test_spike2_mode_roster import _host_run

np = pytest.importorskip("numpy")
ELF_DIR = pathlib.Path(os.environ.get("PAD_SPIKE2_OLD_ELF_DIR", r"C:\tmp\PAD-2744\elfs"))        # <port's name, _ for .>.elf
OLD = sorted(p.stem for p in POPS.PORTS if "data kick_service" in p.read_text(encoding="utf-8"))

HOST = POPS.HOST[:POPS.HOST.index("static pm_addr data(")] + r"""
static unsigned char pops[4 * 0x20], slings[3 * 0x24], rows_of[8 * 54], flags_of[2][16], service[0x100];
static unsigned pop_at, sling_at, held, locks, unlocks, outside;
static unsigned lock(void) { locks++; held++; return 7; }
static void unlock(unsigned was) { if (was != 7 || held != 1) outside++; unlocks++; held--; }
static int no_lock;
static unsigned low(void *p) { return (unsigned)(unsigned long)p; }
static pm_addr data(const char *n)
{ return !strcmp(n, "pop_table") ? low(&pop_at) : !strcmp(n, "sling_table") ? low(&sling_at) :
         !strcmp(n, "kick_service") ? low(service) : 0; }
static unsigned long fn(const char *n)
{ return !strcmp(n, "kick_lock") ? no_lock ? 0 : (unsigned long)lock : !strcmp(n, "kick_unlock") ? (unsigned long)unlock : 0; }
static long pm_port_value(const char *n, long d) { return !strcmp(n, "pop_rows") ? 3 : !strcmp(n, "sling_rows") ? 2 : d; }
static const char *pm_port_text(const char *n)
{ return !strcmp(n, "pop_bumpers") ? "0x2=Left pop bumper, 0x4=Right pop bumper, 0x8=Bottom pop bumper" :
         "0x2=Left slingshot, 0x4=Right slingshot"; }
static unsigned short *ms(unsigned char *t, int size, int i) { return (unsigned short *)(t + size * i + 0x12); }
static void put(unsigned a, unsigned v) { *(unsigned *)(service + a) = v; }
static void setup(void)
{
    int i;
    for (i = 1; i < 4; i++) *ms(pops, 0x20, i) = 32, pops[0x20 * i + 0x1b] = i, pops[0x20 * i + 0x1c] = 1;     /* coils 1 to 3, on */
    for (i = 1; i < 3; i++) *ms(slings, 0x24, i) = 24, slings[0x24 * i + 0x1f] = 3 + i, slings[0x24 * i + 0x20] = 1;     /* 4 and 5 */
    for (i = 1; i < 6; i++) rows_of[54 * (i - 1)] = 0x80 | (i & 1), rows_of[54 * (i - 1) + 1] = i;   /* board: the low 4 bits */
    put(0x8c, low(rows_of)), put(0xc, low(flags_of[0])), put(0x10, low(flags_of[1]));
}
/* the pulses, the coils whose rule goes out again, and how often the lock was taken; then the service has run */
static void show(const char *t)
{
    int b, i;
    printf("%s: %u %u %u | %u %u |", t, *ms(pops, 0x20, 1), *ms(pops, 0x20, 2), *ms(pops, 0x20, 3), *ms(slings, 0x24, 1),
           *ms(slings, 0x24, 2));
    for (b = 0; b < 2; b++) for (i = 0; i < 16; i++) {
        if (flags_of[b][i] == 0xfb) printf(" %d", i - 1);
        else if (flags_of[b][i] != 0xff) printf(" other bits %x", flags_of[b][i]);
        flags_of[b][i] = 0xff;
    }
    printf(" | %u %u %u\n", locks, unlocks, outside);
    locks = unlocks = 0;
}
static void kick_tick(void);
static void later(unsigned long d) { now += d; kick_tick(); }
"""

MAIN = r"""
int main(void)
{
    memset(flags_of, 0xff, sizeof flags_of);
    setup();
    pm_pop_power("all", 150); show("no tables yet");
    pop_at = low(pops), sling_at = low(slings);
    printf("known %d %d\n", pm_pop_known(), pm_sling_known());
    later(300); show("tables up");
    for (int i = 0; i < 50; i++) later(10);
    show("held");
    pm_pop_power("Right pop bumper", 25); show("one");
    pm_sling_power("Left slingshot", 150); show("a sling");
    kick_done("the ball ended"); show("ball");
    now += 300; pops[0x20 + 0x1b] = 0; pops[0x40 + 0x1b] = 41; pm_pop_power("all", 50); show("no such coil");
    later(300); pops[0x20 + 0x1b] = 1; pops[0x40 + 0x1b] = 2; put(0x8c, 0); one.runs = 0; later(1); show("no service yet");
    /* the game switches coils off: pop 1 before our change, pop 2 right behind it, pop 3 not at all */
    put(0x8c, low(rows_of)); one.runs = 1; later(300); show("settled");
    pops[0x20 + 0x1c] = 0; pm_pop_power("all", 50); pops[0x40 + 0x1c] = 0;
    printf("flags %x %x %x\n", flags_of[1][2], flags_of[0][3], flags_of[1][4]);
    later(10); printf("then %x %x %x\n", flags_of[1][2], flags_of[0][3], flags_of[1][4]);
    flags_of[1][4] = 0xff; later(10); locks = unlocks = 0; later(10); printf("done %u %u\n", locks, outside);
    pops[0x20 + 0x1c] = pops[0x40 + 0x1c] = 1; one.runs = 0; later(300); show("all off");
    one.runs = 1; no_lock = 1; printf("no lock %d %d\n", pm_pop_power("all", 50), pm_pop_known()); show("untouched");
    return 0;
}
"""


def test_the_older_tables_on_the_host(tmp_path):
    out = _host_run(tmp_path, HOST + POPS._section(POPS.RUNTIME.read_text(encoding="utf-8")) + MAIN, flags=("-no-pie",))
    got = dict(ln.split(": ", 1) for ln in out.splitlines() if ln.count("|") == 3)
    assert "known 1 1" in out and "no lock 0 0" in out
    assert got["no tables yet"] == "32 32 32 | 24 24 | | 0 0 0"
    assert got["tables up"] == "48 48 48 | 24 24 | 2 1 3 | 3 3 0"        # each pop's rule again, no other coil's
    assert got["held"] == "48 48 48 | 24 24 | | 1 1 0"                   # in 50 ticks one look at whether the rules went out
    assert got["one"] == "48 8 48 | 24 24 | 2 | 1 1 0"
    assert got["a sling"] == "48 8 48 | 36 24 | 4 | 1 1 0"
    assert got["ball"] == "32 32 32 | 24 24 | 2 4 1 3 | 4 4 0"
    assert got["no such coil"] == "16 16 16 | 24 24 | 3 | 3 3 0"         # a coil number out of range marks nothing
    assert got["no service yet"] == "32 32 32 | 24 24 | | 4 4 0"
    assert "flags ff fb fb" in out                                       # one already off is still told so
    assert "then ff ff fb" in out                                        # so is one switched off before its rule went out
    assert "done 0 0" in out                                             # and then the lock is left alone
    assert got["untouched"] == "32 32 32 | 24 24 | | 0 0 0"


class _Program:
    """A made-up older program: the patterns' own words, the addresses put in, and its data."""

    def __init__(self):
        self.tva, self.words, self.mem = 0x10000, [], {}

    def code(self, words, **at):
        """*at*: {address name: (movw's word, movt's word, address)}."""
        words = list(words)
        for w, t, a in at.values():
            for k, v in ((w, a & 0xFFFF), (t, a >> 16)):
                words[k] = words[k] & 0xFFF0F000 | (v & 0xF000) << 4 | v & 0xFFF
        i = len(self.words)
        self.words += words + [0xE1A00000] * 3
        self.arr = np.array(self.words, dtype="<u4")
        return self.tva + 4 * i

    def put(self, at, raw):
        self.mem.update({at + k: b for k, b in enumerate(raw)})

    def raw(self, at, n):
        return bytes(self.mem[at + k] for k in range(n)) if all(at + k in self.mem for k in range(n)) else None

    def word(self, at):
        raw = self.raw(at, 4)
        return struct.unpack("<I", raw)[0] if raw else None

    def va(self, i):
        return self.tva + 4 * i


POP, SLING, POP_N, SLING_N, FLAG, BASE = 0x81000, 0x81010, 0x81020, 0x81030, 0x81040, 0x82000


def _older(monkeypatch, pops=((57, 9), (58, 10)), slings=((24, 1), (25, 2)), names=None, lock=FLAG):
    e = _Program()
    e.code(PP._LOCK, f=(1, 2, lock)), e.code(PP._UNLOCK, f=(1, 2, FLAG)), e.code(PP._BASE, b=(0, 1, BASE))
    e.code(PP._SERVE, t=(0, 1, POP), f=(10, 11, FLAG), n=(15, 17, POP_N))
    e.code(tuple(PP._SERVE_SLINGS.get(w, w) for w in PP._SERVE), t=(0, 1, SLING), f=(10, 11, FLAG), n=(15, 17, SLING_N))
    e.code(PP._BUILD, r=(3, 6, 0x83000)), e.code(PP._BUILD_SLINGS, r=(2, 4, 0x84000))
    for n_at, rows_at, rows, col in ((POP_N, 0x83000, pops, 6), (SLING_N, 0x84000, slings, 8)):
        e.put(n_at, struct.pack("<I", len(rows) + 1))
        for r, row in enumerate(((0, 0),) + tuple(rows)):
            raw = bytearray(10)
            struct.pack_into("<H", raw, 0, 32)
            raw[col:col + 2] = bytes(row)
            e.put(rows_at + 10 * r, raw)
    names = names or {57: "LEFT POP BUMPER", 58: "RIGHT POP BUMPER", 24: "LEFT SLINGSHOT", 25: "RIGHT SLINGSHOT"}
    monkeypatch.setattr(PP, "_switch_names", lambda e, numbers, size: {n: names[n] for n in numbers if n in names})
    monkeypatch.setattr(PP, "_raw", lambda e, at, n: e.raw(at, n))
    return e


def test_the_reader_of_an_older_program(monkeypatch):
    e = _older(monkeypatch)
    got, why = PP.find_old(e, False)
    assert not why and (got["table"], got["service"], got["rows"]) == (POP, BASE, 2)
    assert got["lock"] == e.tva and got["unlock"] == e.tva + 4 * (len(PP._LOCK) + 3)
    assert got["pops"] == [(2, "Left pop bumper"), (4, "Right pop bumper")]
    got, why = PP.find_old(e, True)
    assert not why and (got["table"], got["service"], got["rows"]) == (SLING, BASE, 2)
    assert got["slings"] == [(2, "Left slingshot"), (4, "Right slingshot")]


def test_the_reader_refuses_what_it_is_not_sure_of(monkeypatch):
    got, why = PP.find_old(_older(monkeypatch, lock=FLAG + 4), False)
    assert got is None and "lock" in why
    got, why = PP.find_old(_older(monkeypatch, names={24: "LEFT SLINGSHOT", 25: "TROUGH 1"}), True)
    assert got is None and "not a sling" in why
    got, why = PP.find_old(_older(monkeypatch, names={24: "LEFT SLINGSHOT"}), True)
    assert got is None and "no name" in why
    e = _older(monkeypatch)
    e.code(PP._LOCK, f=(1, 2, FLAG))                                     # two of them: neither is known to be the one
    assert PP.find_old(e, False)[0] is None
    got, why = PP.find_old(_older(monkeypatch, pops=()), False)          # Foo Fighters LE 1.03: no pops
    assert not why and got["rows"] == 0 and not got["pops"]


def test_an_older_builds_switch_numbers(monkeypatch):
    from pinball_decryptor.plugins.stern import portswitch as PS
    e = _Program()
    e.code(PP._NUMBER, t=(9, 11, 0x90000))
    for n, name in ((57, b"Left Bumper"), (58, b"RIGHT POP BUMPER"), (24, b"LEFT SLINGSHOT")):
        e.put(0x90000 + 32 * n + 8, struct.pack("<I", 0x91000 + 4 * n))
        e.put(0x91000 + 4 * n, struct.pack("<I", 0x92000 + 32 * n))
        e.put(0x92000 + 32 * n, name + b"\0")

    def text(e, at):
        out = b""
        while e.mem.get(at):
            out, at = out + bytes([e.mem[at]]), at + 1
        return out.decode()
    monkeypatch.setattr(PS, "_text", text)
    assert PP._number_names(e, {57, 58, 24, 99}) == {57: "LEFT POP BUMPER", 58: "RIGHT POP BUMPER", 24: "LEFT SLINGSHOT"}


def test_the_older_ports():
    assert len(OLD) == 10 and "turtles_pro-1.58" in OLD and "turtles_pro-1.59" not in OLD
    for stem in OLD:
        text = (POPS.SDK / "ports" / (stem + ".port")).read_text(encoding="utf-8")
        assert not re.search(r"^site (?:pop|sling)_[gs]et", text, re.M), stem
        for line in ("site kick_lock", "site kick_unlock", "data kick_service"):          # the pops' and the slings' are one
            assert len(re.findall("^" + line, text, re.M)) == 1, (stem, line)
        assert portgen.entries_sha1(text) == portgen.entries_sha1(re.sub(
            r"^(?:site kick_|data kick_|data (?:pop|sling)_table|value (?:pop|sling)_rows|text (?:pop_bumpers|slingshots)).*\n",
            "", text, flags=re.M))                                       # read off each build, never copied from another
    assert portgen.REVISION >= 19                                        # a port derived before has no such lines


@pytest.mark.parametrize("stem", OLD)
def test_write_gives_an_older_port_its_lines(stem, tmp_path):
    elf = ELF_DIR / (stem.replace(".", "_") + ".elf")
    if not elf.is_file():
        pytest.skip("no game program here")
    whole = (POPS.SDK / "ports" / (stem + ".port")).read_text(encoding="utf-8")
    bare = tmp_path / "old.port"
    bare.write_text(re.sub(r"^(?:site kick_|data kick_|data (?:pop|sling)_table|value (?:pop|sling)_rows|"
                           r"text (?:pop_bumpers|slingshots)).*\n", "", whole, flags=re.M), encoding="utf-8")
    got = pathlib.Path(MW.with_pops(str(bare), str(elf), str(tmp_path / "s"))).read_text(encoding="utf-8")
    lines = PP.lines(elf.read_bytes())[0] + PP.sling_lines(elf.read_bytes())[0]
    assert len(lines) == 12
    for ln in lines:
        assert got.splitlines().count(ln) == 1 and ln in whole.splitlines(), ln
    kept = MW.with_pops(str(POPS.SDK / "ports" / (stem + ".port")), str(elf), str(tmp_path / "t"))
    assert kept == str(POPS.SDK / "ports" / (stem + ".port"))            # it has them: the port as it was


def test_venoms_pair():
    elf = ELF_DIR / "venom_le-1_06.elf"
    if not elf.is_file():
        pytest.skip("no game program here")
    pops, slings = PP.lines(elf.read_bytes())[0], PP.sling_lines(elf.read_bytes())[0]
    assert pops[0].startswith("site pop_get") and slings[0].startswith("site sling_get")
    assert any("Left pop bumper" in ln for ln in pops) and any("Left slingshot" in ln for ln in slings)
