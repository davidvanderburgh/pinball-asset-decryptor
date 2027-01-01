"""PAD-2748 proof shots: the Blocks editor's drop target conditions on the makers that share the JJP editor.

    python scripts/shot_pad2748.py <repo to run> <out dir> --prefix before|after [--only jjp,pb,spooky]

Serves <repo> as shot_pad2691 does and shoots the Conditions group of the palette, <prefix>_drop-conditions-<maker>.png.
before: the script asks what it could ask; after: two Ifs hold the two new conditions.  Nothing is built.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import shot_pad2691 as S  # noqa: E402
from shot_pad2268 import _num as n  # noqa: E402

S.TICKET, S.SHOT = "PAD-2748", "drop-conditions"
#: name -> (manufacturer, the api's prefix, its input, "bank:target (0 = the bank):state" of the after shot)
S.CASES = {"jjp": ("jjp", "jjp", "JJP/Godfather-v02.03.iso", "bad_guy:1:up *:0:down"),
           "pb": ("pb", "pb", "Pinball Brothers/pbpp_predator_game_1_0_1.upd", "left:2:down left:0:down"),
           "spooky": ("spooky", "spk", "Spooky/2026.07.15.ed", "gro:1:down gro:0:some")}
S.HEAD = "Conditions"


def program(drops):
    def scr(cond):
        return {"op": "if", "cond": cond, "then": [{"op": "score", "points": n(1000000)}], "else": None}
    do = [scr({"k": "drops", "what": w, "target": int(t), "state": s}) for w, t, s in drops] or [scr({"k": "running"})]
    return {"format": 1, "vars": [], "scripts": [{"hat": {"kind": "every", "seconds": 1}, "do": do}]}


S.program = program

if __name__ == "__main__":
    S.main()
    os._exit(0)
