"""The half every maker's ``machine_audits`` module but Stern's shares (PAD-2628): rows, averages and the Godot games'
audits file.

A game's names are a **table**, a list of rows ``[key, name, kind]`` or ``[key, name, kind, over]``: *key* the figure the
row shows, *over* the figure it is divided by (an average or a share).  A row's figure is always worked out from running
totals, so the same table reads a machine's totals and what was counted between two readings.

A game that keeps only an average gets a total of its own from it, keyed :func:`derived`: the average times the count
it is over.  The average is rounded, so such a total can go back a little with nothing reset
(:func:`.machine_audits.step` knows).
"""
import io
import json
import re
import tarfile

from .machine_audits import CENTS, CLOCK, COUNT, HOURS, LAST, PERCENT, RATE, derived

#: the most a file of counts is read of (they are a few KB)
MAX_FILE = 4 << 20


def files(raw, want):
    """``{name: bytes}`` of the files of a backup's tar whose name *want* (a compiled pattern) matches whole."""
    out = {}
    with tarfile.open(fileobj=io.BytesIO(raw)) as t:
        for m in t.getmembers():
            if m.isfile() and m.size <= MAX_FILE and want.fullmatch(m.name):
                out[m.name] = t.extractfile(m).read()
    return out


def number(v):
    """A count of a file as a whole number, or None: never a truth value, a text or a negative."""
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not 0 <= v < 1 << 63:
        return None
    return int(v)


def _value(figures, key, kind, over):
    n = figures.get(key, 0)
    if over is None:
        return n
    d = figures.get(over, 0)
    if d <= 0:
        return None
    return n * {PERCENT: 100, RATE: 100}.get(kind, 1) // d


def report(figures, table, plays, left_out=()):
    """``core.machine_audits``' report of *figures* by *table*; *plays*: the key of the games played."""
    rows = [{"name": r[1], "kind": r[2], "value": _value(figures, r[0], r[2], r[3] if len(r) > 3 else None)}
            for r in table]
    return {"rows": rows, "left_out": list(left_out), "plays": figures.get(plays, 0), "unnamed": 0}


def unique(rows):
    """``[(section, row)]`` -> the rows, a name two sections use said with its section (a report's rows go by name)."""
    seen, out = {}, []
    for _s, r in rows:
        seen[r[1]] = seen.get(r[1], 0) + 1
    used = set()
    for section, r in rows:
        name = "%s: %s" % (section, r[1]) if section and seen[r[1]] > 1 else r[1]
        base, n = name, 1
        while name in used:
            n += 1
            name = "%s (%d)" % (base, n)
        used.add(name)
        out.append([r[0], name, *r[2:]])
    return out


# ------------------------------------------------------------------ the Godot games (Barrels of Fun, Looney Tunes)
_SECTION = re.compile(r"^\[(\w+)\]\s*$", re.M)
_ENTRY = re.compile(r"^(\w+)=(\{.*?^\})", re.M | re.S)


def godot(raw):
    """``[(section, key, entry)]`` of a ``user_audits.cfg``, in the file's (the menu's) order.  ValueError for a file
    that is not one, or was cut short."""
    text = raw.decode("utf-8", "replace").replace("\r\n", "\n")
    marks = [(m.start(), m.group(1)) for m in _SECTION.finditer(text)]
    out = []
    for m in _ENTRY.finditer(text):
        try:
            e = json.loads(m.group(2))
        except ValueError:
            continue
        section = next((s for at, s in reversed(marks) if at < m.start()), "")
        if isinstance(e, dict) and "current" in e:
            out.append((section, m.group(1), e))
    if not any(k == "games_started" for _s, k, _e in out) or text.count("{") != text.count("}"):
        raise ValueError("not a list of audits")
    return out


def godot_saves(raw, folder):
    """``{app folder: entries}`` of a backup's Godot audits files; *folder*: a pattern of the path up to and with the
    app's own folder, that folder its one group.  The game keeps a second copy for a file that doesn't read."""
    got = {}
    for name, data in sorted(files(raw, re.compile(folder + r"/user_audits(?:_backup)?\.cfg")).items()):
        got.setdefault(re.match(folder, name).group(1), []).append((name.endswith("_backup.cfg"), data))
    out = {}
    for app, copies in got.items():
        for _backup, data in sorted(copies):
            try:
                entries = godot(data)
            except ValueError:
                continue
            if len(entries) > len(out.get(app, ())):        # one cut short just after an entry still reads
                out[app] = entries
    return out


#: the averages with the count each is over (their own code: ``Audits.update_average``)
_GODOT_OVER = {"average_ball_time": "balls_finished", "average_game_time": "games_finished"}


def _godot_over(k, keys):
    """The count that the average *k*, a time in milliseconds, is over, or None."""
    over = _GODOT_OVER.get(k) or (k[:-len("_avg_time")] + "_finished" if k.endswith("_avg_time") else None)
    return over if over in keys else None


def godot_figures(entries):
    now = {k: number(e["current"]) or 0 for _s, k, e in entries}
    out = {}
    for k, n in now.items():
        over = _godot_over(k, now)
        if over:
            out[derived(k, over)] = n * now[over] // 1000
        else:
            out[k] = n
    return out


def godot_table(entries):
    """The names, in the menu's order.  An average of points has no total behind it: it is shown as it stands."""
    keys, rows = {k for _s, k, _e in entries}, []
    for section, k, e in entries:
        name = str(e.get("display_string") or k.replace("_", " ").upper())
        over = _godot_over(k, keys)
        if over:
            row = [derived(k, over), name, CLOCK, over]
        elif k == "free_game_percent" and {"free_game_credits", "games_started_credits"} <= keys:
            row = ["free_game_credits", name, PERCENT, "games_started_credits"]
        elif "_avg" in k or "average" in k or k.endswith(("_percent", "_streak")):
            row = [k, name, LAST]
        else:
            row = [k, name, COUNT]
        rows.append((section.capitalize(), row))
    return unique(rows)


__all__ = ["CENTS", "CLOCK", "COUNT", "HOURS", "LAST", "PERCENT", "RATE", "derived", "files", "godot", "godot_figures",
           "godot_saves", "godot_table", "number", "report", "unique"]
