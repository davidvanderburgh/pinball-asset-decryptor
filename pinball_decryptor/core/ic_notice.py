"""PAD-2389: the notice a machine shows at power-up when its card keeps scores off the maker's online service.

A card may come from somebody else, and its players then have no way to know why their scores never arrive. The notice
says what is off, what still works, and why. This module is the words and the line wrapping, for any maker; a plugin
puts them on its machines (Stern: ``plugins/stern/ic_notice.py``)."""

#: what may keep every game's scores on the machine, in the words the notice lists them by
MODES = "added game modes"
ATTRACT = "added attract screens"
RECORDS = "custom high scores"
SPECIES = "added Pokemon"
COOP = "co-op play"

TITLE_OFF = "INSIDER CONNECTED SCORES ARE OFF"
TITLE_OFFLINE = "INSIDER CONNECTED IS OFFLINE"
KEPT = ("This game's software was modified. You can still log in, but scores, high scores and achievements are not sent "
        "to Stern.")

EVERY, ROW, GAME, OFFLINE = "every", "row", "game", "offline"
TITLE, TEXT, WHY = "title", "text", "why"


def offered(mfr):
    """Whether *mfr*'s current platform can show the notice: the games that have Insider Connected."""
    # parity: Insider Connected is Stern's own service, on Spike 2 and Spike 3 games only
    return getattr(mfr, "key", "") == "stern" and getattr(mfr, "_era", "") in ("spike2", "spike3")


def notices(reasons, coop=False, coop_row="CO-OP PLAY"):
    """``{when: [(kind, words)]}``: each notice this card may need. *reasons* hold every game's scores back; *coop*
    alone holds back its own games, or every game while its operator row is not Off. The machine picks the one that is
    true when it starts, so the Offline one is always there: Offline Insider may be put on or taken off a card later."""
    out = {}
    if reasons:
        listed = list(reasons) + ([COOP] if coop else [])
        out[EVERY] = [(TITLE, TITLE_OFF), (TEXT, KEPT), (WHY, "Why: %s." % ", ".join(listed))]
    elif coop:
        out[ROW] = [(TITLE, TITLE_OFF), (TEXT, KEPT),
                    (WHY, "Why: co-op play is on. To send scores again, set %s to Off in the operator menu." % coop_row)]
        out[GAME] = [(TITLE, "CO-OP SCORES STAY ON THIS MACHINE"),
                     (TEXT, "Co-op and team games are not sent to Insider Connected."),
                     (TEXT, "Standard games still count."),
                     (WHY, "Why: co-op play was added to this game's software.")]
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
