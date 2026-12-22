"""PAD-2267: the bit operators' case in the makers' rig proofs (pb_modes/proof_pbblocks.py, spooky proc/proof_spkblocks.py).

The blocks that work out every CASE on the running game and log "bits <name> ok", or "bits <name> WRONG". Both numbers
come from variables, so the game's own interpreter does the sum. The two variables are VARS: the mode must list them.
"""

VARS = [{"name": "bits", "reset": "mode"}, {"name": "by", "reset": "mode"}]

#: name, the Change block's how, the operator as a value, a, b, what a becomes
CASES = (("and", "and", "&", 12, 10, 8), ("or", "or", "|", 12, 3, 15), ("xor", "xor", "^", 15, 5, 10),
         ("clear", "clear", "&~", 15, 4, 11), ("left", "shl", "<<", 3, 4, 48), ("right", "shr", ">>", -8, 1, -4),
         ("far", "shl", "<<", 1, 64, 0))


def _num(v):
    return {"k": "num", "v": v}


def _is(a, b):
    return {"k": "cmp", "op": "==", "a": a, "b": b}


def _log(name, cond):
    return {"op": "if", "cond": cond, "then": [{"op": "log", "text": "bits %s ok" % name}],
            "else": [{"op": "log", "text": "bits %s WRONG" % name}]}


def blocks():
    bits, by = {"k": "var", "name": "bits"}, {"k": "var", "name": "by"}
    out = []
    for name, how, op, a, b, want in CASES:
        out += [{"op": "set", "var": "bits", "value": _num(a)}, {"op": "set", "var": "by", "value": _num(b)},
                _log(name + " value", _is({"k": "op", "op": op, "a": bits, "b": by}, _num(want))),
                {"op": "change", "var": "bits", "how": how, "by": by}, _log(name, _is(bits, _num(want)))]
    return out


def expect():
    return tuple("bits %s ok" % (c[0] + w) for c in CASES for w in (" value", ""))
