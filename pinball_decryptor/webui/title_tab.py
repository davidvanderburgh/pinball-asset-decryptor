"""What the Play options and Service menu tabs of a title kept in its mode folder share (PAD-2370): which title is
open, one option written to its title.cfg, and the Modes page told. A maker's part is its store
(plugins/title_store.py)."""

import os

from .tabs.base import TabService
from ..core import machine_page, title_options
from ..plugins import title_store

NONE_WHY = "Pick this game's file on the Select card tab first. These options are kept with that game's custom modes."
#: the options that go on the machine with no custom mode (core/staged_modes.title_extras)
ALONE = ("colour_blind", "spoken_scores")
NEED_MODE = "Goes on the machine together with a custom mode of your own. Make or change one on the Modes tab."


class TitleTab(TabService):
    """A tab over the open title's title.cfg. A subclass adds what it shows in :meth:`extra` and its rpcs."""
    MAKERS = title_store.MAKERS

    def _modes(self):
        try:
            return self.window.service("modes")
        except AttributeError:                              # no window (a test's bare tab)
            return None

    def title(self):
        """``(maker, its store module, label, card)``; label "" with no card (or an unknown one) picked."""
        modes = self._modes()
        got = modes.title_store() if modes is not None and hasattr(modes, "title_store") else None
        return got if got and got[0] in self.MAKERS else ("", None, "", "")

    def need(self):
        got = self.title()
        if not got[2]:
            raise ValueError("no game picked")
        return got

    def extra(self, maker, SM, label, cfg, engine):
        return {}

    def publish(self, error=""):
        maker, SM, label, card = self.title()
        got = {"options": [], "has_page": True, "modes": 0}
        if label:
            try:
                from ..core import staged_modes
                cfg, MJ = SM.read_title(label), title_store.checker()
                engine = title_store.engine(maker, label)
                # parity: pinHeck's own board draws the screen, and its runtime has no settings page
                has = maker == "jjp" or machine_page.has_page(engine)
                got = {"options": title_options.offered(MJ, title_store.form(maker, label), cfg, has),
                       "has_page": has, "modes": len(staged_modes.staged(
                           SM, label, examples=maker + "_modes" in staged_modes.PACKS_EXAMPLES))}
                for o in got["options"]:                    # a build with no mode in it carries only these two
                    o["note"] = "" if got["modes"] or not o["on"] or o["key"] in ALONE else NEED_MODE
                got.update(self.extra(maker, SM, label, cfg, engine))
            except Exception as e:                          # noqa: BLE001 - the tab says it instead of staying blank
                error = error or "Could not read this game's options: %s" % e
        self.set(label=label, card_name=os.path.basename(card or ""), none_why=NONE_WHY, error=error, **got)

    def put_option(self, key, value):
        """One option set ("" = off) and saved at once; the Modes tab's page shows the same file."""
        maker, SM, label, _card = self.need()
        try:
            cfg = title_options.put(title_store.checker(), title_store.form(maker, label), SM.read_title(label), key,
                                    value)
        except ValueError as e:
            self.publish(str(e))
            return False
        SM.write_title(label, cfg)
        self.publish()
        self._modes().title_changed(label)
        return True

    def on_show(self):
        self.publish()

    def on_manufacturer(self, mfr):
        if self.shown():
            self.publish()

    def rail_needs(self):
        return "none"                                       # the title's mode folder is the person's, not a project's
