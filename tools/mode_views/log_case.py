"""PAD-2413: the log's data lines in the emulator proofs' blocks modes: values and conditions, with and without a name.

blocks(var) goes in a mode's "when the mode starts", where *var* holds 1; expect(var) is the lines a log then has."""


def _data(value, text=""):
    return {"op": "log", "what": "data", "text": text, "value": value}


def blocks(var):
    v, n = {"k": "var", "name": var}, lambda x: {"k": "num", "v": x}
    return [_data(v),
            _data({"k": "op", "op": "*", "a": v, "b": n(12)}, '5% of "it"'),
            _data({"k": "op", "op": "-", "a": v, "b": n(8)}),
            _data({"k": "running"}),
            _data({"k": "not", "a": {"k": "running"}}, "over yet"),
            _data({"k": "cmp", "op": ">=", "a": v, "b": n(1)})]


def expect(var):
    return ("says: %s = 1" % var, 'says: 5% of "it" = 12', "says: (%s - 8) = -7" % var,
            "says: the mode is running = yes", "says: over yet = no", "says: %s >= 1 = yes" % var)
