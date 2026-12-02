"""Every node board answers `fc` with a chip ID of its own (PAD-1780).

King Kong makes each Kong board's serial number from the board's `fc` reply,
its 16-byte chip ID (0x6e134 topper node 13, 0x2bf8f0 playfield node 10 on
king_kong_le 1.01): the four LE32 words XORed, bit 31 cleared. It keeps the
serial as a key that says "this board's calibration is already copied in"
(adjustment 425 topper, 417 playfield). A key of 0, or one unlike the board's
serial, makes the game copy the board's calibration over the Kong limit
adjustments again and log it to /dump/kong_mech_topper_adjustment.txt.

The rig answered `fc` with zeros, so the serial was 0, the key stayed 0 and
every boot copied the calibration again. This compiles the REAL nb_chip_uid()
out of hwshim.c and checks what is worth failing on:

  * THE SERIAL THE GAME MAKES IS NEVER 0, for every node a bus can address.
  * IT IS THE SAME EVERY BOOT (a key stored once must match the next boot)
    and DIFFERS PER BOARD (the playfield and topper Kong are two chips).
  * THE fc REPLY USES IT, and PAD_NB_RT's test pattern and PAD_NB_UID=0
    still turn it off.
"""
import os
import re
import shutil
import struct
import subprocess

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SHIM = os.path.join(ROOT, "tools", "spike2_emu", "hwshim.c")
CC = shutil.which("gcc") or shutil.which("cc") or shutil.which("clang")

pytestmark = [
    pytest.mark.skipif(not os.path.isfile(SHIM), reason="rig not present"),
]

HARNESS = r"""
#include <stdio.h>
%s
int main(void)
{
    unsigned nid, k;
    unsigned char p[16];
    for (nid = 0; nid < 64; nid++) {
        nb_chip_uid(nid, p);
        printf("%%u ", nid);
        for (k = 0; k < 16; k++) printf("%%02x", p[k]);
        printf("\n");
    }
    return 0;
}
"""


def _src():
    return open(SHIM, encoding="utf-8", errors="replace").read()


def _extract(name):
    src = _src()
    m = re.search(r"^static [^\n]*\b%s\([^;{]*\)\s*\{" % re.escape(name), src, re.M)
    assert m, "%s not found in hwshim.c - did it get renamed?" % name
    depth, j = 0, src.index("{", m.start())
    while j < len(src):
        depth += {"{": 1, "}": -1}.get(src[j], 0)
        if depth == 0:
            return src[m.start():j + 1]
        j += 1
    raise AssertionError("unbalanced braces reading %s" % name)


def _game_serial(uid):
    """The serial King Kong makes from an fc reply (0x6e134 / 0x2bf8f0)."""
    w = struct.unpack("<4I", uid)
    return (w[0] ^ w[1] ^ w[2] ^ w[3]) & 0x7FFFFFFF


@pytest.fixture(scope="module")
def uids(tmp_path_factory):
    if not CC:
        pytest.skip("no C compiler on this host")
    d = tmp_path_factory.mktemp("chipuid")
    src = d / "chipuid.c"
    src.write_text(HARNESS % _extract("nb_chip_uid"), encoding="utf-8")
    out = d / ("chipuid.exe" if os.name == "nt" else "chipuid")
    r = subprocess.run([CC, "-O1", "-Wall", "-o", str(out), str(src)],
                       capture_output=True, text=True)
    assert r.returncode == 0, "nb_chip_uid did not compile:\n" + r.stderr
    got = {}
    for _ in range(2):                       # two "boots"
        r = subprocess.run([str(out)], capture_output=True, text=True)
        assert r.returncode == 0, r.stderr
        boot = {}
        for line in r.stdout.split("\n"):
            if line.strip():
                nid, hexs = line.split()
                boot[int(nid)] = bytes.fromhex(hexs)
        got.setdefault("boots", []).append(boot)
    return got["boots"]


def test_the_game_serial_is_never_zero(uids):
    for nid, uid in uids[0].items():
        assert len(uid) == 16
        assert _game_serial(uid) != 0, "node %d would read serial 0" % nid


def test_the_serial_is_the_same_every_boot(uids):
    assert uids[0] == uids[1]


def test_each_board_has_its_own_serial(uids):
    serials = [_game_serial(u) for u in uids[0].values()]
    assert len(set(serials)) == len(serials)
    assert _game_serial(uids[0][10]) != _game_serial(uids[0][13])


def test_the_fc_reply_answers_the_chip_id():
    src = _src()
    m = re.search(r"nb_req\[2\] == 0xfc && plen >= 16 &&\s*!getenv\(\"PAD_NB_RT\"\)\)"
                  r"\s*\{(.*?)\n            \}", src, re.S)
    assert m, "the fc reply no longer calls nb_chip_uid under PAD_NB_RT"
    body = m.group(1)
    assert 'getenv("PAD_NB_UID")' in body and "e[0] == '0'" in body
    assert "nb_chip_uid((unsigned)(nb_req[0] & 0x3f), p)" in body
    # it comes after PAD_NB_RT's own pattern fill, which must still name fc
    assert src.index("nb_req[2] == 0xf9 || nb_req[2] == 0xfc") < m.start()
