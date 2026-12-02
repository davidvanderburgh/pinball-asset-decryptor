"""King Kong's Kong boards start factory-calibrated on the rig (PAD-1776).

A real King Kong's Kong SPI boards (node 10 playfield, node 13 topper) leave
the factory with the mech calibration in their own flash. The rig's boards
started blank and nothing could ever fill them (the game throws its own menu
Write away before it reaches the board, PAD-1771), so the service menu read
NOT SET on every boot. hwshim.c's nbb_factory() now gives a board with no
valid calibration the one a factory board has, built from the game's own
default limits.

This compiles the REAL functions out of hwshim.c (the coil drive test's
extractor) with the log stubbed, and checks what is worth failing on:

  * THE BLOCK IS ONE THE GAME TAKES: mech id, 'SKK', six limits and the check
    word, checked here the way the game checks it (0xa84ec on king_kong_le
    1.01), and the outer check word the board's flash keeps.
  * THE LIMITS ARE THE GAME'S DEFAULTS, in the block's order (playfield:
    adjustments 422 423 418 419 420 421; topper: 432 426 427 428 429, 0).
  * A SAVED CALIBRATION WINS; a blank saved block (the all-zero block the
    game writes back from a blank board) does not count.
  * ONLY KING KONG'S TWO KONG BOARDS, and PAD_NB_FACTORY=0 turns it off.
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
]

# The defaults in the game's adjustment table (0x8212a4 on king_kong_le 1.01,
# 0x8112e4 on king_kong_pro 1.01), in the order the game builds the block.
PLAYFIELD = [124, 225, 155, 181, 180, 111]   # adj 422 423 418 419 420 421
TOPPER = [96, 75, 134, 95, 58, 0]            # adj 432 426 427 428 429, zero

HARNESS = r"""
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
static void logmsg(const char *m) { fputs(m, stderr); }
%s
int main(int argc, char **argv)
{
    /* argv: node [66 hex bytes of a saved block] */
    unsigned nid = (unsigned)atoi(argv[1]), k;
    if (argc > 2) {
        for (k = 0; k < 66; k++) {
            unsigned v;
            sscanf(argv[2] + 2 * k, "%%2x", &v);
            nbc[nid].cfg[k] = (unsigned char)v;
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


def _src():
    return open(SHIM, encoding="utf-8", errors="replace").read()


def _extract(name):
    """One static function's DEFINITION, brace-counted out of hwshim.c (a
    prototype is skipped)."""
    src = _src()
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


def _block(pattern):
    m = re.search(pattern, _src(), re.M | re.S)
    assert m, "a declaration this test reads moved: %s" % pattern
    return m.group(0)


@pytest.fixture(scope="module")
def exe(tmp_path_factory):
    if not CC:
        pytest.skip("no C compiler on this host")
    d = tmp_path_factory.mktemp("kongcal")
    body = "\n".join([
        _block(r"^static struct \{[^}]*\} nbc\[64\];"),
        _extract("nbb_check"),
        _block(r"^static const struct \{[^}]*\} nbb_factory_tab\[\] = \{.*?^\};"),
        _block(r"^#define NBB_FACTORY_N .*?$"),
        _extract("nbb_calibrated"),
        _extract("nbb_factory"),
    ])
    src = d / "kongcal.c"
    src.write_text(HARNESS % body, encoding="utf-8")
    out = d / ("kongcal.exe" if os.name == "nt" else "kongcal")
    r = subprocess.run([CC, "-O1", "-Wall", "-o", str(out), str(src)],
                       capture_output=True, text=True)
    assert r.returncode == 0, "the shim's factory block did not compile:\n" + r.stderr
    return str(out)


def _run(exe, node, saved=None, game="king_kong_le", **env):
    e = dict(os.environ)
    e.pop("PAD_NB_FACTORY", None)
    e["PAD_GAME"] = game
    e.update(env)
    args = [exe, str(node)] + ([saved.hex()] if saved is not None else [])
    r = subprocess.run(args, capture_output=True, text=True, env=e)
    assert r.returncode == 0, r.stderr
    have, hexs = r.stdout.split()
    return int(have), bytes.fromhex(hexs)


def _outer(b64):
    """The board flash's check word over the 64 bytes (hwshim nbb_check)."""
    s = 0xFFDF
    for k in range(0, 64, 2):
        s = (s - (b64[k] | b64[k + 1] << 8)) & 0xFFFF
    return b64 + bytes([s & 0xFF, s >> 8])


def _game_takes(b, mech):
    """The game's own test of a calibration (0xa84ec on king_kong_le 1.01)."""
    s = sum(b[4:10]) & 0xFFFF
    return (b[0] == mech and b[1:4] == b"SKK"
            and (b[10] | b[11] << 8) == s ^ 0x93D3)


def _cal(mech, lims):
    s = sum(lims) & 0xFFFF
    inner = bytes([mech]) + b"SKK" + bytes(lims) + bytes([(s ^ 0x93D3) & 0xFF, (s ^ 0x93D3) >> 8])
    return _outer(inner + bytes(64 - len(inner)))


@pytest.mark.parametrize("node,mech,lims", [(10, 1, PLAYFIELD), (13, 2, TOPPER)])
def test_a_blank_board_starts_with_the_factory_calibration(exe, node, mech, lims):
    have, b = _run(exe, node)
    assert have == 1
    assert b == _cal(mech, lims)
    assert _game_takes(b, mech)
    assert b[12:64] == bytes(52)


def test_the_playfield_check_word_matches_the_one_pad_1771_caught():
    # PAD-1771 caught the game's own block in memory: limits 126 224 158
    # 182 178 115 with check 0x9004. The same rule here gives the same word.
    b = _cal(1, [126, 224, 158, 182, 178, 115])
    assert b[10] | b[11] << 8 == 0x9004


def test_a_blank_saved_block_does_not_count(exe):
    # The game writes back what a blank board answered: 64 zeros, whose outer
    # check word is valid, but which holds no calibration.
    have, b = _run(exe, 10, saved=_outer(bytes(64)))
    assert have == 1 and b == _cal(1, PLAYFIELD)


def test_a_saved_calibration_wins(exe):
    mine = _cal(2, [100, 120, 90, 60, 97, 0])
    have, b = _run(exe, 13, saved=mine)
    assert have == 1 and b == mine


def test_a_saved_block_for_the_other_mech_is_replaced(exe):
    # node 10 is the playfield mech (1); a topper block there is not its own
    have, b = _run(exe, 10, saved=_cal(2, TOPPER))
    assert b == _cal(1, PLAYFIELD)


@pytest.mark.parametrize("node,game", [
    (10, "godzilla_le"), (13, "jurassic_park_le"), (9, "king_kong_le"),
    (12, "king_kong_pro"),
])
def test_only_king_kongs_two_kong_boards(exe, node, game):
    have, b = _run(exe, node, game=game)
    assert have == 0 and b == bytes(66)


def test_king_kong_pro_gets_the_topper(exe):
    have, b = _run(exe, 13, game="king_kong_pro")
    assert have == 1 and b == _cal(2, TOPPER)


def test_pad_nb_factory_0_leaves_the_board_blank(exe):
    have, b = _run(exe, 10, PAD_NB_FACTORY="0")
    assert have == 0 and b == bytes(66)


def test_the_topper_block_is_the_one_the_game_builds(exe):
    # PAD-1770: checked against the game's own topper builder (0x6da34 on
    # king_kong_le 1.01), which writes its check halfword as ~(sum ^ 0x6c2c),
    # not the validator's sum ^ 0x93d3: the two must agree for the game to
    # take the block instead of wiping it and switching the topper Kong off.
    have, b = _run(exe, 13)
    built = bytearray(64)
    built[0:4] = bytes([2]) + b"SKK"
    built[4:9] = bytes(TOPPER[:5])
    built[10:12] = (~((sum(built[4:10]) & 0xFFFF) ^ 0x6C2C) & 0xFFFF).to_bytes(2, "little")
    assert have == 1
    assert b[:64] == bytes(built)
