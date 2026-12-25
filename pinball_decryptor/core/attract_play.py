"""PAD-2350: a game's attract mode as a timeline a page can play.

Nothing here knows a maker. An adapter (Stern Spike 2: :mod:`..plugins.stern.attract_preview`) names the steps of one
round in the game's own order, each a dict:

``key``      what the page asks the picture of
``kind``     ``slide`` (a picture over the moving background), ``film`` (a clip, full screen) or ``own`` (the owner's
             item, its ``file`` set when it is a clip)
``seconds``  how long it stays up (a film whose length is known stays its own length)
``films``    a film's lists: the game takes one list a round, in turn, and the next clip of that list each time
``turns``    True where the moving background changes to the next one

:func:`rounds` lays them out round by round, since a round is not like the one before it: other films, another
background. The page plays the rounds and starts over."""

from math import gcd

#: what a film's screen stays up past its own last frame (Godzilla LE 1.16 in the emulator at real speed: 25.47 s
#: of film, 25.68 s on the glass)
FILM_GAP = 0.2
#: a film whose length nobody knows
FILM_SECONDS = 10.0
#: a screen whose time nobody knows
SLIDE_SECONDS = 3.0
#: rounds laid out at most (a round is some four minutes; Godzilla's lists only come out even after 60)
MAX_ROUNDS = 12


def film_of(films, r):
    """The clip of round *r* (0 = the first): the lists take turns, each going on where it was."""
    films = [f for f in films or () if f]
    if not films:
        return ""
    clips = films[r % len(films)]
    return clips[(r // len(films)) % len(clips)]


def period(steps, backs=()):
    """After how many rounds the attract mode is back where it began."""
    n = max(1, len(backs or ()))
    for s in steps:
        films = [f for f in s.get("films") or () if f]
        for clips in films:
            k = len(films) * len(clips)
            n = n * k // gcd(n, k)
    return n


def rounds(steps, backs=(), lengths=None, most=MAX_ROUNDS):
    """``[[step, ...], ...]``, one list a round, each step ``{key, kind, seconds, film, back, at}`` with the adapter's
    other keys kept; ``at`` is when it comes up, in seconds from the round's start. *lengths*: clip name to seconds."""
    lengths = lengths or {}
    out = []
    for r in range(min(most, period(steps, backs))):
        at, got, turned = 0.0, [], 0
        for s in steps:
            one = {k: v for k, v in s.items() if k not in ("films", "turns")}
            if s.get("turns"):
                turned = 1
            film = film_of(s.get("films"), r) if s["kind"] == "film" else ""
            secs = float(s.get("seconds") or 0)
            if film:
                own = float(lengths.get(film) or 0)
                secs = own + FILM_GAP if own else secs or FILM_SECONDS
            one.update(film=film, seconds=round(secs or SLIDE_SECONDS, 3), at=round(at, 3),
                       back=backs[(r + turned) % len(backs)] if backs and s["kind"] == "slide" else "")
            at += one["seconds"]
            got.append(one)
        if got:
            out.append(got)
    return out


def length(steps):
    """A round's seconds."""
    return round(sum(s["seconds"] for s in steps), 3)
