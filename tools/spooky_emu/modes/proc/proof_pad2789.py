"""PAD-2789: the emulator proof of When a drop target is hit: one mode, DROP, for a title of any maker that has drop targets.

    python proof_pad2789.py <pb|spooky|bof|ap|jjp> <port label> <out dir> [<group it listens to>] [<group it knocks down>]

  A switch starts it (START=). "one" = a target of the group was hit while it runs, "any" = any target at any time, "idle" =
  any target while it does not run. With a group to knock down it does that itself 10 seconds in: that is no hit.
Prints what proof_pad2691.py prints, whose staging this is, and a SW= line: each switch of the group | made = down?
"""
import importlib
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import proof_pad2691 as P  # noqa: E402

KNOCK_AT = 2            # times GAP seconds


def program(group, knock=""):
    def make(start, _up="*", _down=""):
        def num(v):
            return {"k": "num", "v": v}

        def hit(what, when, text):
            return {"hat": {"kind": "drop_hit", "what": what, "when": when}, "do": [{"op": "log", "text": text}]}
        scripts = [{"hat": {"kind": "mode_start"}, "do": [{"op": "log", "text": "runs"}]},
                   hit(group, "running", "one"), hit("*", "any", "any"), hit("*", "idle", "idle")]
        if knock:
            at = {"k": "cmp", "op": "=", "a": {"k": "var", "name": "n"}, "b": num(KNOCK_AT)}
            scripts.append({"hat": {"kind": "every", "seconds": P.GAP}, "do": [
                {"op": "change", "var": "n", "by": num(1)},
                {"op": "if", "cond": at, "then": [{"op": "drop", "what": knock, "to": "down"}], "else": None}]})
        if start:
            scripts.insert(0, {"hat": {"kind": "shot", "shot": start, "when": "idle"}, "do": [{"op": "start_mode"}]})
        return {"v": 1, "vars": [{"name": "n", "start": 0, "reset": "mode"}], "scripts": scripts}
    return make


def port_of(maker, label):
    if P.ROOT not in sys.path:
        sys.path.insert(0, P.ROOT)
    if maker == "ap":
        from pinball_decryptor.plugins import proc_modes
        return proc_modes.maker("ap").load_port(label)
    return importlib.import_module("pinball_decryptor.plugins.%s.custom_modes" % maker).load_port(label)


def main(maker, label, out, group="*", knock=""):
    was, P.program = P.program, program(group, knock)
    try:
        rc = P.main(maker, label, out, "*", knock)
    finally:
        P.program = was
    if rc:
        return rc
    from pinball_decryptor.plugins.jjp import block_drops as DR
    port = port_of(maker, label)
    ids = port.get("switch_ids") or {}
    if isinstance(ids, list):
        ids = dict(zip(port["switches"], ids))
    for what in dict.fromkeys((group, "*")):
        print("SW=%s|%s" % (what, " ".join("%s:%d" % (ids.get(s, s), d) for s, d in DR.hit_switches(port, what))))
    return 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))
