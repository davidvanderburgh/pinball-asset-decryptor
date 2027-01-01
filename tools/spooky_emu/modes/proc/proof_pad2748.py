"""PAD-2748: the emulator proof of "a drop target / a bank is up or down": one mode, DROP, for any maker's title with drop targets.

    python proof_pad2748.py <pb|spooky|bof|ap|jjp> <port label> <out dir> [<group it asks about>]

  A switch starts it (START=) and, hit again, makes it stand the group up.  Every second it asks all three states of the
  group, of every bank (*) and of each target of the group, and logs the whole answer when it changed, as one number, a digit
  each in that order: 1 up, 2 partly down, 4 down; 0 none of them was true.  Prints what proof_pad2789.py prints, whose
  staging this is.
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import proof_pad2789 as P  # noqa: E402

NAMES = {"up": 1, "some": 2, "down": 4}


def program(group, count):
    """The DROP mode's blocks: one number holds the answer, a digit each: group, every bank, target 1..."""
    def num(v):
        return {"k": "num", "v": v}

    def ask(what, target, state, add):
        return {"op": "if", "cond": {"k": "drops", "what": what, "target": target, "state": state},
                "then": [{"op": "change", "var": "now", "by": num(add)}], "else": None}
    ask_ = [ask(what, 0, s, v * 10 ** at) for at, what in ((count + 1, group), (count, "*")) for s, v in NAMES.items()]
    ask_ += [ask(group, t, s, v * 10 ** (count - t)) for t in range(1, count + 1) for s, v in (("up", 1), ("down", 4))]
    now, was = {"k": "var", "name": "now"}, {"k": "var", "name": "was"}
    tick = [{"op": "set", "var": "now", "value": num(0)}] + ask_ + [
        # both forms in one condition, and a block behind them: every number of the word was read
        {"op": "if", "cond": {"k": "and", "a": {"k": "not", "a": {"k": "cmp", "op": "=", "a": now, "b": was}},
                              "b": {"k": "or", "a": {"k": "drops", "what": "*", "target": 0, "state": "some"},
                                    "b": {"k": "cmp", "op": ">=", "a": now, "b": num(0)}}},
         "then": [{"op": "log", "what": "data", "text": "state", "value": now}, {"op": "set", "var": "was", "value": now}],
         "else": None}]

    def make(start, _up="*", _down=""):
        return {"v": 1, "vars": [{"name": n, "start": v, "reset": "kept"} for n, v in (("now", 0), ("was", -1))], "scripts": [
            {"hat": {"kind": "shot", "shot": start, "when": "idle"}, "do": [{"op": "start_mode"}]},
            {"hat": {"kind": "mode_start"}, "do": [{"op": "log", "text": "runs"}]},
            {"hat": {"kind": "shot", "shot": start, "when": "running"}, "do": [{"op": "drop", "what": group, "to": "up"}]},
            {"hat": {"kind": "every", "seconds": 1}, "do": tick}]}
    return make


def main(maker, label, out, group="*", _knock=""):
    port = P.port_of(maker, label)
    from pinball_decryptor.plugins.jjp import block_drops as DR
    count = len(DR.hit_switches(port, group))
    was, P.program = P.program, lambda g, _k="": program(g, count)
    try:
        return P.main(maker, label, out, group)
    finally:
        P.program = was


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))
