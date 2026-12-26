# A mode in Python. Every function is optional; delete the ones you do not need.
# The .mode file still sets its name, time, screen and sounds, and what starts it.
# Save, then press Try it. Errors are written to the log with the line they are on.


def start(m):
    """The mode has just started."""
    m.my.jackpots = 0
    m.hud("HIT ANYTHING")


def shot(m, sw):
    """A switch was hit while the mode runs. Return True to keep the form from scoring it."""
    m.my.jackpots += 1
    m.score(1000 * m.my.jackpots)
    if m.my.jackpots == 10:
        m.award("TEN HITS", "MORE TIME")
        m.add_seconds(10)


def tick(m):
    """Ten times a second while the mode runs."""
    if m.total() >= 1000000:
        m.end()


def end(m, why):
    """The mode is over: time ran out, the ball ended, or its own code ended it."""
    m.log("%d hits, %d points (%s)" % (m.my.jackpots, m.total(), why))


# def idle(m, sw):
#     """A switch was hit in a game while the mode is not running."""
#     if sw == "name of a switch" and m.can_start():
#         m.start()
