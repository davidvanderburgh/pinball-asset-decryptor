"""PAD-2041: the Modes tab's Script page on a Spooky blocks mode, proven in the emulator.

proof_spkblocks.py's two modes (between them every hat, block, value and condition the P-ROC runtime offers) are
turned into the Script page's text by the Spooky tab's own call (spk_blocks_script), read back by its own call
(spk_blocks_read_script) and written in place of the blocks the proof made, then staged as Try it would. The rig
then plays them exactly as PAD-2039's proof does, and --check wants the same lines.

    python proof_pad2041.py <port label> <out dir>   -> <out>/modes (with <slug>.script.py), <out>/pad
"""
import io
import json
import os
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(HERE))))
sys.path.insert(0, HERE)
sys.path.insert(0, REPO)
import proof_spkblocks as P  # noqa: E402
from pinball_decryptor.plugins.spooky import custom_modes as SM  # noqa: E402
from pinball_decryptor.webui.modes_spooky import SpookyModesMixin  # noqa: E402


def main(label, out):
    mk = P._mk()
    port = mk.load_port(label)
    md, pad = os.path.join(out, "modes"), os.path.join(out, "pad")
    P.write_modes(port, md)
    tab = SpookyModesMixin.__new__(SpookyModesMixin)
    bm = SM.mk().spk().jb()
    for fn in ("1_blk.blocks.json", "2_two.blocks.json"):
        path = os.path.join(md, fn)
        with io.open(path, encoding="utf-8") as f:
            made = json.load(f)
        text = tab.spk_blocks_script(made)["text"]
        got = tab.spk_blocks_read_script(text)
        if "program" not in got:
            print("PROBLEM %s: the Script page could not read its own text: %s" % (fn, got))
            return 1
        with io.open(path[:-len(".blocks.json")] + ".script.py", "w", newline="") as f:
            f.write(text)
        with io.open(path, "w", newline="") as f:
            f.write(json.dumps(got["program"], indent=1))
        print("SCRIPT %s: %d lines, read back %s" % (fn, text.count("\n") + 1,
                                                    "unchanged" if got["program"] == bm.normalize(made) else "CHANGED"))
    modes, problems = mk.check_modes(md, port)
    for p in problems:
        print("PROBLEM %s" % p)
    if problems:
        return 1
    if os.path.isdir(pad):
        shutil.rmtree(pad)
    mk.stage(md, pad, port)
    print("MODES=%s" % md)
    print("PAD=%s" % pad)
    print("SWITCHES='%s'" % P.switches(port))
    return 0


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    sys.exit(main(sys.argv[1], sys.argv[2]))
