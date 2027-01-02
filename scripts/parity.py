"""Parity: what each platform can do, and every place the code keeps a
feature to some platforms only (PAD-2165).

New features land on Stern Spike 2 first, and "Spike 2 first" had quietly
become "Spike 2 only". Two things here keep that in view:

1. The parity matrix. Every feature (a tab of the app, a Capabilities
   feature, or a core feature with its own ``offered()`` check) against
   every platform, read from the code the app itself runs: the tab rules
   (WebWindow._gate, through scripts/support_docs.py) and each feature's
   check. It is written into docs/guide/parity.md; the README's table is
   PAD-2121's, from the same source.

       python scripts/parity.py            # list what is out of date
       python scripts/parity.py --write    # rewrite docs/guide/parity.md
       python scripts/parity.py --json     # the matrix and its gaps, for pad-triage's review
       python scripts/parity.py --gates    # every platform gate and its marker

2. Gate markers. Every place the code keeps a feature to one maker, era or
   CPU (``key == "stern"``, ``_era == "spike2"``, ``arch == "a64"``,
   ``is_spike3(prof)``, ``if spike3:``, a ``LEFT_OUT`` list...) carries a marker saying why, on its own line or in
   a comment within the three lines above it:

       if getattr(mfr, "key", "") != "stern":   # parity: PAD-2157
       # parity: Spike 3 cards are encrypted; this reads Spike 2's plain ext4
       if era == "spike2":

   A marker names the ticket that ports the feature (``PAD-n``), or gives
   the technical reason it stays where it is (a few words at least). An
   ``if`` that only picks each platform's own code for the same feature is
   a reason too ("each era reads its own format").

tests/test_pad2165_parity.py fails while the page is out of date, while a
gate has no marker, and while a feature is in neither ROWS nor the skip
lists here.
"""
import importlib
import importlib.util
import json
import os
import re
import subprocess
import sys
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import support_docs  # noqa: E402

PAGE = os.path.join(ROOT, "docs", "guide", "parity.md")
PACKAGE = os.path.join(ROOT, "pinball_decryptor")

# ---------------------------------------------------------------- platforms

#: short column names, in support_docs.PLATFORMS order
SHORT = {
    "American Pinball": "AP", "Barrels of Fun": "BoF", "Capcom": "Capcom",
    "Chicago Gaming Company": "CGC", "Data East (classic DMD)": "DE",
    "Dutch Pinball": "DP", "Jersey Jack Pinball": "JJP", "Pedretti Gaming": "Pedretti",
    "Pinball Brothers": "PB", "Sega (Whitestar DMD)": "Sega", "Spooky Pinball": "Spooky",
    "Stern Spike 3": "Spike 3", "Stern Spike 2": "Spike 2", "Stern Spike 1": "Spike 1",
    "Stern SAM": "SAM", "Stern Whitestar": "Whitestar", "Williams (WPC)": "WPC",
    "Williams Pinball 2000": "P2K",
}

#: ROM machines: the game is a CPU's ROM image with no operating system or
#: files of its own, so nothing can be installed onto it or run beside it.
ROM = {"Capcom", "DE", "Sega", "SAM", "Whitestar", "WPC", "P2K"}

ROM_WHY = "a ROM machine"

#: features a ROM machine can still have: they work on its ROM images here
ROM_ROWS = {"Extract", "Replace Audio", "Replace Images", "A clip as a dot-matrix animation", "Replace Text", "Write", "Copy an update to a USB stick",
            "Mod Pack", "Compare", "Emulate", "Emulate on a Mac", "Emulate a Showcase game", "Visual Pinball",
            "PinMAME capture", "Auto-transcribe", "Music ID", "Default Settings", "Game controller"}

# ---------------------------------------------------------------- rows

#: core features with their own per-platform check (beyond the tab rules)
def _core(mod, fn="offered"):
    def probe(mfr):
        m = importlib.import_module("pinball_decryptor.core." + mod)
        return bool(getattr(m, fn)(mfr))
    return probe


def _machine_health(mfr):
    """Machine health, the live page of a machine's switches and readings."""
    from pinball_decryptor.core import machine_health
    if mfr.key == "stern":                      # parity: a Spike 1 machine has no network, so nothing can follow it
        return mfr.current_era in ("spike2", "spike3")
    return machine_health.offered(mfr.key)


def _house_rules(mfr):
    """A machine's own settings switched from My machines and the phone page."""
    from pinball_decryptor.core import house_rules
    if mfr.key == "stern":                      # parity: a Spike 1 machine has no network, so nothing can reach it
        return mfr.current_era in ("spike2", "spike3")
    return house_rules.offered(mfr.key)


def _machine_check(mfr):
    """The health check of a machine over its recorded games."""
    from pinball_decryptor.core import machine_check
    if mfr.key == "stern":                      # parity: a Spike 1 machine has no network, so nothing can read its games
        return mfr.current_era in ("spike2", "spike3")
    return machine_check.offered(mfr.key)


def _score_feed(mfr):
    """A machine's scores sent to the app's Network tab: a score_feed module
    in its plugin (Stern's goes through the mode runtime)."""
    if mfr.key == "stern":
        return bool(mfr.capabilities.modes or mfr.capabilities.spike1_modes      # PAD-2575: Spike 1's, over USB serial
                    or mfr.capabilities.sam_feed                                 # PAD-2756: SAM's, over its serial plug
                    or mfr.capabilities.whitestar_feed)                          # PAD-2756: Whitestar's, over a spare pin
    from pinball_decryptor.plugins import proc_modes
    if mfr.key in proc_modes.MAKERS:            # American Pinball and Dutch Pinball share one
        return True
    try:
        return importlib.util.find_spec("pinball_decryptor.plugins.%s.score_feed" % mfr.key) is not None
    except ModuleNotFoundError:                 # a maker inside another plugin (capcom)
        return False


def _usb_stick(mfr):
    """Write makes the install stick itself (JJP), or copies the built update onto one (PAD-2365)."""
    return mfr.flash_target_kind == "usb_stick" or _core("usb_update")(mfr)


def _mode_boards(mfr):
    """Boards for shared custom modes (PAD-2293): every maker whose runtime plays modes and has the score feed."""
    if mfr.key == "stern":
        return bool(mfr.capabilities.modes)
    if not _score_feed(mfr):
        return False
    from pinball_decryptor.plugins import proc_modes
    m = (proc_modes.score_feed(mfr.key) if mfr.key in proc_modes.MAKERS
         else importlib.import_module("pinball_decryptor.plugins.%s.score_feed" % mfr.key))
    return hasattr(getattr(m, "_F", None), "boards_load")


def _music_modes(mfr):
    """Music modes and the other Audio-tab sound options (PAD-494, PAD-2134): a maker whose plugin
    offers them. Stern: every Spike 2 game, and the Spike 3 versions spike3_music.title_refusal lets through."""
    from pinball_decryptor.core.registry import Manufacturer
    if mfr.key == "stern":                      # parity: Stern's music modes ride Spike 2's and Spike 3's sound banks
        return mfr.current_era in ("spike2", "spike3")
    return type(mfr).sound_modes_offer is not Manufacturer.sound_modes_offer


def _song_shows(mfr):
    """A light show for each song the owner added (PAD-2637 Stern, PAD-2639 the makers): the Expression lights page
    and the music modes on one platform."""
    from pinball_decryptor.plugins import maker_lights
    return _music_modes(mfr) and _on(mfr, "spike2", "spike3", **dict.fromkeys(maker_lights.MAKERS, True))


def _theme_look(mfr):
    """A theme's look over the videos and its music mode: Stern's own (Spike 2 and 3), or the mode runtime's."""
    from pinball_decryptor.plugins import mode_themes
    return _on(mfr, "spike2", "spike3") or mode_themes.by_page(mfr)


def _see_in_game(mfr):
    """See it in the game (PAD-2289): a sound, clip or picture row whose right-click menu plays it in the
    running game. It runs in the Emulate tab, so the web app has the check."""
    from pinball_decryptor.webui import see_in_game
    return see_in_game.offered(mfr)


def _split_battle(mfr):
    """Split Flipper Battle (PAD-2078, PAD-2251): two players share one game, one on each flipper. It runs in
    Stern's mode runtime, on every title with a preset (split_battle.offered)."""
    if mfr.key != "stern":                      # parity: the battle is a mode of Stern's mode runtime
        return False
    return mfr.current_era in ("spike2", "spike3")  # parity: the mode runtime runs on Spike 2 and Spike 3 only


def _while_extracting(mfr):
    """Replace tabs that open while an Extract is still running (PAD-2280, core/extract_feed.py): every
    maker's pipeline takes the feed, so it is there wherever there is a Replace tab."""
    c = mfr.capabilities
    return bool(c.extract and (c.replace_audio or c.replace_video or c.replace_image or c.replace_text))


def _time_machine(mfr):
    """Going back to an earlier state of the project (PAD-2343, core/time_machine.py): every maker with a project."""
    return bool(mfr.capabilities.extract)


def _warm_start(mfr):
    from pinball_decryptor.core import box_warm
    from pinball_decryptor.plugins.cgc import warm_start as cgc
    from pinball_decryptor.plugins.stern import warm_start as stern
    return stern.offered(mfr) or cgc.offered(mfr) or box_warm.offered(mfr)


def _race_best(mfr):
    from pinball_decryptor.plugins.stern import race_best
    return race_best.offered(mfr)


def _duel(mfr):
    from pinball_decryptor.plugins.stern import duel
    return duel.offered(mfr)


def _timed_game(mfr):
    from pinball_decryptor.plugins.stern import timed_game
    return timed_game.offered(mfr)


def _boot_steps(mfr):
    from pinball_decryptor.core import boot_steps
    return boot_steps.offered(mfr)


def _on(mfr, *eras, **makers):
    """Stern on one of *eras*, or a maker named in *makers*."""
    if mfr.key == "stern":                      # parity: dispatch, a Stern row names its eras
        return mfr.current_era in eras
    return bool(makers.get(mfr.key))


def _cap(*flags):
    """Any of these capability flags."""
    return lambda mfr: any(bool(getattr(mfr.capabilities, f, False)) for f in flags)


def _plugin(path, fn="offered"):
    """A check in the app outside core/: ``webui.emulate_replay``, ``plugins.stern.captions``."""
    def probe(mfr):
        return bool(getattr(importlib.import_module("pinball_decryptor." + path), fn)(mfr))
    return probe


def _mode_tool(module):
    """A tool of the Modes page: Stern's own page has it, and *module* of core/ says which other makers' do (PAD-2485)."""
    shared = _core(module)
    return lambda mfr: bool(getattr(mfr.capabilities, "modes", False)) or shared(mfr)


def _own_modes(mfr):
    """The Modes page edits the game's own modes: Stern's page on a build with the mode runtime, or core/stock_files.py's
    editor on a maker whose page has its calls."""
    if mfr.key == "stern":                      # parity: dispatch, Stern's page has an editor of its own
        return mfr.current_era in ("spike2", "spike3")
    from pinball_decryptor.core import stock_files
    return stock_files.offered(mfr.key)


def _title_key(what):
    """Co-op, handicaps and the like: a key of the maker's title card (plugins/mode_forms.py)."""
    def probe(mfr):
        from pinball_decryptor.plugins import mode_forms
        return mode_forms.offered(mfr, what)
    return probe


def _coop_extra(what):
    """PAD-2496: a title key the rules engine on Spike 1, Chicago Gaming and Pedretti refuses for all its games."""
    def probe(mfr):
        from pinball_decryptor.plugins import mode_forms, padrules_modes
        if mfr.key == "stern" and mfr.current_era in ("spike2", "spike3"):  # parity: dispatch, plugins/stern/coop_play.py
            return mode_forms.offered(mfr, what)
        if any(getattr(mfr.capabilities, i["cap"], False) for i in padrules_modes.MAKERS.values()):
            return False
        return mode_forms.offered(mfr, what)
    return probe


def _holds_modes(mfr):
    """The game's own modes and multiballs wait while one of ours runs (PAD-2487)."""
    if mfr.key in ("stern", "jjp"):             # parity: dispatch, each has a runtime of its own that does it
        return mfr.key == "jjp" or mfr.current_era in ("spike2", "spike3")
    from pinball_decryptor.plugins import mode_forms
    return "game_modes" in mode_forms.mode_form(mfr)


def _mode_key(*keys):
    """Keys of a mode file (tools/jjp_emu/MODES.md) that some title of the maker takes (PAD-2492)."""
    def probe(mfr):
        from pinball_decryptor.plugins import proc_modes
        from pinball_decryptor.plugins.spooky import custom_modes as SM
        if mfr.key == "stern":                  # parity: dispatch, Stern's mode runtime has its own file format
            return mfr.current_era in ("spike2", "spike3")
        if mfr.key == "jjp":                    # parity: dispatch, the JJP checker lists its keys itself
            from pinball_decryptor.plugins.jjp import custom_modes as JM
            return set(keys) <= set(JM.mk().KEYS)
        if mfr.key in proc_modes.MAKERS:
            M = proc_modes.maker(mfr.key)
        elif mfr.key in ("spooky", "pb", "bof"):    # parity: dispatch, the makers with the shared checker
            M = importlib.import_module("pinball_decryptor.plugins.%s.custom_modes" % mfr.key)
        else:
            return False
        ports = [M.load_port(t["label"]) for t in M.titles()]
        return any(p and not set(keys) & set(SM.mk().keys_not_here(p)) for p in ports)
    return probe


def _mode_part(part, *keys):
    """A part of a mode (PAD-2505): Stern by the form's own gates, the rest by the mode file's *keys*. On Spike 3 the
    newest build of EVERY title must offer it, since each part is opened title by title, after an emulator run."""
    others = _mode_key(*keys)

    def probe(mfr):
        if mfr.key != "stern":                  # parity: dispatch, Stern's form has a gate for each part
            return bool(keys) and others(mfr) or (part == "lights" and _rules_lamps(mfr))
        if mfr.current_era == "spike1":         # parity: dispatch, the shared rules core lights lamps and waits there
            return part == "stack" or (part == "lights" and _rules_lamps(mfr))
        if mfr.current_era == "spike2":         # parity: dispatch, most Spike 2 builds offer all three
            return others(mfr)
        return mfr.current_era == "spike3" and all(_settled(p, part) for p in newest_spike3())  # parity: dispatch
    return probe


def _mode_shot_lights(mfr):
    """The lamps of whichever shots score, lit while a mode runs (PAD-2493). Not the shared rules core: its modes light the
    lamps they name."""
    # parity: the shared rules core (these three) lights the lamps a mode names, not the ones at its shots
    return not (mfr.key in ("cgc", "pedretti") or mfr.current_era == "spike1") and _mode_part("lights", "light_shots")(mfr)


def _settled(profile, part):
    """Whether a title offers a part of a mode, or its own machine or game has nothing to offer it with (PAD-2506):
    a voice with no numbers, a machine with no such coil, a game with no mini-wizards."""
    from pinball_decryptor.plugins.stern import mode_project as MP
    if profile.can(part) or profile.limit(part):
        return True
    if part in MP.HARDWARE_PARTS and part not in MP.MACHINE_HARDWARE.get(profile.game_dir, MP.HARDWARE_PARTS):
        return True
    return part == "wizard" and profile.game_dir in MP.NO_GAME_WIZARDS


def _rules_lamps(mfr):
    """Whether the modes of a platform on the shared rules core (core/padrules.py) light the game's lamps."""
    from pinball_decryptor.plugins import padrules_modes as RM
    key = {"stern": "s1m", "cgc": "cgm", "pedretti": "pgm"}.get(mfr.key)
    if key is None:
        return False
    M = RM.maker(key)
    ports = [M.load_port(t["label"]) for t in M.titles()]
    return any(p and p.get("lamps") and "lamps" not in M.screen_keys_out(p) for p in ports)


def newest_spike3():
    """The mode profile of each Spike 3 title's newest build."""
    from pinball_decryptor.plugins.stern import mode_project as MP
    newest = {}
    for p in MP.profiles().values():
        if p.arch == "a64":                     # parity: the Spike 3 builds are the ones asked for
            v = tuple(int(n) for n in p.version.split("."))
            if p.game_dir not in newest or v > newest[p.game_dir][0]:
                newest[p.game_dir] = (v, p)
    return [p for _v, p in newest.values()]


def _mode_video_mode(mfr):
    """A video mode that a custom mode starts (PAD-1675, PAD-2492): the makers whose runtime plays one."""
    if mfr.key == "stern":                      # parity: the video mode engine runs in Spike 2's and Spike 3's runtime
        return mfr.current_era in ("spike2", "spike3")
    if mfr.key not in ("jjp", "spooky", "pb", "bof", "ap", "dp"):  # parity: no other runtime can draw a whole screen
        return False
    return importlib.util.find_spec("pinball_decryptor.plugins.%s.video_modes" % mfr.key) is not None


def _video_mode_words(mfr):
    """A video mode from a sentence (PAD-2783): on the Video Modes tab itself, so wherever that tab is."""
    from pinball_decryptor.webui.window import WebWindow
    return any(getattr(mfr.capabilities, f, False) for f in WebWindow.VIDEO_MODE_FLAGS)


def _longer_sounds(mfr):
    c = mfr.capabilities
    return bool(c.replace_audio and (mfr.audio_grows() or not mfr.audio_forces_length_match()))


def _write_list(mfr):
    """The Write tab's rows for staged default settings, random clips and custom modes (PAD-2359): each maker lists
    the ones it has."""
    from pinball_decryptor.core import staged_modes
    if mfr.key == "stern":                      # parity: dispatch, the older eras have none of the three to list
        return mfr.current_era in ("spike2", "spike3") or bool(staged_modes.capability(mfr))
    return bool(staged_modes.capability(mfr) or mfr.capabilities.settings_editor)


def _random_clips(mfr):
    """Random clips (PAD-1009, PAD-2135): a maker whose plugin offers them (Stern's need a mode runtime)."""
    from pinball_decryptor.core.registry import Manufacturer
    if mfr.key == "stern":                      # parity: the clips are drawn by the Spike 2 and Spike 3 mode runtime
        return mfr.current_era in ("spike2", "spike3")
    if mfr.key == "ap":                         # parity: Houdini draws every animation from pictures: no clip to swap
        return False
    return type(mfr).video_variants_offer is not Manufacturer.video_variants_offer


def _my_machines(mfr):
    from pinball_decryptor.core import machines
    if mfr.key == "stern":                      # parity: the older Stern machines run ROM files, not a card
        return mfr.current_era in ("spike1", "spike2", "spike3")
    return mfr.key in machines.kinds()


def _multi_boot(mfr):
    """The Multi-boot tab, and so webui/multi_games.py (PAD-2483): each platform's builder reads its own file back."""
    from pinball_decryptor.webui.multiboot_backend import BACKENDS
    from pinball_decryptor.webui.tabs.multiboot import multiboot_platform
    return bool(mfr.capabilities.multiboot) and multiboot_platform(mfr) in BACKENDS


def _quick_multi_boot(mfr):
    """A multi-boot changed in place: the builder's own ``update`` (PAD-2329 Spike 2, PAD-2408 Spike 3, PAD-2454 JJP,
    PAD-2524 the others)."""
    from pinball_decryptor.webui.multiboot_backend import BACKENDS
    from pinball_decryptor.webui.tabs.multiboot import multiboot_platform
    return _multi_boot(mfr) and bool(BACKENDS[multiboot_platform(mfr)].update)


def _recover_images(mfr):
    """Recover images... on the Multi-boot tab: each game written back out as a file of its own (PAD-2148 Spike 3,
    PAD-2698 JJP, PAD-2699 the rest)."""
    from pinball_decryptor.webui.multiboot_backend import BACKENDS
    from pinball_decryptor.webui.tabs.multiboot import multiboot_platform
    return _multi_boot(mfr) and bool(BACKENDS[multiboot_platform(mfr)].extract)


def _boot_menu(mfr, probe):
    """*probe* of the platform's own Multi-boot backend (webui/multiboot_backend.py)."""
    from pinball_decryptor.webui.multiboot_backend import BACKENDS
    from pinball_decryptor.webui.tabs.multiboot import multiboot_platform
    return _multi_boot(mfr) and bool(probe(BACKENDS[multiboot_platform(mfr)]))


def _multi_boot_update(mfr):
    """Update on a multi-boot's row of My machines: Stern's cards (PAD-1585, PAD-2408), the others' files (PAD-2500)."""
    return _on(mfr, "spike2", "spike3") or _boot_menu(mfr, lambda be: be.machine_update)


def _newer_code(mfr):
    """Get <newer build> on My machines (PAD-2443, PAD-2446)."""
    from pinball_decryptor.core import maker_downloads
    return _my_machines(mfr) and maker_downloads.offered(mfr.key)


def _mac_emulator(mfr):
    """The Emulate tab works on a Mac: each tab's own platform check, asked as on a Mac."""
    if mfr.capabilities.emulate_sam:            # PinMAME runs on the Mac itself, no Docker
        from pinball_decryptor.webui import emulate_sam_core
        with mock.patch.object(sys, "platform", "darwin"):
            return emulate_sam_core.platform_ok()
    if mfr.key == "stern" and mfr.current_era == "spike1":      # parity: dispatch, Spike 1 has a tab of its own
        from pinball_decryptor.webui import emulate_spike1_core
        with mock.patch.object(sys, "platform", "darwin"):
            return emulate_spike1_core.platform_ok()
    if mfr.key == "stern":                      # parity: dispatch, Stern's tab sets up Docker on a Mac
        from pinball_decryptor.webui.tabs.emulate import EmulateTab
        return bool(mfr.capabilities.emulate) and hasattr(EmulateTab, "_setup_fix_darwin")
    try:
        core = importlib.import_module("pinball_decryptor.webui.emulate_%s_core" % mfr.key)
    except ModuleNotFoundError:
        return False
    if not hasattr(core, "platform_ok"):
        return False
    with mock.patch.object(sys, "platform", "darwin"):
        return bool(core.platform_ok())



def _high_scores(mfr):
    if mfr.key == "stern":                      # parity: dispatch, the reader takes Spike 2 and Spike 3's tables
        return _on(mfr, "spike2", "spike3")
    from pinball_decryptor.core import machine_scores
    return machine_scores.offered(mfr.key)


def _audits(mfr):
    from pinball_decryptor.core import machine_audits
    if mfr.key == "stern":                      # parity: dispatch, Stern's reader is Spike 2 and Spike 3's
        return _on(mfr, "spike2", "spike3")
    return machine_audits.offered(mfr.key)


def _attract_sounds(mfr):
    """PAD-2836: Stern's items carry a sound (PAD-1747); of the shared page's makers, JJP's do."""
    return _on(mfr, "spike2", "spike3") or mfr.key == "jjp"     # parity: PAD-2836 the other runtimes play silent items


CORE_ROWS = [
    ("Test a card before flashing it", lambda m: bool(m.capabilities.flash_image)),      # PAD-2605 every maker with Flash
    ("Build for a bigger SD card", lambda m: _on(m, "spike2", "spike3")),     # PAD-2509
    ("Overnight updates", _core("overnight")),      # PAD-2553
    ("Compare projects", _core("project_layout")),  # PAD-2416 Stern, PAD-2429 every maker
    ("Plays and coins report", _audits),       # PAD-2603 Spike 2, PAD-2628 Spike 3 and six makers
    ("Change or remove a high score", _high_scores),       # PAD-2715 Spike 2, PAD-2798 the others
    ("Remote access", _core("ssh_card")),
    ("Bluetooth", _core("bluetooth_card")),
    ("Wi-Fi options", _core("wifi_card")),
    ("Remote buttons", _core("remote_buttons")),
    ("Score feed", _score_feed),
    ("Attract items with sound", _attract_sounds),        # PAD-1747 Stern, PAD-2836 JJP
    ("Mode boards", _mode_boards),
    ("Challenge of the week", _mode_boards),         # PAD-2604, PAD-2629
    ("Shots light up on the playfield", _core("shot_places")),     # PAD-2564 Spike 2, PAD-2574 Spike 3, JJP, PB, Spooky, BoF
    ("Room lights", _core("room_lights")),      # PAD-2465 Stern Spike 2, PAD-2529 the others
    ("Speaker for a phone's music", _core("speaker")),      # PAD-2714 Stern Spike 2
    ("Room on the card checked before a build starts",             # PAD-176, PAD-2380, PAD-2515
     lambda mfr: _on(mfr, "spike2", "spike3", "spike1")),
    ("Machine health", _machine_health),      # PAD-2559 Stern, PAD-2573 every maker with remote access
    ("Machine check", _machine_check),        # PAD-2457, PAD-2560 Stern, PAD-2568 every maker whose games PAD records
    ("Machine screen", _core("machine_screen")),        # PAD-2503 every maker with remote access but CGC
    ("Phone page", _core("phone_page")),
    ("Phone alerts", _core("phone_page")),        # PAD-2552 every maker with the phone page
    ("Player names", _core("phone_page")),        # PAD-2467 every maker with the phone page
    ("Players list with handicaps", _core("players")),      # PAD-2655 Stern, PAD-2690 every maker with player names, PAD-2736 Spike 1 and Pedretti
    ("Champion photos", _core("champion_photos")),        # PAD-2466 every maker with the phone page but CGC
    ("League night", _core("phone_page")),        # PAD-2340 every maker with Score feed
    ("TV and stream pages", _core("live_pages")),        # PAD-2608 every maker with Score feed, its moments too (PAD-2686)
    ("Trophies", _core("trophies")),                     # PAD-2718 every maker with Score feed
    ("Topper screen", _core("live_pages")),              # PAD-2669 the same
    ("Twitch chat votes", _core("twitch_votes")),        # PAD-2555 the mode runtime draws the vote
    ("Music modes", _music_modes),
    ("Leave a sound out of the game", lambda m: bool(m.audio_unused(None))),     # PAD-2685
    ("A light show for attract mode and for a game", lambda m: _on(m, "spike2", "spike3")),      # PAD-2835
    ("A light show for each song you added", _song_shows),      # PAD-2637 Stern, PAD-2639 JJP, Spooky, BoF, PB
    ("Cut a mode's video and sounds from a film", _mode_tool("film_modes")),   # PAD-2485 every maker whose modes play files
    ("Place a mode's screen where you want it", _mode_tool("screen_layout")),   # PAD-2507 every maker whose modes draw one
    ("Save and load modes as a file", _mode_tool("mode_files")),       # PAD-2485 every maker with modes
    ("Copy a mode to another game", _mode_tool("mode_files")),         # PAD-2485
    ("Write a mode from a sentence", _core("mode_writer")),     # PAD-2607 Stern Spike 2 and 3, PAD-2630 the rest
    ("Make a video mode from a sentence", _video_mode_words),     # PAD-2783 every maker with the Video Modes tab
    ("Practice mode", _core("practice")),       # PAD-2004 Stern, PAD-2132 JJP, Spooky, PB, PAD-2357 BoF, AP, DP
    ("Game controller", _core("gamepad", "supports")),   # PAD-2464 Stern Spike 2, PAD-2528 the rest
    ("Inactivity pauses timers", _core("idle_pause")),   # PAD-1022 Stern Spike 2, PAD-2164 JJP, Spooky, PB
    ("Accessibility", _core("accessibility")),  # PAD-1589 Stern, PAD-1607 Spike 3, PAD-2138 JJP, Spooky, PB,
                                                # PAD-2357 BoF, AP, DP
    ("Lamp colors", _core("lamp_colours")),     # PAD-2609
    ("Sharpen with AI", _core("sharpen")),      # PAD-2290 every maker with Replace Video or Images
    ("Repaint a picture", _core("picture_maker")),      # PAD-2666, the same makers
    ("A clip as a dot-matrix animation", _core("dot_clip")),     # PAD-2781 Spike 1 and SAM
    ("Use part of a clip", _core("clip_cut")),  # PAD-2344 every maker with Replace Video
    ("Cutting room", _core("cutting_room")),    # PAD-2667 every maker with Replace Video
    ("Record a clip", _core("video_record")),    # PAD-2602 every maker with Replace Video
    ("Bring a picture to life", _core("still_clip")),   # PAD-2551 every maker with Replace Video
    ("Draft from a movie", _core("film_draft")),    # PAD-2468 every maker with Replace Video
    ("Callouts from a movie", _core("line_draft")),     # PAD-2654 every maker with Replace Audio, Replace Video and transcribe
    ("Music from a movie", _core("film_music")),     # PAD-2779 every maker with Replace Audio and Replace Video
    ("Cut out a subject", _core("cutout")),      # PAD-2462 every maker with Replace Images
    ("Pick while extracting", _while_extracting),
    ("Go back to an earlier state", _time_machine),     # PAD-2343 every maker
    ("Emulator starts without a boot after an edit", _warm_start),   # PAD-2281 Spike 2, PAD-2381 Spike 3, PAD-2502 Spike 1 + CGC, PAD-2591 the PC-program makers
    ("Emulate your changes without a Write",      # PAD-2770 the update-file makers; Stern has its own tick for it
     lambda m: _on(m, "spike2", "spike3") or _core("lay_over")(m)),
    ("Sharper picture in the emulator", lambda m: _on(m, "spike2", "spike3")),   # PAD-2526 Spike 2, PAD-2532 Spike 3
    ("Sound and video log", _plugin("webui.emulate_tabs")),         # PAD-1071 Spike 2, PAD-2754 every maker with an emulator
    ("Emulator boot shown as steps", _boot_steps),       # PAD-2348, PAD-2414 every maker with an emulator
    ("Emulate a Showcase game", _plugin("webui.emulate_tabs")),      # PAD-2484 every maker with an emulator
    ("Make a clip", _core("clip_maker")),               # PAD-2719, every maker with Replace Video
    ("Make a picture", _core("picture_maker")),         # PAD-2463, every maker with pictures to replace
    ("Make a sound", _core("sound_maker")),             # PAD-2710, every maker with Replace Audio
    ("Search by content", _core("picture_search")),      # PAD-2285, every maker with pictures or clips to replace
    ("Search sounds by content", _core("sound_search")),     # PAD-2653, every maker with Replace Audio
    ("Callouts by voice", _core("voice_groups")),        # PAD-2335 every maker with Auto-transcribe
    ("Translate", _core("translate")),                   # PAD-2336 Stern Spike 2, PAD-2402 every maker with Text or Audio
    ("See it in the game", _see_in_game),       # PAD-2289 every maker with an Emulate tab and a mode runtime
    ("Watch a Blocks mode run", _core("block_watch")),   # PAD-2338 Spike 2, PAD-2392 most others, PAD-2427 AP, DP
    ("My blocks", _core("my_blocks")),                   # PAD-2711 every maker whose modes are made of blocks
    ("Change a Blocks mode while the game runs", _core("block_watch")),      # PAD-2704 Spike 2, PAD-2746 the others
    ("Let a bot play a mode", _core("mode_bot")),        # PAD-2554: Spike 2 first
    ("The bot balances a mode", _core("mode_balance")),  # PAD-2665: every maker the bot plays on
    ("The bot plays several games at once", _core("mode_bot_fleet")),     # PAD-2664: a rig that runs copies side by side
    ("The bot's games on the playfield", _core("shot_ways")),     # PAD-2613 Spike 2, PAD-2679 the others
    ("Split Flipper Battle", _split_battle),    # PAD-2078 Godzilla, PAD-2251 every Spike 2 and Spike 3 title
    ("Let a bot play the Split Flipper Battle", _split_battle),   # PAD-2738 every title with the battle
    ("Insider Connected notice", _core("ic_notice")),   # PAD-2389 Stern Spike 2 and Spike 3
    ("Themes by date", _core("theme_dates")),            # PAD-2550 Stern Spike 2 and Spike 3, PAD-2577 the makers with a mode runtime
    ("Quiet hours", _core("quiet_hours")),       # PAD-2339 Stern Spike 2, PAD-2415 Spike 3, PAD-2488 the mode-file makers, PAD-2545 Spike 1, CGC, Pedretti
    ("Play times and a PIN", _core("play_times")),     # PAD-2470 Stern Spike 2 and Spike 3
    ("Race your best", _race_best),              # PAD-2461 Stern Spike 2 first
    ("Apron cards", _core("apron_cards")),       # PAD-2656 every maker: it needs only a project
    ("Translite", _core("translite")),           # PAD-2713 the same
    ("Duel", _duel),                             # PAD-2600 Stern Spike 2 first
    ("Timed game", _timed_game),                 # PAD-2778 Stern Spike 2 first
    ("Ask about saved progress", lambda m: _on(m, "spike2", "spike3")),     # PAD-2829
    ("Share reel", _core("share_reel")),         # PAD-2342 every maker with Replace Video
    # sounds
    ("Voice studio", _cap("replace_audio")),
    ("Split a song", _cap("replace_audio")),
    ("Use part of a song", _cap("replace_audio")),
    ("Mix desk", _cap("replace_audio")),
    ("Longer replacement sounds", _longer_sounds),
    ("Normalize to full scale", _core("audio_balance", "normalize_offered")),   # PAD-2486 every maker leveled
    ("Profile vs stock", _core("audio_profile")),        # PAD-2486 every maker with Replace Audio
    # pictures and videos
    ("Before and after wipe", _cap("replace_image", "replace_video")),
    ("Animated pictures", _cap("animated_pictures")),
    ("Video quality report", _cap("video_quality_report")),
    ("Video source search", _cap("video_source_search")),
    ("Random clips", _random_clips),
    ("Full frame clips", lambda m: _on(m, "spike2", "spike3")),        # PAD-2440 Spike 2, PAD-2508 Spike 3
    ("Best size for every clip", lambda m: m.video_frame_cost() is not None),
    ("Clips sized as the game shows them", lambda m: _on(m, "spike2", "spike3")),        # PAD-2508 Spike 3
    ("Theme video look and music", _theme_look),        # Stern Spike 2 and 3, PAD-2497 the mode-runtime makers
    ("Fan out", _cap("scenes", "godot_scenes", "ap_screens")),                  # PAD-2354, wherever Scenes shows
    ("Godot projects", lambda m: any(c[0] == "godot" for c in m.capabilities.extract_categories or ())),
    # building and moving a project
    ("Build queue", _cap("write")),
    ("Write list shows settings, clips and modes", _write_list),
    ("Copy an update to a USB stick", _usb_stick),   # PAD-2365
    ("Editions", lambda m: _on(m, "spike2", "spike3")),                         # PAD-1325 Spike 3
    ("Keep the unpacked game between builds", lambda m: _on(m, jjp=True, bof=True)),    # PAD-2328, PAD-2409 BoF
    ("Keep decoded sounds for the next extract", lambda m: _on(m, "spike2", "sam")),    # PAD-2326, PAD-2390 SAM
    ("Project on the card", _core("project_carrier")),
    ("Modes in a mod pack", _core("modpack", "packs_modes")),
    ("Transfer to a new version", _cap("mod_transfer")),
    ("Fast multi-boot build and update", _quick_multi_boot),
    ("Recover the games off a multi-boot", _recover_images),                    # PAD-2148, PAD-2698 JJP
    ("Own scores for a multi-boot game with custom modes", lambda m: _on(m, "spike2", "spike3")),        # PAD-226, PAD-2508 Spike 3
    ("My machines", _my_machines),
    ("Service log", _my_machines),                                              # PAD-2716 plays typed where they can't be read
    ("House rules (switch settings from your phone)", _house_rules),     # PAD-2777
    ("Power on and off (smart plug)", _core("machine_power")),                  # PAD-2601 every machine with a power cord
    ("Get the maker's newer code", _newer_code),                                # PAD-2443, PAD-2446
    ("Multi-boot games named on My machines", lambda m: _multi_boot(m) and _my_machines(m)),    # PAD-2483
    ("Multi-boot updated from My machines", _multi_boot_update),                # PAD-2500
    ("Own settings for a game on a multi-boot",                                 # PAD-2500
     lambda m: _boot_menu(m, lambda be: be.keeps_apart or (be.own_stores and be.own_settings))),
    ("Own high scores for a game on a multi-boot",                              # PAD-2500
     lambda m: _boot_menu(m, lambda be: be.keeps_apart or be.own_stores)),
    ("Boot menu on the network", lambda m: _boot_menu(m, lambda be: be.menu_network)),      # PAD-2500
    ("Boot menu with music and sounds", lambda m: _boot_menu(m, lambda be: be.sound)),      # PAD-2793, PAD-2794 CGC and Spike 1
    ("Boot menu shown on Select card", _multi_boot),                            # PAD-2483
    ("A multi-boot picked on Extract opens in Multi-boot", _multi_boot),        # PAD-2483
    # what a game gains
    ("Captions word by word", _core("captions")),  # PAD-2565 Stern Spike 2 and 3, PAD-2578 every runtime that has captions
    ("Captions", _core("captions")),             # PAD-2337 Stern Spike 2, PAD-2399 Spike 3, PAD-2489 the other makers and Spike 1
    ("Co-op play", _title_key("coop")),
    ("Co-op awards", _coop_extra("awards")),                                    # PAD-2496
    ("Co-op characters", _coop_extra("characters")),                            # PAD-2496
    ("Handicap", _title_key("handicap")),
    ("Editable handicap levels", _title_key("handicap")),                       # PAD-2496: every runtime reads them
    ("Handicap on the game's own ball save", _coop_extra("handicap")),          # PAD-2496
    ("Competition", _title_key("competition")),
    ("Saved progress", _cap("modes", "jjp_modes", "spooky_modes", "pb_modes", "bof_modes", "ap_modes", "dp_modes")),
    ("Write a mode in code", _mode_key("code")),         # PAD-2495: C on Stern, C++ on JJP, the game's own language elsewhere
    # PAD-2494: Stern's own page, and the .stock editor every other maker's Modes page shares
    ("Change the game's own modes", _own_modes),
    # Stern: pm_block_game_modes, in the same mode runtime on both; the rest: tools/spooky_emu/modes/game_holds.py
    ("Hold off the game's own modes", _holds_modes),                            # PAD-2487
    # PAD-2492: what a custom mode's file can say (tools/jjp_emu/MODES.md)
    ("Start after the game's modes", _mode_part("done", "start_all")),
    ("Mode sounds by music mode", _mode_key("sound_by_mode")),
    # PAD-2493: Stern's rules, on the makers whose modes are a mode file
    ("Pick a mode from a list in the game", _mode_part("screen", "starts_on", "select_title")),
    ("Light the shots that score", _mode_shot_lights),
    ("Mode that runs on after the ball, or ends on an event", _mode_part("events", "ends_on")),
    # Stern: a mode's own music fades the game's out; the rest also turn off its other sounds (game_sounds, PAD-2367)
    ("Quiet the game's music or sounds in a mode", _mode_part("own_sound", "game_sounds")),
    ("Picture or clip in a mode", _mode_key("picture", "video")),
    ("Clip at the end of a mode", _mode_key("video_end")),
    ("High score table for your own modes", _mode_key("score_table")),
    ("Video mode from a custom mode", _mode_video_mode),
    # PAD-2505: opened title by title on Spike 3
    ("A mode's own sounds", _mode_part("own_sound", "sound_start")),
    ("A mode's lights", _mode_part("lights", "lamps")),
    ("Keep a mode and the game's multiball apart", _mode_part("stack", "game_modes")),
    # PAD-2506: when a mode starts beside the game's own, and what of the machine it may use
    ("Start in place of a game mode", _mode_part("place", "in_place_of")),
    ("Start after a number of the game's modes", _mode_part("done", "start_all_count")),
    ("Run alongside a game mode", _mode_part("with")),
    ("Hand over the game's own mini-wizard", _mode_part("wizard")),
    ("Spoken countdown in a mode", _mode_part("countdown")),
    ("The game's light shows in a mode", _mode_part("shows")),
    ("Shaker in a mode", _mode_part("shaker")),
    ("Held coils in a mode", _mode_part("coils", "coil_hold")),
    ("Drop targets in a mode", lambda m: _on(m, "spike2", "spike3", jjp=True, pb=True, spooky=True, bof=True, ap=True)),     # PAD-2691, their state PAD-2748
    ("Ball save with its light, grace and limit in a mode", lambda m: _on(m, "spike2", "spike3", jjp=True, pb=True, spooky=True,
                                                                          bof=True, ap=True, dp=True)),      # PAD-2743
    ("Light by light patterns in a light show", lambda m: _on(m, "spike2", "spike3", jjp=True, spooky=True, bof=True,
                                                                    pb=True)),       # PAD-2683, PAD-2688
    # the emulator
    ("Emulate on a Mac", _mac_emulator),
    ("Emulator save states", lambda m: _on(m, "spike1", "spike2", "spike3", bof=True, spooky=True, ap=True, pb=True,
                                         dp=True, pedretti=True, cgc=True)),
    ("Rewind in the emulator", lambda m: _on(m, "spike1", "spike2", "spike3", bof=True, spooky=True, ap=True, pb=True,
                                         dp=True, pedretti=True, cgc=True)),    # PAD-2547, PAD-2735
    ("Replay a machine's game", _plugin("webui.emulate_replay")),
    ("Replay speed and jump", _plugin("webui.emulate_replay", "speeds_offered")),
    ("Video of a recorded game", _plugin("webui.emulate_replay")),              # PAD-2469: every replay card has it
]

#: rows that belong to one platform by nature: (row, platforms it is for, why)
NATIVE = [
    ("Key Server", {"JJP"}, "only JJP games have a USB key for it to share"),
    ("Apply Delta", {"DP", "PB"}, "only Dutch Pinball and Pinball Brothers ship update deltas"),
    ("PinMAME capture", ROM, "only ROM machines run under PinMAME"),
    ("A clip as a dot-matrix animation", {"Spike 1"} | ROM - {"P2K"}, "only games with a dot matrix display have these"),
    ("Test Card", {"Spike 2", "Spike 3"}, "only Stern Spike 2 and Spike 3 have a factory test card"),
    ("Insider Connected notice", {"Spike 2", "Spike 3"},
     "only Stern Spike 2 and Spike 3 games have Insider Connected"),
    ("Godot projects", {"BoF", "Spooky", "Spike 3"}, "the other makers' games are not made with Godot"),
    ("Full frame clips", {"Spike 2", "Spike 3"},
     "the crop it takes off is a setting of the video player in Stern's own scenes (PAD-2508)"),
    ("Split Flipper Battle", {"Spike 2", "Spike 3"}, "it is a mode of Stern's own mode runtime"),
    ("Bluetooth", {"Spike 2", "Spike 3"},
     "it is another developer's plugin, which only knows Stern's Spike 2 and Spike 3 games"),
    ("Plugins", {"Spike 2", "Spike 3"},
     "they are made by another developer for Stern's Spike 2 and Spike 3 games"),
    ("Editions", {"Spike 2", "Spike 3"},
     "it is an EDITION row in the service menu of Stern's own Spike 2 and Spike 3 games"),
    ("Best size for every clip", {"Spike 2"},
     "it works out how much video memory a clip takes, and only the video chip in Spike 2 machines has been measured"),
    ("Wi-Fi options", {"Spike 2"},
     "they fix Spike 2's own system and its USB Wi-Fi drivers; no other machine has been measured"),
]

#: open tickets that port a feature to more platforms: row -> [(ticket, [platforms])].
#: The matrix shows the ticket in the cells it covers. A row that asks the code
#: (_core, _cap, _plugin ...) turns "on" by itself when the ticket ships. A row
#: that lists its platforms by hand (_on) does not: the ticket that ships it adds
#: them to the row. Either way the ticket takes its entry off here and off PARTLY;
#: stale() finds the ones that did not, and a test fails on them.
PORTS = {}

#: a tab that is there but does nothing on these platforms yet: no tick, so PORTS (or a gap) shows instead
NOT_YET = [("Room lights", ["Spike 1", "SAM", "Whitestar"])]     # PAD-2529: Stern's adapter is Spike 2 and Spike 3's

#: ticked cells with more on the way: (row, platforms, ticket, what is still missing)
PARTLY = []


#: rows a few platforms can't take, for a reason found when the feature was ported:
#: (row, platforms, why). Shown as · with the reason under the table.
_CGC_SCREEN = "a Chicago Gaming card holds no video or layout files, the game draws its screen live"
_DOT_MATRIX = "Spike 1 games have a dot matrix display, with no videos, layouts or colors to change"
_PATCHED = "Stern and Chicago Gaming cards are changed where they are, so nothing is unpacked"
_PLAIN = "the other makers' sounds take no slow decoding, so there is nothing to keep"
_PACKED = ("a build packs the project's own files, or copies the original update straight through, so the game is never "
           "unpacked again (PAD-2525)")
_READ_ONCE = ("a build packs the project's own files, or reads the original update straight through in about a second, so a "
              "kept copy would save nothing (PAD-2525)")
_NO_CARD = "a build there is an update file or a drive image, not an SD card that could run out of room"
CANT = [
    ("A clip as a dot-matrix animation", {"Capcom", "DE", "Sega", "Whitestar"},
     "these games have no Replace Images, so there is no animation to pick"),
    ("Timed game", {"CGC", "Pedretti", "Spike 1"},
     "a mode there is made of rules beside the game's own program, which keeps the start of a game and the end of a ball"),
    ("Ask about saved progress", {"CGC", "Pedretti", "Spike 1"},
     "our modes can't tell which player is signed in there, so there is no saved progress to ask about"),
    ("Drop targets in a mode", {"DP"}, "its games' programs name no coil that moves a drop target"),
    ("Drop targets in a mode", {"CGC", "Pedretti", "Spike 1"}, "it is a block, and a mode there is made of rules, not blocks"),
    ("Ball save with its light, grace and limit in a mode", {"CGC", "Pedretti", "Spike 1"},
     "it is a block, and a mode there is made of rules, not blocks"),
    ("Leave a sound out of the game", {"Spike 3"},
     "its sounds have no size limit to make room under, so there is nothing to gain"),
    ("Game controller", ROM - {"SAM", "Whitestar", "Sega", "DE"}, "the app has no Emulate tab for these games, so there is nothing to play"),
    ("Emulate on a Mac", ROM - {"SAM", "Whitestar", "Sega", "DE", "P2K"}, "the app has no Emulate tab for these games, so there is nothing to run"),
    ("Emulate on a Mac", {"JJP"},
     "the games only run with their purple USB key, which Docker on a Mac can't reach, and their copy protection "
     "needs a debugger that Intel programs don't have on Apple silicon"),
    ("Emulator save states", {"JJP"},
     "the game watches itself with the system's debugger and stops when anything else looks in, and it holds a live "
     "licence from its USB key, so a running game can't be frozen (PAD-2523)"),
    ("Emulator starts without a boot after an edit", {"JJP"},
     "the game's copy protection holds the game in the system's debugger, and Linux allows only one at a time, so its "
     "boot can't be frozen and kept: tried on a running Guns N' Roses and refused (PAD-2626)"),
    ("Emulate your changes without a Write", {"CGC", "Spike 1"},
     "a Write there changes the card image in place, so there is no update to build and unpack again"),
    ("Rewind in the emulator", {"JJP"},
     "the game watches itself with the system's debugger and stops when anything else looks in, so its past can't be "
     "kept (PAD-2547)"),
    ("Plays and coins report", {"CGC"},
     "the game keeps its counts in a memory chip on its own board, not in a file (PAD-2628)"),
    ("Plays and coins report", {"Spike 1"},
     "the machine has no network, so its counts can't be read over remote access (PAD-2628)"),
    ("Change or remove a high score", {"CGC"},
     "the game keeps its scores in a memory chip on its own board, not in a file (PAD-2798)"),
    ("Change or remove a high score", {"Spike 1", "Pedretti"},
     "the machines have no remote access, so nothing can read or change their scores (PAD-2798)"),
    ("Plays and coins report", {"Pedretti"},
     "the machines have no remote access, so there is no settings backup to read the counts from (PAD-2628)"),
    ("Remote buttons", {"Pedretti"},
     "their updaters copy only the game's own files and the machines have no remote access, so nothing can carry a "
     "press to the game (PAD-2373)"),
    ("Co-op awards", {"CGC", "Pedretti", "Spike 1"},
     "their games keep the screen once a game is over, so nothing can show the awards (PAD-2496)"),
    ("Co-op characters", {"CGC", "Pedretti", "Spike 1"},
     "our code there has no list on the screen for a player to pick from (PAD-2496)"),
    ("Handicap on the game's own ball save", {"CGC", "Pedretti", "Spike 1"},
     "our code there can't read the game's own ball save, so it can't make it longer or shorter (PAD-2496)"),
    ("Hold off the game's own modes", {"CGC", "Pedretti", "Spike 1"},
     "our modes there can't see the game's own modes, so they can't keep one from starting (PAD-2487)"),
    ("Room on the card checked before a build starts", {"AP", "PB", "Pedretti", "Spooky"},
     "a build there is an update file that can be any size, so there is no card for it to outgrow (PAD-2515)"),
    ("Flash", {"AP", "BoF", "DP", "PB", "Pedretti"},
     "these games update from a USB stick, so there is no card to flash (PAD-2504)"),
    ("Test a card before flashing it", {"AP", "BoF", "DP", "PB", "Pedretti"},
     "these games update from a USB stick that keeps its other files, so nothing is erased and there is no card to test "
     "(PAD-2605)"),
    ("Direct card access", {"Spooky"},
     "Flash makes the whole small card again from the game's update in seconds, and the other Spooky games update "
     "from a USB stick (PAD-2504)"),
    ("Machine health", {"Pedretti"},
     "PAD has no remote access to these machines, so nothing can follow a game on one"),
    ("Machine health", {"Spike 1"},
     "the machine has no network, so the app can't follow it"),
    ("Machine check", {"CGC", "Pedretti"},
     "PAD's modes there write nothing down about a game, so there are no recorded games to check"),
    ("Machine check", {"Spike 1"},
     "the machine has no network, so the app can't read its recorded games"),
    ("Machine screen", {"CGC"},
     "the machine's Linux tells only the game itself which picture is on show, so nothing else can read it (PAD-2503)"),
    ("Multi-boot", {"Pedretti"},
     "the updaters there copy only the game's own files, so a menu can't be put in front of the game (PAD-2514)"),
    *((row, {"Pedretti"}, "there is no multi-boot for these games to read (PAD-2514)")
      for row in ("Recover the games off a multi-boot", "Multi-boot games named on My machines", "Multi-boot updated from My machines",
                  "Own settings for a game on a multi-boot", "Own high scores for a game on a multi-boot",
                  "Boot menu on the network", "Boot menu with music and sounds", "Boot menu shown on Select card",
                  "A multi-boot picked on Extract opens in Multi-boot")),
    *((row, {"DP"}, "The Big Lebowski hands its one database from version to version, so settings and scores follow "
                    "the player to every build (PAD-2500)")
      for row in ("Own settings for a game on a multi-boot", "Own high scores for a game on a multi-boot")),
    *((row, {"Spooky"}, "builds of one game share its settings and scores, so they follow the player from build to "
                        "build; Halloween and Ultraman on one machine are kept apart (PAD-2500)")
      for row in ("Own settings for a game on a multi-boot", "Own high scores for a game on a multi-boot")),
    ("Boot menu on the network", {"BoF"},
     "the machine's Wi-Fi is turned on by the game itself, so it is off until a game has started (PAD-2500)"),
    ("Get the maker's newer code", {"Pedretti"},
     "Pedretti's update page is written steps, with no file PAD could fetch (PAD-2446)"),
    ("Cut a mode's video and sounds from a film", {"CGC", "Pedretti", "Spike 1"},
     "their modes play the game's own sounds and show no pictures or videos, so there is nothing to put a cut in "
     "(PAD-2485)"),
    ("Own scores for a multi-boot game with custom modes", {"Pedretti"},
     "there is no multi-boot for these games to read (PAD-2514)"),
    ("Own scores for a multi-boot game with custom modes", {"AP", "CGC", "DP", "PB", "Spike 1", "Spooky"},
     "every version on their multi-boots keeps scores of its own already (PAD-2508)"),
    ("Clips sized as the game shows them", {"JJP", "PB", "Pedretti", "DP"},
     "these games draw their screens in code, so there is no layout file that says how big a clip is shown "
     "(PAD-2508)"),
    ("Place a mode's screen where you want it", {"CGC", "Pedretti", "Spike 1"},
     "their modes draw nothing of their own on the display, so there is nothing to place (PAD-2507)"),
    ("Overnight updates", {"Pedretti"},
     "Pedretti has no public download of a game's code, so there is no newer version PAD could fetch (PAD-2446)"),
    ("Captions word by word", {"CGC", "Pedretti"},
     "those games can't show captions: what PAD adds to them draws nothing of its own on the display (PAD-2489)"),
    ("Captions", {"CGC", "Pedretti"},
     "what PAD adds to those games draws nothing of its own on the display, so there is nowhere to put the words "
     "(PAD-2489)"),
    ("Write a mode in code", {"CGC", "Pedretti", "Spike 1"},
     "PAD's mode runtime there follows a form and has nothing for code to call (PAD-2495)"),
    ("Watch a Blocks mode run", {"CGC", "Pedretti", "Spike 1"},
     "their modes are made from a form, not from blocks, so there are no blocks to light up (PAD-2427)"),
    ("My blocks", {"CGC", "Pedretti", "Spike 1"},
     "their modes are made from a form, not from blocks (PAD-2711)"),
    ("Change a Blocks mode while the game runs", {"CGC", "Pedretti", "Spike 1"},
     "their modes are made from a form, not from blocks (PAD-2704)"),
    ("Let a bot play a mode", {"CGC", "Pedretti", "Spike 1"},
     "their modes are made from a form, not from blocks, and the bot reads the blocks to know what to shoot (PAD-2554)"),
    ("The bot balances a mode", {"CGC", "Pedretti", "Spike 1"},
     "the bot can't play their modes, which are made from a form, not from blocks (PAD-2554)"),
    ("The bot plays several games at once", {"CGC", "Pedretti", "Spike 1"},
     "the bot can't play their modes, which are made from a form, not from blocks (PAD-2554)"),
    ("The bot's games on the playfield", {"CGC", "Pedretti", "Spike 1"},
     "the bot can't play their modes, which are made from a form, not from blocks (PAD-2554)"),
    ("The bot plays several games at once", {"JJP"},
     "the game runs only with its USB key, and the emulator never runs two copies of one title (PAD-2664)"),
    ("Accessibility", {"CGC"},
     "the inserts on these remakes light in one color each, so there is no color to swap, and modes there can't play "
     "a spoken score"),
    ("Lamp colors", {"CGC"},
     "the inserts on these remakes light in one color each, so there is no color to change (PAD-2609)"),
    ("Attract", {"CGC", "Pedretti", "Spike 1"},
     "a mode of ours only runs while a ball is in play there, so it can't add a screen between games"),
    ("Practice mode", {"CGC", "Pedretti"},
     "a practice game stops after its one mode, and our modes can't end a ball or a game there"),
    ("Competition", {"CGC", "Pedretti", "Spike 1"},
     "our modes can't switch the game's own random awards to a fixed order there"),
    ("Saved progress", {"CGC", "Pedretti", "Spike 1"},
     "our modes can't tell which player is signed in there, so there is nobody to save progress for"),
    ("Partition Explorer", {"AP"},
     "an American Pinball update is a set of loose files, with no disk image to look inside"),
    ("Partition Explorer", {"Pedretti"},
     "a Funhouse 2.0 update is a plain zip, with no disk image to look inside"),
    ("Save card as image", {"JJP", "DP"},
     "the game is on a hard drive of hundreds of gigabytes inside the machine, not on a card you can pull and copy"),
    ("Save card as image", {"BoF", "PB"},
     "the game is on a drive built into the machine's computer, not on a card you can pull and copy"),
    ("Expression Lights", {"AP", "DP"},
     "American Pinball's games and The Big Lebowski have no strips of cabinet or backbox lights for a show to paint"),
    ("Light by light patterns in a light show", {"AP", "DP"},
     "American Pinball's games and The Big Lebowski have no strips of cabinet or backbox lights for a show to paint"),
    ("A light show for attract mode and for a game", {"AP", "DP"},
     "American Pinball's games and The Big Lebowski have no strips of cabinet or backbox lights for a show to light."),
    ("A light show for each song you added", {"AP", "DP"},
     "American Pinball's games and The Big Lebowski have no strips of cabinet or backbox lights for a show to paint"),
    ("Random clips", {"AP"},
     "Houdini, Oktoberfest and Valhalla draw their animations from pictures, and the newer games play clips in a "
     "separate video player that opens each file by itself (PAD-2375)"),
    ("Save card as image", {"AP", "Pedretti"},
     "the app reads these makers' update files, not a drive from the machine, so it couldn't open the copy"),
    ("Scenes", {"JJP", "PB", "Pedretti", "DP"},
     "Jersey Jack, Pinball Brothers and Pedretti draw their screens in compiled code, "
     "and Dutch Pinball's screens are Python code and encoded clips, so there is no "
     "layout file to edit (PAD-2160)"),
    ("Copy an update to a USB stick", {"Capcom", "DE", "Sega", "Whitestar", "WPC"},
     "these take new code as ROM chips, not from a USB stick"),
    ("Copy an update to a USB stick", {"Spike 1", "Spike 2", "Spike 3", "CGC"},
     "Write makes a whole card or drive for a Stern Spike or Chicago Gaming machine, not an update file"),
    ("Default Settings", {"Capcom", "DE", "Sega", "Whitestar", "WPC"},
     "the app builds new sound chips for these, not the game chip the settings are on"),
    ("Scenes", {"CGC"}, _CGC_SCREEN),
    ("Scenes", {"Spike 1"}, _DOT_MATRIX),
    ("Replace Text", {"JJP"}, "a Jersey Jack game's words are inside its sealed program, which can't be read or changed"),
    ("Color Profile", {"Spike 1"}, _DOT_MATRIX),
    ("Inactivity pauses timers", {"Spike 3"}, "Spike 3 games have a setting of their own for this"),
    ("Music ID", {"JJP", "PB", "BoF"},
     "these games already name each song in its file name"),
    ("Music ID", {"Pedretti"},
     "the online song database knew none of Funhouse 2.0's music, and Tales of the Arabian Nights "
     "has no sound long enough to look up"),
    ("Longer replacement sounds", {"SAM"}, "a SAM game file has a fixed size"),
    ("Keep the unpacked game between builds", {"Spike 1", "Spike 2", "Spike 3", "CGC"}, _PATCHED),
    ("Keep the unpacked game between builds", {"AP", "DP", "PB", "Spooky"}, _PACKED),
    ("Keep the unpacked game between builds", {"Pedretti"}, _READ_ONCE),
    ("Keep decoded sounds for the next extract",
     {"AP", "BoF", "CGC", "DP", "JJP", "Pedretti", "PB", "Spooky", "Spike 1"}, _PLAIN),
    ("Keep decoded sounds for the next extract", {"Spike 3"},
     "a Spike 3 game's sounds are plain samples, so there is no slow decoding to save"),
    ("Fast multi-boot build and update", {"Pedretti"}, "there is no multi-boot for these games to read (PAD-2514)"),
    ("Random clips", {"Pedretti"},
     "a mode on Funhouse 2.0 has no way to start one of the game's clips, and Tales of the Arabian Nights has no "
     "clips"),
    ("Themes by date", {"Pedretti"},
     "a theme needs a second set of the game's files. An update to Tales of the Arabian Nights has no place for one, "
     "and on Funhouse 2.0 our code can't choose which files the game opens"),
    ("Fan out", {"JJP", "PB", "Pedretti", "DP"}, "there is no layout file to take apart, so these have no Scenes tab"),
    ("Build for a bigger SD card", {"AP", "BoF", "DP", "JJP", "PB", "Pedretti"}, _NO_CARD),
] + [
    (row, {p}, why) for row in ("Replace Video", "Themes", "Theme video look and music", "Themes by date", "Share reel", "Video quality report",
                                "Video source search", "Random clips", "Use part of a clip", "Cutting room", "Record a clip", "Bring a picture to life", "Make a clip", "Draft from a movie", "Callouts from a movie", "Music from a movie",
                                "Full frame clips", "Best size for every clip",
                                "Clips sized as the game shows them", "Fan out")
    for p, why in (("CGC", _CGC_SCREEN), ("Spike 1", _DOT_MATRIX))
] + [
    (row, {"CGC", "Pedretti", "Spike 1"}, why) for row, why in (
        ("Start after the game's modes", "a mode of ours can't read which of the game's own modes were played there"),
        ("Pick a mode from a list in the game", "a mode of ours starts from its own switches there and can't draw a list"),
        ("Light the shots that score", "a mode of ours lights the lamps you name there, not the ones at its scoring shots"),
        ("Mode that runs on after the ball, or ends on an event", "a mode of ours ends with its ball or its clock there"),
        ("Quiet the game's music or sounds in a mode", "a mode of ours can't tell the game's sounds apart from its own there"),
        ("Mode sounds by music mode", "a mode of ours can only play the game's own sounds there, and there are no music modes"),
        ("A mode's own sounds", "a mode of ours can only play the game's own sounds there"),
        ("Picture or clip in a mode", "a mode's words are drawn as dots over the game's own display, with no pictures or clips"),
        ("Clip at the end of a mode", "a mode's words are drawn as dots over the game's own display, with no pictures or clips"))
] + [
    ("Keep a mode and the game's multiball apart", {"CGC", "Pedretti"},
     "a mode of ours can't tell there that the game's multiball is running"),
    ("Video mode from a custom mode", {"Pedretti", "Spike 1"},
     "a mode of ours can't draw a whole screen or read the flipper buttons there"),
    ("Video mode from a custom mode", {"CGC"},
     "one video mode fits on a Chicago Gaming card, and the game's own lit shot or ball hold starts it, not a custom mode"),
    ("Animated pictures", {"JJP", "PB", "Pedretti", "DP", "CGC", "Spike 1"},
     "they play in a layout file of the game, and these games have none"),
    ("See it in the game", {"Spike 1"},
     "a Spike 1 game's modes can't play a file of your own, and its emulator runs the card as it "
     "is, without the project's edits"),
    ("See it in the game", {"CGC"},
     "a Chicago Gaming game's modes can only play the game's own sounds, so they can't play a file "
     "of your own"),
    ("See it in the game", {"Pedretti"},
     "a Pedretti game's modes can only play the game's own sounds, so they can't play a file of "
     "your own"),
]


def _native(row):
    for name, plats, why in NATIVE:
        if name == row:
            return plats, why
    return None, None


# ---------------------------------------------------------------- the matrix

def matrix():
    """{"platforms": [short], "rows": [{"row", "cells": {short: "on"|"PAD-n"|"n/a"|""}}],
    "reasons": {(row, short): why}} in a json-friendly shape."""
    facts = support_docs.platform_facts()
    mfrs = support_docs._manufacturers()
    plats = [SHORT[f["name"]] for f in facts]
    have = {}                                   # short -> set of row names it has
    for (key, era, name, _h, _n), f in zip(support_docs.PLATFORMS, facts):
        rows = set(f["tabs"]) | {_feature_row(x) for x in f["features"]}
        mfr = mfrs[key]
        if hasattr(mfr, "set_era"):
            mfr.set_era(era)
        try:
            rows |= {r for r, probe in CORE_ROWS if probe(mfr)}
        finally:
            if hasattr(mfr, "set_era"):
                mfr.set_era("")
        have[SHORT[name]] = rows - {r for r, ps in NOT_YET if SHORT[name] in ps}
    order = []
    for guide_name, _group in support_docs.TAB_LABELS.values():
        if guide_name and guide_name not in order:
            order.append(guide_name)
    for _flag, label in support_docs.FEATURES:
        r = _feature_row(label or "Direct SD")
        if r not in order:
            order.append(r)
    order += [r for r, _ in CORE_ROWS]
    out, reasons = [], {}
    for row in order:
        if not any(row in have[p] for p in plats):
            continue                            # a tab no platform shows today
        native, why = _native(row)
        cells = {}
        for p in plats:
            if row in have[p]:
                cells[p] = "on"
                continue
            port = next((t for t, ps in PORTS.get(row, []) if p in ps), "")
            cant = next((w for r, ps, w in CANT if r == row and p in ps), "")
            if port:
                cells[p] = port
            elif cant:
                cells[p] = "n/a"
                reasons[(row, p)] = cant
            elif native is not None and p not in native:
                cells[p] = "n/a"
                reasons[(row, p)] = why
            elif p in ROM and row not in ROM_ROWS:
                cells[p] = "n/a"
                reasons[(row, p)] = ROM_WHY
            else:
                cells[p] = ""
        out.append({"row": row, "cells": cells})
    return {"platforms": plats, "rows": out, "reasons": reasons}


def _feature_row(label):
    """One row for Direct SD / Direct SSD / read only: the same feature."""
    return "Direct card access" if label.startswith("Direct S") else label


def gaps(m=None):
    """[(row, platform, ticket)] for every cell that could be on and is not.
    ticket is the PAD-n porting it, or ""."""
    m = m or matrix()
    out = []
    for r in m["rows"]:
        for p in m["platforms"]:
            c = r["cells"][p]
            if c == "" or c.startswith("PAD-"):
                out.append((r["row"], p, c))
    return out


def _git(*args):
    try:
        out = subprocess.run(["git", "-C", ROOT] + list(args), capture_output=True, text=True, encoding="utf-8",
                             errors="replace", timeout=60, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError):
        return ""
    return out.stdout if out.returncode == 0 else ""


def shipped():
    """The tickets this copy of the code holds, from git: each is merged as "PAD-n: merge ticket branch", and the one
    whose own branch this is counts too (it is about to ship).  None without the history to tell (no git, or a
    shallow clone, as on CI)."""
    if _git("rev-parse", "--is-shallow-repository").strip() != "false":
        return None
    log = _git("log", "--format=%s", "--grep=^PAD-[0-9]*: merge ticket branch")
    out = set(re.findall(r"^(PAD-\d+): merge ticket branch", log, re.M))
    return out | set(re.findall(r"^ticket/(PAD-\d+)$", _git("rev-parse", "--abbrev-ref", "HEAD").strip()))


def stale(done=None):
    """[(row, ticket)] of PORTS and PARTLY whose ticket has shipped: the row's own check, or its platforms, was not
    updated, or the entry was left behind."""
    done = shipped() if done is None else done
    named = [(row, t) for row, entries in PORTS.items() for t, _ps in entries]
    named += [(row, t) for row, _ps, t, _w in PARTLY]
    return [(row, t) for row, t in named if t in (done or ())]


# ---------------------------------------------------------------- the page

_BEGIN = "<!-- parity matrix: made by scripts/parity.py, do not edit by hand -->\n"
_END = "<!-- end of parity matrix -->\n"
_MARK = {"on": "✓", "n/a": "·", "": ""}


def page_table(m):
    plats = m["platforms"]
    lines = ["| Feature | " + " | ".join(plats) + " |",
             "|---|" + "|".join([":-:"] * len(plats)) + "|"]
    for r in m["rows"]:
        cells = [_MARK.get(r["cells"][p], r["cells"][p]) for p in plats]
        lines.append("| %s | %s |" % (r["row"], " | ".join(cells)))
    g = gaps(m)
    counts = []
    for p in plats:
        on = sum(1 for r in m["rows"] if r["cells"][p] == "on")
        could = on + sum(1 for row, q, _t in g if q == p)
        counts.append("%d%%" % round(100 * on / could) if could else "-")
    lines.append("| **Share of what applies** | " + " | ".join(counts) + " |")
    rom = sorted({r for (r, p), why in m["reasons"].items() if p in ROM and why == ROM_WHY})
    notes = ["", "Why a cell is · (can't apply there):", "",
             "- **ROM machines** (%s) run a game from a CPU's ROM with no operating system "
             "or files, so these can't go on them: %s." % (", ".join(p for p in m["platforms"] if p in ROM),
                                                           ", ".join(rom))]
    for row, _ps, why in NATIVE:
        if any(m["reasons"].get((row, p)) == why for p in plats):
            notes.append("- **%s**: %s." % (row, why))
    shared = {}                                 # one line per reason and platforms, however many rows it covers
    for row, ps, why in CANT:
        ps = tuple(p for p in plats if p in ps and m["reasons"].get((row, p)) == why)
        if ps:
            shared.setdefault((why, ps), []).append(row)
    notes += ["- **%s** (%s): %s." % (", ".join(rows), ", ".join(ps), why) for (why, ps), rows in shared.items()]
    if PARTLY:
        notes += ["", "Ticked, with more on the way:", ""]
    notes += ["- **%s** (%s): still missing %s (%s)." % (row, ", ".join(p for p in plats if p in ps), what, ticket)
              if not what.startswith("it is") else
              "- **%s** (%s): %s (%s)." % (row, ", ".join(p for p in plats if p in ps), what, ticket)
              for row, ps, ticket, what in PARTLY]
    return _BEGIN + "\n".join(lines + notes) + "\n" + _END


def fix_page(text, m):
    a = text.index(_BEGIN)
    b = text.index(_END) + len(_END)
    return text[:a] + page_table(m) + text[b:]


def drift():
    """The page's fixed text, or None when it is up to date."""
    with open(PAGE, encoding="utf-8") as fh:
        text = fh.read()
    new = fix_page(text, matrix())
    return None if new == text else new


# ---------------------------------------------------------------- gate markers

#: what a platform gate looks like: a maker, era or CPU compared or listed
GATE = re.compile(
    r"""[!=]=\s*['"](stern|spike[123]|sam|whitestar|a64|armv7)['"]"""
    r"""|['"](stern|spike[123]|a64)['"]\s*[!=]="""
    r"""|\bin\s*[(\[{][^)\]}]*['"](stern|spike[123]|a64)['"]"""
    r"""|\b[A-Z_]*LEFT_OUT\s*="""
    r"""|^NO_MODES\s*=\s*\{"""                  # a maker's titles that can't take custom modes (PAD-2539)
    # a helper that asks the era (is_spike3(prof), project_is_spike3(p)) ...
    r"""|(?<!def )\b\w*is_spike[123]\w*\("""
    # ... or a flag holding the answer, tested in a condition (if spike3:, and not a64)
    r"""|\b(if|elif|and|or|not)\s+(not\s+)?(spike[123]|s3|is_s3|a64|is_s2)\b(?!\s*[=(\[.])""")
MARKER = re.compile(r"#\s*parity:\s*(.*)$")
TICKET = re.compile(r"\bPAD-\d+\b")
ABOVE = 3


def marker_ok(text):
    """A marker names a ticket or says why in three words or more."""
    text = text.strip()
    return bool(TICKET.search(text)) or len(re.findall(r"[A-Za-z0-9']+", text)) >= 3


def _code_part(line):
    """The line without a trailing comment or a string's contents, roughly:
    enough that a gate in a comment or a docstring is not counted."""
    s = line.lstrip()
    if s.startswith("#"):
        return ""
    return line.split("  #", 1)[0]


def gates(root=PACKAGE):
    """[(relpath, lineno, line, marker or None)] for every gate in the package."""
    out = []
    for d, _dirs, files in os.walk(root):
        if "__pycache__" in d:
            continue
        for fn in sorted(files):
            if not fn.endswith(".py"):
                continue
            path = os.path.join(d, fn)
            with open(path, encoding="utf-8") as fh:
                lines = fh.read().split("\n")
            in_doc = False
            for i, line in enumerate(lines):
                # skip docstrings: a triple quote toggles them (good enough here)
                if line.count('"""') % 2 == 1:
                    in_doc = not in_doc
                    continue
                if in_doc:
                    continue
                if not GATE.search(_code_part(line)):
                    continue
                mark = None
                for j in range(i, max(-1, i - ABOVE - 1), -1):
                    m = MARKER.search(lines[j])
                    if m and (j == i or lines[j].lstrip().startswith("#")):
                        mark = m.group(1).strip()
                        break
                out.append((os.path.relpath(path, ROOT).replace(os.sep, "/"), i + 1,
                            line.strip(), mark))
    return out


def unmarked(found=None):
    return [g for g in (found if found is not None else gates())
            if g[3] is None or not marker_ok(g[3])]


# ---------------------------------------------------------------- main

def as_json():
    m = matrix()
    found = gates()
    tickets = {}
    for _f, _n, _l, mark in found:
        for t in TICKET.findall(mark or ""):
            tickets[t] = tickets.get(t, 0) + 1
    return {
        "platforms": m["platforms"],
        "rows": m["rows"],
        "gaps": [{"row": r, "platform": p, "ticket": t} for r, p, t in gaps(m)],
        "partly": [{"row": r, "platforms": list(ps), "ticket": t, "missing": w} for r, ps, t, w in PARTLY],
        "gates": len(found),
        "gate_tickets": tickets,
        "unmarked": ["%s:%d" % (f, n) for f, n, _l, _m in unmarked(found)],
    }


def main(argv):
    if "--json" in argv:
        print(json.dumps(as_json(), indent=1))
        return 0
    if "--gates" in argv:
        for f, n, line, mark in gates():
            print("%s:%d  %s  [%s]" % (f, n, line[:70], mark or "NO MARKER"))
        return 0
    bad = unmarked()
    for f, n, line, _m in bad:
        print("no parity marker: %s:%d  %s" % (f, n, line[:80]))
    old = stale()
    for row, t in old:
        print("%s has shipped but is still in PORTS or PARTLY: %s" % (t, row))
    new = drift()
    if new is not None:
        if "--write" in argv:
            with open(PAGE, "w", encoding="utf-8", newline="") as fh:
                fh.write(new)
            print("rewrote", os.path.relpath(PAGE, ROOT))
        else:
            print("out of date:", os.path.relpath(PAGE, ROOT))
            return 1
    return 1 if bad or old else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
