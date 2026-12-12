"""PAD-2041: the Modes tab's Script page on a Pinball Brothers blocks mode, proven in the emulator.

proof_pbblocks.py's two modes (between them every hat, block, value and condition PB offers) are turned into the
Script page's text by the PB tab's own call (pb_blocks_script), read back by its own call (pb_blocks_read_script) and
written in place of the blocks the proof made, before they are checked and built into padmodes.cfg. The rig then
plays them with proof_pbblocks.sh, exactly as PAD-2035's proof does.

    python proof_pad2041.py <port label> <out dir>   -> <out>/modes (with <slug>.script.py), <out>/vm
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, HERE)
sys.path.insert(0, REPO)
import proof_pbblocks as P  # noqa: E402
from pinball_decryptor.plugins.pb import custom_modes as PM  # noqa: E402
from pinball_decryptor.webui.modes_pb import PbModesMixin  # noqa: E402

_write = P.write_modes


def write_modes(port, md, with_media=True):
    """proof_pbblocks's modes, each sent through the Script page and back, then checked as it checks them."""
    _write(port, md, with_media)
    tab = PbModesMixin.__new__(PbModesMixin)
    bm = PM._bm()
    for fn in ("1_blk", "2_two"):
        path = os.path.join(md, fn + P.B.SUFFIX)
        with open(path, encoding="utf-8") as f:
            made = json.load(f)
        text = tab.pb_blocks_script(made)["text"]
        got = tab.pb_blocks_read_script(text)
        if "program" not in got:
            raise SystemExit("PROBLEM %s: the Script page could not read its own text: %s" % (fn, got))
        with open(os.path.join(md, fn + ".script.py"), "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            json.dump(got["program"], f, indent=1)
        print("SCRIPT %s: %d lines, read back %s" % (fn, text.count("\n") + 1,
                                                    "unchanged" if got["program"] == bm.normalize(made) else "CHANGED"))
    return P.M.check(md, port)


P.write_modes = write_modes

if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    sys.exit(P.main(sys.argv[1], sys.argv[2]))
