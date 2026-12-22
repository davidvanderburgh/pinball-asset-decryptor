"""PAD-2235: the Change a variable block adds, takes away, multiplies or divides.

Ben (Discord): "Can the "by" be changed to another drop down option that would allow you to add/subtract/multiply/
divide by a certain number? ... Easiest option could be to truncate any fraction of a whole number."

A Change block is ``{"op": "change", "var": name, "by": <number slot>, "how": "add"|"sub"|"mul"|"div"}``. ``how`` is
new: a block without it adds, as every Change block saved before it did. Every maker's blocks (Stern Spike 2, its
simulator, Jersey Jack, and the padvm runtime of Spooky and Pinball Brothers) already has an arithmetic value
``{"k": "op", "op": "+-*/", ...}`` whose ``/`` drops the fraction (toward zero) and gives 0 for a 0 divisor. So a
Change that does not add is built as a Set of the variable to ``var <op> by``: no runtime learns anything new, and an
adding Change builds exactly what it built before.

PAD-2267 (Ben again): bits, so one variable holds the state of many things (drop target 1 is worth 1, the next 2, 4,
8...). The arithmetic value also takes ``& | ^ &~ << >>`` and a Change the hows ``and or xor clear shl shr``. ``&~`` is
a AND NOT b: it clears b's bits. Everywhere: values are 64-bit signed (32-bit on Spooky's pinHeck games), a shift count
below 0 or past the last bit gives 0, a left shift drops what falls off the top and a right shift keeps the sign.
"""

HOWS = ("add", "sub", "mul", "div", "and", "or", "xor", "clear", "shl", "shr")
OPS = {"sub": "-", "mul": "*", "div": "/", "and": "&", "or": "|", "xor": "^", "clear": "&~", "shl": "<<", "shr": ">>"}


def how(b):
    """The block's ``how``: "add" when it has none."""
    return (b.get("how") or "add") if isinstance(b, dict) else "add"


def problem(b, where):
    """A checker's line for a Change block whose ``how`` is not one this version knows, else ""."""
    if how(b) in HOWS:
        return ""
    return "%s changes a variable in a way this version does not know." % where


def as_set(b):
    """The value a Change block that does not add sets its variable to (``var <op> by``), or None when it adds."""
    op = OPS.get(how(b))
    if op is None:
        return None
    return {"k": "op", "op": op, "a": {"k": "var", "name": b.get("var")}, "b": b.get("by")}
