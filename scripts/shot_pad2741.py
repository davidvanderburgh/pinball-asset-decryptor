"""PAD-2741 proof shots: the Blocks palette's Mechanisms with the slingshot blocks, and a mode that uses them.

    python scripts/shot_pad2741.py <repo to run> <out dir> --prefix before|after

shot_pad2682.py's server, card and pages with the slingshots' blocks in place of the pop bumpers' (before PAD-2741: on
the pop bumper block, the last one there was).
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import shot_pad2682 as S  # noqa: E402

ONE = os.environ.get("PAD2741_ONE", "Left slingshot")


def _slings(b):
    if isinstance(b, dict):
        b = {k: _slings(v) for k, v in b.items()}
        if b.get("op") == "pop_power":
            b.update(op="sling_power", which="all" if b["which"] == "all" else ONE)
    return [_slings(x) for x in b] if isinstance(b, list) else b


pops, hover = S.program, S._hover_palette
S.program = lambda new: _slings(pops(new))
S._hover_palette = lambda page, label: hover(page, "Set slingshot power" if "after" in sys.argv else "Set pop bumper power")

if __name__ == "__main__":
    S.main()
