"""Custom modes on the platforms that run the shared padrules engine (PAD-2162): the Tk-free half of their Modes tab.

``core/padrules.py`` compiles the mode files for one small rules core (``tools/padvm/padrules.h``) that each platform
hosts in its own game program.  Spike 1 is the first (``tools/padvm/s1/mks1modes.py``); Chicago Gaming's host
(``tools/cgc_emu/modes/mkcgcmodes.py``) is one more entry in :data:`MAKERS`.

Like plugins/proc_modes.py, ``maker(key)`` is a copy of Spooky's tab module (plugins/spooky/custom_modes.py) with its
places replaced:

* the titles: the port reports in that platform's ``ports`` folder;
* the selected card's title: the port whose label is the card's file name (``GOT_LE-1_37.iso``), else the game's
  only port;
* a mode folder per title in the app's settings folder, seeded from that platform's ``examples/<label>``;
* the build (the maker's own ``build``) and the Try it folder;
* the form without the keys the title cannot do (``keys_not_here``).
"""
import importlib.util
import os
import re

from ..core.module_copy import copy_of
from .spooky import custom_modes as _SM

#: per platform: the settings folder and env, the tools folder under tools/, the module there, the card library,
#: the capability that turns the tab on, the card's file kinds
MAKERS = {
    "s1m": {"name": "Stern Spike 1", "folder": "s1m_modes", "env": "PAD_S1M_MODES_DIR",
            "tools": ("padvm", "s1"), "module": "mks1modes.py", "library": r"D:\Pinball\images\Stern Spike 1",
            "cap": "spike1_modes", "cards": (".iso", ".img", ".bin")},
    # a Chicago Gaming project is an extract folder: its title is the ROM in it, and the card is written on the Write tab
    "cgm": {"name": "Chicago Gaming", "folder": "cgm_modes", "env": "PAD_CGM_MODES_DIR",
            "tools": ("cgc_emu", "modes"), "module": "mkcgcmodes.py", "library": r"D:\Pinball\images\CGC",
            "cap": "cgc_modes", "cards": (".img",)},
    # so is a Pedretti one (PAD-2384): its update is written on the Write tab, with the modes inside the game program
    "pgm": {"name": "Pedretti Gaming", "folder": "pgm_modes", "env": "PAD_PGM_MODES_DIR",
            "tools": ("pedretti_emu", "modes"), "module": "mkpedmodes.py", "library": r"D:\Pinball\images\Pedretti",
            "cap": "pedretti_modes", "cards": (".zip", ".code")},
}

#: a rules-engine game on another maker's page: Alice's Adventures in Wonderland on Dutch Pinball's (PAD-2516),
#: whose module (plugins/proc_modes.py) hands over to this one's for that title. Same mode folders as the page's.
JOINED = {
    "aaiw": {"name": "Dutch Pinball", "folder": "dp_modes", "env": "PAD_DP_MODES_DIR",
             "tools": ("dp_emu", "modes"), "module": "mkaaiwmodes.py", "library": r"D:\Pinball\images\Dutch Pinball",
             "cap": "dp_modes", "cards": (".img",)},
}

_MODS = {}


def _info(key):
    return MAKERS.get(key) or JOINED.get(key)


def tools_dir(key="s1m"):
    """The platform's tools folder, from this file (a checkout or the installed app alike)."""
    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    return os.path.join(root, "tools", *_info(key)["tools"])


def maker(key):
    """Spooky's tab module for *key*'s games, loaded once."""
    if not _info(key):
        raise ValueError("no custom modes for %r" % key)
    if key not in _MODS:
        mod = copy_of(_SM, "%s._padrules_%s" % (_SM.__package__, key))
        _adapt(mod, key)
        _MODS[key] = mod
    return _MODS[key]


def _adapt(M, key):
    info = _info(key)
    M.MAKER = key
    M.MAKER_NAME = info["name"]
    M.LIBRARY = info["library"]
    M._PORTS = {}
    M._MK = None
    M.NOT_ON_FORM = tuple(_SM.NOT_ON_FORM)

    def tools_dir_():
        return tools_dir(key)

    def modes_root():
        env = os.environ.get(info["env"])
        if env:
            return env
        from ..core import config
        return os.path.join(os.path.dirname(config.SETTINGS_FILE), info["folder"])

    def mk():
        """The platform's maker module (its checker and build; mkspkmodes' keys behind it)."""
        path = os.path.join(tools_dir(key), info["module"])
        if M._MK is None or getattr(M._MK, "__file__", None) != path:
            spec = importlib.util.spec_from_file_location("pad_%s_maker" % key, path)
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            M._MK = mod
        return M._MK

    def labels_of(game):
        return [t["label"] for t in M.titles() if t["game"] == game]

    def version_of(path):
        return ""

    def label_for_card(path):
        """The port whose label is the card's file name (``GOT_LE-1_37.iso``), else the game's only port."""
        path = (path or "").strip()
        if path and os.path.isdir(path):                    # a project (extract) folder
            return label_for_extract(path)
        return label_for_name(path) if path and os.path.isfile(path) else ""

    def label_for_name(path):
        """PAD-2363: the same from the file's name alone."""
        stem = os.path.splitext(os.path.basename(path or ""))[0].lower()
        if not stem:
            return ""
        stem = re.sub(r"(?<=\d)\.(?=\d)", "_", stem)        # transformers_pin-1.0.18.iso, as the labels write it
        labels = [t["label"] for t in M.titles()]
        for lb in labels:
            if lb.lower() == stem:
                return lb
        for lb in sorted(labels, key=len, reverse=True):
            if stem.startswith(lb.lower()):
                return lb
        return ""

    def screen_keys_out(port):
        return set(mk().keys_not_here(port)) | {"video_mode"}

    def install_note(label):
        if "install_note" in vars(mk()):
            return mk().install_note(label)
        if key == "cgm":
            return ("The modes go onto the card when you write the card on the Write tab. To take them out, delete "
                    "the modes and write the card again.")
        return ("Put the new card image on the machine's SD card the way you write any card image. The game runs "
                "the modes from its first start. To take them out, write the stock card again.")

    def loads_how(label):
        if "loads_how" in vars(mk()):
            return mk().loads_how(label)
        return "the game program itself runs them"

    def default_out(stock, folder):
        """The new card image: the stock one's name in a folder of its own, never beside the stock one."""
        if not stock:
            return ""
        return os.path.join(folder, "PAD modes", os.path.basename(stock))

    def refresh_video(label):
        return []

    def label_for_extract(folder, meta=None):
        """The title of a project folder: the maker's own reader, else the ROM it holds (Chicago Gaming)."""
        m = mk()
        if "label_for_extract" in vars(m):
            return m.label_for_extract(folder, meta)
        if "find_rom" in vars(m) and "label_for_rom" in vars(m):
            return m.label_for_rom(m.find_rom(folder)[1])
        return ""

    def find_stock(label, folders):
        """The title's stock card in *folders*: the file named for the label."""
        for d in folders:
            if not d or not os.path.isdir(d):
                continue
            for fn in sorted(os.listdir(d)):
                if os.path.splitext(fn)[0].lower() == label.lower() and fn.lower().endswith(info["cards"]):
                    return os.path.join(d, fn)
        return ""

    for name, fn in (("tools_dir", tools_dir_), ("modes_root", modes_root), ("mk", mk), ("labels_of", labels_of),
                     ("version_of", version_of), ("label_for_card", label_for_card), ("label_for_name", label_for_name),
                     ("screen_keys_out", screen_keys_out), ("install_note", install_note),
                     ("loads_how", loads_how), ("refresh_video", refresh_video),
                     ("label_for_extract", label_for_extract), ("default_out", default_out),
                     ("find_stock", find_stock)):
        setattr(M, name, fn)


def goes_alone(M, label):
    """Whether *label*'s title.cfg asks for something that goes on the card with no custom mode: captions (PAD-2489),
    or practice on a game with modes of its own to pick (PAD-2745)."""
    from ..core import staged_modes
    got = dict(staged_modes.title_extras(M, label))
    return "captions" in got.get("access", "") or bool(got.get("play"))


def project_modes(key, card_path):
    """``(label, folder)`` of the person's modes for the card *card_path*: the title's mode folder when it holds
    mode files or asks for captions or practice (goes_alone); None when the card is no title of this platform or the person has made
    neither for it."""
    M = maker(key)
    label = M.label_for_card(card_path)
    if not label:
        return None
    folder = M.title_dir(label, seed=False)
    if not os.path.isdir(folder) or not (any(fn.endswith(".mode") for fn in os.listdir(folder))
                                         or goes_alone(M, label)):
        return None
    return label, folder
