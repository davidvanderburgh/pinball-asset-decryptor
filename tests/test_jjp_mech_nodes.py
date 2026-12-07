"""The mechanism boards a JJP title expects (PAD-1954, tools/jjp_emu/padpath.sh).

Godfather's lamps are on ten LilyPad boards; with none up it shows HARDWARE
ERROR, Lamp Board #1.  jjp_mech_nodes names them from the MOUNTED title, so
the Emulate tab starts them with no JJP_MECH_NODES; a title not listed gets
none, as before.
"""

import os
import re
import shutil
import subprocess

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RIG = os.path.join(ROOT, "tools", "jjp_emu")
BASH = shutil.which("bash")

pytestmark = [
    pytest.mark.skipif(not os.path.isdir(RIG), reason="rig not present"),
    pytest.mark.skipif(not BASH, reason="no bash"),
]


def _posix(p):
    p = p.replace("\\", "/")
    if re.match(r"^[A-Za-z]:/", p):
        probe = subprocess.run([BASH, "-c", "[ -d /mnt/c ] && echo wsl"],
                               capture_output=True, text=True).stdout
        pre = "/mnt/" if "wsl" in probe else "/"
        p = pre + p[0].lower() + p[2:]
    return p


def _nodes(title, env=""):
    """jjp_mech_nodes, and the list jjpcuse.sh would start, for a fake mounted
    image whose game folder is <title>."""
    script = r'''
t=$(mktemp -d) || exit 1
mkdir -p "$t/root/jjpe/gen1/%s"
printf '#!/bin/sh\n' > "$t/root/jjpe/gen1/%s/game"; chmod +x "$t/root/jjpe/gen1/%s/game"
unset JJP_MECH_NODES JJP_ISO JJP_GAME JJPEDIR
export JJP_BASE="$t" JJP_ROOT="$t/root"
%s
. "%s/padpath.sh"
echo "title=$(jjp_title)"
echo "nodes=$(jjp_mech_nodes)"
eval "$(sed -n 's/^\(MECH_NODES=.*\)$/\1/p' "%s/jjpcuse.sh")"
echo "start=$MECH_NODES"
rm -rf "$t"
''' % (title, title, title, env, _posix(RIG), _posix(RIG))
    out = subprocess.run([BASH, "-c", script], capture_output=True,
                         text=True, timeout=60)
    assert out.returncode == 0, out.stderr
    return dict(line.split("=", 1) for line in out.stdout.splitlines()
                if "=" in line)


GODFATHER_LPS = " ".join("jjplp%d" % n for n in range(100, 110))


def test_godfather_gets_its_ten_lilypad_lamp_boards():
    got = _nodes("Godfather")
    assert got["title"] == "Godfather"
    assert got["nodes"] == GODFATHER_LPS
    assert got["start"] == GODFATHER_LPS


def test_a_title_not_listed_gets_no_mechanism_boards():
    for title in ("Wonka", "GunsNRoses", "EltonJohn"):
        got = _nodes(title)
        assert got["title"] == title
        assert got["nodes"] == "" and got["start"] == ""


def test_jjp_mech_nodes_overrides_the_title_even_when_empty():
    assert _nodes("Godfather", 'export JJP_MECH_NODES=""')["start"] == ""
    assert _nodes("Wonka", 'export JJP_MECH_NODES="jjplp100 jjpstep100"')[
        "start"] == "jjplp100 jjpstep100"
