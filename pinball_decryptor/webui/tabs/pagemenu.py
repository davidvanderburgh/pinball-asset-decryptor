"""Service menu for Spooky, Pinball Brothers, Barrels of Fun, American Pinball, Dutch Pinball, Stern Spike 1, Chicago
Gaming and Pedretti (PAD-2370, PAD-2450, PAD-2519): the settings page our mode runtime draws on the machine, as that
machine draws it, and which rows are on it.

None of these games lets us add rows to its own service menu, so the rows are on a page of ours (both flipper buttons
held for 5 seconds with no game on). core/machine_page.py lays it out; Stern's tab is svcmenu.py, JJP's jjpmenu.py."""

from .base import rpc
from ..title_tab import TitleTab
from ...core import machine_page
from ...plugins import title_store

INTRO = "The settings page your custom modes add to this machine. Pick its rows and what each one starts at."


class ServiceMenuPageTab(TitleTab):
    ns = "pagemenu"
    key = "Service Menu Page"
    label = "Service menu"
    group = "Make"
    icon = "list"
    # parity: JJP's rows go in its own operator menu (jjpmenu.py)
    MAKERS = tuple(m for m in title_store.MAKERS if m != "jjp")

    def __init__(self, window):
        super().__init__(window)
        self.set(intro=INTRO, label="", options=[], error="")

    def extra(self, maker, SM, label, cfg, engine):
        saved, music = title_store.uses_saved(maker, label), title_store.music_names(maker, label)
        return {"page": machine_page.page(title_store.checker(), engine, cfg, saved, music,
                                          title_store.caption_parts(maker, label),
                                          title_store.practice_picks(maker, label)),
                "saved": saved, "music": len(music)}

    @rpc
    def set_option(self, key, value=""):
        return self.put_option(key, value)

    @rpc
    def set_options(self, values):
        return self.put_options(values)

    @rpc
    def refresh(self):
        self.publish()
        return True


TAB = ServiceMenuPageTab
