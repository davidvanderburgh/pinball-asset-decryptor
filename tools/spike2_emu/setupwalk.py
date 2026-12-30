"""setupwalk.py - a Spike 2 game's Guided Setup, left by its own Save & Exit (PAD-2738).

A game whose settings were never saved on this rig opens it at every boot and stays there: Start and the flippers only
walk its rows, so a bot never gets a game. The walk is rigjob.sh's job_guided_setup, for a helper that holds the switches
itself: SERVICE PLUS until the last row is the lit one (menurow.py reads the frame), then SERVICE SELECT.
"""
import os
import time

import menurow

WALK_S = 35.0                   # real seconds: the app gives a helper that says nothing 45
FRAME_S = 4.0
ROWS = 16
LOOKS = 4                       # the lit row pulses on some titles, and is not read while it is dim


def frame(dump, wait=FRAME_S):
    """The path of a fresh picture of the game's screen, or None."""
    req, png = os.path.join(dump, "glshot.req"), os.path.join(dump, "glshot.png")
    try:
        if os.path.exists(png):
            os.remove(png)
        open(req, "w").close()
    except OSError:
        return None
    end = time.monotonic() + wait
    while time.monotonic() < end:
        if not os.path.exists(req) and os.path.exists(png):
            return png
        time.sleep(0.05)
    return None


def row(dump, looks=LOOKS):
    """True / False: a setup page is up and its last row is (not) the lit one. None: no such page."""
    for k in range(looks):
        if k:
            time.sleep(0.4)
        png = frame(dump)
        if png is None:
            return None
        try:
            got = menurow.classify(png)
        except (OSError, ValueError, AssertionError):
            got = None
        if got is not None:
            return got
    return None


def leave(ids, tap, nap, look, real=time.monotonic):
    """Leaves the page when it is up; True when it was. ``ids`` = {symbol: switch id}, ``tap(id)`` presses a switch,
    ``nap(s)`` waits in the game's time, ``look(looks)`` = :func:`row`."""
    plus, select = ids.get("switch_service_plus"), ids.get("switch_service_select")
    if plus is None or select is None or look(1) is None:
        return False
    end = real() + WALK_S
    for _i in range(ROWS):
        last = look(LOOKS)
        if last is None or real() >= end:
            return False
        tap(select if last else plus)
        nap(4.0 if last else 0.8)
        if last:
            return True
    return False
