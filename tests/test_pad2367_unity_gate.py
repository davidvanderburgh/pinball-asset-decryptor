"""PAD-2367: the coil gate of the Spooky Unity titles (padunity.so) holds the game's coils for hold_ball and blocks one
launch coil for auto_launch, on both board protocols.  The shipped library is loaded and written through."""
import os
import sys

import pytest

SO = os.path.join(os.path.dirname(__file__), "..", "tools", "spooky_emu", "modes", "unity", "prebuilt", "padunity.so")
RUN = r"""
import ctypes, os, sys
lib = ctypes.CDLL(sys.argv[1]); board = sys.argv[2]
r, w = os.pipe(); r2 = os.dup2(r, 40); w2 = os.dup2(w, 41); os.set_blocking(40, False)
lib.write.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_size_t]; lib.write.restype = ctypes.c_ssize_t
if board == "warden":
    pulse = lambda c: bytes([0x3E, 132, c, 30]); hold = lambda c: bytes([0x3E, 129, c]); off = lambda c: bytes([0x3E, 130, c])
else:
    pulse = lambda c: bytes([0x3C, 23, 0x83, c]) ; hold = lambda c: bytes([0x3C, 18, 0x85, c, 1]); off = lambda c: bytes([0x3C, 18, 0x85, c, 0])
def send(m):
    assert lib.write(41, m, len(m)) == len(m)
    try: return os.read(40, 500)
    except BlockingIOError: return b""
def kept():
    a = (ctypes.c_int * 16)(); return list(a[:lib.pad_gate_kept(a, 16)])
assert send(pulse(5)) == pulse(5)
lib.pad_gate_block(7, 1)                             # the launch coil alone is quiet
assert send(pulse(7)) == b"" and send(pulse(5)) == pulse(5)
assert send(pulse(5) + pulse(7) + pulse(6)) == pulse(5) + pulse(6)
lib.pad_gate_block(7, 1); lib.pad_gate_block(7, 0)   # twice on, once off: off
assert send(pulse(7)) == pulse(7)
lib.pad_gate_pass(9, 1); lib.pad_gate(2)             # hold_ball: only the passed coils fire
assert send(pulse(9)) == pulse(9)
assert send(pulse(6)) == b"" and send(pulse(5)) == b"" and send(pulse(6)) == b""
assert kept() == [5, 6], kept()                      # in the order asked last
assert send(hold(8)) == b"" and 8 in kept()
assert send(off(8)) == off(8) and 8 not in kept()    # let go again: nothing to replay
assert send(off(5)) == off(5) and 5 in kept()        # a pulse stays asked for
lib.pad_gate(0)
assert lib.pad_gate_kick(5) == 1 and os.read(40, 500) == pulse(5)
assert send(pulse(6)) == pulse(6)
print("OK")
"""


@pytest.mark.skipif(sys.platform != "linux" or os.uname().machine != "x86_64", reason="a Linux x86-64 library")
@pytest.mark.parametrize("board", ["warden", "pinotaur"])
def test_the_gate_holds_keeps_and_replays_the_games_coils(board, tmp_path):
    import subprocess
    p = subprocess.run([sys.executable, "-c", RUN, os.path.abspath(SO), board], capture_output=True, text=True,
                       cwd=str(tmp_path), timeout=60)
    assert p.returncode == 0 and "OK" in p.stdout, p.stdout + p.stderr
