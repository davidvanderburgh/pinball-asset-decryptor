"""PAD-2266: a blocks variable's starting number, the one rule every maker's blocks share (and PAD-2622: how long its
name may be, and the key a saved one is kept under).

A variable of a program may say ``"start": 3``: the number it holds before anything changes it, and goes back to at
each reset (``reset`` says when). Without one (missing, null or empty) it is 0, as before. A shared variable without
one leaves the number to the mode that gives it (Stern's ``pad_start_<name>``), so "none" and 0 are not the same there.
"""

import re
import zlib

#: PAD-2622: the longest name of a variable or a timer (was 24); the page's NAME_MAX in modes_blocks.js is the same
NAME_MAX = 48
#: the longest key the machines' saved stores take (SAVED_KEY_MAX, padsaved.h's PS_KEY_MAX, less the ending 0)
SAVED_KEY_LEN = 47

#: the largest start for a runtime that reads its config's numbers as C ints (Jersey Jack's format: Pinball Brothers,
#: Spooky); Stern's C takes its own block limit
INT_START_MAX = 2 * 10 ** 9


def saved_key(owner, name):
    """The key a saved variable is kept under on the machine: ``<owner>:<name>``, letters, digits and _ only. One too
    long for the store ends in a checksum of the whole of it, so two long names that start alike stay two values
    (PAD-2622). A key that fits, as every name of 24 letters or fewer gives, is the plain one: progress already saved
    on a machine is found again."""
    key = "%s:%s" % (owner, re.sub(r"[^a-z0-9]", "_", str(name or "").lower()))
    if len(key) <= SAVED_KEY_LEN:
        return key
    return "%s_%08x" % (key[:SAVED_KEY_LEN - 9], zlib.crc32(key.encode("ascii")) & 0xFFFFFFFF)


def given(v):
    """Whether variable *v* says where it starts (0 counts)."""
    s = v.get("start") if isinstance(v, dict) else None
    return s is not None and not (isinstance(s, str) and not s.strip())


def start(v, limit=INT_START_MAX):
    """Where variable *v* starts as an int, or None: it does not say, or not as a whole number up to *limit*."""
    if not given(v) or isinstance(v["start"], bool):
        return None
    try:
        n = int(v["start"])
        return n if float(v["start"]) == n and -limit <= n <= limit else None
    except (TypeError, ValueError, OverflowError):
        return None


def problem(v, limit=INT_START_MAX):
    """A checker's line for a start that is not one, else ""."""
    if not given(v) or start(v, limit) is not None:
        return ""
    return "%s starts at %s, which is not a whole number from -%s to %s." % (
        str(v.get("name") or "A variable"), v["start"], format(limit, ","), format(limit, ","))
