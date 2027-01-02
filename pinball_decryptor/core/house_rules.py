"""House rules (PAD-2777): named sets of a machine's own operator settings, put on it over remote access between games.

A maker's own part is its plugin's ``house_rules`` module::

    Rules(machine, game)        the settings as the machine plays with them now
        .title                  the game
        .get(setting)           the value, or None when this game has no such setting
        .limits(setting)        (smallest, largest) its menu lets one pick
        .fit(setting, value)    what it makes of a value: its nearest one
        .word(setting, value)   that one as its own menu says it, when that is another number ("8" of a volume of 20)
        .put(setting, value)    changed to its nearest one
        .scores()               the high score tables' bytes: a switch has to leave them as they are
        .write(machine)         the changed settings on the machine, checked, or none of them
    pin(machine)                the Play times PIN on the machine's card as four digits, or "" (only where there are Play
                                times: the other machines' PIN is kept in the app)
    AT_ONCE = True              the game takes the settings as it runs: it is not held, and there is no file to back up

A switch is refused while a game is played.  It holds the game (it plays from memory and would save over the change),
writes, and starts the game again.  Only settings are written: the high scores and audits stay.
"""
import hmac
import importlib
import uuid

from . import machine_backups, machine_care, maker_machines

#: every maker with remote access: the titles it can't go on are maker_machines.CANNOT
MAKERS = tuple(maker_machines.NAMES)

#: id: (label, smallest, largest, the words of a value).  A game's own limits can be tighter.
SETTINGS = {
    "balls": ("Balls per game", 1, 10, {}),
    "extra_balls": ("Most extra balls in a game", 0, 10, {0: "None"}),
    "ball_save": ("Ball save, in seconds", 0, 90, {0: "Off"}),
    "tilt_warnings": ("Tilt warnings", 0, 10, {0: "None"}),
    "volume": ("Volume", 0, 63, {}),
    "free_play": ("Free play", 0, 1, {0: "Off", 1: "On"}),
    "competition": ("Competition mode", 0, 1, {0: "Off", 1: "On"}),
}
#: the settings a game can count in its own way: a volume up to 11, extra balls only on or off
OWN_WORDS = ("volume", "extra_balls")
MOST_SETS, LONGEST_NAME = 8, 24
#: how much louder than the machine is now the Party set starts out
LOUDER = 8

PLAYING = "A game is being played on %s. Switch when it is over."
UNSURE = "PAD can't tell whether a game is being played on %s. Switching ends one. Switch anyway?"
NO_PIN = "%s has no Play times PIN on its card, so the phone can't switch its rules."
NEED_CODE = "Type a PIN of four digits for the phone page."
NO_CODE = "Set a PIN for %s in the House rules window first, so the phone can switch its rules."
WRONG_PIN = "That is not the PIN."


def offered(mfr_key):
    return mfr_key in MAKERS


# ------------------------------------------------------------------------------------------------ the sets
def starters(now=None):
    """The sets to begin with; *now* (:func:`current`'s values) gives them a volume."""
    volume = (now or {}).get("volume")
    usual = {} if volume is None else {"volume": volume}
    loud = {} if volume is None else {"volume": min(SETTINGS["volume"][2], volume + LOUDER)}
    return [
        {"id": "family", "name": "Family",
         "values": dict(balls=5, extra_balls=5, ball_save=15, tilt_warnings=3, competition=0, **usual)},
        {"id": "party", "name": "Party",
         "values": dict(balls=3, extra_balls=0, ball_save=10, tilt_warnings=2, competition=0, **loud)},
        {"id": "tournament", "name": "Tournament",
         "values": dict(balls=3, extra_balls=0, ball_save=5, tilt_warnings=1, competition=1, **usual)}]


def clean_values(raw):
    """The settings of a set that can be used, each within its limits."""
    got = {}
    for key, (_label, low, high, _words) in SETTINGS.items():
        value = (raw or {}).get(key) if isinstance(raw, dict) else None
        if isinstance(value, int):
            got[key] = max(low, min(high, int(value)))
    return got


def clean(raw):
    """The sets as kept in the app's settings, whatever those hold."""
    got, seen = [], set()
    for one in raw if isinstance(raw, list) else []:
        if not isinstance(one, dict) or not isinstance(one.get("name"), str):
            continue
        name, values = " ".join(one["name"].split())[:LONGEST_NAME], clean_values(one.get("values"))
        ident = one.get("id")
        if not isinstance(ident, str) or not ident or len(ident) > 40 or ident in seen:
            ident = uuid.uuid4().hex[:12]
        if name and values:
            seen.add(ident)
            got.append({"id": ident, "name": name, "values": values})
    return got[:MOST_SETS]


def wrong(raw):
    """What has to be changed before the sets can be saved, or ''."""
    names = [" ".join(str((s or {}).get("name") or "").split()).lower() for s in raw or []]
    if not names:
        return "Keep at least one set."
    if "" in names:
        return "Give every set a name."
    if len(set(names)) < len(names):
        return "Two sets have the same name."
    for one in raw:
        if not clean_values(one.get("values")):
            return "%s changes nothing. Pick a value for at least one setting." % one["name"]
    return ""


def which_on(now, sets, last=""):
    """The id of the set the machine plays by, or ''.  *now* is :func:`current`.  A setting this game doesn't have is
    passed over, and one it has no exact value for counts at the nearest it has.  Of several, *last* (the one last switched to),
    else the one that says the most."""
    fits = []
    for one in sets:
        same = [now["values"][k] == now["fits"][k][v - SETTINGS[k][1]]
                for k, v in one["values"].items() if k in now["values"]]
        if same and all(same):
            fits.append((one["id"] == last, len(same), one["id"]))
    return max(fits, key=lambda f: f[:2])[2] if fits else ""


# ------------------------------------------------------------------------------------------------ the machine
def _module(kind):
    return importlib.import_module("pinball_decryptor.plugins.%s.house_rules" % kind)


def _plugin(machine):
    kind = machine_care.kind(machine)
    if not offered(kind):
        raise machine_care.CareError("The rules of this machine can't be switched from here.")
    return _module(kind)


def live(mfr_key):
    """Whether this maker's games take a switch as they run, without starting again."""
    return offered(mfr_key) and bool(getattr(_module(mfr_key), "AT_ONCE", False))


def own_pin(mfr_key):
    """Whether this maker's machines can have a PIN on their card.  The others are asked the app's own."""
    return offered(mfr_key) and hasattr(_module(mfr_key), "pin")


def _view(rules):
    values = {k: rules.get(k) for k in SETTINGS}
    values = {k: v for k, v in values.items() if v is not None}
    every = {k: range(SETTINGS[k][1], SETTINGS[k][2] + 1) for k in values}
    word = getattr(rules, "word", None)
    own = {k: [word(k, v) for v in every[k]] for k in values if word}
    return {"game": rules.title, "values": values, "limits": {k: list(rules.limits(k)) for k in values},
            "fits": {k: [rules.fit(k, v) for v in every[k]] for k in values},
            # only where the machine's own number is another one
            "own": {k: words for k, words in own.items() if k in OWN_WORDS
                    and any(w not in (str(v), SETTINGS[k][3].get(v)) for w, v in zip(words, every[k]))}}


def current(machine):
    """``{"game", "values": {setting: value}, "limits": {setting: [smallest, largest]}, "fits": {setting: what the
    machine makes of each value from the setting's smallest on}, "own": {setting: each in the machine's own words}}``"""
    return _view(_plugin(machine).Rules(machine, machine_care.game_on(machine)))


def clean_code(raw):
    """Four digits, or ''."""
    return raw if isinstance(raw, str) and len(raw) == 4 and raw.isascii() and raw.isdigit() else ""


def check_pin(machine, typed, name="The machine", code=""):
    """'' when *typed* is the Play times PIN on the machine's card, or *code* (the app's own PIN) on a machine without
    Play times.  Else what to say."""
    on_card = getattr(_plugin(machine), "pin", None)
    pin = on_card(machine) if on_card else clean_code(code)
    if not pin:
        return (NO_PIN if on_card else NO_CODE) % name
    return "" if hmac.compare_digest(pin.encode(), str(typed or "").strip().encode("utf-8", "replace")) else WRONG_PIN


def switch(machine, values, name="the machine", sure=False, over=False, keep=machine_backups.KEEP_DEFAULT):
    """Put *values* on the machine.  ``{"status", "now", "lacks"}``: status ``ask`` (nobody can say whether a game is
    on; nothing was done: ask, then call with *sure*), ``same`` (it plays by them already) or ``done``; *lacks* names the
    settings this game doesn't have.  *over*: the machine itself said that its last game is over."""
    plugin = _plugin(machine)
    Rules, live = plugin.Rules, getattr(plugin, "AT_ONCE", False)
    game = machine_care.game_on(machine)
    values = clean_values(values)

    def put(rules):
        before = _view(rules)["values"]
        lacks = [SETTINGS[k][0] for k, v in values.items() if rules.put(k, v) is None]
        return before != _view(rules)["values"], lacks

    rules = Rules(machine, game)                        # what can't be read is said before the game stops
    moved, lacks = put(rules)
    if len(lacks) == len(values):
        raise machine_care.CareError("This game has none of the settings in this set.")
    if not moved:
        return {"status": "same", "now": _view(rules), "lacks": lacks}
    playing = machine_care.playing_now(machine)
    if playing:
        raise machine_care.CareError(PLAYING % name)
    if playing is None and not over and not sure:
        return {"status": "ask", "now": None, "lacks": lacks}
    if live:
        rules.write(machine)
        return {"status": "done", "now": _view(Rules(machine, game)), "lacks": lacks, "live": True}
    mid, address = machine_backups._who(machine)
    # not one for every switch: they would push out the older backups, and the game keeps its last settings files itself
    machine_backups.take(machine, mid, keep, why="rules", address=address)
    if machine_care.playing_now(machine):
        raise machine_care.CareError(PLAYING % name)
    machine.pause_game()
    try:
        rules = Rules(machine, game)                    # as the game left them
        scores = rules.scores()
        put(rules)
        if rules.scores() != scores:
            raise machine_care.CareError("The high scores would have changed. Nothing was written.")
        rules.write(machine)
        return {"status": "done", "now": _view(rules), "lacks": lacks}
    finally:
        machine.resume_game()
