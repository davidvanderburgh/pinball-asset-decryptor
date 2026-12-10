"""Service menu (JJP): the game's CUSTOM CODE page as the machine will show it, and its rows edited (PAD-2019).

David: "Should we have a visual editor for the settings menu as a tab in JJP games like we do for spike2 games?"
The Spike 2 tab (svcmenu.py) shows where the app's rows land among the game's own. On a JJP game they all sit on one
page of their own, SETTINGS > CUSTOM CODE, so this tab draws that page as the machine draws it
(:func:`...plugins.jjp.service_menu.page`) and edits what is on it: the stock rows (on the card or not, their
default) and each mode's rows, as fields checked the way the runtime reads them. Everything is saved at once into
the title's mode folder (title.cfg and the .mode files), the folder the Modes tab works in."""

from .base import TabService, rpc
from ...plugins.jjp import custom_modes as CM
from ...plugins.jjp import service_menu as SM

INTRO = ("The CUSTOM CODE page of the game's operator menu, as this card will show it at the machine (SETTINGS, the "
         "last entry). Tick the rows you want, pick their defaults, and add rows of your own to a mode. Click a row "
         "on the screen to see its help line.")
NONE_WHY = ("Pick a Jersey Jack Pinball card on the Select card tab first: the page is its game's, and its rows "
            "live with that game's modes.")
NEW_ROW = {"label": "New Setting", "values": "Off, On", "default": "Off", "help": "Turns it on. Off by default."}
FIELDS = ("key", "label", "values", "default", "help")
#: what each part does: the tooltips (CLAUDE.md: say what it does, plainly)
TIPS = {
    "stock_on": "Ticked, the row is on the card's CUSTOM CODE page. Unticked, the game plays as it always has.",
    "stock_default": "What the row is set to until the operator changes it at the machine.",
    "key": "The name the mode's code reads it by (jm_setting). Lower case letters, digits and _.",
    "label": "The row's name on the machine's screen. Up to 32 characters.",
    "values": "The choices, as names (Off, On) or numbers (3-8, or 5-60 by 5 for steps of 5).",
    "default": "Which choice it starts at. Empty: the first.",
    "help": "The line shown beside the row on the machine. Up to 63 characters. Say the default.",
}


class JjpServiceMenuTab(TabService):
    ns = "jjpmenu"
    key = "Service Menu JJP"
    label = "Service menu"
    group = "Make"
    icon = "list"

    def __init__(self, window):
        super().__init__(window)
        self.set(intro=INTRO, none_why=NONE_WHY, tips=TIPS, label="", card_name="", page=None, error="")

    def _label(self):
        modes = self.window.service("modes")
        card = modes._jjp_card() if modes is not None and hasattr(modes, "_jjp_card") else ""
        return CM.label_for_card(card), card

    def _need(self):
        label, _card = self._label()
        if not label:
            raise ValueError("no JJP card picked")
        return label

    def publish(self, error=""):
        import os
        label, card = self._label()
        page = None
        if label:
            try:
                page = SM.page(label)
            except Exception as e:                       # noqa: BLE001
                error = error or "Could not read this game's modes: %s" % e
        self.set(label=label, card_name=os.path.basename(card or ""), page=page, error=error)

    def _done(self):
        self.publish()
        modes = self.window.service("modes")            # the Modes tab shows the same files
        if modes is not None and getattr(modes, "_jjp_label", "") and hasattr(modes, "jjp_refresh"):
            try:
                modes.jjp_refresh()
            except Exception:                           # noqa: BLE001
                pass
        return True

    # ---------------------------------------------------------------- stock rows
    @rpc
    def set_stock(self, key, on=True, default=None):
        label = self._need()
        CM.write_title(label, SM.set_stock(CM.read_title(label), key, bool(on), default or None))
        return self._done()

    # ---------------------------------------------------------------- mode rows
    def _lines(self, label, fn):
        if fn not in CM.mode_files(label):
            raise ValueError("no mode %s" % fn)
        rows, _shown = SM.mode_rows(label, fn)
        return [r["line"] for r in rows if r["source"] == "mode"]

    @rpc
    def set_field(self, fn, index, field, value):
        """One field of a mode's row *index* (its setting lines counted from 0), saved at once."""
        label = self._need()
        lines = self._lines(label, fn)
        index = int(index)
        if field not in FIELDS or not 0 <= index < len(lines):
            raise ValueError("no such row")
        f = [x.strip() for x in lines[index].split("|", 4)] + [""] * 5
        row = dict(zip(FIELDS, f[:5]))
        row[field] = str(value or "").strip()
        if field == "key":
            row["key"] = row["key"].lower().replace(" ", "_")
        lines[index] = SM.row_line(row)
        SM.set_mode_rows(label, fn, lines)
        return self._done()

    @rpc
    def add_row(self, fn):
        label = self._need()
        lines = self._lines(label, fn)
        keys = {l.split("|", 1)[0].strip() for l in lines}
        lines.append(SM.row_line(dict(NEW_ROW, key=SM.new_key(keys))))
        SM.set_mode_rows(label, fn, lines)
        return self._done()

    @rpc
    def delete_row(self, fn, index):
        label = self._need()
        lines = self._lines(label, fn)
        index = int(index)
        if 0 <= index < len(lines):
            del lines[index]
            SM.set_mode_rows(label, fn, lines)
        return self._done()

    @rpc
    def move_row(self, fn, index, delta):
        label = self._need()
        lines = self._lines(label, fn)
        i, j = int(index), int(index) + int(delta)
        if 0 <= i < len(lines) and 0 <= j < len(lines):
            lines[i], lines[j] = lines[j], lines[i]
            SM.set_mode_rows(label, fn, lines)
        return self._done()

    @rpc
    def refresh(self):
        self.publish()
        return True

    def on_show(self):
        self.publish()

    def on_manufacturer(self, mfr):
        if self.shown():
            self.publish()

    def rail_needs(self):
        # like the Modes tab's JJP half: a title's modes are the person's own folder, not a project
        return "none"


TAB = JjpServiceMenuTab
