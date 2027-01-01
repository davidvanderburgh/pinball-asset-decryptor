"""Custom modes on American Pinball and Dutch Pinball games (PAD-2155): the Tk-free half of their Modes tab.

Both makers' games are Python on procgame, so they run Spooky's P-ROC mode runtime
(tools/spooky_emu/modes/proc/padmodes_proc.py) with the same mode files, the same form and the same blocks.
``tools/proc_modes/mkprocmodes.py`` is the checker and the build (each maker's way in and update), and this
module is Spooky's tab module (plugins/spooky/custom_modes.py) run on those games: ``maker("ap")`` /
``maker("dp")`` is a copy of it with its places replaced -

* the titles: the port reports in ``tools/proc_modes/ports`` of that maker's games;
* the selected card's title: the port whose stock update has its name (or game and version);
* a mode folder per title in the app's settings folder (``ap_modes`` / ``dp_modes``), seeded from
  ``tools/proc_modes/examples/<label>``;
* the stock update in the maker's image library, the build (mkprocmodes.build) and the Try it folder.

Alice's Adventures in Wonderland (PAD-2516) is Dutch Pinball's too, but a native program: its modes run on the rules
engine (tools/padvm/padrules.h).  ``maker("dp")`` lists it beside The Big Lebowski and hands every call about it to
padrules_modes' module for it (:func:`_join`).
"""
import importlib.util
import inspect
import os
import re

from ..core.module_copy import copy_of
from .spooky import custom_modes as _SM

#: per maker: (settings folder name and env, the image library, the update's kind)
MAKERS = {
    "ap": {"name": "American Pinball", "folder": "ap_modes", "env": "PAD_AP_MODES_DIR",
           "library": r"D:\Pinball\images\AP"},
    "dp": {"name": "Dutch Pinball", "folder": "dp_modes", "env": "PAD_DP_MODES_DIR",
           "library": r"D:\Pinball\images\Dutch Pinball"},
}
_MODS = {}


def tools_dir():
    """tools/proc_modes, from this file (a checkout or the installed app alike)."""
    return os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
                        "tools", "proc_modes")


def maker(key):
    """Spooky's tab module for *key*'s games ("ap" or "dp"), loaded once."""
    if key not in MAKERS:
        raise ValueError("no custom modes for %r" % key)
    if key not in _MODS:
        mod = copy_of(_SM, "%s._proc_%s" % (_SM.__package__, key))
        _adapt(mod, key)
        if key == "dp":
            _join(mod)
        _MODS[key] = mod
    return _MODS[key]


_FEEDS = {}
ALICE_NOTE = ("After each game the machine posts the final scores here. It goes on the machine with the next update you "
              "build for it. Connect the machine to your network with a cable.")
# parity: her runtime is the rules library, which starts no mode, award or handicap from outside the game
ALICE_NO_VOTES = "Chat can't vote on Alice's Adventures in Wonderland. Its custom modes can't be started from outside the game."


def score_feed(key):
    """PAD-2101's score feed for *key*'s games: Spooky's (plugins/spooky/score_feed.py, the P-ROC runtime posts it)
    kept in this maker's own mode folders, sent with the modes as ``pad/modes/scorefeed.cfg``."""
    if key not in _FEEDS:
        from .spooky import score_feed as _KF
        from . import mode_feed as _MF
        mod = copy_of(_KF, "%s._proc_feed_%s" % (_KF.__package__, key))
        mod._mk = lambda: maker(key)
        f = _MF.ModeFolderFeed(mod._mk, mod._version)
        mod._F = f
        mod.cfg_path, mod._read, mod.load, mod.live_on, mod.wanted = f.cfg_path, f.read, f.load, f.live_on, f.wanted
        mod.cfg_text, mod._write, mod.save, mod.save_live = f.cfg_text, f.write, f.save, f.save_live
        mod.online_load, mod.online_save, mod.online_wanted, mod.online_counts = (
            f.online_load, f.online_save, f.online_wanted, f.online_counts)     # PAD-2293: not Spooky's folders
        mod.NO_TITLE = ("Pick the %s game's update first: the feed goes on the machine with that game's modes."
                        % MAKERS[key]["name"])
        if key == "dp":                                     # PAD-2755: Alice's has a runtime of its own, in C
            mod.note = lambda label: ALICE_NOTE if rules_title(key, label) else mod.NOTE
            f.seeds = lambda label: not rules_title(key, label)
            mod.no_votes = lambda label: ALICE_NO_VOTES if rules_title(key, label) else ""
        _FEEDS[key] = mod
    return _FEEDS[key]


def _adapt(M, key):
    info = MAKERS[key]
    M.MAKER = key
    M.MAKER_NAME = info["name"]
    M.LIBRARY = info["library"]
    M._PORTS = {}
    M._MK = None
    M.NOT_ON_FORM = tuple(_SM.NOT_ON_FORM)

    def tools_dir_():
        return tools_dir()

    def modes_root():
        env = os.environ.get(info["env"])
        if env:
            return env
        from ..core import config
        return os.path.join(os.path.dirname(config.SETTINGS_FILE), info["folder"])

    def mk():
        """mkprocmodes.py as a module (mkspkmodes' keys and checks behind it)."""
        path = os.path.join(tools_dir(), "mkprocmodes.py")
        if M._MK is None or getattr(M._MK, "__file__", None) != path:
            spec = importlib.util.spec_from_file_location("pad_mkprocmodes", path)
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            M._MK = mod
        return M._MK

    orig_titles = M.titles

    def titles():
        """This maker's titles only (the ports folder holds both makers')."""
        return [t for t in orig_titles() if (M.load_port(t["label"]) or {}).get("maker") == key]

    def labels_of(game):
        return [t["label"] for t in titles() if t["game"] == game]

    def version_of(path):
        """An update's version from its name: houdini-gamecode_21.10.25.pkg -> 21.10.25, tank-gamecode_26.07.27B.pkg
        -> 26.07.27B, TBL-v1.15.zip -> 1.15."""
        base = os.path.basename(path or "")
        m = re.search(r"_(\d{2}\.\d{2}\.\d{2}[A-Za-z]?)\.", base) or re.search(r"-v(\d+\.\d+)", base)
        return m.group(1) if m else ""

    def label_for_card(path):
        """The port whose stock update this is: by its name, else its game and version."""
        path = (path or "").strip()
        return label_for_name(path) if path and os.path.isfile(path) else ""

    def label_for_name(path):
        """PAD-2363: the same from the file's name alone."""
        base = os.path.basename(path or "")
        if not base:
            return ""
        ports = [(t["label"], M.load_port(t["label"]) or {}) for t in titles()]
        for lb, p in ports:
            if base in (p.get("version_match") or ()) or base == p.get("update_name"):
                return lb
        ver = version_of(path)
        for lb, p in ports:
            if ver and p.get("version") == ver and re.match(r"(?i)%s" % re.escape(_short(p)), base):
                return lb
        return ""

    def screen_keys_out(port):
        out = set(mk().keys_not_here(port))
        if (port or {}).get("screen") in mk().ms().NO_MEDIA_SCREENS:
            out |= {"picture", "picture_at", "video", "video_at", "video_loop", "video_end", "video_end_at"}
        return out

    def own_file(label, _key, value):
        """The Big Lebowski plays only its own clip format: a video picked for a mode is made into one beside it
        (plugins/dp/cdmd.py), and the mode names that (PAD-2492)."""
        port = M.load_port(label) or {}
        if port.get("screen") != "dp_display_controller":
            return M.played_video(port, M.title_dir(label), value)
        if value.lower().endswith(".cdmd"):
            return value
        from .dp import cdmd
        src = os.path.join(M.title_dir(label), value)
        if not os.path.isfile(src):
            raise ValueError("%s is not in this game's mode folder" % value)
        name = os.path.splitext(value)[0] + ".cdmd"
        why = cdmd.attract_clip(src, os.path.join(M.title_dir(label), name))
        if why:
            raise ValueError("%s could not be made into a clip for this game: %s" % (value, why))
        return name

    def install_note(label):
        p = M.load_port(label) or {}
        if p.get("maker") == "dp":
            return ("Put it on the machine with the Multi-boot tab, as a game of the card: the machine boots the game "
                    "with the modes from then on. To take them out, write the card without them.")
        return ("Install it the way a stock game-code update installs: on a USB stick, under its own name. The "
                "modes are in the game from its first start after the update. To take them out, install the stock "
                "update again.")

    def loads_how(label):
        p = M.load_port(label) or {}
        if p.get("load") == "padvm":
            return "the game's Python starter (padvm) loads it"
        return "a few lines at the top of the game's launcher load it"

    def default_out(stock, folder):
        """AP: the new .pkg, under the stock one's name.  DP: the modes folder the Multi-boot tab's Custom modes
        row carries (TBL-v1.15 modes), as the game cannot take them in an update of its own."""
        out = _SM.default_out(stock, folder)
        if key == "dp" and out:
            out = os.path.splitext(out)[0] + " modes"
        return out

    def label_for_extract(folder, meta=None):
        from . import mode_extras                   # PAD-2358: the project's sounds say which game it is
        return mode_extras.label_for_project(key, folder)

    for name, fn in (("tools_dir", tools_dir_), ("modes_root", modes_root), ("mk", mk), ("titles", titles),
                     ("labels_of", labels_of), ("version_of", version_of), ("label_for_card", label_for_card),
                     ("label_for_name", label_for_name),
                     ("screen_keys_out", screen_keys_out),
                     ("own_file", own_file), ("install_note", install_note),
                     ("loads_how", loads_how),
                     ("label_for_extract", label_for_extract), ("default_out", default_out)):
        setattr(M, name, fn)


def rules_title(key, label):
    """Whether *label* is a title of *key*'s page whose modes run on the rules engine (Alice's on Dutch Pinball's):
    its modes go in by the Write tab, from the project."""
    return key == "dp" and bool(label) and label in _alice().ports()


def _alice():
    """The builder of Alice's Adventures in Wonderland (tools/dp_emu/modes/mkaaiwmodes.py)."""
    from . import padrules_modes
    return padrules_modes.maker("aaiw").mk()


def _join(M):
    """Dutch Pinball's module *M* with Alice's Adventures in Wonderland beside The Big Lebowski: a call about one of
    its titles, or with its port, goes to that game's own module."""
    from . import padrules_modes
    A = padrules_modes.maker("aaiw")

    def dispatch(fn, other, first):
        def call(*a, **kw):
            what = a[0] if a else kw.get(first)
            hers = (what or {}).get("engine") == "padrules" if first == "port" else rules_title("dp", what)
            return (other if hers else fn)(*a, **kw)
        call.__name__, call.__doc__ = fn.__name__, fn.__doc__
        return call

    for name, fn in list(vars(M).items()):
        if not inspect.isfunction(fn) or not callable(getattr(A, name, None)):
            continue
        first = next(iter(inspect.signature(fn).parameters), "")
        if first in ("label", "port"):
            setattr(M, name, dispatch(fn, getattr(A, name), first))

    lebowski, by_name, by_card, by_project, stock = (M.titles, M.label_for_name, M.label_for_card, M.label_for_extract,
                                                     M.default_out)

    def titles():
        return lebowski() + A.titles()

    def label_for_name(path):
        if (path or "").lower().endswith(".img"):           # Alice's installer image: the only .img of this maker
            from .dp.formats import names_alice
            return _alice().LABEL if names_alice(path) else ""
        return by_name(path)

    def label_for_card(path):
        """A Lebowski update, Alice's installer image or an Alice project folder."""
        path = (path or "").strip()
        if path and os.path.isdir(path):
            return _alice().label_for_extract(path)
        if path.lower().endswith(".img") and os.path.isfile(path):
            from .dp.formats import detect_game
            return _alice().LABEL if detect_game(path) == "aaiw" else ""
        return by_card(path)

    def label_for_extract(folder, meta=None):
        return _alice().label_for_extract(folder) or by_project(folder, meta)

    def default_out(path, folder):
        return "" if rules_title("dp", label_for_card(path)) else stock(path, folder)

    either = M.has_access

    def has_access(label):
        """Whether the color blind colors or spoken scores work with no mode on the machine. On Alice's they are
        part of the modes' library."""
        return not rules_title("dp", label) and either(label)

    def only_captions(label):
        """Whether the captions go on with no mode here and the other options do not (PAD-2489)."""
        return rules_title("dp", label)

    def route(label):
        """How Write puts this title's modes on the machine (core/staged_modes.goes): Alice's update carries them,
        Lebowski's cannot and they go as a folder on the Multi-boot card."""
        return "update" if rules_title("dp", label) else "folder"

    M.rules_mk = _alice
    for fn in (titles, label_for_name, label_for_card, label_for_extract, default_out, has_access, only_captions, route):
        setattr(M, fn.__name__, fn)


def _short(port):
    """The start of the title's update names: houdini-gamecode_..., TBL-v..."""
    n = port.get("update_name") or ""
    return re.split(r"[-_]", n)[0] if n else port.get("game", "")
