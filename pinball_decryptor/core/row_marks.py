"""PAD-2223: which row of a blocks program each of its checker's lines is about.

Ben (Discord): "In a complex mode it may be difficult to figure out which warning relates to which line. Is it
possible to have an icon on the line when there is an error?" Every maker's blocks checker (Stern's
plugins/stern/block_modes.py, JJP's plugins/jjp/block_modes.py, and the Pinball Brothers and Spooky ones built on
it) appends its lines to one list as it walks the scripts in order. While it checks a row it notes where that row's
lines start; :func:`mark` then gives the lines added since that row's path, and :func:`marks_of` turns the list into
what the Blocks page marks: ``[{"text", "paths"}]``, in the order of the list with repeats taken out.

A path is the row's place in the program, as the page's editor holds it: ``["scripts", i, "do", j]`` for a block
(``[..., j, "then", k]`` inside an If), ``["scripts", i, "hat"]`` for a script's When block. A line said of no row
(the mode as a whole) has no paths.
"""


def mark(at, out, n0, path):
    """The lines of ``out`` from index ``n0`` on are about the row at ``path``. ``at`` maps an index of ``out`` to
    its path; a line already given one (an inner row checked first) keeps it."""
    for k in range(n0, len(out)):
        at.setdefault(k, list(path))


def marks_of(out, at):
    """``[{"text", "paths"}]`` for each line of ``out`` once, in order: the paths of every row it was said of."""
    paths, order = {}, []
    for k, t in enumerate(out):
        if t not in paths:
            paths[t] = []
            order.append(t)
        if k in at and at[k] not in paths[t]:
            paths[t].append(at[k])
    return [{"text": t, "paths": paths[t]} for t in order]


def merge(marks, more):
    """``marks`` with the paths ``more`` gives the same lines added (a checker built on another's: Pinball Brothers'
    and Spooky's on JJP's). A line only ``more`` has is left out: the checker dropped it."""
    extra = {}
    for m in more:
        extra.setdefault(m["text"], []).extend(m["paths"])
    out = []
    for m in marks:
        paths = [list(p) for p in m["paths"]]
        for p in extra.get(m["text"], ()):
            if p not in paths:
                paths.append(list(p))
        out.append({"text": m["text"], "paths": paths})
    return out
