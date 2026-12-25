"""Play options for the makers whose modes live in the title's mode folder: Jersey Jack, Spooky, Pinball Brothers,
Barrels of Fun, American Pinball, Dutch Pinball, Stern Spike 1, Chicago Gaming and Pedretti (PAD-2370, PAD-2450). Stern's own tab is playopts.py."""

from .base import rpc
from ..title_tab import TitleTab

INTRO = "Ways to play that go on the machine with your custom modes. All are off until you tick them."


class TitleOptionsTab(TitleTab):
    ns = "titleopts"
    key = "Play Options Title"
    label = "Play options"
    group = "Make"
    icon = "gear"

    def __init__(self, window):
        super().__init__(window)
        self.set(intro=INTRO, label="", options=[], error="")

    @rpc
    def set_option(self, key, value=""):
        return self.put_option(key, value)

    @rpc
    def refresh(self):
        self.publish()
        return True


TAB = TitleOptionsTab
