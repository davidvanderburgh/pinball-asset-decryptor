"""The high score tables of a machine, listed and corrected over remote access (PAD-2715, every maker PAD-2798).

A maker's own part (where the tables are, how the game writes them) is its plugin's ``machine_scores`` module: its
``Scores`` makes a :class:`Tables`, and its ``WHERE`` is shell that prints something else once the machine runs another
game or image (``@GAME@``: the game).  A change holds the game (it plays from memory and would save over the change), backs
the settings up as they are then, checks that the tables are still the ones the user saw, writes, and starts the game
again.
"""
import hashlib
import importlib
import json
import re
import time

from . import machine_backups, machine_care

#: parity: Chicago Gaming keeps its tables in a memory chip on the game board, and no other maker's machine takes
#: remote access (maker_machines.CANNOT has the titles of these makers that don't)
MAKERS = ("stern", "jjp", "pb", "bof", "spooky", "ap", "dp")
#: how long a game may take to put its own line back after it has started again, and how often that is looked for
SETTLE, SETTLE_EVERY = 120, 3


def names(most, chars, said, team=None, least=1):
    """What a machine lets a player type: *least* to *most* of *chars* (the inside of a regular expression's ``[]``),
    and how the page asks for it; *team* asks for the players of one line (``%d``: how many)."""
    return {"least": least, "most": most, "chars": chars, "said": said, "team": team or said}


class Tables:
    """A machine's score tables, read when it is made."""

    #: the three letters most machines take
    names = names(3, "A-Z0-9 ", "Type 1 to 3 letters or digits.",
                  "Type the %d players with / between them, 1 to 3 letters or digits each.")
    #: what the page says instead of its own words: ``rename`` under what is typed, ``remove`` and ``remove_one`` (a
    #: table of one line) before a line is removed
    says = {}
    def __init__(self):
        #: ``{table's name: how many lines it has}`` where the game itself puts a line back when it starts
        self.short = {}

    def tables(self):
        """``[(name, [([initials of each player], score, the game's own line?)])]``.  A line may have a fourth part, a
        dict: ``shown`` the score in words (a time), ``fixed`` its initials can't be changed, ``full`` the player's name
        beside them."""
        raise NotImplementedError

    def rename(self, table, line, initials):
        raise NotImplementedError

    def remove(self, table, line):
        """The lines below move up, the last becomes the game's own."""
        raise NotImplementedError

    def write(self, machine):
        """The changed tables on the machine, checked, or none of them."""
        raise NotImplementedError


def offered(mfr_key):
    return mfr_key in MAKERS


def _maker(machine):
    kind = machine_care.kind(machine)
    if not offered(kind):
        raise machine_care.CareError("The high scores of this machine can't be changed from here.")
    return importlib.import_module("pinball_decryptor.plugins.%s.machine_scores" % kind)


def _load(machine, say=None):
    return _maker(machine).Scores(machine, machine_care.game_on(machine), say)


def _view(scores):
    tables = scores.tables()
    return {"game": scores.title, "stamp": hashlib.sha1(json.dumps(tables).encode()).hexdigest(),
            "names": scores.names, "says": scores.says,
            "tables": [{"name": name, "lines": [dict(*more, initials=who, score=score, own=own)
                                                for who, score, own, *more in lines]}
                       for name, lines in tables]}


def read(machine, say=None):
    """``{"game", "stamp", "names", "says", "tables": [{"name", "lines": [{"initials": [..], "score", "own"}]}]}``"""
    return _view(_load(machine, say))


def typed(text, players, rule=Tables.names):
    """The initials of a line's *players* out of what the user typed, or None when this machine (*rule*: its
    :func:`names`) can't take them."""
    got = [t.strip(" ") if players > 1 else t for t in (text or "").upper().split("/")]
    can = re.compile("[%s]{%d,%d}" % (rule["chars"], rule["least"], rule["most"]))
    return got if len(got) == players and all(can.fullmatch(t) and t.strip() for t in got) else None


def _not_in_play(machine):
    if machine_care.playing_now(machine):
        raise machine_care.CareError("A game is being played on the machine. Try again when it is over.")


def _where(machine, game):
    """Which settings folder the game has: on a multi-boot card an image can have its own."""
    return machine_care._sh(machine, _maker(machine).WHERE.replace("@GAME@", game), 20).strip()


def _settled(machine, now, short):
    """The tables once the game has put its own line back in the *short* ones."""
    until = time.monotonic() + SETTLE
    while time.monotonic() < until:
        time.sleep(SETTLE_EVERY)
        try:
            got = _view(_load(machine))
        except machine_care.CareError:                      # the game is writing them
            continue
        have = {}
        for t in got["tables"]:
            have[t["name"]] = have.get(t["name"], 0) + len(t["lines"])
        if all(have.get(name, 0) >= lines for name, lines in short.items()):
            return got
        now = got
    return dict(now, note="The game had not put its own score back yet. Press Read again in a minute.")


def change(machine, stamp, table, line, initials=None, keep=machine_backups.KEEP_DEFAULT, say=None):
    """Give *line* of *table* other *initials* (a list, one a player), or without them take it out.  *stamp* is the
    :func:`read` the user picked it from.  ``(the tables now, undo)``; *undo* goes to :func:`undo`."""
    _load(machine, say)                             # what can't be read or isn't known is said before the game stops
    _not_in_play(machine)
    machine.pause_game()
    try:
        mid, address = machine_backups._who(machine)
        kept = machine_backups.take(machine, mid, keep, force=True, why="scores", address=address)
        path = kept["path"]
        scores = _load(machine)
        if _view(scores)["stamp"] != stamp:
            raise machine_care.CareError("The machine's scores have changed since they were read here. Nothing was changed: "
                                         "read them again.")
        if initials is None:
            scores.remove(table, line)
        else:
            scores.rename(table, line, initials)
        scores.write(machine)
        now = _view(_load(machine))
        back = {"path": path, "game": now["game"], "where": _where(machine, now["game"])}
    finally:
        machine.resume_game()
    return (_settled(machine, now, scores.short) if scores.short else now), back


def undo(machine, back, earlier=()):
    """Put the backup taken before a :func:`change` back, whole.  The tables then.  *earlier* are the undos of the
    changes before it: they stay good for the folder this one makes anew."""
    if machine_care.game_on(machine) != back["game"] or _where(machine, back["game"]) != back["where"]:
        raise machine_care.CareError("The machine runs another game or image now. Start the one the scores were changed "
                                     "on, then undo.")
    _not_in_play(machine)
    machine_care.restore_settings(machine, back["path"])
    machine_backups.restored(machine, back["path"])
    now = _where(machine, back["game"])
    for b in earlier:
        if (b["game"], b["where"]) == (back["game"], back["where"]):
            b["where"] = now
    return read(machine)
