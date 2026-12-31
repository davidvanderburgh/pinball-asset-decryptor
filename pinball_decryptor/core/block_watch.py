"""Watch a Blocks mode run (PAD-2338): the part every platform shares.

A mode made of blocks has no ids in it, only places: ``scripts/0/hat``, ``scripts/0/do/2/then/1`` - what the editor
puts on each row (``data-bk-path``). A build that can be watched numbers them; :func:`block_ids` is that numbering, for
the translator that writes the number into the mode and for the page that lights the row, so the two cannot disagree.

:class:`Watch` is one run being watched. It is fed what the running modes say (:meth:`Watch.feed`, one dict a report)
and answers what the page shows (:meth:`Watch.state`). How the report gets here is the platform's own: the helpers
beside the games share ``tools/blkwatch_core.py``.

A report: ``{"mode": slug, "hits": {id: count}, "vars": [...], "timers": [ms or -1], "on": bool, "secs": n or None,
"player": n, "held": id or None}``, each key only when it changed, ``{"paused": bool}`` for the whole game, and
``{"gone": slug}`` for a mode that stopped saying anything (the game went down or booted again). ``{"live": true}`` comes first where the helper was started before the game was up.
"""
import os
import random
import re

try:
    from . import my_blocks as MY
except ImportError:         # loaded by its path (the build tools): from its own file
    import importlib.util as _ilu
    _spec = _ilu.spec_from_file_location("pad_my_blocks", os.path.join(
        os.path.dirname(os.path.abspath(__file__)), "my_blocks.py"))
    MY = _ilu.module_from_spec(_spec)
    _spec.loader.exec_module(MY)

#: how many of the last blocks that ran the page is told of in one go: a burst longer than this shows its end
RECENT = 24


def block_ids(program):
    """``[(path, block)]``; a block's id is its place in the list. Each script's hat, then its blocks from the top,
    an If's ``then`` and ``else`` right after it. What is not a block is passed over but keeps its place in the path,
    so a path is the editor's own even in a damaged file. PAD-2711: a block of the user's own is one row there, so the
    blocks inside it all have the path of its call."""
    program = MY.expand(program)
    out = []

    def stack(blocks, at, own=False):
        for i, b in enumerate(blocks if isinstance(blocks, list) else []):
            if not isinstance(b, dict):
                continue
            here = at if own else "%s/%d" % (at, i)
            out.append((here, b))
            for arm in ("then", "else"):
                inside = own or "_my" in b
                stack(b.get(arm), here if inside else "%s/%s" % (here, arm), inside)

    scripts = program.get("scripts") if isinstance(program, dict) else None
    for i, s in enumerate(scripts if isinstance(scripts, list) else []):
        if isinstance(s, dict):
            hat = s.get("hat")
            out.append(("scripts/%d/hat" % i, hat if isinstance(hat, dict) else {}))
            stack(s.get("do"), "scripts/%d/do" % i)
    return out


def offered(mfr):
    """Can this maker's emulator show a Blocks mode's running block?"""
    # parity: Spike 1's modes are forms its rules engine plays, so no blocks to watch; older Sterns have no modes
    if getattr(mfr, "key", "") == "stern":
        return getattr(mfr, "_era", "") in ("spike2", "spike3")
    # parity: CGC's and Pedretti's modes are forms their rules engine plays, so there are no blocks to watch
    return getattr(mfr, "key", "") in ("jjp", "pb", "spooky", "bof", "ap", "dp")


RUN_ID = "watch.id"         # in the folder Try it hands the emulator: which run its helper belongs to
FAST = "watch.fast"


class Watched:
    """PAD-2392: what a maker's Try it build is watched by, filled in as the build is made: the modes as
    :class:`Watch` takes them, by a name that is safe as a file's and in the helper's commands."""

    def __init__(self):
        self.modes = {}
        self.files = {}             # that name -> the mode's file
        self.slots = {}             # pinHeck: the mode's place in the build -> that name
        self.left_out = []          # the modes that play without it: no room for the watched blocks
        self.normalize = dict       # the maker's own reading of a program, so an edit is told from a rewrite
        self.run = "%016x" % random.getrandbits(64)

    def add(self, file, names):
        slug = re.sub(r"[^A-Za-z0-9_-]", "_", os.path.splitext(os.path.basename(file))[0])[:40] or "mode"
        key, n = slug, 1
        while key in self.modes:
            n += 1
            key = "%s_%d" % (slug, n)
        self.normalize = names.pop("normalize", self.normalize)
        self.modes[key] = names
        self.files[key] = os.path.basename(file)
        return key

    def mark(self, folder, fast=False):
        """The run's number into *folder*, which the emulator copies beside its game. *fast*: the run's clock can be
        sped up (the bot's own runs, PAD-2579)."""
        path = os.path.join(folder, FAST)
        if fast:
            open(path, "w").close()
        elif os.path.exists(path):
            os.remove(path)
        with open(os.path.join(folder, RUN_ID), "w", encoding="ascii", newline="\n") as f:
            f.write(self.run + "\n")


class Watch:
    """One run being watched. ``modes`` = ``{slug: {"program", "paths", "vars", "timers"}}`` as they were built:
    ``program`` is the snapshot an edit is told by, ``paths`` the block paths by id, the others the names by index."""

    def __init__(self, modes):
        self.modes = dict(modes)
        self.live = {}                  # slug -> what it last said
        self.paused = False
        self.stepping = False           # Step was pressed and no block has come yet
        self.seq = 0                    # one up for each block that ran: the page lights a row again on a new number

    def _of(self, slug):
        return self.live.setdefault(slug, {"hits": {}, "vars": [], "timers": [], "on": False, "secs": None,
                                           "player": 0, "held": None, "ran": []})

    def feed(self, report):
        """Takes one report; True when the page has something new to show."""
        if not isinstance(report, dict):
            return False
        if "paused" in report:
            was, self.paused = self.paused, bool(report["paused"])
            return was != self.paused
        if "gone" in report:
            return self.live.pop(report["gone"], None) is not None
        slug = report.get("mode")
        if slug not in self.modes:
            return False
        m = self._of(slug)
        ids = range(len(self.modes[slug]["paths"]))
        for key, count in (report.get("hits") or {}).items():
            i = int(key)
            if i not in ids:
                continue
            if count > m["hits"].get(i, 0):
                self.seq += 1
                m["ran"] = [r for r in m["ran"] if r[0] != i][-(RECENT - 1):] + [(i, self.seq)]
            m["hits"][i] = count
        for key in ("vars", "timers", "on", "secs", "player"):
            if key in report:
                m[key] = report[key]
        if "held" in report:
            m["held"] = report["held"] if report["held"] in ids else None
            if m["held"] is not None:
                self.stepping = False
        return True

    def stale(self, slug, program):
        """Was the mode changed since this run was built?"""
        return slug in self.modes and self.modes[slug]["program"] != program

    def state(self, slug, program=None):
        """What the page shows for the open mode, or None when this run has nothing of it. ``ran``: path -> number,
        up each time it runs."""
        if slug not in self.modes:
            return None
        built, m = self.modes[slug], self._of(slug)
        out = {"slug": slug, "paused": self.paused, "stepping": self.stepping, "heard": bool(m["hits"] or m["vars"]
               or m["on"] or m["player"]), "stale": program is not None and self.stale(slug, program)}
        if out["stale"]:
            return out
        paths = built["paths"]
        out.update(on=bool(m["on"]), secs=m["secs"], player=m["player"],
                   held=paths[m["held"]] if m["held"] is not None else "",
                   ran={paths[i]: n for i, n in m["ran"]},
                   vars=dict(zip(built["vars"], m["vars"])),
                   timers={n: (None if ms < 0 else (ms + 999) // 1000) for n, ms in zip(built["timers"], m["timers"])})
        return out
