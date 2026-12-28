"""What a maker's title card can carry besides the modes themselves: co-op play, handicaps, Prolonged
Competition, practice. Each maker's Modes tab keeps its own list of title keys; this asks the right one."""

import importlib

from . import padrules_modes, proc_modes

#: every key :func:`offered` is asked about
KEYS = ("handicap", "difficulty", "coop", "awards", "characters", "competition", "practice")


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


def mode_form(mfr):
    """The keys a mode's own form shows on *mfr*'s Modes tab; () for a maker with none, and for Stern (its own form)."""
    key, caps = getattr(mfr, "key", ""), mfr.capabilities
    # parity: dispatch, each maker keeps the list of its own Modes tab
    for port, info in padrules_modes.MAKERS.items():
        if getattr(caps, info["cap"], False):
            return _keys(padrules_modes.maker(port))
    if key in proc_modes.MAKERS:
        return _keys(proc_modes.maker(key))
    # parity: dispatch, Stern has a form of its own
    if key == "stern" or not getattr(caps, "%s_modes" % key, False):
        return ()
    return _keys(importlib.import_module("%s.%s.custom_modes" % (__package__, key)))


def _keys(tab):
    """Every key some title of *tab* shows."""
    return tuple(dict.fromkeys(k for t in tab.titles() for _g, ks in tab.form_groups(tab.load_port(t["label"])) for k in ks))


def offered(mfr, what):
    """Whether *mfr*'s title card has *what* (one of :data:`KEYS`)."""
    return what in title_form(mfr)
