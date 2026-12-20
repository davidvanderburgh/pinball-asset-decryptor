"""The Modes tab on an American Pinball or Dutch Pinball game (PAD-2155).

Both makers' games run on P-ROC (procgame / SkeletonGame), so their custom modes are Spooky's P-ROC
runtime (tools/spooky_emu/modes/proc) and their model is the Spooky editor's (webui/modes_spooky.py):
a title's modes are one folder of ``key = value`` files, every name picked from the port report
(tools/proc_modes/ports), the build's own check after every edit, Build in-process, Try it in the
maker's Emulate tab.

The mixins are made from modes_spooky.py's own source with its ``spk`` names renamed to the maker's
namespace (``apm`` / ``dpm``: state key, ``modes.apm_*`` calls) and its module the maker's
(plugins/proc_modes.maker), so a fix to the Spooky page reaches these too.  What differs from
Spooky is only words and places: the capability (``ap_modes`` / ``dp_modes``), the settings key, the
Emulate tab, and no video modes yet.
"""
import os
import re

from ..plugins import padrules_modes as _RM
from ..plugins import proc_modes as _PM
from . import modes_maker_views as MV          # noqa: F401  (the generated source uses it)
from .tabs.base import rpc                     # noqa: F401

#: maker key -> (namespace, class name, maker name, Emulate tab, update file kind, intro)
MAKERS = {
    "ap": ("apm", "ApModesMixin", "American Pinball", "emulate_ap", ("American Pinball game code", "*.pkg"),
           "Custom modes that run inside an American Pinball game: started by its switches, scored by its own "
           "scoring, announced with its own callouts and shown on a panel in its fonts. The game's own modes "
           "go on as they were."),
    "dp": ("dpm", "DpModesMixin", "Dutch Pinball", "emulate_dp", ("Dutch Pinball updates", "*.zip"),
           "Custom modes that run inside a Dutch Pinball game: started by its switches, scored by its own "
           "scoring, announced with its own callouts and shown on a panel in its fonts. The game's own modes "
           "go on as they were."),
    "s1m": ("s1m", "S1ModesMixin", "Stern Spike 1", "emulate_spike1", ("Spike 1 card images", "*.iso"),
            "Custom modes that run inside a Stern Spike 1 game: started by its switches, scored by its own scoring "
            "and driving its own lamps and coils. The game's own modes go on as they were."),
}
#: maker key -> the capability that turns its tab on (the P-ROC makers' is ``<key>_modes``)
CAPS = {"s1m": "spike1_modes"}


class _NoVideo:
    """Stands in for plugins/spooky/video_modes: these makers get no video modes yet."""

    @staticmethod
    def can_play(_label):
        return False, "video modes are not made for this maker's games yet"

    @staticmethod
    def place(_label):
        return ""


def _source():
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "modes_spooky.py"), encoding="utf-8") as f:
        return f.read()


def _rewrite(src, key):
    ns, cls, name, emu, (ftype, fpat), _intro = MAKERS[key]
    src = src.replace("from ..plugins.spooky import custom_modes as SM\n", "")
    src = re.sub(r"from \.\.plugins\.spooky import video_modes as SV", "SV = _NoVideo", src)
    src = src.replace('"maker": "Spooky"', '"maker": MAKER_NAME, "intro": INTRO')
    src = src.replace('("Spooky updates", "*.*")', repr((ftype, fpat)))
    src = src.replace("Spooky ports have no lamp or switch places", "These ports have no lamp or switch places")
    src = src.replace("Spooky modes: ", name + " modes: ")
    src = src.replace("select a Spooky game's update first", "select the %s game's update first" % name)
    src = src.replace('"spooky_modes", False', '"%s", False' % CAPS.get(key, key + "_modes"))
    if key == "s1m":                                # PAD-2162: a card image, not an update
        for a, b in (("select a Spooky game's update first", "select the Stern Spike 1 card first"),
                     ("Pick the game's stock update", "Pick the game's stock card"),
                     ("Pick the stock update of", "Pick the stock card of"),
                     ("Say where the new update goes first", "Say where the new card goes first"),
                     ("The new update cannot replace the stock one", "The new card cannot replace the stock one"),
                     ("Copying the update...", "Copying the card..."), ('"update")', '"card")')):
            src = src.replace(a, b)
    src = re.sub(r'"Where the update with your modes goes[^)]*\)"', '"Where the card with your modes goes"', src) \
        if key == "s1m" else src
    src = src.replace("emulate_spooky", emu)
    src = src.replace("PAD_SPOOKY_TRY_DIR", "PAD_%s_TRY_DIR" % key.upper())
    src = src.replace("spooky_modes", "%s_modes" % key).replace("spooky-modes-build", "%s-modes-build" % key)
    src = src.replace("class SpookyModesMixin", "class " + cls)
    src = re.sub(r"\b(_?)spk_", lambda m: m.group(1) + ns + "_", src)
    src = src.replace('"spk"', '"%s"' % ns)
    src = re.sub(r"\bspk=", ns + "=", src)
    return src


def _make(key):
    ns, cls, name, _emu, _ft, intro = MAKERS[key]
    g = {"__name__": __name__ + "." + cls, "__package__": __package__, "__file__": __file__,
         "SM": (_RM if key in _RM.MAKERS else _PM).maker(key), "_NoVideo": _NoVideo, "MAKER_NAME": name, "INTRO": intro}
    exec(compile(_rewrite(_source(), key), "<modes_proc %s>" % key, "exec"), g)     # noqa: S102
    out = g[cls]
    out.__module__ = __name__
    return out


ApModesMixin = _make("ap")
DpModesMixin = _make("dp")
S1ModesMixin = _make("s1m")
