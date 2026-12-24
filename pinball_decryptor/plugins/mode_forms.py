"""What a maker's title card can carry besides the modes themselves: co-op play, handicaps, Prolonged
Competition, practice. Each maker's Modes tab keeps its own list of title keys; this asks the right one."""

import importlib

from . import padrules_modes, proc_modes

#: every key :func:`offered` is asked about
KEYS = ("handicap", "difficulty", "coop", "competition", "practice")


def title_form(mfr):
    """The title keys of *mfr*'s Modes tab, its picked era included; () for a maker with no modes."""
    key, caps = getattr(mfr, "key", ""), mfr.capabilities
    # parity: dispatch, each maker keeps the list of its own Modes tab
    if key == "stern":
        if getattr(caps, "modes", False):
            return KEYS
    for port, info in padrules_modes.MAKERS.items():        # Stern Spike 1 and Chicago Gaming
        if getattr(caps, info["cap"], False):
            return tuple(padrules_modes.maker(port).title_form())
    if key in proc_modes.MAKERS:                            # American Pinball and Dutch Pinball
        return tuple(proc_modes.maker(key).title_form())
    if not getattr(caps, "%s_modes" % key, False):
        return ()
    tab = importlib.import_module("%s.%s.custom_modes" % (__package__, key))
    form = getattr(tab, "title_form", None)
    return tuple(form() if form else tab.TITLE_FORM)


def offered(mfr, what):
    """Whether *mfr*'s title card has *what* (one of :data:`KEYS`)."""
    return what in title_form(mfr)
