"""PAD-1840: an emulator root's /dev/null, zero, random and urandom are real
char nodes on disk, not empty placeholder files.

The runs bind the host's nodes over them inside their private namespace, but
anything entering a slot root from outside a run (a side process, a chroot
proof) found empty files: /dev/urandom read 0 bytes, so openssl could not seed,
and writes to /dev/null piled up on disk. Proven on rig 1 (Godzilla LE 1.16):
after a root run the nodes are 1:3/1:5/1:8/1:9 and openssl seeds in a chroot.
"""
import re
from pathlib import Path

import pytest

TOOLS = Path(__file__).resolve().parent.parent / "tools"
NODES = {"null": "1:3", "zero": "1:5", "random": "1:8", "urandom": "1:9"}


@pytest.mark.parametrize("script", [
    "spike2_emu/run_game.sh",
    "spike3_emu/s3run.sh",
    "spike1_emu/emu_root.sh",
])
def test_root_dev_nodes_are_made_real(script):
    text = (TOOLS / script).read_text(encoding="utf-8")
    loop = re.search(r"for d in ((?:\w+:\d+:\d+ ?)+); do", text)
    assert loop, f"{script}: no real-node loop"
    pairs = dict(p.split(":", 1) for p in loop.group(1).split())
    for name, mm in NODES.items():
        assert pairs.get(name) == mm, f"{script}: /dev/{name} should be {mm}"
    body = text[loop.end():loop.end() + 400]
    assert '[ -c "$R/dev/$n" ]' in body and "mknod -m 666" in body
    # the real-node loop comes before the placeholder loop, so an old empty
    # placeholder is replaced rather than kept by its `[ -e ] ||`
    assert loop.start() < re.search(r"for [df] in null zero ", text).start()


def test_spike2_only_makes_nodes_as_root():
    text = (TOOLS / "spike2_emu/run_game.sh").read_text(encoding="utf-8")
    i = text.index("for d in null:1:3")
    assert 'if [ "$(id -u)" = 0 ]; then' in text[i - 200:i]
