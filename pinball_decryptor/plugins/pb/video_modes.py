"""Video modes on a Pinball Brothers game with PB's own I/O boards: Alien, ABBA, Queen (PAD-1677, epic PAD-1654).

A PB title has no mode runtime of its own, so PAD brings one: ``tools/padvm/padvm_pbio.so``, preloaded into both of the
machine's programs (pinprog, the rules; vidprog, the screens) - its header says how it reads and holds the buttons,
turns the coils off, holds the ball in the shooter lane and draws over the main screen. It reads the files
:func:`build` writes (``core/video_mode/host_files.py``) from ``$PADVM_DIR``, plus these lines of its own:

    hide <sw...>     the other flipper buttons and the launch button: the rules never see them pressed in a play
    hold <sw>        the shooter lane: the ball waits there; it leaving ends the play
    ends <sw...>     the tilt and the coin door's ESCAPE: going active ends the play
    start <ms>       both flipper buttons held this long with the ball in the shooter lane starts a play (0: only
                     when asked for, from the app)

The buttons are each title's own, by the names its program gives its switches (``tools/pbio_emu/pbiotitles.py``, read
off the games): the LEFT and RIGHT BUTTONs, and Action - the LAUNCH BUTTON where it has one (Alien, ABBA). Queen has
none (its flippers launch the ball, both at once), so its Action is the START BUTTON, and as both flippers held would
launch the held ball, a play there starts only when asked for.
"""

from __future__ import annotations

import importlib.util
import os

MACHINE = "pb"
RUNTIME = "padvm_pbio.so"
START_MS = 1000
_TOOLS = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))),
                      "tools")


def _titles_module():
    spec = importlib.util.spec_from_file_location("pad_pbiotitles", os.path.join(_TOOLS, "pbio_emu", "pbiotitles.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def titles():
    """The I/O-board titles (``alien``, ``abba``, ``queen``)."""
    return sorted(_titles_module().TITLES)


def _switch(t, *names):
    by_name = {s: n for n, s in t["switches"].items()}
    for name in names:
        if name in by_name:
            return by_name[name]
    return None


def buttons(title):
    """``(left, right, action, word)``: the title's switch numbers for the play's three buttons, and what Action is."""
    t = _titles_module().TITLES[title]
    left, right = _switch(t, "LEFT BUTTON"), _switch(t, "RIGHT BUTTON")
    launch = _switch(t, "LAUNCH BUTTON")
    if launch is not None:
        return left, right, launch, "LAUNCH"
    return left, right, _switch(t, "START BUTTON"), "START"


def cfg_lines(title):
    """The runtime's own lines for the title (above)."""
    t = _titles_module().TITLES[title]
    left, right, action, _word = buttons(title)
    hide = [n for n in (_switch(t, "UPPER LEFT BUTTON", "LEFT BUTTON 2"), _switch(t, "UPPER RIGHT BUTTON", "RIGHT BUTTON 2"),
                        _switch(t, "LAUNCH BUTTON")) if n is not None and n != action]
    ends = [n for n in (_switch(t, "TILT"), _switch(t, "ESCAPE")) if n is not None]
    lines = ["hide %s" % " ".join(str(x) for x in hide) if hide else "",
             "hold %d" % t["shooter"],
             "ends %s" % " ".join(str(x) for x in ends) if ends else "",
             # the flippers launch Queen's ball: holding both there is no way to start a play
             "start %d" % (0 if _switch(t, "LAUNCH BUTTON") is None else START_MS)]
    return [x for x in lines if x]


def build(folder, doc, out_dir, slug, title, log=None):
    """Write the video mode ``slug`` (its folder and loaded document) for ``title`` into ``out_dir``: what
    ``$PADVM_DIR`` holds on the machine and in the emulator. Returns :func:`host_files.write`'s summary."""
    from ...core.video_mode import host_files as H
    left, right, action, _word = buttons(title)
    return H.write(folder, doc, out_dir, slug, MACHINE, (left, right, action), extra=cfg_lines(title), log=log)
