"""PAD-2681: a mode puts drop targets back up, or knocks them down where the game has a coil for it, through the game's
own methods (pm_drop_raise / pm_drop_knock), and the two blocks that do it.

The runtime's section lifted verbatim and run on the host; every shipped port's lines; the profile, checks and C."""
import pathlib
import re
import struct

import pytest

from pinball_decryptor.plugins.stern import block_modes as BM, dropbanks as DB, mode_project as MP
from tests.test_spike2_mode_roster import _host_run

ROOT = pathlib.Path(__file__).resolve().parents[1]
SDK = ROOT / "tools" / "spike2_emu" / "modes" / "sdk"
RUNTIME = (SDK / "pad_mode_runtime.c").read_text(encoding="utf-8")
PORTS = sorted((SDK / "ports").glob("*.port"))


def _between(a, b):
    i = RUNTIME.index(a)
    return RUNTIME[i:RUNTIME.index(b, i)]


SECTION = _between("/* ---- PAD-2681: the game's drop targets", "/* ---- PAD-2739: whether the drop targets")


def _lines(path):
    return dict(re.findall(r"^text (drop_\w+) (.*?)\s*$", path.read_text(encoding="utf-8"), re.M))


@pytest.mark.parametrize("path", PORTS, ids=lambda p: p.stem)
def test_every_port_has_its_games_drop_targets(path):
    want = DB.BANKS.get(path.stem.rsplit("-", 1)[0], ())
    got = _lines(path)
    assert got.pop("drop_banks", "").split() == [ident for _c, _n, _k, ident, _l in want]
    # the _sw lines are PAD-2739's (test_pad2739_drop_state.py)
    assert {k for k in got if not k.endswith("_sw")} == {"drop_" + ident for _c, _n, _k, ident, _l in want}
    assert len(want) <= 4                                                # the runtime's DROP_N
    for cls, n, knock, ident, label in want:
        assert BM.HOLD_RE.match(ident)
        value = got["drop_" + ident]
        assert DB.read(value) == {"targets": n, "knock": knock, "label": label}
        _n, up, down, mangled = value.split()[:4]
        assert mangled == "%d%s" % (len(cls), cls) and len(mangled) < 48   # the runtime's cls[48]
        for way, known in ((up, DB.RAISE), (down, DB.KNOCK)):
            if way != "-":
                _slot, words, fp = way.split("/")
                assert (int(words), int(fp, 16)) in known
        assert len("text drop_%s %s" % (ident, value)) < 200


def test_nothing_in_it_names_a_coil():
    code = re.sub(r"/\*.*?\*/", "", SECTION, flags=re.S)
    for call in ("coil_fire", "proc_create", "coil_off", "spare_drive"):
        assert call not in code, call
    hdr = (SDK / "pad_mode.h").read_text(encoding="utf-8")
    for name in ("raise", "knock", "known"):
        assert "int pm_drop_%s(const char *name);" % name in hdr


HEAD = r"""#include <stdio.h>
#include <stdarg.h>
typedef unsigned long pm_addr_;
struct pm_mode { const char *name; };
static const struct pm_mode mode = { "TEST" };
static const struct pm_mode *current = &mode;
static struct { int tilted; } og;
static unsigned long now = 1000;
static int in_game = 1, tilted;
static void say(const char *f, ...) { va_list ap; va_start(ap, f); vprintf(f, ap); va_end(ap); putchar('\n'); }
static unsigned long pm_ms(void) { return now; }
static int pm_in_game(void) { return in_game; }
static int ball_tilted(void) { return tilted; }
static int hexval(char c) { return c >= '0' && c <= '9' ? c - '0' : c >= 'a' && c <= 'f' ? c - 'a' + 10 : -1; }
"""


def _pure(a64):
    a = SECTION.index("#define DROP_N ")
    b = SECTION.index("/* the program's own loads")
    c = SECTION.index("/* the decision, from the state alone")
    return ("#define PM_A64 %d\n" % a64 + HEAD + "#define pm_addr unsigned long\n" + SECTION[a:b]
            + "static void drops_arm(void) { }\n"
              "static pm_addr drop_object(int i) { return drops[i].obj; }\n"
              "static int drop_index(const char *n) { int i; for (i = 0; n && i < n_drops; i++)"
              " if (!__builtin_strcmp(drops[i].name, n)) return i; return -1; }\n" + SECTION[c:])


@pytest.mark.parametrize("a64", (0, 1))
def test_a_fingerprint_is_the_same_here_and_on_the_machine(tmp_path, a64):
    words = [0xe92d4010, 0xeb001234, 0xe3a01001, 0xe3051678, 0xe3401023, 0x0a000004, 0x94001234, 0x14000004, 0x90001234,
             0xb0ffff62, 0x91048000, 0xf9400000, 0xd65f03c0, 0xffffffff, 0]
    out = _host_run(tmp_path, _pure(a64) + "int main(void) { static const unsigned w[] = { %s };"
                    " (void)n_drop_seg; (void)drop_seg; (void)drops_read; (void)drop_way_read;"
                    " printf(\"%%08x\\n\", drop_sum(w, %d)); return 0; }"
                    % (", ".join("0x%xu" % w for w in words), len(words)), flags=("-Wno-unused",))
    assert int(out, 16) == DB.fingerprint(words, bool(a64))


def test_when_a_mode_may_move_them(tmp_path):
    out = _host_run(tmp_path, _pure(0) + r"""
static void up(void *o, unsigned a, unsigned b) { printf("UP %s %u %u\n", (char *)o, a, b); }
static void down(void *o, unsigned a, unsigned b) { printf("DOWN %s %u %u\n", (char *)o, a, b); }
static void bank(const char *n, int knock, char *obj)
{ __builtin_strcpy(drops[n_drops].name, n); drops[n_drops].way[0].at = (pm_addr)up;
  drops[n_drops].way[1].at = knock ? (pm_addr)down : 0; drops[n_drops++].obj = (pm_addr)obj; }
int main(void)
{
    struct drop_way w;
    int i;
    printf("W %d", drop_way_read("28/29/2666001f", &w)); printf(" %u %u %x\n", w.slot, w.n, w.sum);
    printf("W %d %d %d %d\n", drop_way_read("-", &w), drop_way_read("28/29", &w), drop_way_read("28/0/12", &w),
           drop_way_read("28/29/12x", &w));
    printf("R %d\n", pm_drop_raise("*"));                    /* a game with none */
    bank("left", 0, "L"); bank("bash", 1, "B");
    printf("K %d %d %d\n", pm_drop_known("left"), pm_drop_known("bash"), pm_drop_known("no"));
    printf("R %d\n", pm_drop_raise("left")); printf("R %d\n", pm_drop_raise("left"));
    now += 1000; printf("R %d\n", pm_drop_raise("*"));
    now += 1000; printf("R %d\n", pm_drop_knock("bash")); printf("R %d\n", pm_drop_knock("left"));
    printf("R %d\n", pm_drop_knock("*")); printf("R %d\n", pm_drop_raise(0));
    now += 1000; tilted = 1; printf("R %d\n", pm_drop_raise("left")); tilted = 0;
    in_game = 0; printf("R %d\n", pm_drop_raise("left")); in_game = 1;
    drops[0].obj = 0; printf("R %d\n", pm_drop_raise("left"));
    puts("== minute");
    for (i = 0; i < 30; i++) { now += 1000; pm_drop_raise("bash"); }
    return 0;
}""", flags=("-Wno-unused",))
    head, minute = out.split("== minute\n")
    assert [x for x in head.splitlines() if x[:2] in ("W ", "R ", "K ", "UP", "DO")] == [
        "W 1 28 29 2666001f", "W 0 0 0 0", "R 0", "K 1 3 0", "UP L 1 0", "R 1", "R 0", "UP L 1 0", "UP B 1 0", "R 1",
        "DOWN B 1 0", "R 1", "R 0", "R 0", "R 0", "R 0", "R 0", "R 0"]
    for why in ("too soon after the last", "no coil for that", "no such drop targets", "tilted", "no game in play",
                "has not set them up"):
        assert why in head, why
    assert minute.count("UP B") == 18 and "too many this minute" in minute   # and the two before = 20


def _profile(game):
    return next(p for k, p in MP.profiles().items() if k.startswith(game + "_") and re.fullmatch(r"[\d_]+", k[len(game) + 1:]))


def _probs(profile, **block):
    prog = BM.normalize({"name": "X", "scripts": [{"hat": {"kind": "mode_start"}, "do": [dict(block, op="drop")]}]})
    return [x for x in BM.problems(prog, **BM.card_checks(profile)) if "drop targets" in x or "knocks down" in x]


def test_the_blocks_know_each_game():
    dp, kong, gz = _profile("deadpool_le"), _profile("king_kong_le"), _profile("godzilla_le")
    assert [(n, k) for n, _l, _t, k in dp.drop_targets] == [("bashpool", True), ("left", False), ("right", False)]
    assert kong.drop_targets == (("left", "left drop targets", 4, False),) and gz.drop_targets == ()
    for block in ({"what": "*", "to": "up"}, {"what": "left", "to": "up"}, {"what": "bashpool", "to": "down"}):
        assert _probs(dp, **block) == [], block
    for p, block, why in ((dp, {"what": "left", "to": "down"}, "no coil that does that"),
                          (dp, {"what": "*", "to": "down"}, "none chosen"), (dp, {"what": "", "to": "up"}, "none chosen"),
                          (dp, {"what": "left", "to": "sideways"}, "up, or down"),
                          (kong, {"what": "bashpool", "to": "up"}, "has not got"),
                          (gz, {"what": "*", "to": "up"}, "has not got")):
        assert why in " ".join(_probs(p, **block)), block


def test_the_blocks_call_the_runtime():
    prog = BM.normalize({"name": "X", "scripts": [{"hat": {"kind": "mode_start"}, "do": [
        {"op": "drop", "what": "*", "to": "up"}, {"op": "drop", "what": "bashpool", "to": "down"},
        {"op": "drop", "what": 'x"); evil("', "to": "up"}]}]})
    c = BM.to_c(prog, "x")
    assert 'if (!pm_drop_raise("*"))' in c and 'if (!pm_drop_knock("bashpool"))' in c and "evil" not in c
    init = c[c.index("static void on_init(void)"):]
    assert 'pm_drop_known("");' in init[:init.index("\n}")]              # found at boot, not in the middle of a ball
    assert "pm_drop_" not in BM.to_c(BM.normalize({"name": "X", "scripts": []}), "x")


def _program(up):
    """a small ARM program with one class, LeftDropTargetBank: its name, type record, table and two methods"""
    va, name = 0x10000, b"18LeftDropTargetBank\0"
    other = [0xe92d4010, 0xe1a00000, 0xe8bd8010]
    body = {0x120: b"\0" + name, 0x200: struct.pack("<II", va + 0x1f0, va + 0x121),
            0x300: struct.pack("<IIII", 0, va + 0x200, va + 0x400, va + 0x440),
            0x400: struct.pack("<3I", *other), 0x440: struct.pack("<%dI" % len(up), *up)}
    b = bytearray(0x1000)
    b[:7] = b"\x7fELF\1\1\1"
    struct.pack_into("<I", b, 0x1c, 0x34)
    struct.pack_into("<HH", b, 0x2a, 32, 1)
    struct.pack_into("<8I", b, 0x34, 1, 0, va, va, len(b), len(b), 7, 0x1000)
    for at, x in body.items():
        b[at:at + len(x)] = x
    return bytes(b)


def test_a_builds_lines_come_from_its_own_program(monkeypatch):
    up = [0xe92d4070, 0xe5903000, 0xeb000010, 0xe8bd8070]
    monkeypatch.setattr(DB, "RAISE", frozenset(((len(up), DB.fingerprint(up, False)),)))
    got = [x for x in DB.lines(_program(up), "king_kong_le-1.00") if x.startswith("text")]
    assert got == ["text drop_banks left", "text drop_left 4 1/4/%08x - 18LeftDropTargetBank left drop targets"
                   % DB.fingerprint(up, False),
                   "text drop_left_sw p12/2 top,second,third,bottom"]
    assert DB.lines(_program(up[:1] + [0xe3a00001] + up[2:]), "king_kong_le-1.00") == []   # changed code: no line
    assert DB.lines(_program(up), "godzilla_le-1.00") == []                             # no drop targets on the game


def test_star_wars_home_edition_on_spike_3_asks_for_the_reset():
    """Its class has a knock-down method beside the reset, and no knock-down coil: called instead, nothing moves."""
    import pathlib
    port = pathlib.Path(DB.__file__).parents[3] / "tools/spike2_emu/modes/sdk/ports/spike3/star_wars_elg-1.10.port"
    assert "text drop_bank 3 32/74/e640db29 - 18GameDropTargetBank" in port.read_text(encoding="utf-8")
    assert (74, 0xe640db29) in DB.RAISE and (96, 0xade598f8) not in DB.RAISE
