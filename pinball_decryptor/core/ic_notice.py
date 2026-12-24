"""PAD-2389: the notice a machine shows at power-up when its card keeps scores off the maker's online service.

A card may come from somebody else, and its players then have no way to know why their scores never arrive. The notice
says what is off, what still works, and why. This module is the words and the line wrapping, for any maker; a plugin
puts them on its machines (Stern: ``plugins/stern/ic_notice.py``)."""

#: what may keep scores on the machine, in the words the notice lists it by: added Pokemon change every game, the others
#: only the games they take part in (PAD-2422)
MODES = "added game modes"
SPECIES = "added Pokemon"
COOP = "co-op play"

TITLE_OFF = "INSIDER CONNECTED SCORES ARE OFF"
TITLE_SOME = "SOME GAMES STAY ON THIS MACHINE"
TITLE_OFFLINE = "INSIDER CONNECTED IS OFFLINE"
KEPT = ("This game's software was modified. You can still log in, but scores, high scores and achievements are not sent "
        "to Stern.")

EVERY, GAME, OFFLINE = "every", "game", "offline"
TITLE, TEXT, WHY = "title", "text", "why"


def offered(mfr):
    """Whether *mfr*'s current platform can show the notice: the games that have Insider Connected."""
    # parity: Insider Connected is Stern's own service, on Spike 2 and Spike 3 games only
    return getattr(mfr, "key", "") == "stern" and getattr(mfr, "_era", "") in ("spike2", "spike3")


def _or(some):
    return {(MODES,): "added modes", (COOP,): "co-op or teams"}.get(tuple(some), "added modes, co-op or teams")


def _were(some):
    return {(MODES,): "game modes were", (COOP,): "co-op play was"}.get(tuple(some), "game modes and co-op play were")


def notices(whole=(), some=()):
    """``{when: [(kind, words)]}``: each notice this card may need. *whole* keeps every game's scores on the machine;
    *some* only the games it takes part in. The machine picks the one that is true when it starts, so the Offline one is
    always there: Offline Insider may be put on or taken off a card later."""
    out = {}
    if whole:
        out[EVERY] = [(TITLE, TITLE_OFF), (TEXT, KEPT), (WHY, "Why: %s." % ", ".join(whole))]
    elif some:
        out[GAME] = [(TITLE, TITLE_SOME),
                     (TEXT, "Games with %s are not sent to Insider Connected." % _or(some)),
                     (TEXT, "Standard games still count."),
                     (WHY, "Why: %s added to this game's software." % _were(some))]
    out[OFFLINE] = [(TITLE, TITLE_OFFLINE),
                    (TEXT, "Logins, progress and achievements are kept on this machine."),
                    (TEXT, "Nothing is sent to Stern."),
                    (WHY, "Why: Offline Insider was added to this game's software.")]
    return out


def wrap(words, width, measure):
    """*words* broken into lines no wider than *width* by ``measure(text)``."""
    lines, line = [], ""
    for w in words.split():
        longer = (line + " " + w).strip()
        if line and measure(longer) > width:
            lines.append(line)
            line = w
        else:
            line = longer
    return lines + [line] if line else lines
