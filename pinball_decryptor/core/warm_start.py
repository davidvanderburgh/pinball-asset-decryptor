"""PAD-2281: may the emulator start from the state it saved after its last boot?

An emulator that can freeze and thaw a game keeps one state of its own, taken
when the game first reaches its attract screen after a full boot, with a
RECORD of everything that boot was made of.  After an edit the rig describes
what a boot would be made of NOW, and :func:`decide` compares the two: "load"
when nothing the game read while booting has changed, "boot" otherwise.

This module knows no maker.  A platform's own adapter
(``plugins/stern/warm_start.py`` for Spike 2, ``warm_start3.py`` for Spike 3, ``warm_start1.py`` for
Spike 1, ``plugins/cgc/warm_start.py`` for Chicago Gaming, ``core/box_warm.py`` for the makers whose game is a PC program) says which kind each file is and does the reading; here is only the rule.  Standard library alone: the rig
runs it with whatever Python its Linux has.

Anything not known to be safe is a boot.  A wrong "boot" costs the seconds a
boot always cost; a wrong "load" shows the owner a game without their edit.
"""

import collections

#: The game reads the file each time it is needed, whatever its size.
LATE = "late"
#: Read when needed too, but held open by the game: its size may not change.
SAME_SIZE = "same size"
#: Read once and never again, but the platform can put the new bytes into the
#: saved state itself.  *digest* covers everything it can NOT put in, *stamp*
#: the whole file; the size may not change.  :attr:`Decision.swap` names them.
SWAP = "swap"
#: Read while booting (or not known): any change is a boot.
FROZEN = "frozen"

#: The record's own shape.  A record of another version is not read.
VERSION = 1

#: One file of the owner's edits: how the game reads it, its size, a digest of
#: whatever the game takes from it at boot, and what the owner calls it
#: (*what*, singular: "video", "scene").  *stamp* tells a new copy of a late
#: file from the old one, for the words only.
File = collections.namedtuple("File", "kind size digest what stamp")

#: ``load``: start from the saved state.  ``reason``: plain words for the log.
#: ``changed``: whether anything at all differs from the record.  ``swap``: the
#: SWAP files that differ, for the platform to put into the state before a load.
Decision = collections.namedtuple("Decision", "load reason changed swap", defaults=((),))


def _a(what):
    return ("an " if what[:1] in "aeiou" else "a ") + what


def _plural(whats):
    names = sorted({w + "s" for w in whats})
    return " and ".join([", ".join(names[:-1]), names[-1]] if len(names) > 1 else names)


def make_record(facts, files, settings):
    """The JSON-ready record of a boot.

    *facts*: ``{name: [value, words]}``, where *words* finish "Booting: " when
    that value has changed.  *files*: ``{path: File}``.  *settings*: the
    game's own operator settings, ``{id: value}``."""
    return {"version": VERSION,
            "facts": {k: list(v) for k, v in facts.items()},
            "files": {k: list(v) for k, v in files.items()},
            "settings": {str(k): v for k, v in settings.items()}}


def _boot(reason, changed=True):
    return Decision(False, reason, changed)


def decide(record, facts, files, settings):
    """The :class:`Decision` for a boot made of *facts*, *files* and
    *settings*, against the *record* the saved state was made with (None: no
    saved state)."""
    if not record:
        return _boot("there is no saved boot yet")
    if not isinstance(record, dict) or record.get("version") != VERSION:
        return _boot("the saved boot is from another version of the app")
    try:
        old_facts = record["facts"]
        old_files = {k: File(*v) for k, v in record["files"].items()}
        old_settings = record["settings"]
        for name in sorted(set(old_facts) | set(facts)):
            was, now = old_facts.get(name), facts.get(name)
            if was is None or now is None or was[0] != now[0]:
                return _boot((now or was)[1])
    except (KeyError, TypeError, ValueError, IndexError, AttributeError):
        return _boot("the saved boot could not be read")

    late, swap = set(), []
    for path in sorted(set(old_files) | set(files)):
        was, now = old_files.get(path), files.get(path)
        f = now or was
        if was is None or now is None:
            # one taken back out is a boot too: the saved state holds the edit
            if f.kind != LATE or now is None:
                return _boot("%s changed" % _a(f.what))
            late.add(f.what)
            continue
        if was.kind != now.kind:
            return _boot("%s changed" % _a(f.what))
        if now.kind in (SAME_SIZE, SWAP) and was.size != now.size:
            return _boot("the %ss no longer fit where they were" % f.what)
        if now.kind != LATE and was.digest != now.digest:
            return _boot("%s%s changed" % ("more than " if now.kind == SWAP else "", _a(f.what)))
        if now.kind != FROZEN and (was.size, was.stamp) != (now.size, now.stamp):
            late.add(f.what)
            if now.kind == SWAP:
                swap.append(path)

    if not settings or not old_settings:
        return _boot("the game's settings could not be read")
    if old_settings != {str(k): v for k, v in settings.items()}:
        return _boot("a game setting changed")
    if late:
        return Decision(True, "only %s changed" % _plural(late), True, tuple(swap))
    return Decision(True, "nothing changed since then", False)
