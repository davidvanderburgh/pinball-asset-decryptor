"""PAD-1770: a King Kong rig's topper Kong board answers with a valid block.

King Kong checks the topper Kong board's 64-byte config block about 30 s
after boot. A block that fails the game's check is wiped: the game reflashes
the board with 64 zero bytes and switches the topper Kong off. The zeros fail
the same check, so a rig whose topper board started blank did that at every
boot. A real topper leaves the factory with a valid block, so hwshim now
answers with the one the game itself builds from its default limits whenever
the board holds no valid block, and keeps a calibrated one as it is.

The rules below are the GAME's, read off king_kong_le 1.01 and checked here
independently of the shim's code: the builder 0x6da34 (version 2, "SKK", the
body centre and four arm limits, check halfword ~(sum ^ 0x6c2c)) and the
validator 0xa84ec (sum ^ 0x93d3). Compiled from hwshim.c, so it needs a C
compiler (run it under WSL on Windows).
"""
import os
import re
import shutil
import subprocess

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SHIM = os.path.join(ROOT, "tools", "spike2_emu", "hwshim.c")

CC = shutil.which("gcc") or shutil.which("cc") or shutil.which("clang")

pytestmark = [
    pytest.mark.skipif(not os.path.isfile(SHIM), reason="rig not present"),
    pytest.mark.skipif(not CC, reason="no C compiler on this host"),
]

#: King Kong LE and Pro 1.01 defaults: body centre (432), arm limits 426..429
DEFAULTS = (96, 75, 134, 95, 58)

HARNESS = r"""
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static void logmsg(const char *s) { fputs(s, stderr); }
static struct {
    unsigned char loaded, have;
    unsigned char cfg[66];
} nbc[64];

%s

int main(int argc, char **argv)
{
    unsigned nid = (unsigned)atoi(argv[1]), k;
    const char *start = argv[2];
    if (!strcmp(start, "zero")) {                 /* a wiped board's block  */
        nbc[nid].have = 1;
        nbc[nid].cfg[64] = 0xdf; nbc[nid].cfg[65] = 0xff;
    } else if (strcmp(start, "none")) {           /* 66 bytes of hex        */
        for (k = 0; k < 66; k++) {
            char t[3] = { start[2 * k], start[2 * k + 1], 0 };
            nbc[nid].cfg[k] = (unsigned char)strtoul(t, 0, 16);
        }
        nbc[nid].have = 1;
    }
    nbb_factory(nid);
    printf("%%d ", nbc[nid].have);
    for (k = 0; k < 66; k++) printf("%%02x", nbc[nid].cfg[k]);
    printf("\n");
    return 0;
}
"""


def _extract(name):
    """One static function's definition, brace-counted out of hwshim.c."""
    src = open(SHIM, encoding="utf-8", errors="replace").read()
    m = None
    for c in re.finditer(r"^static [^\n]*\b%s\(" % re.escape(name), src, re.M):
        brace, semi = src.find("{", c.start()), src.find(";", c.start())
        if brace >= 0 and (semi < 0 or brace < semi):
            m = c
            break
    assert m, "%s not found in hwshim.c - did it get renamed?" % name
    depth, j = 0, src.index("{", m.start())
    while j < len(src):
        depth += {"{": 1, "}": -1}.get(src[j], 0)
        if depth == 0:
            return src[m.start():j + 1]
        j += 1
    raise AssertionError("unbalanced braces reading %s" % name)


@pytest.fixture(scope="module")
def cbin(tmp_path_factory):
    d = tmp_path_factory.mktemp("kongtopper")
    body = "\n".join(_extract(n) for n in (
        "nbb_check", "nbb_is_block", "nbb_kong_topper", "nbb_kong_valid",
        "nbb_factory"))
    src = d / "kongtopper.c"
    src.write_text(HARNESS % body, encoding="utf-8")
    exe = d / "kongtopper"
    r = subprocess.run([CC, "-O1", "-Wall", "-o", str(exe), str(src)],
                       capture_output=True, text=True)
    assert r.returncode == 0, "the shim's topper block did not compile:\n" + r.stderr
    return str(exe)


def _run(cbin, nid, start="none", game="king_kong_le"):
    e = dict(os.environ)
    e["PAD_GAME"] = game
    r = subprocess.run([cbin, str(nid), start], capture_output=True,
                       text=True, env=e)
    assert r.returncode == 0, r.stderr
    have, hexs = r.stdout.split()
    return int(have), bytes.fromhex(hexs), r.stderr


def _game_builds(limits):
    """The block 0x6da34 builds, as the game builds it."""
    b = bytearray(64)
    b[0:4] = b"\x02SKK"
    b[4:9] = bytes(limits)
    s = sum(b[4:10]) & 0xffff
    c = ~(s ^ 0x6c2c) & 0xffff
    b[10:12] = c.to_bytes(2, "little")
    return bytes(b)


def _game_accepts(b):
    """0xa84ec, the game's check of a topper block it read."""
    s = sum(b[4:10]) & 0xffff
    return (b[0] == 2 and b[1:4] == b"SKK"
            and int.from_bytes(b[10:12], "little") == s ^ 0x93d3)


def _shim_check(b):
    """hwshim's own file check word over the 64 bytes (0xffdf - halfwords)."""
    s = 0xffdf
    for k in range(0, 64, 2):
        s = (s - int.from_bytes(b[k:k + 2], "little")) & 0xffff
    return s.to_bytes(2, "little")


@pytest.mark.parametrize("game", ["king_kong_le", "king_kong_pro"])
@pytest.mark.parametrize("start", ["none", "zero"])
def test_a_blank_topper_board_answers_the_game_s_default_block(cbin, game, start):
    have, b, log = _run(cbin, 13, start, game)
    assert have == 1
    assert b[:64] == _game_builds(DEFAULTS)
    assert _game_accepts(b[:64])
    assert b[64:] == _shim_check(b[:64])
    assert "factory topper Kong block" in log


def test_a_calibrated_topper_block_is_kept(cbin):
    mine = _game_builds((100, 70, 120, 90, 60))
    have, b, log = _run(cbin, 13, (mine + _shim_check(mine)).hex())
    assert (have, b[:64]) == (1, mine)
    assert log == ""


@pytest.mark.parametrize("nid,game", [(10, "king_kong_le"),     # playfield Kong
                                      (13, "godzilla_le")])     # not King Kong
def test_no_other_board_is_given_one(cbin, nid, game):
    assert _run(cbin, nid, "none", game)[:2] == (0, bytes(66))
