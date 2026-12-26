"""Room lights (PAD-2529) on the makers whose machine settings are kept in a title's mode folder: Jersey Jack, Spooky,
Pinball Brothers, Barrels of Fun, American Pinball and Dutch Pinball.

What the lights and looks are is :mod:`..core.room_lights`; the settings and the machine's lines are
:class:`.mode_feed.ModeFolderFeed`'s, because they travel in the score feed's file and the same runtime reads them. A
maker's adapter (``plugins/<maker>/room_lights.py``) is one :class:`FolderLights` with its methods as the module's own
functions; :mod:`.stern.room_lights` and :mod:`.cgc.room_lights` have the same ones over a project."""
from ..core import room_lights as RL

#: the score feed's own words, for the reasons a game can take neither
_WORDS = (("the feed goes", "the lights go"), ("The score feed does not work on", "Room lights do not work on"),
          ("so it can't send a score feed", "so it can't tell lights what to do"))


class FolderLights:
    """*feed()* returns the maker's ``score_feed`` module."""

    #: the settings are kept by title label, not in the project
    BY_TITLE = True

    def __init__(self, feed):
        self._feed = feed

    def load(self, label):
        return self._feed()._F.lights_load(label)

    def save(self, label, rec):
        return self._feed()._F.lights_save(label, rec)

    def wanted(self, label):
        """The record when *label*'s machine should drive a light, else None."""
        return self._feed()._F.lights_wanted(label) if label else None

    def refusal(self, label):
        """Why *label*'s machine cannot drive room lights, or ``""``: it takes what the score feed takes."""
        why = self._feed().title_refusal(label)
        for a, b in _WORDS:
            why = why.replace(a, b)
        return why

    def moments(self, label):
        """The moments of a game this title's runtime can tell apart."""
        return self._feed()._F.light_moments(label) if label else tuple(m[0] for m in RL.MOMENTS)

    def name(self, label):
        return self._feed()._mk().display_name(label) if label else ""

    def goes(self, label):
        """How the settings reach *label*'s machine, said on the page."""
        mod = self._feed()
        says = getattr(mod, "note", None)
        text = says(label) if says else mod.NOTE
        return "These settings go" + text.partition("It goes")[2]
