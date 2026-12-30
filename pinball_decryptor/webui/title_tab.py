"""What the Play options and Service menu tabs of a title kept in its mode folder share (PAD-2370): which title is
open, one option written to its title.cfg, and the Modes page told. A maker's part is its store
(plugins/title_store.py)."""

import os

from .tabs.base import TabService
from ..core import machine_page, title_options
from ..plugins import title_store

NONE_WHY = "Pick this game's file on the Select card tab first. These options are kept with that game's custom modes."
#: the makers whose game is the open project, not a file picked on the Select card tab
IN_PROJECT = ("cgm", "pgm")
NONE_PROJECT = "Open this game's project first. These options are kept with that game's custom modes."
NONE_TITLE = "The app can't add custom modes to this game yet, and these options go on the machine with them."
#: the options that go on the machine with no custom mode (core/staged_modes.title_extras)
ALONE = ("colour_blind", "lamp_colours", "spoken_scores", "quiet_hours", "captions")
#: PAD-2745: parts of co-op play, which go wherever it goes
WITH_COOP = ("awards", "characters")
#: the makers whose build carries the runtime only with a custom mode in it (tools/padvm/padrules.h), so only captions go alone
WITH_MODES = ("s1m", "cgm", "pgm")
NEED_COOP = "Only co-op and team games have this. Tick Co-op play too."
#: PAD-2745: a handicap with no ball save seconds only changes custom modes
SAVES = "1 1 1 1 1 1"
NEED_SAVE = ("Changes custom modes only, and you have none yet. Set ball save seconds in Levels, or make a mode on the "
             "Modes tab.")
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
        got = {"options": [], "has_page": True, "modes": 0, "until_card": False}
        none = ("Not for this game yet", NONE_TITLE) if card else (
            "No game picked", NONE_PROJECT if maker in IN_PROJECT else NONE_WHY)
        if label:
            try:
                from ..core import staged_modes
                cfg, MJ = SM.read_title(label), title_store.checker()
                engine = title_store.engine(maker, label)
                # parity: no page on pinHeck (its own board draws the screen)
                has = maker == "jjp" or machine_page.has_page(engine)
                got = {"options": title_options.offered(MJ, title_store.form(maker, label), cfg, has, engine,
                                                         title_store.quiet_volume(maker, label),
                                                         title_store.quiet_zoned(maker, label),
                                                         title_store.caption_parts(maker, label)),
                       "has_page": has, "until_card": machine_page.until_card(engine), "modes": len(staged_modes.staged(
                           SM, label, examples=title_store.cap(maker) in staged_modes.PACKS_EXAMPLES))}
                port = SM.load_port(label) or {}            # PAD-2745: what changes the game itself needs no mode
                play = MJ.play_alone(cfg, port)
                saves = "handicap" not in play and "handicap" in MJ.play_alone(dict(cfg, handicap_ball_save=SAVES), port)
                for o in got["options"]:                    # a build with no mode in it carries only these
                    alone = o["key"] == "captions" or o["key"] in play or (
                        o["key"] in WITH_COOP and "coop" in play) or (
                        o["key"] in ALONE and maker not in WITH_MODES and engine != "padrules")
                    o["note"] = "" if got["modes"] or not o["on"] or alone else (
                        NEED_SAVE if o["key"] == "handicap" and saves else NEED_MODE)
                    if o["on"] and o.get("needs"):          # PAD-2496
                        o["note"] = NEED_COOP
                got.update(self.extra(maker, SM, label, cfg, engine))
            except Exception as e:                          # noqa: BLE001 - the tab says it instead of staying blank
                error = error or "Could not read this game's options: %s" % e
        self.set(label=label, card_name=os.path.basename(card or ""), none_title=none[0], none_why=none[1],
                 error=error, **got)

    def put_option(self, key, value):
        """One option set ("" = off) and saved at once; the Modes tab's page shows the same file."""
        return self.put_options({key: value})

    def put_options(self, values):
        """Several lines set together, all or none (PAD-2496: a character removed moves the ones after it up)."""
        maker, SM, label, _card = self.need()
        try:
            MJ, form, cfg = title_store.checker(), title_store.form(maker, label), SM.read_title(label)
            for key, value in dict(values).items():
                cfg = title_options.put(MJ, form, cfg, key, value)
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
