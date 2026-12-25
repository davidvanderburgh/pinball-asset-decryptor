"""PAD-2443: the build a Stern machine runs, read off the machine itself.

A Stern card names its release in ``/games/spk/index/<release>.sidx``
(``godzilla_le-1_16_0.sidx``), on Spike 2 and on Spike 3.  A Spike 3 card's
name does not say Spike 3, and Stern numbers the two boards apart, so the
machine is asked for its board as well.

A build is kept as one word, ``godzilla_le-1_16_0`` or
``fallout_le-0_82_0_spike3``: the release, its numbers and its board.
"""

import re

#: Added to what a login asks: the index's names, then the board.
SCRIPT = ('; echo "@@sidx"; ls /games/spk/index 2>/dev/null; '
          'if grep -q "Spike 3" /etc/issue 2>/dev/null || [ -d /games/spike3 ]; then echo "@@spike3"; fi')

_NAME = re.compile(r"^([a-z0-9_]+)-(\d+)_(\d+)_(\d+)(?:_spike([23]))?(?:\.sidx)?$")


def split(build):
    """``("godzilla_le", (1, 16, 0), False)`` for a kept build or an index
    name (the last part is True on Spike 3), or ``None``."""
    m = _NAME.match((build or "").strip().lower())
    if not m:
        return None
    return m.group(1), tuple(int(m.group(i)) for i in (2, 3, 4)), m.group(5) == "3"


def pick(names, game="", spike3=False):
    """The build of *game* (its folder on the card) among the index's
    *names*, as it is kept; ``""`` when they don't say.  An index of one
    title only is that title's, whatever its folder is called."""
    found = [s for s in map(split, names) if s]
    mine = [s for s in found if s[0] == (game or "").lower()]
    if not mine and len({s[0] for s in found}) == 1:
        mine = found
    if not mine:
        return ""
    key, v, s3 = max(mine, key=lambda s: s[1])
    # parity: Stern numbers its two boards' releases apart
    return "%s-%d_%d_%d%s" % ((key,) + v + ("_spike3" if spike3 or s3 else "",))


def read(text, game=""):
    """The build in a login's answer to :data:`SCRIPT`."""
    _before, mark, after = (text or "").partition("@@sidx")
    if not mark:
        return ""
    names = after.split()
    return pick(names, game, "@@spike3" in names)
