"""PAD-2827 (Jim-Beam: "submit to own score server the initials of the logged in players"): a Stern machine's score feed
names a player who is logged in to Insider Connected by their initials, as Spike 1 and the other makers do.

The finder (coop_play.insider_initials) on hand-made code and, with game programs at hand (PAD_GAME_ELVES=<folder>), on
every build; the runtime's readers lifted verbatim and run on the host; the app keeping a typed name in front.
"""
import glob
import os
import struct
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from pinball_decryptor.core import phone_page as PP
from pinball_decryptor.plugins.stern import coop_play as CP, score_feed as SF
from tests import test_spike2_mode_roster as R
from tests.test_pad1326_spike3_insider_logins import TEXT_VA, _program

RUNTIME = Path(__file__).resolve().parents[1] / "tools" / "spike2_emu" / "modes" / "sdk" / "pad_mode_runtime.c"
BASE = 0x10000
NOP = 0xE1A00000


# ---- the finder ----------------------------------------------------------------------------------------------------
def _elf32(offsets, key=b"initials"):
    """A 32-bit program whose reader passes each of *offsets* in r7's record, two words before it names the key."""
    n = 2 + 8 * len(offsets)
    va = BASE + 4 * n + 1                                       # the key, after a NUL behind the code
    w = [NOP, NOP]
    for off in offsets:
        w += [0xE2870000 | off, NOP,                            # add r0, r7, #off
              0xE3001000 | (va & 0xF000) << 4 | va & 0xFFF,     # movw r1, key
              NOP, 0xE3401000 | va >> 16, NOP, NOP, NOP]        # movt r1, key
    code = struct.pack("<%dI" % n, *w) + b"\0" + key + b"\0\0\0"
    hdr = bytearray(0x54)
    hdr[0:4] = b"\x7fELF"
    hdr[4], hdr[5] = 1, 1
    struct.pack_into("<I", hdr, 0x1C, 0x34)
    struct.pack_into("<HH", hdr, 0x2A, 32, 1)
    struct.pack_into("<8I", hdr, 0x34, 1, 0x54, BASE, BASE, len(code), len(code), 5, 4)
    return bytes(hdr) + code


def _wide(off):
    """test_pad1326's 64-bit program with the reader's shape at its end."""
    b = bytearray(_program())
    w = [0xD2800000 | 0x6E69 << 5 | 2, 0xF2A00000 | 0x7469 << 5 | 2, 0xD503201F, 0xD503201F, 0xD503201F,
         0xF9400000 | (off // 8) << 10 | 19 << 5, 0x91000001 | (off + 16) << 10 | 19 << 5] + [0xD503201F] * 20
    size = len(b) - 0x1000 + 4 * len(w)
    struct.pack_into("<QQ", b, 0x40 + 0x20, size, size)
    return bytes(b) + struct.pack("<%dI" % len(w), *w)


@pytest.mark.parametrize("off", [0x40, 0x3C])
def test_the_field_in_a_spike2_program(off):
    assert CP.insider_initials(_elf32([off])) == off
    assert CP.insider_initials(_elf32([off, off])) == off


def test_two_fields_or_no_key_name_none():
    assert CP.insider_initials(_elf32([0x40, 0x3C])) is None
    assert CP.insider_initials(_elf32([0x40], b"username")) is None


def test_the_field_in_a_spike3_program():
    assert TEXT_VA and CP.insider_initials(_wide(0xB0)) == 0xB0
    assert CP.insider_initials(_program()) is None


def test_scorefeed_cfg_names_it_after_the_logins(monkeypatch):
    monkeypatch.setattr(CP, "insider_initials", lambda elf: 0x40)
    monkeypatch.setattr(CP, "insider_users", lambda elf: (0x7B0F50, 0x160, 0x164))
    lines = SF.cfg_text("http://10.0.0.7/", "x", b"elf", only=True).splitlines()
    assert lines[lines.index("users 0x007b0f50 0x160 0x164") + 1] == "initials 0x40"
    monkeypatch.setattr(CP, "insider_users", lambda elf: None)
    assert "initials" not in SF.cfg_text("http://10.0.0.7/", "x", b"elf", only=True)


ELVES = sorted(glob.glob(os.path.join(os.environ.get("PAD_GAME_ELVES") or "C:/tmp/PAD-2827/elfs", "*.elf")))


@pytest.mark.skipif(not ELVES, reason="no game programs here (PAD_GAME_ELVES)")
def test_every_build_has_one_field():
    def one(path):
        raw = Path(path).read_bytes()
        return os.path.basename(path), raw[4], CP.insider_initials(raw)
    with ThreadPoolExecutor(6) as ex:
        for name, wide, off in ex.map(one, ELVES):
            assert off in ((0xB0,) if wide == 2 else (0x40, 0x3C)), (name, off)


# ---- the runtime ---------------------------------------------------------------------------------------------------
MAIN = r"""
#include <stdio.h>
#include <string.h>
#include <stdint.h>
#undef PM_A64
#define PM_A64 1          /* the pointers here are the 64-bit host's */
#define pm_addr unsigned long
#define FEED_USERS 1024u
#define NM_NAME_MAX 100
static unsigned long clock_ms = 5000;
static unsigned long pm_ms(void) { return clock_ms; }
static pm_addr bad_lo, bad_hi;
static int prc_readable(unsigned long a, unsigned long n) { return a >= 0x10000 && !(a < bad_hi && a + n > bad_lo); }
struct feed_report { unsigned char ids[4][16], has_id[4]; char names[4][NM_NAME_MAX]; };
static struct { pm_addr mgr; unsigned initials; struct feed_report kept; } feed;
static struct { struct { char name[4][NM_NAME_MAX]; } s; } nm;
@FNS@
struct rec { unsigned char id[16]; char pad[0x30]; const char *initials; };
int main(void)
{
    static struct rec a, b, c;
    static struct { struct rec **begin, **end; } mgr;
    static struct rec *list[3] = { &a, &b, &c };
    unsigned char none[16] = { 9 };
    char out[NM_NAME_MAX], junk[16], lower[8] = "jim ";
    struct feed_report r;
    unsigned off = (unsigned)__builtin_offsetof(struct rec, initials);
    a.id[0] = 1; b.id[0] = 2; b.id[15] = 7; c.id[0] = 2;
    a.initials = "AAA"; b.initials = lower; c.initials = "CCC";
    mgr.begin = list; mgr.end = list + 3;
#define GET(id) feed_user_initials((pm_addr)&mgr, off, id, junk, sizeof junk) ? junk : "-"
    printf("a=%s\n", GET(a.id));
    printf("b=%s\n", GET(b.id));
    printf("c=%s\n", GET(c.id));
    printf("none=%s\n", GET(none));
    b.initials = "\x80\x81";    printf("odd=%s\n", GET(b.id));
    b.initials = "";            printf("empty=%s\n", GET(b.id));
    b.initials = 0;             printf("null=%s\n", GET(b.id));
    b.initials = "A name far too long for it"; printf("long=%s\n", GET(b.id));
    mgr.end = list;             printf("nolist=%s\n", GET(a.id));
    mgr.end = list + 5000;      printf("huge=%s\n", GET(a.id));
    mgr.end = (struct rec **)((char *)(list + 3) - 3); printf("ragged=%s\n", GET(a.id));
    mgr.end = list + 3;
    bad_lo = (pm_addr)&a; bad_hi = bad_lo + 1; printf("unread=%s\n", GET(a.id)); printf("past=%s\n", GET(c.id));
    bad_lo = bad_hi = 0;
    feed.mgr = (pm_addr)&mgr;
    feed_name(1, a.id, out, sizeof out);    printf("off=%s.\n", out);
    feed.initials = off;
    feed_name(1, a.id, out, sizeof out);    printf("in=%s.\n", out);
    feed_name(2, 0, out, sizeof out);       printf("guest=%s.\n", out);
    strcpy(nm.s.name[0], "Ann");
    feed_name(1, a.id, out, sizeof out);    printf("typed=%s.\n", out);
    nm.s.name[0][0] = 0;
    a.initials = "NEW";
    feed_name(1, a.id, out, sizeof out);    printf("held=%s.\n", out);
    clock_ms += 1000;
    feed_name(1, a.id, out, sizeof out);    printf("again=%s.\n", out);
    clock_ms += 1000; mgr.end = list;
    feed_name(1, a.id, out, sizeof out);    printf("gone=%s.\n", out);
    feed_name(1, c.id, out, sizeof out);    printf("other=%s.\n", out);
    memset(&r, 0, sizeof r);
    feed.kept.has_id[0] = feed.kept.has_id[1] = 1;
    feed.kept.ids[0][3] = 42;
    strcpy(feed.kept.names[0], "AAA"); strcpy(feed.kept.names[1], "BBB");
    r.has_id[1] = 1; strcpy(r.names[1], "XYZ");
    feed_login_kept(&r, 0); feed_login_kept(&r, 1); feed_login_kept(&r, 2);
    printf("kept=%s %d %s %d\n", r.names[0], r.ids[0][3], r.names[1], r.has_id[2]);
    return 0;
}
"""


def test_the_runtime_reads_the_initials(tmp_path):
    src = RUNTIME.read_text(encoding="utf-8")
    fns = "\n".join(R._lift(src, sig) for sig in (
        "static void str_copy(char *dst, unsigned cap, const char *src, unsigned n)\n{",
        "static int coop_user_table_ok(pm_addr t)",
        "static int feed_user_initials(",
        "static void feed_name(",
        "static void feed_login_kept("))
    got = dict(l.split("=", 1) for l in R._host_run(tmp_path, MAIN.replace("@FNS@", fns)).splitlines())
    assert got == {
        "a": "AAA", "b": "JIM", "c": "CCC", "none": "-", "odd": "-", "empty": "-", "null": "-", "long": "A NAME FAR TOO",   # 15 at most, the last space off
        "nolist": "-", "huge": "-", "ragged": "-", "unread": "-", "past": "CCC",
        "off": ".", "in": "AAA.", "guest": ".", "typed": "Ann.", "held": "AAA.", "again": "NEW.", "gone": "NEW.",
        "other": ".", "kept": "AAA 42 XYZ 0"}


def test_every_sender_of_names_goes_through_it():
    src = RUNTIME.read_text(encoding="utf-8")
    assert "feed_name(p + 1, " in R._lift(src, "static void feed_snapshot(struct feed_report *r)")
    live = R._lift(src, "static void live_emit_as(const char *event, const char *mode, const char *kind, unsigned number,")
    assert "feed_name(k + 1, " in live and "live_over->names[k]" in live
    login = R._lift(src, "static int feed_login(unsigned p, unsigned char out[16])")
    assert "if (cu_g && p == cu_g) p = cu_p;" in login          # a co-op turn: each player their own


# ---- the app -------------------------------------------------------------------------------------------------------
def test_a_typed_name_stays_in_front_of_the_initials():
    doc = {"names": ["DAV", ""], "insider": ["3f2a", None]}
    assert PP.typed_first(doc, ["Dave", "Bob"])["names"] == ["Dave", "Bob"]
    assert PP.typed_first(doc, ["", "Bob"])["names"] == ["DAV", "Bob"]
    assert PP.typed_first(doc, ()) is doc
    assert PP.typed_first({"insider": ["3f2a", None]}, ["Dave"])["names"] == ["Dave"]


def test_a_machine_with_no_logins_keeps_its_own_names():
    doc = {"names": ["DAV"], "insider": [None]}
    assert PP.typed_first(doc, ["Dave"]) is doc
