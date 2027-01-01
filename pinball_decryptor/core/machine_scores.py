"""The high score tables of a machine, listed and corrected over remote access (PAD-2715).

A maker's own part (where the tables are, how the game writes them) is its plugin's ``machine_scores`` module::

    Scores(machine, game, say)    the tables as they are on the machine now
        .tables()                 [(name, [([initials of each player], score, the game's own line?)])]
        .rename(table, line, [initials])
        .remove(table, line)      the lines below move up, the last becomes the game's own
        .write(machine)           the changed tables on the machine, checked, or none of them

A change holds the game (it plays from memory and would save over the change), backs the settings up as they are then,
checks that the tables are still the ones the user saw, writes, and starts the game again.
"""
import hashlib
import importlib
import json
import re

from . import machine_backups, machine_care

#: parity: Spike 2 first; the other makers with remote access and a settings backup keep their tables in files of
#: their own kind, and Chicago Gaming's are in a chip on the game board
MAKERS = ("stern",)
#: what the user may type for one player
INITIALS = re.compile(r"^[A-Z0-9 ]{1,3}$")
# the folder's own number; not stat, which Spike 3 doesn't have (PAD-2777)
_ID = 'ls -di /data/nv/%s 2>/dev/null'


def offered(mfr_key):
    return mfr_key in MAKERS


def _load(machine, say=None):
    kind = machine_care.kind(machine)
    if not offered(kind):
        raise machine_care.CareError("The high scores of this machine can't be changed from here.")
    mod = importlib.import_module("pinball_decryptor.plugins.%s.machine_scores" % kind)
    return mod.Scores(machine, machine_care.game_on(machine), say)


def _view(scores):
    tables = scores.tables()
    return {"game": scores.title, "stamp": hashlib.sha1(json.dumps(tables).encode()).hexdigest(),
            "tables": [{"name": name, "lines": [{"initials": who, "score": score, "own": own} for who, score, own in lines]}
                       for name, lines in tables]}


def read(machine, say=None):
    """``{"game", "stamp", "tables": [{"name", "lines": [{"initials": [..], "score", "own"}]}]}``"""
    return _view(_load(machine, say))


def typed(text, players):
    """The initials of a line's *players* out of what the user typed, or None when it can't be used."""
    got = [t.strip(" ") if players > 1 else t for t in (text or "").upper().split("/")]
    return got if len(got) == players and all(INITIALS.match(t) and t.strip() for t in got) else None


def _not_in_play(machine):
    if machine_care.playing_now(machine):
        raise machine_care.CareError("A game is being played on the machine. Try again when it is over.")


def _where(machine, game):
    """Which settings folder the game has: on a multi-boot card an image can have its own."""
    return machine_care._sh(machine, _ID % game, 20).strip()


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
        return now, {"path": path, "game": now["game"], "where": _where(machine, now["game"])}
    finally:
        machine.resume_game()


def undo(machine, back):
    """Put the backup taken before a :func:`change` back, whole.  The tables then."""
    if machine_care.game_on(machine) != back["game"] or _where(machine, back["game"]) != back["where"]:
        raise machine_care.CareError("The machine runs another game or image now. Start the one the scores were changed "
                                     "on, then undo.")
    _not_in_play(machine)
    machine_care.restore_settings(machine, back["path"])
    machine_backups.restored(machine, back["path"])
    return read(machine)
