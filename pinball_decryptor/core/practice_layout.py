"""The practice menu's order, folders, names and countdown on the makers that keep a title.cfg (PAD-2372).

title.cfg holds the menu as ``practice_row`` lines, one a line of the menu, plus ``practice_count``,
``practice_title`` and ``practice_normal`` (``tools/jjp_emu/MODES.md`` "The practice menu's order"). With no rows the
runtime shows every mode in its own order, as it always has.

Each runtime lays the rows out itself, because only it knows which modes loaded: ``tools/jjp_emu/padlayout.h`` (Jersey
Jack, Pinball Brothers), ``PadModes.cs``, ``pad_modes.gd`` and ``padmodes_proc.py``. :class:`Menu` is the reference
they are tested against, and what the Start menu tab's preview walks. The rows' grammar is
``tools/jjp_emu/mkjjpmodes.py`` ``parse_practice_row``, handed in as *MJ*."""

KEYS = ("practice_row", "practice_count", "practice_title", "practice_normal")
BACK = "< BACK"
HINT = "FLIPPERS: CHOOSE   START: PLAY"
HINT_FOLDERS = "FLIPPERS: CHOOSE   BOTH: OPEN   START: PLAY"


def rows(MJ, text):
    """The good rows of title.cfg's ``practice_row`` value (its lines newline-joined):
    ``[{depth, kind, hide, id, name}]``."""
    out = []
    for line in (text or "").splitlines():
        if line.strip():
            bad, got = MJ.parse_practice_row(line)
            if not bad:
                out.append(got)
    return out[:MJ.PRACTICE_ROWS_MAX]


def text(got):
    """:func:`rows` the other way: the ``practice_row`` value."""
    out = []
    for r in got:
        s = "%d %s%s" % (r["depth"], "hide " if r.get("hide") else "", r["kind"])
        if r.get("id"):
            s += " " + r["id"]
        if r.get("name"):
            s += " | " + r["name"]
        out.append(s)
    return "\n".join(out)


def resolve(got, cands, top_depth=4):
    """The menu's lines: ``[{kind, id, label, parent}]`` (*parent*: the index of the folder it is in, -1 none).

    *cands*: what the machine can start, ``[(kind, id, label)]`` in the order it shows them with no rows. A row whose
    mode is gone is left out, a mode no row names goes at the end of the first page, and a folder with nothing to
    play in it is not shown."""
    used, of_row = set(), {}
    for n, r in enumerate(got):
        if r["kind"] in ("folder", "games"):
            continue
        for c, (kind, cid, _label) in enumerate(cands):
            if c not in used and kind == r["kind"] and cid.lower() == r["id"].lower():
                used.add(c)
                of_row[n] = c
                break
    items, at, can = [], {}, 0

    def add(kind, cid, label, parent):
        items.append({"kind": kind, "id": cid, "label": label, "parent": parent})

    for n, r in enumerate(got):
        if r.get("hide"):
            if r["kind"] == "games":
                used.update(c for c, x in enumerate(cands) if x[0] == "game")
            continue
        if r["kind"] not in ("folder", "games") and n not in of_row:
            continue
        depth = min(r["depth"], can)
        parent = at[depth - 1] if depth else -1
        can = depth
        if r["kind"] == "folder":
            at[depth] = len(items)
            can = min(depth + 1, top_depth)
            add("folder", "", r["name"] or "FOLDER", parent)
        elif r["kind"] == "games":
            for c, (kind, cid, label) in enumerate(cands):
                if kind == "game" and c not in used:
                    used.add(c)
                    add(kind, cid, label, parent)
        else:
            kind, cid, label = cands[of_row[n]]
            add(kind, cid, r["name"] or label, parent)
    for c, (kind, cid, label) in enumerate(cands):
        if c not in used:
            add(kind, cid, label, -1)
    shown = [i["kind"] != "folder" for i in items]
    for n in range(len(items) - 1, -1, -1):
        if shown[n] and items[n]["parent"] >= 0:
            shown[items[n]["parent"]] = True
    new = {}
    for n, i in enumerate(items):
        if shown[n]:
            new[n] = len(new)
    return [dict(i, parent=new.get(i["parent"], -1)) for n, i in enumerate(items) if shown[n]]


class Menu:
    """The menu as a player walks it: :meth:`lines` of the page on the screen, ``sel`` the line picked."""

    def __init__(self, items, normal="NORMAL GAME", title="PRACTICE"):
        self.items, self.normal, self.title = items, normal, title
        self.open, self.sel = -1, 0

    def page(self):
        return [n for n, i in enumerate(self.items) if i["parent"] == self.open]

    def lines(self):
        first = self.normal if self.open < 0 else BACK
        return [first] + [self.items[n]["label"] + (" >" if self.items[n]["kind"] == "folder" else "")
                          for n in self.page()]

    def heading(self):
        return self.title if self.open < 0 else self.items[self.open]["label"]

    def move(self, step):
        self.sel = (self.sel + step) % (len(self.page()) + 1)

    def both(self):
        """Both flippers: into a folder, or back out of one."""
        here = self.items[self.page()[self.sel - 1]] if self.sel else None
        if here and here["kind"] == "folder":
            self.open, self.sel = self.page()[self.sel - 1], 1
        elif self.open >= 0:
            was, self.open = self.open, self.items[self.open]["parent"]
            self.sel = self.page().index(was) + 1

    def pick(self):
        """What Start plays: an item, or None for a normal game."""
        here = self.items[self.page()[self.sel - 1]] if self.sel else None
        return here if here and here["kind"] != "folder" else None
