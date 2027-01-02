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
Emulate tab.  The Spike 1, Chicago Gaming and Pedretti pages (PAD-2162) also have no video modes.
"""
import os
import re
import shutil

from ..core import staged_originals               # noqa: F401  (the generated source uses it)
from ..plugins import padrules_modes as _RM
from ..plugins import proc_modes as _PM
from . import modes_maker_views as MV          # noqa: F401  (the generated source uses it)
from .tabs.base import rpc                     # noqa: F401

#: maker key -> (namespace, class name, maker name, Emulate tab, update file kind, intro)
MAKERS = {
    "ap": ("apm", "ApModesMixin", "American Pinball", "emulate_ap", ("American Pinball game code", "*.pkg"),
           "Custom modes that run inside an American Pinball game: started by its switches, scored by its own "
           "scoring, announced with its own callouts and shown on a panel in its fonts. "
           "The game's own modes wait until yours ends, and can be changed too."),
    "dp": ("dpm", "DpModesMixin", "Dutch Pinball", "emulate_dp", ("Dutch Pinball updates and images", "*.zip;*.img"),
           "Custom modes that run inside a Dutch Pinball game: started by its switches, scored by its own "
           "scoring, announced with its own callouts and shown on its screen. "
           "The Big Lebowski's own modes wait until yours ends, and can be changed too."),
    "s1m": ("s1m", "S1ModesMixin", "Stern Spike 1", "emulate_spike1", ("Spike 1 card images", "*.iso"),
            "Custom modes that run inside a Stern Spike 1 game: started by its switches, scored by its own scoring "
            "and driving its own lamps and coils. The game's own modes go on as they were."),
    "cgm": ("cgm", "CgModesMixin", "Chicago Gaming", "emulate_cgc", ("Chicago Gaming card images", "*.img"),
            "Custom modes that run inside a Chicago Gaming remake's game program: started by its switches, adding "
            "points to the game's own score and lighting its lamps. The game's own modes go on as they were."),
    "pgm": ("pgm", "PgModesMixin", "Pedretti Gaming", "emulate_pedretti", ("Pedretti Gaming updates", "*.zip;*.code"),
            "Custom modes that run inside a Pedretti Gaming game: started by its switches, adding points to the "
            "game's own score and lighting its lamps. The game's own modes go on as they were."),
}
#: maker key -> the capability that turns its tab on (the P-ROC makers' is ``<key>_modes``)
CAPS = {"s1m": "spike1_modes", "cgm": "cgc_modes", "pgm": "pedretti_modes"}

#: maker key -> what the tab says before its game is picked: (heading, text, button)
NO_CARD = {
    "s1m": ("No card selected", "Pick the Stern Spike 1 card to make modes for. Its game is the one these modes "
            "are for.", "Select card"),
    "cgm": ("No project selected", "Open the Chicago Gaming project to make modes for. Its game is the one these "
            "modes are for.", "Open project"),
    "pgm": ("No project selected", "Open the Tales of the Arabian Nights or Funhouse 2.0 project to "
            "make modes for.", "Open project"),
}


class _NoVideo:
    """Stands in for plugins/spooky/video_modes on the makers whose rules run inside the game program: their
    screen is the game's dots, which a custom mode cannot take over (tools/padrules)."""

    @staticmethod
    def can_play(_label):
        return False, "a custom mode cannot start a video mode on this game"

    @staticmethod
    def place(_label):
        return ""


def _source():
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "modes_spooky.py"), encoding="utf-8") as f:
        return f.read()


def _rewrite(src, key):
    ns, cls, name, emu, (ftype, fpat), _intro = MAKERS[key]
    src = src.replace("from ..plugins.spooky import custom_modes as SM\n", "")
    if key in _RM.MAKERS:       # parity: rules inside the game program cannot take the dots over for a play
        src = re.sub(r"from \.\.plugins\.spooky import video_modes as SV", "SV = _NoVideo", src)
    src = src.replace("vm.use_spooky(label)", "vm.use_maker(%r, label)" % key)
    src = src.replace('"maker": "Spooky"', '"maker": MAKER_NAME, "intro": INTRO, "no_card": NO_CARD_WORDS')
    src = src.replace('("Spooky updates", "*.*")', repr((ftype, fpat)))
    src = src.replace("Spooky ports have no lamp or switch places", "These ports have no lamp or switch places")
    src = src.replace("Spooky modes: ", name + " modes: ")
    src = src.replace("select a Spooky game's update first", "select the %s game's update first" % name)
    src = src.replace('"spooky_modes", False', '"%s", False' % CAPS.get(key, key + "_modes"))
    if key == "cgm":                                # PAD-2162: the project folder is the card
        src = src.replace("select the %s game's update first" % name, "select the Chicago Gaming project first")
    if key == "pgm":
        src = src.replace("select the %s game's update first" % name, "select the Pedretti Gaming project first")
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
    # parity: the padrules makers' (Spike 1, CGC, Pedretti) modes are forms, so there are no blocks to watch (PAD-2427)
    src = src.replace("WATCHES = True", "WATCHES = %r" % (key in _PM.MAKERS))
    src = src.replace('"proc/blkwatch.sh"', '"blkwatch.sh"')        # AP's and DP's helper is at their rig's top
    src = src.replace("emulate_spooky", emu)
    src = src.replace("PAD_SPOOKY_TRY_DIR", "PAD_%s_TRY_DIR" % key.upper())
    src = src.replace("spooky_modes", "%s_modes" % key).replace("spooky-modes-build", "%s-modes-build" % key)
    src = src.replace("class SpookyModesMixin", "class " + cls)
    src = re.sub(r"\b(_?)spk_", lambda m: m.group(1) + ns + "_", src)
    src = src.replace('"spk"', '"%s"' % ns)
    src = re.sub(r"\bspk=", ns + "=", src)
    return src


def _chicago(cls, SM):
    """PAD-2162: Chicago Gaming's project is an extract folder and its card is written on the Write tab, so the tab
    reads the project and Build puts the modes into the project (Write compiles them).  PAD-2382: Try it hands the
    same sources to the Emulate tab, whose rig compiles them against the picked image's own libraries."""

    def card(self):
        return self.project() or ""

    def build_state(self, _orig=cls._cgm_build_state):
        b = _orig(self)
        b.update({"iso": self.project() or "", "out": "", "in_project": True,
                  "head": "Put the modes into the project",
                  "sub": "the card gets them when you write it on the Write tab", "button": "Put in the project",
                  "try_sub": "these modes in the emulator, without writing a card",
                  "try_note": "It starts the image picked on the Emulate tab. Start a game there and make a mode's "
                              "start shots: its points go on the score, and you hear its sounds and see its lamps."})
        return b

    def build(self):
        label = self._cgm_need()
        project = self.project()
        if not project:
            raise ValueError("Pick the project folder first")
        _modes, problems = SM.check(label)
        if problems:
            raise ValueError("Fix the %d problem(s) the check found first" % len(problems))
        mk = SM.mk()
        lines = []
        try:
            mk.refresh(project, SM.title_dir(label, seed=False), SM.load_port(label), log=lines.append,
                       card_rom=lambda p: staged_originals.pristine_path(project, p))
        except mk.Refused as e:
            raise ValueError(str(e)) from None
        msg = "Put the modes into the project. Write the card on the Write tab to get them onto it."
        self._cgm_build = {"lines": lines, "done": True, "ok": True, "msg": msg}
        self.log("Chicago Gaming modes: " + msg, "info")
        self._cgm_publish(build=self._cgm_build_state())

    def try_it(self):
        """The picked image in the Emulate tab with these modes in it -> True when the start was handed over."""
        from ..plugins.cgc import mods
        from . import emulate_cgc_core as cgc
        label = self._cgm_need()
        name = SM.display_name(label)
        emu = self.window.service("emulate_cgc")
        if emu is None or not hasattr(emu, "launch_file"):
            raise ValueError("the Emulate tab is not in this app")
        image = emu.file_path()
        if not image or not os.path.isfile(image):
            raise ValueError("Pick the image (.img) of %s on the Emulate tab first" % name)
        port = SM.load_port(label)
        on_file = cgc.title_of(image).replace(" (CGC)", "")
        if on_file and on_file.lower() != port["title"].lower():
            raise ValueError("The Emulate tab has %s picked. Pick the image of %s there first" % (on_file, name))
        _modes, problems = SM.check(label)
        if problems:
            raise ValueError("Fix the %d problem(s) the check found first" % len(problems))
        mk = SM.mk()
        base = self._cgm_try_base()
        shutil.rmtree(base, ignore_errors=True)
        try:
            mk.write_lib(SM.title_dir(label), port, base)
        except mk.Refused as e:
            raise ValueError(str(e)) from None
        mods.write_try(base, mk.LIB, ["pad_rules.c"], ["include"], port.get("rom", ""),
                       port.get("build", ""))
        self.window.select_tab("emulate_cgc")
        return bool(emu.launch_file(image, mods_dir=base))

    cls._cgm_card, cls._cgm_build_state, cls.cgm_build, cls.cgm_try = card, build_state, rpc(build), rpc(try_it)


def _pedretti(cls, SM):
    """PAD-2384: a Pedretti project is an extract folder too, and Write puts the modes into the update's game program
    by itself, so the tab's button checks them and goes to the Write tab.  Try it (PAD-2510) makes that game program
    from the project's own and runs it in the Emulate tab with the update picked there."""

    def card(self):
        return self.project() or ""

    def build_state(self, _orig=cls._pgm_build_state):
        b = _orig(self)
        b.update({"iso": self.project() or "", "out": "", "in_project": True,
                  "head": "Put the modes into the update", "sub": "the Write tab does it when it builds the update",
                  "button": "Go to Write", "tip": "Checks the modes and opens the Write tab",
                  "try_sub": "these modes in the emulator, without writing an update",
                  "try_note": "It starts the update picked on the Emulate tab. Start a game there and make a mode's "
                              "start shots: its points go on the score, and you hear its sounds and see its lamps."})
        if self._pgm_label == "FH2":  # parity: its sound board's own Linux is not in its updates
            b["no_try"] = True
        return b

    def build(self):
        label = self._pgm_need()
        project = self.project()
        if not project:
            raise ValueError("Pick the project folder first")
        _modes, problems = SM.check(label)
        if problems:
            raise ValueError("Fix the %d problem(s) the check found first" % len(problems))
        mk = SM.mk()
        try:
            port = SM.load_port(label)
            mk.check_program(os.path.join(project, *port["program"].split("/")), port)
        except (mk.Refused, OSError) as e:
            raise ValueError(str(e)) from None
        msg = "The modes are ready. Write the update to get them onto the machine."
        self._pgm_build = {"lines": [], "done": True, "ok": True, "msg": msg}
        self.log("Pedretti Gaming modes: " + msg, "info")
        self._pgm_publish(build=self._pgm_build_state())
        self.window.select_tab("write")

    def try_it(self):
        """The picked update in the Emulate tab with these modes in it -> True when the start was handed over."""
        from ..plugins.pedretti import video_modes as VM
        from . import emulate_pedretti_core as ped
        label = self._pgm_need()
        name = SM.display_name(label)
        if label == "FH2":      # parity: its sound board's own Linux is not in its updates
            raise ValueError("The emulator can't run Funhouse 2.0, so its modes can't be tried here. "
                             "Write puts them into the update")
        emu = self.window.service("emulate_pedretti")
        if emu is None or not hasattr(emu, "launch_file"):
            raise ValueError("the Emulate tab is not in this app")
        update = emu.file_path()
        if not update or not os.path.isfile(update):
            raise ValueError("Pick the update (.zip) of %s on the Emulate tab first" % name)
        if not ped.supported_file(update):
            raise ValueError("The Emulate tab has another file picked. Pick the update of %s there first" % name)
        project = self.project()
        if not project:
            raise ValueError("Pick the project folder first")
        _modes, problems = SM.check(label)
        if problems:
            raise ValueError("Fix the %d problem(s) the check found first" % len(problems))
        mk = SM.mk()
        base = self._pgm_try_base()
        shutil.rmtree(base, ignore_errors=True)
        try:
            # with the project's video mode beside them, as Write puts it
            mk.build(SM.title_dir(label), SM.load_port(label), os.path.join(project, *mk.PP.split("/")),
                     os.path.join(base, "pp"), VM.pack(project, mk)[1])
        except (mk.Refused, VM.VideoModeError, OSError) as e:
            raise ValueError(str(e)) from None
        self.window.select_tab("emulate_pedretti")
        return bool(emu.launch_file(update, mods_dir=base))

    cls._pgm_card, cls._pgm_build_state, cls.pgm_build, cls.pgm_try = card, build_state, rpc(build), rpc(try_it)


def _dutch(cls, SM):
    """PAD-2516: Alice's Adventures in Wonderland is a native program whose modes run on the rules engine, so for it
    the page works from the project, as Pedretti's does: Write puts the modes into the update it builds, and Try it
    loads them into the picked image's game.  The Big Lebowski keeps the P-ROC way."""
    orig_card, orig_state, orig_build, orig_try = cls._dpm_card, cls._dpm_build_state, cls.dpm_build, cls.dpm_try

    def ours(self):
        return _PM.rules_title("dp", self._dpm_label)

    def card(self):
        project = self.project() or ""
        return project if project and SM.label_for_card(project) else orig_card(self)

    def build_state(self):
        if not ours(self):
            return orig_state(self)
        project = self.project() or ""
        return {**(self._dpm_build or {}), "iso": project, "out": "", "in_project": True, "running": False, "busy": False,
                "install_note": SM.install_note(self._dpm_label),
                "head": "Put the modes into an update", "sub": "the Write tab does it when it builds the update",
                "button": "Go to Write", "tip": "Checks the modes and opens the Write tab",
                "try_sub": "these modes in the emulator, without writing an update",
                "try_note": "It starts the image picked on the Emulate tab. Start a game there and make a mode's "
                            "start shots: its points go on the score, and you hear its sounds and see its lamps."}

    def checked(self):
        """The label, once its modes pass the check."""
        label = self._dpm_need()
        _modes, problems = SM.check(label)
        if problems:
            raise ValueError("Fix the %d problem(s) the check found first" % len(problems))
        return label

    def build(self):
        if not ours(self):
            return orig_build(self)
        label = self._dpm_need()
        project = self.project()
        if not project or SM.label_for_card(project) != label:
            raise ValueError("Open the project of %s first" % SM.display_name(label))
        checked(self)
        from ..plugins.dp import alice
        try:
            alice.check_project(project)
        except alice.Refused as e:
            raise ValueError(str(e)) from None
        msg = "The modes are ready. Write the update to get them onto the machine."
        self._dpm_build = {"lines": [], "done": True, "ok": True, "msg": msg}
        self.log("Dutch Pinball modes: " + msg, "info")
        self._dpm_publish(build=self._dpm_build_state())
        self.window.select_tab("write")

    def try_it(self):
        """The picked image in the Emulate tab with these modes in it -> True when the start was handed over."""
        if not ours(self):
            return orig_try(self)
        name = SM.display_name(self._dpm_need())
        emu = self.window.service("emulate_dp")
        if emu is None or not hasattr(emu, "launch_modes"):
            raise ValueError("the Emulate tab is not in this app")
        image = emu.img_path()
        if not image or not os.path.isfile(image) or SM.label_for_card(image) != self._dpm_label:
            raise ValueError("Pick the disk image (.img) of %s on the Emulate tab first" % name)
        label = checked(self)
        mk = SM.rules_mk()
        base = self._dpm_try_base()
        shutil.rmtree(base, ignore_errors=True)
        try:
            mk.data(SM.title_dir(label), SM.load_port(label))       # the rig makes the same library (run_aaiw.sh)
        except mk.Refused as e:
            raise ValueError(str(e)) from None
        shutil.copytree(SM.title_dir(label), base)
        from ..plugins.mode_lights import room_into
        room_into("dp", label, base)                # PAD-2616
        self.window.select_tab("emulate_dp")
        return bool(emu.launch_modes(image, base))

    cls._dpm_card, cls._dpm_build_state, cls.dpm_build, cls.dpm_try = card, build_state, rpc(build), rpc(try_it)


def _make(key):
    ns, cls, name, _emu, _ft, intro = MAKERS[key]
    g = {"__name__": __name__ + "." + cls, "__package__": __package__, "__file__": __file__,
         "SM": (_RM if key in _RM.MAKERS else _PM).maker(key), "_NoVideo": _NoVideo, "MAKER_NAME": name, "INTRO": intro,
         "NO_CARD_WORDS": NO_CARD.get(key)}
    exec(compile(_rewrite(_source(), key), "<modes_proc %s>" % key, "exec"), g)     # noqa: S102
    out = g[cls]
    out.__module__ = __name__
    if key == "dp":
        _dutch(out, g["SM"])
    if key == "cgm":
        _chicago(out, g["SM"])
    if key == "pgm":
        _pedretti(out, g["SM"])
    return out


ApModesMixin = _make("ap")
DpModesMixin = _make("dp")
S1ModesMixin = _make("s1m")
CgModesMixin = _make("cgm")
PgModesMixin = _make("pgm")
