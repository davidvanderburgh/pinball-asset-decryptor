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


# ---------------------------------------------------------------- the Start menu tab: the menu as a list to edit
#: a folder inside this many others can hold nothing (the runtimes take 4 levels under the first page)
FOLDER_DEPTH = 3
#: the line that stands for the game's own modes where only the machine knows their names (Jersey Jack)
GROUP = "THE GAME'S OWN MODES"


def _claim(got, cands):
    """Which candidate each row names, as :func:`resolve` pairs them: ``{row: candidate}``."""
    used, of_row = set(), {}
    for n, r in enumerate(got):
        if r["kind"] not in ("folder", "games"):
            for c, (kind, cid, _label) in enumerate(cands):
                if c not in used and kind == r["kind"] and cid.lower() == r["id"].lower():
                    used.add(c)
                    of_row[n] = c
                    break
    return of_row


def editable(got, cands, group=False):
    """The whole menu as rows, each with what the machine calls it (``label``) and a ``key``: the rows of title.cfg,
    then the modes they leave out, as the machine adds them. *group*: the game's own modes are one line, and a line
    naming one of them is kept as it is (nobody can say here whether the game has it)."""
    of_row = _claim(got, cands)
    used, out, can, grouped = set(of_row.values()), [], 0, False

    def add(depth, kind, cid, name, label, hide=False):
        out.append({"depth": depth, "kind": kind, "id": cid, "name": name, "label": label, "hide": hide})

    for n, r in enumerate(got):
        kind, hide = r["kind"], bool(r.get("hide"))
        depth = 0 if hide else min(r["depth"], can)
        if kind == "folder":
            depth = min(depth, FOLDER_DEPTH)
            add(depth, kind, "", r["name"], r["name"])
        elif kind == "games" and group:
            if grouped:
                continue
            grouped = True
            add(depth, kind, "", "", GROUP, hide)
        elif kind == "games":
            for c, (k, cid, label) in enumerate(cands):
                if k == "game" and c not in used:
                    used.add(c)
                    add(depth, k, cid, "", label, hide)
        elif n in of_row:
            add(depth, kind, cands[of_row[n]][1], r["name"], cands[of_row[n]][2], hide)
        elif kind == "game" and group:
            add(depth, kind, r["id"], r["name"], ("PRACTICE: " + r["id"])[:31], hide)
        else:
            continue
        if not hide:
            can = depth + 1 if kind == "folder" else depth
    for c, (kind, cid, label) in enumerate(cands):
        if c not in used:
            add(0, kind, cid, "", label)
    if group and not grouped:
        add(0, "games", "", "", GROUP)
    out = [r for r in out if not r["hide"]] + [r for r in out if r["hide"]]     # the ones left off come last
    seen = {}
    for r in out:
        key = "%s:%s" % (r["kind"], (r["id"] or r["name"]).lower())
        seen[key] = seen.get(key, 0) + 1
        r["key"] = key if seen[key] == 1 else "%s:%d" % (key, seen[key])
    return out


def shown(items):
    return [r for r in items if not r["hide"]]


def _at(items, key):
    for n, r in enumerate(items):
        if r["key"] == key:
            return n
    raise ValueError("that line is not on the menu any more")


def _on(items, key):
    n = _at(items, key)
    if items[n]["hide"]:
        raise ValueError("that line is not on the menu")
    return n


def _end(items, n):
    """Where the block of row *n* ends: a folder takes all that is in it along."""
    e = n + 1
    while e < len(items) and not items[e]["hide"] and items[e]["depth"] > items[n]["depth"]:
        e += 1
    return e


def _put(items, n, at, depth):
    """Row *n* (a folder with all in it) to index *at* (counted before it leaves), *depth* folders deep."""
    e = _end(items, n)
    if n < at < e:
        raise ValueError("a folder cannot go inside itself")
    block = items[n:e]
    by = depth - block[0]["depth"]
    if any(r["kind"] == "folder" and r["depth"] + by > FOLDER_DEPTH for r in block):
        raise ValueError("folders go %d deep at most" % (FOLDER_DEPTH + 1))
    block = [dict(r, depth=r["depth"] + by, hide=False) for r in block]
    rest = items[:n] + items[e:]
    at -= (e - n) if at >= e else 0
    return rest[:at] + block + rest[at:]


def move(items, key, by, after):
    """Row *key* dropped beside row *by*: at its level, or into it when dropped just under a folder."""
    n, b = _at(items, key), _on(items, by)
    if n < b < _end(items, n):
        raise ValueError("a folder cannot go inside itself")
    into = after and items[b]["kind"] == "folder"
    return _put(items, n, b + 1 if after else b, items[b]["depth"] + (1 if into else 0))


def step(items, key, way):
    """Row *key* one place up (*way* -1) or down (1) among the rows of its page; past the end of a folder it leaves it."""
    n = _on(items, key)
    depth, e = items[n]["depth"], _end(items, n)
    if way < 0:
        p = n - 1
        while p >= 0 and items[p]["depth"] > depth:
            p -= 1
        return items if p < 0 else _put(items, n, p, items[p]["depth"])
    if e >= len(items) or items[e]["hide"]:
        return items if not depth else _put(items, n, e, depth - 1)
    if items[e]["depth"] < depth:
        return _put(items, n, e, depth - 1)
    return _put(items, n, _end(items, e), depth)


def folder_above(items, key):
    """The folder row *key* would go into: the line above it on its page, or None."""
    n = _on(items, key)
    p = n - 1
    while p >= 0 and items[p]["depth"] > items[n]["depth"]:
        p -= 1
    return items[p] if p >= 0 and items[p]["depth"] == items[n]["depth"] and items[p]["kind"] == "folder" else None


def into(items, key):
    """Row *key* into the folder above it."""
    if not folder_above(items, key):
        raise ValueError("there is no folder above it to go into")
    n = _on(items, key)
    return _put(items, n, n, items[n]["depth"] + 1)


def out_of(items, key):
    """Row *key* out of its folder, to just after it."""
    n = _on(items, key)
    depth = items[n]["depth"]
    if not depth:
        raise ValueError("it is not in a folder")
    e = n + 1
    while e < len(items) and not items[e]["hide"] and items[e]["depth"] >= depth:
        e += 1
    return _put(items, n, e, depth - 1)


def leave_off(items, key):
    """Row *key* off the menu. A folder goes for good, and what was in it takes its place."""
    n = _at(items, key)
    if items[n]["kind"] == "folder":
        e = _end(items, n)
        return items[:n] + [dict(r, depth=r["depth"] - 1) for r in items[n + 1:e]] + items[e:]
    return items[:n] + items[n + 1:] + [dict(items[n], hide=True, depth=0)]


def put_back(items, key):
    """A row left off, back at the end of the first page."""
    n = _at(items, key)
    rest = items[:n] + items[n + 1:]
    at = len(shown(rest))
    return rest[:at] + [dict(items[n], hide=False, depth=0)] + rest[at:]


def add_folder(items, name):
    """An empty folder at the top of the menu."""
    return [{"depth": 0, "kind": "folder", "id": "", "name": name, "label": name, "hide": False,
             "key": "folder:new"}] + items


def add_game(items, name):
    """One of the game's own modes by the name its menu shows, before the line for the rest of them."""
    row = {"depth": 0, "kind": "game", "id": name, "name": "", "label": name, "hide": False, "key": "game:new"}
    n = len(shown(items))
    return items[:n] + [row] + items[n:]


def preview(got, cands, group=False):
    """:func:`resolve` for a menu of the person's: with *group*, the game's own modes named in *got* and one line for
    the rest stand in for the ones only the machine knows."""
    if group:
        cands = list(cands) + [("game", r["id"], ("PRACTICE: " + r["id"])[:31]) for r in got if r["kind"] == "game"]
        cands.append(("game", "\n", GROUP))
    return resolve(got, cands)
