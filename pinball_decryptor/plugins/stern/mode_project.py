"""A game mode of the user's OWN, as part of a card PROJECT (item 127).

WHERE A MODE LIVES. ``<project>/modes/<slug>/mode.json``, with the mode's own art, clip
and sound files beside it (David, 2026-09-16: modes belong to the project and reach a
card through Write, like every other tab's edits). A project carries up to
:data:`MAX_MODES` of them, the slots ``mode.so`` reads (item 133).

WHY JSON AND NOT THE RUNTIME FILE. ``mode.so`` reads a key-per-line file of shot MASKS,
message ids and raw light commands, because it is built ``-nostdlib`` against fixed
buffers. Nobody should have to author that. ``mode.json`` holds what a person decides -
a shot BY NAME, a colour, a title - and :func:`runtime_cfg` turns it into the runtime
file, filling in the names of the assets the build generates (the screen node, the clip,
the sound key). The runtime file is an OUTPUT; it is never edited.

WHICH GAMES. A mode drives the game's own code at addresses measured on one build, so a
:class:`TitleProfile` holds everything per title - today Godzilla Pro 1.15 only. Its shot
names come from ``tools/spike2_emu/modes/MODE_API.md``'s measured switch -> shot table;
the spinners are left out, because each fires three bits and that reading is unproven.
"""
from __future__ import annotations

import json
import os
import re
import shutil
from dataclasses import dataclass, field, fields, replace

from . import cabinet_buttons as _CB
from ...core import mode_groups as MG   # PAD-2264
from ...core.one_look import look_again, once
from ...core.hidden_data import tidy as _tidy

FORMAT = 1
MODES_DIRNAME = "modes"
MODE_FILE = "mode.json"
#: The slots mode.so reads (sdk/mode_file.c MODES_MAX); high enough never to be the limit a
#: person meets, so the tab shows no cap.
MAX_MODES = 64


#: PAD-1400: the port's sites pad_mode_runtime.c's pm_own_game must hold back (one of each group), or a whole-game
#: mode would run with the game's own points or calls beside it
OWN_GAME_SITES = (("score_add", "score_add32"), ("callout",))


#: PAD-1406: the framework's all-flippers off and on (pm_flippers, pm_drain_to_one)
FLIPPER_SITES = ("flippers_off", "flippers_on")


def own_game_sites(sites):
    """PAD-1400: True when a port with these sites can switch the game's own rules off (pm_own_game)."""
    return all(any(s in sites for s in group) for group in OWN_GAME_SITES)


class ModeProjectError(ValueError):
    """A mode that cannot be saved, loaded or built as asked."""


# ---- what is measured, per title -------------------------------------------------
@dataclass(frozen=True)
class TitleProfile:
    key: str
    label: str
    game_dir: str
    shots: tuple                 # (name, shot mask) - what cmode_manager::v[7] is handed
    callout_countdown: int       # variant (seconds - 1) for 5 down to 1
    callout_ten_seconds: int
    callout_time_up: int
    light_owner: int
    light_lts: int
    hud_scene: str               # auto_loaded scene the mode screens are added to
    bank_scene: str              # auto_loaded video bank the clips are added to
    events: tuple = ()           # item 147: event names the title's port carries, proven in the emulator
    # ---- item 148: every ported title. Defaulted, so a profile written by hand (and
    # GODZILLA_PRO_1_15) keeps meaning "this title can do everything the tab offers".
    version: str = ""            # the game build, as its port says ("1.15")
    port: str = ""               # the port's file name in PORTS_DIR (or an absolute path)
    arch: str = "arm"            # PAD-1277: the machine its build runs on - "arm" Spike 2, "a64" Spike 3
    proven: bool = True          # False: the port was drafted and never run
    proven_note: str = ""        # why it is not proven
    example_start_shot: str = ""
    shot_mask_bits: int = 64     # the port's shot_mask_bits: how wide a mask the game sends
    runtime_can: tuple = ()      # what pad_mode_runtime.c would arm with, in its own words
    cannot: tuple = ()           # ((part, reason), ...) - PARTS this title cannot do, and why
    sound_note: str = ""         # what is not known yet about the title's callouts (never heard)
    score_bits: int = 64         # 32 for a port with the 32-bit scoring pair (score_add32 + scores32)
    insider_gate: bool = False   # item 166: the port names agent_header + agent_begin, so the runtime
    #                              keeps every score report off Insider Connected (a must for a card)
    switch_shots: tuple = ()     # names in ``shots`` that come from the port's `switch` lines
    switch_shots_note: str = ""  # why those are not proven yet; "" when they are (or there are none)
    button_shots: tuple = ()     # PAD-1403: names in ``shots`` that are the cabinet buttons' (cabinet_buttons.py)
    drain_shot: str = ""         # PAD-690: the port's code-only switch shot a drain closes ("Trough"), or ""
    stack_note: str = ""         # item 164: what ``stack no`` waits for when it is less than every mode
    game_modes: tuple = ()       # PAD-363: ((id, name, held off by default), ...) the game's own modes a
    #                              mode can keep from starting (the port's block_start_<id> lines)
    game_rules: tuple = ()       # PAD-398: ((n, name), ...) the game's rules (its features) that see no
    #                              shots while a mode blocks, unless it keeps them (block_rule_<n> lines)
    own_game: bool = False       # PAD-1400: a mode can be the whole game (game_modes own_game): the port names
    #                              the game's score and callout sites the runtime holds back, and its mode starts
    flippers: bool = False       # PAD-1406: the mode that has the whole game can switch the flippers off and on
    #                              (pm_flippers): the port names the framework's flippers_off and flippers_on
    lamps: int = -1              # named inserts tied to a shot the runtime can light (PM_CAN_LAMPS);
    #                              0 = none, so "Light the shots that score" lights nothing; -1 = not counted
    light_route: str = ""        # item 164: how a mode's Lights run - "language" (the game's own light
    #                              commands: Godzilla), "inserts" (every insert held in the mode's colour), ""
    bank_tree: str = "auto_loaded"   # item 164: the lcd tree the video bank is in (JP LE, Avengers,
    hud_tree: str = "auto_loaded"    # Iron Maiden keep it in demand_loaded) - and the HUD scene's
    drawn_screens: bool = False      # PAD-2152: Spike 3 - the runtime draws the modes' screens (modes.padgfx), no HUD graft
    magnet_shot: str = ""            # PAD-381: the shot whose hit is the ball over the magnet; "" = no magnet
    held_coils: tuple = ()           # PAD-381: ((name, label), ...) the other coils a mode may hold, proven ones only
    own_game_coils: tuple = ()       # PAD-1406: ((name, label), ...) held coils only the mode that IS the whole game may
    #                                  hold (`value <name>_own_game 1`: toys and posts the game's rules drive), proven
    toys: tuple = ()                 # PAD-1406: ((name, label, (action, ...)), ...) a toy's own moves (pm_toy): `text toys`
    mode_toys: tuple = ()            # PAD-2074: the toys any mode may move (`value <name>_modes 1`), as toys
    kickbacks: bool = False          # PAD-1406: the whole game's mode can switch the game's kickbacks (pm_kickback):
    #                                  the port names `site kickback_set` and `data kickback_count` (Guardians)
    ball_devices: tuple = ()         # PAD-1406: ((name, label), ...) the game's ball devices a whole-game mode may keep balls
    #                                  in or let go of (pm_device_keep): `text ball_device_names` with `site ball_device_keep`
    drop_targets: tuple = ()         # PAD-2681: ((name, label, targets, knock), ...) the drop targets a mode can reset
    drop_names: tuple = ()           # PAD-2739: ((name, (target, ...)), ...) the ones it can tell are up or down
    #                                  (pm_drop_raise), and knock down where knock is True (the game has that coil)
    pulse_coils: tuple = ()          # PAD-1406: ((name, label), ...) the game's own one-shot devices (pm_coil_pulse), the
    #                                  whole game's mode's alone, proven
    pop_bumpers: tuple = ()          # PAD-2682: the names of the pop bumpers a mode may make softer or harder (pm_pop_power):
    #                                  `text pop_bumpers`
    no_pops: bool = False            # PAD-2682: the game has no pop bumpers (`value pop_rows 0`)
    disc_dirs: int = 0               # PAD-2742: the ways its spinning disc turns (pm_disc: `value disc_dirs`); 0 = it has none
    slingshots: tuple = ()           # PAD-2741: the same for the slingshots (pm_sling_power): `text slingshots`
    coil_caps: tuple = ()            # PAD-420: ((name, ms), ...) a held coil's longest hold where the game's own
    #                                  longest command on it is shorter than COIL_MAX_MS (its `_drive` line's last word);
    #                                  PAD-621: or longer, where the port names the game's own longest hold there
    #                                  (`value <name>_max_ms`: a post the game holds the ball with itself)
    shield_rule: str = ""            # PAD-392: the game's own shield feature (the port's `text shield_rule`, one of
    #                                  game_rules): it turns the platform back while it counts shots
    roster: tuple = ()               # PAD-589: the battle selection's slots a mode may take (their names, slot order);
    #                                  () where the title has no roster a mode can take
    roster_counts: bool = False      # PAD-706: a pick counts as the battle it replaced (the port's `site battle_stop`):
    #                                  won, Completed and the city's win; lost, played again. Else only the city's bit
    challenge_menu: int = 0          # PAD-615 round 2: how many challenges of the modes' own the game's start menu has
    challenge_by_default: bool = False   # PAD-619: the service menu's Default Game Mode can pick its challenges
    #                                  room for (0 = none: the build's menu is not the runtime's to change)
    challenges: tuple = ()           # PAD-615: the game's Challenge list a mode may take a place in (the challenges'
    #                                  names, in the game's menu order); () where the title names none a mode can take
    places: tuple = ()               # PAD-710: ((id, name, counts), ...) the game's own modes a mode may run in the
    #                                  place of (when the game starts one); counts: it counts as that mode there
    places_plain: tuple = ()         # PAD-2005: the ids of those whose start takes arguments of its own (a plain-C
    #                                  title's): a mode cannot hand their place back (Let the game's mode run)
    done_modes: tuple = ()           # PAD-747: ((id, name), ...) the game's own modes whose completion the runtime
    #                                  sees, for a mode that starts once the player has completed some of them
    follows: tuple = ()              # PAD-1537: ((id, name, ends), ...) the game's own modes a mode can run WITH (its
    #                                  intro and outro): ends "stop" (every end seen), "completed" (only that end: else
    #                                  its clock), "clock" (none seen: its clock ends it)
    building_rule: str = ""          # PAD-589: the game's own building locks (one of game_rules, BUILDING_RULES): a
    #                                  mode moves the building only while it sees no shots
    shakes: tuple = ()               # PAD-414: ((name, label), ...) the game's own shakes (`text shake_<name>`)
    shake_max_ms: tuple = ()         # PAD-414: the game's own longest shake at strength 0..3 (`text shake_max_ms`)
    game_shows: tuple = ()           # PAD-418: ((name, kind, secs), ...) the game's own light shows a mode can play
    #                                  (the port's show_<n> lines, in number order; kind flashy / subdued / accent)
    show_lit: tuple = None           # PAD-1476: the numbers seen lighting the playfield on their own (the show reel,
    #                                  `text show_lit`); None = not measured on this build
    show_reeled: tuple = None        # PAD-1475 reopened: the numbers the reel played (`text show_reeled`, "1-537");
    #                                  None with show_lit set = the ones the game's own modes start (the first reels)
    show_hangs: tuple = ()           # PAD-1475 reopened: the numbers that stop the game when started by number
    #                                  (`text show_hangs`); never played, refused wherever one is picked
    show_numbers: int = 0            # PAD-1476: how many numbers the game's show table has, where the port can start
    #                                  and stop any of them by it (a mode's "#211"); 0 = not on this build
    absent: tuple = ()               # PAD-420: HARDWARE_PARTS this machine does not have (machine_absent): the tab
    #                                  leaves their sections out rather than saying why they cannot be used
    game_wizards: tuple = ()         # PAD-436: ((name, film), ...) the game's own mini-wizards a mode can hand over
    #                                  (the port's wizard_name_<n> / wizard_film_<n> lines, in number order)
    wizard_shot: str = ""            # PAD-436: the game's shot that starts a lit mini-wizard (`text wizard_shot`)
    wizard_lights: tuple = ()        # PAD-473: the names of those a mode can light for it (the rest are started)
    wizard_claims: bool = False      # PAD-457: one a mode hands out is its mode's: the game's own lighting leaves it
    white_shots: tuple = ()          # PAD-733: the shots whose inserts are all one light (white only: no colour shows)
    one_colour: tuple = ()           # PAD-2521: the names in `inserts` that are one light each (On / Off, no colour)
    inserts: tuple = ()              # PAD-503: the names of every insert the port names a mode can light (a villain's
    #                                  on Bond's Right ramp, shot or not); () = none it can light on this title
    status_bar: bool = False         # PAD-521: the port names the game's own status bar (`site status_bar`): a mode's
    #                                  name, colour and clock can go in it (Bond LE: the coloured bar under the TV)
    bond_women: bool = False         # PAD-889: the port names the game's Bond Women multiplier (`site bond_women_mult`):
    #                                  a blocks value reads it (James Bond LE / Pro)
    limits: tuple = ()               # PAD-479: the parts (PARTS, "end_game" = the game's own time-up call, "stack",
    #                                  "own_music") whose reason is a GAME limit, every place on the card checked:
    #                                  the tab says so in grey, not in yellow (nothing left for the app to find)
    spare: tuple = ()                # PAD-826: "in" / "out": the board inputs the game has no switch on and the driver
    #                                  outputs it never fires, for hardware a mod adds (the port's spare lines, the
    #                                  build in SPARE_IO_PROVEN); () = neither on this build
    info_at: tuple = ()              # PAD-547: (x, y) on the glass, the middle of a mode's info line (its words and a
    #                                  value, "SUPER JACKPOT = 53,200,000"), from the port's `text info_line_at`: where
    #                                  the game shows its own (Bond LE: under the status bar); () = INFO_AT_DEFAULT

    def lcd(self, which):
        """``assets/lcd/<tree>/<scene id>`` of the title's ``"bank"`` or ``"hud"`` scene."""
        if which == "bank":
            return "assets/lcd/%s/%s" % (self.bank_tree, self.bank_scene)
        return "assets/lcd/%s/%s" % (self.hud_tree, self.hud_scene)

    def can(self, part):
        """True unless this title cannot do ``part`` (one of :data:`PARTS`)."""
        return part not in dict(self.cannot)

    def why_not(self, part):
        """Why this title cannot do ``part``, as a sentence; "" when it can."""
        return dict(self.cannot).get(part, "")

    def limit(self, part):
        """PAD-479: True when what keeps ``part`` from this title is the game itself (:attr:`limits`)."""
        return part in self.limits

    def mask(self, names):
        """The OR of the named shots' masks. Raises on a name this title does not have."""
        table = dict(self.shots)
        out = 0
        for n in names:
            if n not in table:
                raise ModeProjectError("%s has no shot called %r" % (self.label, n))
            out |= table[n]
        return out


GODZILLA_PRO_1_15 = TitleProfile(
    key="godzilla_pro_1_15",
    label="Godzilla Pro 1.15",
    game_dir="godzilla_pro",
    shots=(
        ("Left ramp", 0x00100000),
        ("Right ramp", 0x00200000),
        ("Building", 0x00400000),
        ("Godzilla target", 0x00080000),
        ("Maser target", 0x08000000),
        ("Powerline left", 0x10000000),
        ("Powerline center", 0x20000000),
        ("Powerline right", 0x40000000),
        ("Shield target left", 0x80000000),
        ("Shield target right", 0x100000000),
        ("Skill shot", 0x400000000),
        ("Big loop", 0x1000000000),
        # item 160: the spinners' middle bits, the bits the game's own rules count (Ebirah's spins)
        ("Left spinner", 0x200),
        ("Top spinner", 0x2000),
        ("Right spinner", 0x20000),
        # PAD-228: the cabinet buttons, from the framework's switch drain (the port's `switch` lines)
        ("Action button", 0x1000000000000000),
        ("Left flipper button", 0x2000000000000000),
        ("Right flipper button", 0x4000000000000000),
    ),
    switch_shots=("Action button", "Left flipper button", "Right flipper button"),
    callout_countdown=1287,
    callout_ten_seconds=1291,
    callout_time_up=1295,
    light_owner=538,
    light_lts=224,
    hud_scene="32e6ae280ddaec08e203a02289bb39a04968e7b0",
    bank_scene="60ed7e5036b8ce09d35a3e101ea6fc1380b37d97",
    version="1.15",
    port="godzilla_pro-1.15.port",
    # item 148: what profile_from_port reads off the same port, so a caller comparing the
    # runtime's "can" line or asking for the example shot gets the port's answer here too
    example_start_shot="Maser target",
    runtime_can=("callout", "lights", "screens", "clips", "own-sound", "messages", "award-screen"),
    insider_gate=True,
)

# ---- item 147: the game's events a mode can start or end on ------------------------
#: A person-readable phrase for each event name a port may carry (MODE_SDK.md, "Events").
EVENT_LABELS = {
    "game_start": "a game starts",
    "ball_start": "a ball starts",
    "ball_end": "a ball ends",
    "bonus_start": "the end-of-ball bonus starts",
    "bonus_end": "the end-of-ball bonus ends",
    "tilt_warning": "a tilt warning",
    "tilt": "the player tilts",
    "game_over": "the game ends",
    "skill_shot": "the skill shot is made",
    "multiball_start": "a multiball starts",
    "multiball_end": "a multiball ends",
    # PAD-1715: the game gives a mystery award (its AUD_MYSTERY_AWARDS audit counted, mode_framework.mystery_lines)
    "mystery_award": "a mystery award is given",
    # PAD-428: James Bond 007 (LE/Pro 1.06): a film's four parts (henchman, villain, Q Branch, gadget) all done
    "film_dr_no": "Dr. No done",
    "film_frwl": "From Russia With Love done",
    "film_goldfinger": "Goldfinger done",
    "film_thunderball": "Thunderball done",
    "film_yolt": "You Only Live Twice done",
    "film_daf": "Diamonds Are Forever done",
}

#: PAD-1715: the event a mystery award raises (every Spike 2 build with a mystery: its audit counted)
MYSTERY_EVENT = "mystery_award"

#: Godzilla Pro 1.15's events, each one proven by a marked game in the emulator
#: (item 147, event_probe.c and the runtime's own log).
GODZILLA_PRO_1_15 = replace(GODZILLA_PRO_1_15, events=(
    "ball_start", "game_start", "ball_end", "bonus_start", "bonus_end", "tilt_warning",
    "tilt", "game_over", "skill_shot", "multiball_start", "multiball_end",
    MYSTERY_EVENT))                          # PAD-1715: the right scoop's mystery award (its audit, emulator)

#: PAD-1403: the cabinet buttons' shots, as its port gives them (profile_from_port)
GODZILLA_PRO_1_15 = replace(GODZILLA_PRO_1_15, **dict(zip(("shots", "button_shots"), _CB.with_button_shots(
    GODZILLA_PRO_1_15.shots, GODZILLA_PRO_1_15.game_dir))))

PROFILES = {p.key: p for p in (GODZILLA_PRO_1_15,)}


def profile(key):
    try:
        return PROFILES[key]
    except KeyError:
        found = profiles().get(key)          # item 148: every port in PORTS_DIR
        if found is None:
            found = _machine_profiles().get(key)   # derived on this machine, or read this session
        if found is not None:
            return found
        raise ModeProjectError("modes are not supported on %r yet" % key) from None


#: Profiles of ports a card's read found this session (title_reader: a port worked out on
#: this machine can live outside the folders :func:`profiles` scans), by key.
_REMEMBERED = {}
#: the port file's mtime when each remembered profile was read (a changed file is read again)
_REMEMBERED_AT = {}


def _listed_ports():
    """The port files every lookup may use, as normalised paths: exactly
    :func:`.mode_runtime.port_paths` (the shipped ports, then the ports derived on this machine
    that are still current). THE ONE SOURCE LIST: :func:`profiles`, :func:`profile`,
    :func:`profile_for_card`, ``mode_runtime.port_file`` and ``mode_write.find_port`` all
    answer from it, so a derived port that went stale is gone from every one of them at once."""
    from . import mode_runtime
    return once("listed ports", lambda: frozenset(_norm_path(p) for _g, _v, p in mode_runtime.port_paths()))


def _norm_path(path):
    return os.path.normcase(os.path.abspath(path)) if path else ""


def _is_listed(p, listed):
    """Is the port behind profile ``p`` one of :func:`_listed_ports`?"""
    return _norm_path(port_path(p)) in listed


def _machine_profiles():
    """``{key: profile}`` a read found this session (:func:`remember_profile`) whose port is
    still one every lookup uses (:func:`_listed_ports`). A remembered profile whose port file
    is gone, went stale (another drafting revision, a changed reference) or changed since is
    left out: the ports derived on this machine are read by :func:`profiles` itself, from the
    same list, so a Write or a Try it in a later session finds them there."""
    listed = _listed_ports()
    out = {}
    for key, p in _REMEMBERED.items():
        if not _is_listed(p, listed):
            continue
        try:
            same = os.path.getmtime(port_path(p)) == _REMEMBERED_AT.get(key)
        except OSError:
            continue
        if same:
            out[key] = p
    return out


def remember_profile(p):
    """Make :func:`profile` answer ``p.key`` with ``p`` for the rest of this session: the
    Modes tab calls it with the profile of the port it read off a card, so validating and
    building a mode made for that card finds its title."""
    if p is not None and p.key and p.key not in PROFILES:
        _REMEMBERED[p.key] = p
        try:
            _REMEMBERED_AT[p.key] = os.path.getmtime(port_path(p))
        except OSError:
            _REMEMBERED_AT.pop(p.key, None)
    return p


# ---- every ported title: profiles from the SDK's port files (item 148) ---------------
#: One port per game build (tools/spike2_emu/modes/sdk/MODE_SDK.md, "Ports"). A port file
#: added here shows up in the Modes tab by itself.
#: PAD-2588: symlinks followed, as mode_runtime.sdk_dir() follows them. In the Mac app the code is reached through
#: Contents/Frameworks, a link to Contents/Resources: spelled two ways, no shipped port matched :func:`_listed_ports`
#: and nearly every game was "cannot tell which game this project is for".
PORTS_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.realpath(__file__))))), "tools", "spike2_emu", "modes", "sdk", "ports")

#: The parts of a mode a title may be unable to do. The tab greys each one it cannot,
#: with :meth:`TitleProfile.why_not`, and :func:`runtime_cfg` leaves its lines out.
PARTS = ("countdown", "lights", "screen", "clip", "own_sound", "stack", "events", "multiball", "ball_save",
         "magnet", "scoop", "coils", "shield", "building", "shaker", "shows", "wizard", "roster", "challenge",
         "place", "done", "with", "video")

#: PAD-420: the parts that are a piece of the machine. A machine without one has no section for it on the tab.
HARDWARE_PARTS = ("magnet", "scoop", "coils", "shield", "building", "shaker")

#: PAD-420: which of HARDWARE_PARTS each model's machine has, by its game directory (the same machine on every
#: version), from the coil names in each newest build's device table: a magnet that catches the ball (not
#: Metallica's grave marker or electric chair, which fling it), a scoop / VUK / eject the ball settles in, another
#: mechanism a mode may hold (a second magnet, a diverter, a gate, an up post; not a lock post), the shield
#: platform's motor, the shaker motor. Foo Fighters' parts were first read off its adjustments (the Overlord magnet,
#: the upper playfield diverter, the outlane up post); its device tables name them now, and the Pro's has only the
#: van up post of them. Venom's scoops are named
#: by its switches and adjustments (the center and 180 scoops), not by a coil. A game directory not listed here
#: shows every section. PAD-474: the shaker is the SHAKER MOTOR device, coil 0 of the cabinet board; the newer titles
#: name it like any coil, Godzilla and the older ones only in the test menu's record ("an optional accessory for
#: Premium games, and is included in LE editions"), which the coil names missed. Every title but the Home Editions
#: has it; it is listed where the latest build's own shake call is ported and proven (not James Bond 60th, whose
#: newer framework has no such call). D&D LE joined once the emulator started its game (PAD-713).
MACHINE_HARDWARE = {
    "aerosmith": ("magnet", "scoop", "shaker"),
    "aerosmith_le": ("magnet", "scoop", "coils", "shaker"),
    "avengers_infinity_le": ("magnet", "scoop", "coils", "shaker"),
    "avengers_infinity_pro": ("magnet", "coils", "shaker"),
    "batman": ("magnet", "scoop", "coils", "shaker"),
    "beatles": ("magnet", "coils", "shaker"),
    "deadpool_le": ("scoop", "coils", "shaker"),
    "deadpool_pro": ("scoop", "coils", "shaker"),
    "dungeons_and_dragons_le": ("magnet", "scoop", "coils", "shaker"),
    "dungeons_and_dragons_pro": ("magnet", "scoop", "coils", "shaker"),
    "elvira3": ("scoop", "coils", "shaker"),
    "foo_fighters_le": ("magnet", "coils", "shaker"),
    "foo_fighters_pro": ("coils", "shaker"),       # run 21: its device table (the names resolve now) has no OVERLORD MAGNET - the LE's only
    "godzilla_le": ("magnet", "scoop", "coils", "shield", "building", "shaker"),   # its shaker drive is no coil name: PAD-414 shakes it
    "godzilla_pro": ("magnet", "scoop", "shaker"),   # the shaker kit is optional; the game's own shake call is the LE's
    "guardians": ("magnet", "scoop", "coils", "shaker"),
    "guardians_le": ("magnet", "scoop", "coils", "shaker"),
    "iron_maiden_le": ("scoop", "coils", "shaker"),
    "iron_maiden_pro": ("coils", "shaker"),
    "james_bond_60th_le": ("scoop", "coils"),
    "james_bond_le": ("magnet", "scoop", "coils", "shaker"),
    "james_bond_pro": ("scoop", "coils", "shaker"),
    "jaws_le": ("coils", "shaker"),
    "jaws_pro": ("coils", "shaker"),
    "john_wick_le": ("scoop", "coils", "shaker"),
    "john_wick_pro": ("scoop", "shaker"),
    "jurassic_park_le": ("magnet", "coils", "shaker"),
    "jurassic_park_pro": ("coils", "shaker"),
    "jurassic_park_the_pin": ("coils",),
    "king_kong_le": ("magnet", "scoop", "coils", "shaker"),
    "king_kong_pro": ("magnet", "scoop", "coils", "shaker"),
    "led_zeppelin_le": ("magnet", "scoop", "coils", "shaker"),
    "led_zeppelin_pro": ("scoop", "coils", "shaker"),
    "mando_le": ("magnet", "scoop", "coils", "shaker"),
    "mando_pro": ("scoop", "coils", "shaker"),
    "metallica_spike": ("scoop", "coils", "shaker"),   # PAD-475: COFFIN MAGNET DOWN holds the coffin, not a ball
    "munsters_le": ("magnet", "scoop", "coils", "shaker"),
    "munsters_pro": ("magnet", "scoop", "coils", "shaker"),
    "rush_le": ("magnet", "scoop", "coils", "shaker"),
    "rush_pro": ("magnet", "scoop", "coils", "shaker"),
    # PAD-2506: its device table has no gate, diverter or post: ejects, a VUK and the drop targets' coils besides the
    # flippers and slings; the LE has a magnet, the Pro none
    "star_wars_2025_le": ("magnet", "scoop", "shaker"),
    "star_wars_2025_pro": ("scoop", "shaker"),
    "star_wars_elg": ("coils",),
    "star_wars_le": ("scoop", "coils", "shaker"),
    "star_wars_pro": ("scoop", "coils", "shaker"),
    "stranger_things": ("scoop", "coils", "shaker"),
    "stranger_things_le": ("scoop", "coils", "shaker"),
    "sword_of_rage_le": ("magnet", "scoop", "coils", "shaker"),
    "sword_of_rage_pro": ("magnet", "scoop", "coils", "shaker"),
    "turtles_le": ("magnet", "coils", "shaker"),
    "turtles_pro": ("magnet", "coils", "shaker"),
    "uncanny_xmen_le": ("magnet", "coils", "shaker"),
    "uncanny_xmen_pro": ("magnet", "coils", "shaker"),
    "venom_le": ("scoop", "coils", "shaker"),
    "venom_pro": ("scoop", "coils", "shaker"),
    "ac_dc_remastered": ("magnet", "scoop", "coils", "shaker"),   # Spike 3, off its device table (PAD-2506)
    "fallout_le": ("magnet", "scoop", "coils", "shaker"),   # Spike 3, off its device table (PAD-2506)
    "pokemon_le": ("magnet", "scoop", "coils", "shaker"),   # Spike 3, off its device table (PAD-2506)
    "pokemon_pro": ("scoop", "coils", "shaker"),   # Spike 3, off its device table (PAD-2506)
    "transformers_mtmte_le": ("scoop", "coils", "shaker"),   # Spike 3, off its device table (PAD-2506)
    "walking_dead_remastered_le": ("magnet", "scoop", "coils", "shaker"),   # Spike 3, off its device table (PAD-2506)
}


def machine_absent(game_dir):
    """PAD-420: the HARDWARE_PARTS game ``game_dir``'s machine does not have, as a tuple; () for a machine not in
    MACHINE_HARDWARE (every section shows)."""
    has = MACHINE_HARDWARE.get(game_dir)
    if has is None:
        return ()
    return tuple(p for p in HARDWARE_PARTS if p not in has)


#: What ``stack no`` (item 140) needs from a port before pad_mode_runtime.c's
#: pm_stock_mode_running can tell a battle or a multiball is on: (sites, data). Without
#: them mode_file.c logs "this game's port cannot tell" and starts the mode anyway.
STACK_NEEDS = (("stock_battle_running", "stock_multiball_running"), ("stock_mode_manager",))

#: item 164: the GENERIC route every other cmode title takes - the runtime walks the game's mode TABLE
#: itself and asks each mode its ACTIVE slot (MODE_SDK.md "The game's own modes on every title"):
#: (data, values)
STACK_TABLE_NEEDS = (("stock_mode_table", "typeinfo_cmode", "typeinfo_cmode_mball"),
                     ("stock_mode_count", "stock_slot_active"))

#: item 164: the builds where a ``stack no`` mode was seen held back in the emulator by the table
#: route (the game's own mode running, then refused; nothing running, then started)
STACK_PROVEN = frozenset({
    "dungeons_and_dragons_le-1.11",   # PAD-1555 2026-11-24 newbuild/gmjob.sh (the ball scored first): a stack no mode refused while the game's Mimic Hurry Up (12): cmimic_hurry_up is running
    "dungeons_and_dragons_pro-1.11",  # PAD-1555 2026-11-24 newbuild/gmjob.sh (the ball scored first): a stack no mode refused while the game's Mimic Hurry Up (12): cmimic_hurry_up is running
    "foo_fighters_le-1.05",           # PAD-1555 2026-11-24 newbuild/gmjob.sh (the ball scored first): a stack no mode refused while the game's Super Skill Shot (8): csuper_skill_shot is running
    "foo_fighters_pro-1.05",          # PAD-1555 2026-11-24 newbuild/gmjob.sh (the ball scored first): a stack no mode refused while the game's Super Skill Shot (8): csuper_skill_shot is running
    "avengers_infinity_le-1.12",      # PAD-1555 2026-11-24 newbuild/gmjob.sh: a stack no mode refused while the game's Soul Gem (8) ran: one of the game's modes (cmode_soul_gem) is running
    "avengers_infinity_pro-1.12",     # PAD-1555 2026-11-24 newbuild/gmjob.sh: a stack no mode refused while the game's Soul Gem (8) ran: one of the game's modes (cmode_soul_gem) is running
    "king_kong_le-1.00",              # PAD-1555 2026-11-24 newbuild/gmjob.sh (stock card, hidden, muted): a stack no mode refused while the game's King Kombos (27) ran: one of the game's modes (cmode_king_kombos) is running
    "king_kong_le-1.01",              # PAD-1555 2026-11-24 newbuild/gmjob.sh (stock card, hidden, muted): a stack no mode refused while the game's King Kombos (27) ran: one of the game's modes (cmode_king_kombos) is running
    "king_kong_pro-1.01",             # PAD-1555 2026-11-24 newbuild/gmjob.sh (stock card, hidden, muted): a stack no mode refused while the game's King Kombos (27) ran: one of the game's modes (cmode_king_kombos) is running
    "jaws_le-1.02", "jurassic_park_le-1.16", "deadpool_le-1.14", "deadpool_pro-1.16",
    "avengers_infinity_le-1.09", "turtles_pro-1.59", "led_zeppelin_le-1.22", "munsters_le-1.28",
    "venom_le-1.07", "dungeons_and_dragons_le-1.00", "king_kong_le-0.97", "mando_le-1.44",
    "iron_maiden_le-1.16", "sword_of_rage_le-1.18", "rush_le-1.18", "star_wars_le-1.30",
    "john_wick_le-1.01", "led_zeppelin_pro-1.22", "foo_fighters_le-1.04", "turtles_le-1.59",
    "deadpool_le-1.16",                  # PAD-420 2026-10-07 st3_job (stock card, hidden, muted): a stack no mode started with nothing of the game's running; one of the game's battles started through its own start (the port's block start) and the mode, asked for at once, was refused while it ran: stackgo: started Battle Mystique: the runtime says one of the game's modes (cbattle_mystique) is running | WAITER not started (trigger file): one of the game's modes (cbattle_mystique) is running
    "dungeons_and_dragons_le-1.10",      # PAD-420 2026-10-07 st3_job (stock card, hidden, muted): a stack no mode started with nothing of the game's running; one of the game's battles started through its own start (the port's block start) and the mode, asked for at once, was refused while it ran: stackgo: started Mimic Hurry Up: the runtime says one of the game's modes (cmimic_hurry_up) is running | WAITER not started (trigger file): one of the game's modes (cmimic_hurry_up) is running
    "foo_fighters_pro-1.04",             # PAD-420 2026-10-07 st3_job (stock card, hidden, muted): a stack no mode started with nothing of the game's running; one of the game's battles started through its own start (the port's block start) and the mode, asked for at once, was refused while it ran: stackgo: started Super Skill Shot: the runtime says one of the game's modes (csuper_skill_shot) is running | WAITER not started (trigger file): one of the game's modes (csuper_skill_shot) is running
    "iron_maiden_le-1.18",               # PAD-420 2026-10-07 st3_job (stock card, hidden, muted): a stack no mode started with nothing of the game's running; one of the game's battles started through its own start (the port's block start) and the mode, asked for at once, was refused while it ran: stackgo: started Soul Shard Hurry Up: the runtime says one of the game's modes (cmode_soul_shard_hurry_up) is running | WAITER not started (trigger file): one of the game's modes (cmode_soul_shard_hurry_up) is running
    "iron_maiden_pro-1.18",              # PAD-420 2026-10-07 st3_job (stock card, hidden, muted): a stack no mode started with nothing of the game's running; one of the game's battles started through its own start (the port's block start) and the mode, asked for at once, was refused while it ran: stackgo: started Soul Shard Hurry Up: the runtime says one of the game's modes (cmode_soul_shard_hurry_up) is running | WAITER not started (trigger file): one of the game's modes (cmode_soul_shard_hurry_up) is running
    "john_wick_pro-1.02",                # PAD-420 2026-10-07 st3_job (stock card, hidden, muted): a stack no mode started with nothing of the game's running; one of the game's modes started through its own start (the port's block start) and the mode, asked for at once, was refused while it ran: stackgo: started Tick Tock: the runtime says one of the game's modes (cmode_tick_tock) is running | WAITER not started (trigger file): one of the game's modes (cmode_tick_tock) is running
                                         # re-run 2026-10-08 with its locations base play (440aecb0): the same, Tick Tock refused it
    "munsters_pro-1.28",                 # PAD-420 2026-10-07 st3_job (stock card, hidden, muted): a stack no mode started with nothing of the game's running; one of the game's modes started through its own start (the port's block start) and the mode, asked for at once, was refused while it ran: stackgo: started Lily Mode: the runtime says one of the game's modes (clily_mode) is running | WAITER not started (trigger file): one of the game's modes (clily_mode) is running
    "rush_le-1.19",                      # PAD-420 2026-10-07 st3_job (stock card, hidden, muted): a stack no mode started with nothing of the game's running; one of the game's modes started through its own start (the port's block start) and the mode, asked for at once, was refused while it ran: stackgo: started La Villa Strangiato: the runtime says one of the game's modes (cmode_la_villa_strangiato) is running | WAITER not started (trigger file): one of the game's modes (cmode_la_villa_strangiato) is running
    "sword_of_rage_le-1.19",             # PAD-420 2026-10-07 st3_job (stock card, hidden, muted): a stack no mode started with nothing of the game's running; one of the game's modes started through its own start (the port's block start) and the mode, asked for at once, was refused while it ran: stackgo: started Sand Worm: the runtime says one of the game's modes (cmode_sand_worm) is running | WAITER not started (trigger file): one of the game's modes (cmode_sand_worm) is running
    "sword_of_rage_pro-1.19",            # PAD-420 2026-10-07 st3_job (stock card, hidden, muted): a stack no mode started with nothing of the game's running; one of the game's modes started through its own start (the port's block start) and the mode, asked for at once, was refused while it ran: stackgo: started Sand Worm: the runtime says one of the game's modes (cmode_sand_worm) is running | WAITER not started (trigger file): one of the game's modes (cmode_sand_worm) is running
    "avengers_infinity_le-1.10",         # PAD-420 2026-10-08 st3_job (stock card, hidden, muted; re-run on the direct harness): a stack no mode started with nothing of the game's running; one of the game's modes started through its own start (the port's block start) and the mode, asked for at once, was refused while it ran: stackgo: started Soul Gem: the runtime says one of the game's modes (cmode_soul_gem) is running | WAITER not started (trigger file): one of the game's modes (cmode_soul_gem) is running
    "avengers_infinity_pro-1.10",        # PAD-420 2026-10-08 st3_job (stock card, hidden, muted; re-run on the direct harness): a stack no mode started with nothing of the game's running; one of the game's modes started through its own start (the port's block start) and the mode, asked for at once, was refused while it ran: stackgo: started Soul Gem: the runtime says one of the game's modes (cmode_soul_gem) is running | WAITER not started (trigger file): one of the game's modes (cmode_soul_gem) is running
    "dungeons_and_dragons_pro-1.10",     # PAD-420 2026-10-08 st3_job (stock card, hidden, muted; re-run on the direct harness): a stack no mode started with nothing of the game's running; one of the game's modes started through its own start (the port's block start) and the mode, asked for at once, was refused while it ran: stackgo: started Mimic Hurry Up: the runtime says one of the game's modes (cmimic_hurry_up) is running | WAITER not started (trigger file): one of the game's modes (cmimic_hurry_up) is running
    "jurassic_park_pro-1.16",            # PAD-420 2026-10-08 st3_job (stock card, hidden, muted; re-run on the direct harness): a stack no mode started with nothing of the game's running; one of the game's modes started through its own start (the port's block start) and the mode, asked for at once, was refused while it ran: stackgo: started Trex Chase: the runtime says one of the game's modes (cmode_trex_chase) is running | WAITER not started (trigger file): one of the game's modes (cmode_trex_chase) is running
    "rush_pro-1.19",                     # PAD-420 2026-10-08 st3_job (stock card, hidden, muted; re-run on the direct harness): a stack no mode started with nothing of the game's running; one of the game's modes started through its own start (the port's block start) and the mode, asked for at once, was refused while it ran: stackgo: started La Villa Strangiato: the runtime says one of the game's modes (cmode_la_villa_strangiato) is running | WAITER not started (trigger file): one of the game's modes (cmode_la_villa_strangiato) is running
    "star_wars_le-1.31",                 # PAD-420 2026-10-08 st3_job (stock card, hidden, muted; re-run on the direct harness): a stack no mode started with nothing of the game's running; one of the game's modes started through its own start (the port's block start) and the mode, asked for at once, was refused while it ran: stackgo: started Hoth I: the runtime says one of the game's modes (choth_i) is running | WAITER not started (trigger file): one of the game's modes (choth_i) is running
    "star_wars_pro-1.31",                # PAD-420 2026-10-08 st3_job (stock card, hidden, muted; re-run on the direct harness): a stack no mode started with nothing of the game's running; one of the game's modes started through its own start (the port's block start) and the mode, asked for at once, was refused while it ran: stackgo: started Hoth I: the runtime says one of the game's modes (choth_i) is running | WAITER not started (trigger file): one of the game's modes (choth_i) is running
    "venom_pro-1.07",                    # PAD-420 2026-10-08 st3_job (stock card, hidden, muted; re-run on the direct harness): a stack no mode started with nothing of the game's running; one of the game's modes started through its own start (the port's block start) and the mode, asked for at once, was refused while it ran: stackgo: started Riot Mode: the runtime says one of the game's modes (criot_mode) is running | WAITER not started (trigger file): one of the game's modes (criot_mode) is running
    "king_kong_pro-0.97",                # PAD-420 2026-10-08 st3_job (stock card, hidden, muted): a stack no mode started with nothing of the game's running (WAITER asked right after the plunge): stackgo: started Island Scene Escape the Swamp: the runtime says one of the game's modes (cmode_island_scene_escape_the_swamp) is running | WAITER not started (trigger file): one of the game's modes (cmode_island_scene_escape_the_swamp) is running
    "mando_le-1.45",                     # PAD-420 2026-10-08 st3_job (stock card, hidden, muted): a stack no mode started with nothing of the game's running (WAITER asked right after the plunge, before the bounty's first shot): stackgo: started Super Skill Shot: the runtime says one of the game's modes (csuper_skill_shot) is running | WAITER not started (trigger file): one of the game's modes (csuper_skill_shot) is running
    "mando_pro-1.45",                    # PAD-420 2026-10-08 st3_job (stock card, hidden, muted): a stack no mode started with nothing of the game's running (WAITER asked right after the plunge, before the bounty's first shot): stackgo: started Super Skill Shot: the runtime says one of the game's modes (csuper_skill_shot) is running | WAITER not started (trigger file): one of the game's modes (csuper_skill_shot) is running
    "john_wick_le-1.02",                 # PAD-420 2026-10-08 st3_job (stock card, fresh NVRAM, hidden, muted; its locations base play, 440aecb0): a stack no mode started with nothing of the game's running: stackgo: started Tick Tock: the runtime says one of the game's modes (cmode_tick_tock) is running | WAITER not started (trigger file): one of the game's modes (cmode_tick_tock) is running
    "jaws_pro-1.02",                     # PAD-420 2026-10-08 st3_job (stock card, past Guided Setup, hidden, muted): a stack no mode started with nothing of the game's running; stackgo: started Cast N Catch 1, the runtime said cmode_cast_n_catch_1 is running and WAITER was refused
    "godzilla_le-1.17", "godzilla_pro-1.17",   # PAD-2185 2026-12-16 rigbatch, the stock 1.17 card, hidden, muted, newbuild/gmjob.sh PHASES=stack STACK_ID=12: a stack no mode refused while the game's Battle vs Ebirah (12) ran: "STACK TEST not started (trigger file): a battle is running"
})


#: item 164: the titles with no cmode rules (plain C, Elvira's Rule classes) - the framework's own count of
#: the balls in play, called by the runtime: it sees a multiball there, not the other modes (sites)
STACK_BALLS_NEEDS = ("balls_in_play",)

#: item 167: a multiball of the mode's own needs the framework's start-a-multiball (`site
#: multiball_serve`: serve balls until N are in play, with a ball save) and its count of the balls in
#: play, as pad_mode_runtime.c multiball_arm checks them.
MULTIBALL_NEEDS = ("multiball_serve", "balls_in_play")
#: item 167: the builds where a mode file's `multiball` line was seen served in the emulator: the
#: framework's count rose to the balls asked for while the mode ran, and the mode ended on "one ball
#: left" once they drained. Until a build is here the tab greys Multiball and says so.
MULTIBALL_PROVEN = frozenset({
    "king_kong_le-1.00",               # PAD-1555 2026-11-24 newbuild/mbjob.sh (stock card, hidden, muted): 3 balls asked for and served, add-a-ball to 4, drains to END (one ball left)
    "king_kong_le-1.01",               # PAD-1555 2026-11-24 newbuild/mbjob.sh (stock card, hidden, muted): 3 balls asked for and served, add-a-ball to 4, drains to END (one ball left)
    "king_kong_pro-1.01",              # PAD-1555 2026-11-24 newbuild/mbjob.sh (stock card, hidden, muted): 3 balls asked for and served, add-a-ball to 4, drains to END (one ball left)
    "avengers_infinity_le-1.12",       # PAD-1555 2026-11-24 newbuild/mbjob.sh (stock card, hidden, muted): 3 balls asked for and served, add-a-ball to 4, drains to END (one ball left)
    "avengers_infinity_pro-1.12",      # PAD-1555 2026-11-24 newbuild/mbjob.sh (stock card, hidden, muted): 3 balls asked for and served, add-a-ball to 4, drains to END (one ball left)
    "foo_fighters_le-1.05",            # PAD-1555 2026-11-24 newbuild/mbjob.sh (stock card, hidden, muted): 3 balls asked for and served, add-a-ball to 4, drains to END (one ball left)
    "foo_fighters_pro-1.05",           # PAD-1555 2026-11-24 newbuild/mbjob.sh (stock card, hidden, muted): 3 balls asked for and served, add-a-ball to 4, drains to END (one ball left)
    "dungeons_and_dragons_le-1.11",    # PAD-1555 2026-11-24 newbuild/mbjob.sh (stock card, hidden, muted): 3 balls asked for and served, add-a-ball to 4, drains to END (one ball left)
    "dungeons_and_dragons_pro-1.11",   # PAD-1555 2026-11-24 newbuild/mbjob.sh (stock card, hidden, muted): 3 balls asked for and served, add-a-ball to 4, drains to END (one ball left)
    "metallica_spike-1.05",            # PAD-1555 2026-11-24 newbuild/mbjob.sh (stock card, hidden, muted): 3 balls asked for and served, add-a-ball to 4, drains to END (one ball left)
    "turtles_le-1.59",                 # 2026-09-26 mb_batch.sh (on the rig's van): served 3, jackpots, add-a-ball to 4, drains 4-3-2-1, END (one ball left)
    "foo_fighters_le-1.04",            # 2026-09-26 mb_batch.sh (the rig's device table got its coils): served 3, jackpots, add-a-ball to 4, drains 4-3-2-1, END (one ball left)
    "venom_le-1.07",                   # 2026-09-26 mb_batch.sh: served 3, jackpots, add-a-ball to 4, drains 4-3-2-1, END (one ball left)
    "uncanny_xmen_le-0.98",            # 2026-09-26 mb_batch.sh: served 3, jackpots, add-a-ball to 4, drains 4-3-2-1, END (one ball left)
    "turtles_pro-1.59",                # 2026-09-26 mb_batch.sh: served 3, jackpots, add-a-ball to 4, drains 4-3-2-1, END (one ball left)
    "turtles_pro-1.58",                # 2026-09-26 mb_batch.sh: served 3, jackpots, add-a-ball to 4, drains 4-3-2-1, END (one ball left)
    "star_wars_le-1.30",               # 2026-09-26 mb_batch.sh: served 3, jackpots, add-a-ball to 4, drains 4-3-2-1, END (one ball left)
    "star_wars_elg-1.10",              # 2026-09-26 mb_batch.sh: served 3, jackpots, add-a-ball to 4, drains 4-3-2-1, END (one ball left)
    "munsters_le-1.28",                # 2026-09-26 mb_batch.sh (a switch pressed between drains): served 3, jackpots, add-a-ball to 4, drains 4-3-2-1, END (one ball left)
    "metallica_spike-1.03",            # 2026-09-26 mb_batch.sh: served 3, jackpots, add-a-ball to 4, drains 4-3-2-1, END (one ball left)
    "metallica_spike-1.04",            # 2026-10-01 PAD-306 mb_e2e flow (rig 3, stock card): served 3, jackpots, add-a-ball to 4, drains 4-3-2-1, END (one ball left), then the game's own ball end
    "led_zeppelin_pro-1.22",           # 2026-09-26 mb_batch.sh: served 3, jackpots, add-a-ball to 4, drains 4-3-2-1, END (one ball left)
    "led_zeppelin_le-1.22",            # 2026-09-26 mb_batch.sh: served 3, jackpots, add-a-ball to 4, drains 4-3-2-1, END (one ball left)
    "king_kong_le-0.97",               # 2026-09-26 mb_batch.sh: served 3, jackpots, add-a-ball to 4, drains 4-3-2-1, END (one ball left)
    "jurassic_park_the_pin-1.05",      # 2026-09-26 mb_batch.sh: served 3, jackpots, add-a-ball to 4, drains 4-3-2-1, END (one ball left)
    "jurassic_park_le-1.16",           # 2026-09-26 mb_batch.sh: served 3, jackpots, add-a-ball to 4, drains 4-3-2-1, END (one ball left)
    "john_wick_le-1.01",               # 2026-09-26 mb_batch.sh: served 3, jackpots, add-a-ball to 4, drains 4-3-2-1, END (one ball left)
    "jaws_le-1.02",                    # 2026-09-26 mb_batch.sh: served 3, jackpots, add-a-ball to 4, drains 4-3-2-1, END (one ball left)
    "james_bond_le-1.06",              # 2026-09-26 mb_batch.sh: served 3, jackpots, add-a-ball to 4, drains 4-3-2-1, END (one ball left)
    "james_bond_60th_le-1.11",         # 2026-09-26 mb_batch.sh: served 3, jackpots, add-a-ball to 4, drains 4-3-2-1, END (one ball left)
    "godzilla_pro-1.16",               # 2026-09-26 mb_batch.sh: served 3, jackpots, add-a-ball to 4, drains 4-3-2-1, END (one ball left)
    "godzilla_pro-1.17",   # PAD-2185 2026-12-16 rigbatch, the stock 1.17 card, hidden, muted: newbuild/mbjob.sh: 3 balls asked for, 3 in play, ball save 5 s serving, add-a-ball, MB TEST END (one ball left)
    "elvira3-1.13",                    # 2026-09-26 mb_batch.sh: served 3, jackpots, add-a-ball to 4, drains 4-3-2-1, END (one ball left)
    "dungeons_and_dragons_le-1.00",     # 2026-09-26 mb_batch.sh: served 3, jackpots, add-a-ball to 4, drains 4-3-2-1, END (one ball left)
    "deadpool_pro-1.16",               # 2026-09-26 mb_batch.sh: served 3, jackpots, add-a-ball to 4, drains 4-3-2-1, END (one ball left)
    "deadpool_le-1.14",                # 2026-09-26 mb_batch.sh: served 3, jackpots, add-a-ball to 4, drains 4-3-2-1, END (one ball left)
    "sword_of_rage_le-1.18",           # 2026-09-26 mb_batch.sh (SWELF: the rig's device table got its coils): served 3, jackpots, add-a-ball to 4, drains 4-3-2-1, END (one ball left)
    "rush_le-1.18",                    # 2026-09-26 mb_batch.sh (SWELF: the rig's device table got its coils): served 3, jackpots, add-a-ball to 4, drains 4-3-2-1, END (one ball left)
    "mando_le-1.44",                   # 2026-09-26 mb_batch.sh (SWELF: the rig's device table got its coils): served 3, jackpots, add-a-ball to 4, drains 4-3-2-1, END (one ball left)
    "iron_maiden_le-1.16",             # 2026-09-26 mb_batch.sh (SWELF: the rig's device table got its coils): served 3, jackpots, add-a-ball to 4, drains 4-3-2-1, END (one ball left)
    "guardians_le-1.14",               # 2026-09-26 mb_batch.sh (SWELF: the rig's device table got its coils): served 3, jackpots, add-a-ball to 4, drains 4-3-2-1, END (one ball left)
    "avengers_infinity_le-1.09",       # 2026-09-26 mb_batch.sh (SWELF: the rig's device table got its coils): served 3, jackpots, add-a-ball to 4, drains 4-3-2-1, END (one ball left)
    "stranger_things_le-1.12",         # 2026-09-26 mb_batch.sh (SWELF: the rig's device table got its coils): served 3, jackpots, add-a-ball to 4, drains 4-3-2-1, END (one ball left)
    "batman-1.13",                     # 2026-09-26 mb_batch.sh (SWELF: the rig's device table got its coils): served 3, jackpots, add-a-ball to 4, drains 4-3-2-1, END (one ball left)
    "aerosmith_le-1.15",               # 2026-09-26 mb_batch.sh (SWELF: the rig's device table got its coils): served 3, jackpots, add-a-ball to 4, drains 4-3-2-1, END (one ball left)
    "godzilla_le-1.16",                # 2026-09-26 mb_e2e.sh: the same on the Premium (David's card): served 3, jackpots, add-a-ball to 4, drains to 1, END (one ball left)
    "godzilla_le-1.17",   # PAD-2185 2026-12-16 rigbatch, the stock 1.17 card, hidden, muted: newbuild/mbjob.sh: 3 balls asked for, 3 in play, ball save 5 s serving, add-a-ball, MB TEST END (one ball left)
    "beatles-1.29",                    # 2026-09-26 mb_e2e.sh: the same on its switch shots (Target 1-4): served 3, jackpots, add-a-ball to 4, drains to 1, END (one ball left)
    "godzilla_pro-1.15",               # 2026-09-26 mb_e2e.sh: served 3 on the start, jackpots, add-a-ball to 4, drains 4-3-2-1, END (one ball left), then the game's own ball end
    "aerosmith-1.16",                    # PAD-420 2026-10-07 mb_job (stock card, hidden, muted): served 3, jackpots, add-a-ball to 4, drains 4-3-2-1, END (one ball left): counts [3, 4, 3, 2, 1]
    "aerosmith_le-1.16",                 # PAD-420 2026-10-07 mb_job (stock card, hidden, muted): served 3, jackpots, add-a-ball to 4, drains 4-3-2-1, END (one ball left): counts [3, 4, 3, 2, 1]
    "avengers_infinity_le-1.10",         # PAD-420 2026-10-07 mb_job (stock card, hidden, muted): served 3, jackpots, add-a-ball to 4, drains 4-3-2-1, END (one ball left): counts [3, 4, 3, 2, 1]
    "avengers_infinity_pro-1.10",        # PAD-420 2026-10-07 mb_job (stock card, hidden, muted): served 3, jackpots, add-a-ball to 4, drains 4-3-2-1, END (one ball left): counts [3, 4, 3, 2, 1]
    "deadpool_le-1.16",                  # PAD-420 2026-10-07 mb_job (stock card, hidden, muted): served 3, jackpots, add-a-ball to 4, drains 4-3-2-1, END (one ball left): counts [3, 4, 3, 2, 1]
    "dungeons_and_dragons_le-1.10",      # PAD-420 2026-10-07 mb_job (stock card, hidden, muted): served 3, jackpots, add-a-ball to 4, drains 4-3-2-1, END (one ball left): counts [3, 4, 3, 2, 1]
    "foo_fighters_pro-1.04",             # PAD-420 2026-10-07 mb_job (stock card, hidden, muted): served 3, jackpots, add-a-ball to 4, drains 4-3-2-1, END (one ball left): counts [3, 4, 3, 2, 1]
    "dungeons_and_dragons_pro-1.10",     # PAD-420 2026-10-07 mb_job (stock card, hidden, muted): served 3, jackpots, add-a-ball to 4, drains 4-3-2-1, END (one ball left): counts [3, 4, 3, 2, 1]
    "guardians_le-1.15",                 # PAD-420 2026-10-07 mb_job (stock card, hidden, muted): served 3, jackpots, add-a-ball to 4, drains 4-3-2-1, END (one ball left): counts [3, 4, 3, 2, 1]
    "guardians-1.15",                    # PAD-420 2026-10-07 mb_job (stock card, hidden, muted): served 3, jackpots, add-a-ball to 4, drains 4-3-2-1, END (one ball left): counts [3, 4, 3, 2, 1]
    "iron_maiden_le-1.18",               # PAD-420 2026-10-07 mb_job (stock card, hidden, muted): served 3, jackpots, add-a-ball to 4, drains 4-3-2-1, END (one ball left): counts [3, 4, 3, 2, 1]
    "iron_maiden_pro-1.18",              # PAD-420 2026-10-07 mb_job (stock card, hidden, muted): served 3, jackpots, add-a-ball to 4, drains 4-3-2-1, END (one ball left): counts [3, 4, 3, 2, 1]
    "james_bond_pro-1.06",               # PAD-420 2026-10-07 mb_job (stock card, hidden, muted): served 3, jackpots, add-a-ball to 4, drains 4-3-2-1, END (one ball left): counts [3, 4, 3, 2, 1]
    "jaws_pro-1.02",                     # PAD-420 2026-10-08 mb_job3 (stock card, hidden, muted; past Guided Setup, coins one at a time after the tech alerts): served 3, jackpots, add-a-ball to 4, drains 4-3-2-1, END (one ball left): counts [3, 4, 3, 2, 1]
    "john_wick_le-1.02",                 # PAD-420 2026-10-07 mb_job (stock card, hidden, muted): served 3, jackpots, add-a-ball to 4, drains 4-3-2-1, END (one ball left): counts [3, 4, 3, 2, 1]
    "john_wick_pro-1.02",                # PAD-420 2026-10-07 mb_job (stock card, hidden, muted): served 3, jackpots, add-a-ball to 4, drains 4-3-2-1, END (one ball left): counts [3, 4, 3, 2, 1]
    "jurassic_park_pro-1.16",            # PAD-420 2026-10-07 mb_job (stock card, hidden, muted): served 3, jackpots, add-a-ball to 4, drains 4-3-2-1, END (one ball left): counts [3, 4, 3, 2, 1]
    "king_kong_pro-0.97",                # PAD-420 2026-10-07 mb_job (stock card, hidden, muted): served 3, jackpots, add-a-ball to 4, drains 4-3-2-1, END (one ball left): counts [3, 4, 3, 2, 1]
    "mando_le-1.45",                     # PAD-420 2026-10-07 mb_job (stock card, hidden, muted): served 3, jackpots, add-a-ball to 4, drains 4-3-2-1, END (one ball left): counts [3, 4, 3, 2, 1]
    "mando_pro-1.45",                    # PAD-420 2026-10-07 mb_job (stock card, hidden, muted): served 3, jackpots, add-a-ball to 4, drains 4-3-2-1, END (one ball left): counts [3, 4, 3, 2, 1]
    "rush_le-1.19",                      # PAD-420 2026-10-07 mb_job (stock card, hidden, muted): served 3, jackpots, add-a-ball to 4, drains 4-3-2-1, END (one ball left): counts [3, 4, 3, 2, 1]
    "rush_pro-1.19",                     # PAD-420 2026-10-07 mb_job (stock card, hidden, muted): served 3, jackpots, add-a-ball to 4, drains 4-3-2-1, END (one ball left): counts [3, 4, 3, 2, 1]
    "star_wars_pro-1.31",                # PAD-420 2026-10-07 mb_job (stock card, hidden, muted): served 3, jackpots, add-a-ball to 4, drains 4-3-2-1, END (one ball left): counts [3, 4, 3, 2, 1]
    "stranger_things_le-1.13",           # PAD-420 2026-10-07 mb_job (stock card, hidden, muted): served 3, jackpots, add-a-ball to 4, drains 4-3-2-1, END (one ball left): counts [3, 4, 3, 2, 1]
    "sword_of_rage_le-1.19",             # PAD-420 2026-10-07 mb_job (stock card, hidden, muted): served 3, jackpots, add-a-ball to 4, drains 4-3-2-1, END (one ball left): counts [3, 4, 3, 2, 1]
    "sword_of_rage_pro-1.19",            # PAD-420 2026-10-07 mb_job (stock card, hidden, muted): served 3, jackpots, add-a-ball to 4, drains 4-3-2-1, END (one ball left): counts [3, 4, 3, 2, 1]
    "uncanny_xmen_pro-0.98",             # PAD-420 2026-10-07 mb_job (stock card, hidden, muted): served 3, jackpots, add-a-ball to 4, drains 4-3-2-1, END (one ball left): counts [3, 4, 3, 2, 1]
    "stranger_things-1.13",              # PAD-420 2026-10-07 mb_job (stock card, hidden, muted): served 3, jackpots, add-a-ball to 4, drains 4-3-2-1, END (one ball left): counts [3, 4, 3, 2, 1]
    "star_wars_le-1.31",                 # PAD-420 2026-10-07 mb_job (stock card, hidden, muted): served 3, jackpots, add-a-ball to 4, drains 4-3-2-1, END (one ball left): counts [3, 4, 3, 2, 1]
    "venom_pro-1.07",                    # PAD-420 2026-10-07 mb_job (stock card, hidden, muted): served 3, jackpots, add-a-ball to 4, drains 4-3-2-1, END (one ball left): counts [3, 4, 3, 2, 1]
    "batman-1.14",                       # PAD-420 2026-10-08 mb_job (stock card, hidden, muted; the port's 22 block lines in): served 3, jackpots, add-a-ball to 4, drains 4-3-2-1, END (one ball left): counts [3, 4, 3, 2, 1]
    "munsters_pro-1.28",                 # PAD-480 2026-10-14 mb_job (stock card, hidden, muted; pop bumpers tapped through the multiball, as balls in play hit them - its ball search wrote silent balls off): served 3, jackpots, add-a-ball to 4, drains 4-3-2-1, END (one ball left): counts [3, 4, 3, 2, 1]
    # PAD-1285 2026-11-14, the Spike 3 card (rig slot 85, hidden, muted, a mode file started on Top lane center x3 - three
    # Death Star hits start the game's own multiball): served 3 through the game's serve, the mode ran its 40 s (the game's
    # Orbits start refused meanwhile), drains 3-2-1, then "ours is over" at one ball
    "star_wars_elg-1.10/spike3",
    # PAD-1289 2026-11-15, Pokemon LE's Spike 3 card (rig slot 129, hidden, muted, s3proof.sh TITLE=pokemon_le PROOF=mb,
    # a mode file started on Berry target left x3): 3 balls asked for, served through the game's serve (trough 3/6),
    # 3 shots scored 6,000,000, balls in play 3 -> 2, the mode ended on its 40 s clock, then "ours is over" at one ball
    "pokemon_le-0.82/spike3",
    # PAD-1504 2026-11-22, Pokemon LE 0.87's Spike 3 card (rig slots 150-154, hidden, muted, the port carried from 0.82's,
    # s3proof.sh TITLE=pokemon_le PROOF=mb): MB TEST's 3 balls asked for and served through the game's serve, 3 in play,
    # 3 shots scored 6,000,000, balls in play 3 -> 2, the mode ended on its 40 s clock, then "ours is over" at one ball
    "pokemon_le-0.87/spike3",
    # PAD-1506 2026-11-24, Pokemon Pro 0.87's Spike 3 card (rig slot 173, hidden, muted, the port carried from the LE
    # 0.87's, s3proof.sh TITLE=pokemon_pro PROOF=mb): MB TEST on Berry target left x3, 3 balls asked for and served through
    # the game's serve, 3 shots scored 6,000,000, the mode ended on its 40 s clock, then "ours is over" at one ball
    "pokemon_pro-0.87/spike3",
    # PAD-2016 2026-12-09, Pokemon LE and Pro 0.88's Spike 3 cards (rig, hidden, muted, the ports carried from 0.87's,
    # PROOF=mb): MB TEST on Berry target left x3, 3 balls asked for and served through the game's serve, 3 shots scored
    # 6,000,000, the mode ended on its 40 s clock, then "ours is over" at one ball - on both builds
    "pokemon_le-0.88/spike3",
    "pokemon_pro-0.88/spike3",
    # PAD-1287 2026-11-15 (Spike 3 rig slot 37, hidden, muted): a mode.cfg `multiball 3 10` on three Tower target hits,
    # the game served to 3 balls in play (trough 3/6), 3 shots scored, counted 3 -> 2 -> 1 and gave its multiball back
    "walking_dead_remastered_le-0.92/spike3",
    # PAD-2204 2026-12-18, 0.95 (Spike 3 rig slot 6, hidden, muted, s3proof.sh PROOF=mb CFG=mb_wdr.cfg): MB TEST on three
    # Tower target hits had 3 balls in play, scored 3 shots, ran its 40 s, counted 3 -> 2 -> 1, "ours is over"
    "walking_dead_remastered_le-0.95/spike3",
    # PAD-2378 2026-12-24 (Spike 3 rig, hidden, muted, s3proof.sh PROOF=mb TITLE=ac_dc_remastered): MB TEST passed
    "ac_dc_remastered-0.87/spike3",
    # PAD-1288 2026-11-15 (Spike 3 rig slot 66, hidden, muted, s3proof.sh PROOF=mb TITLE=fallout_le): MB TEST on three
    # Junk target hits served 3 through the game's serve, scored 3 shots, ran its 40 s, drains 3-2-1, "ours is over"
    "fallout_le-0.82/spike3",
    "fallout_le-0.83/spike3",      # PAD-2204 2026-12-18 (slot 7, hidden, muted, s3proof.sh PROOF=mb): 3 balls asked, served by the game, "ours is over" at 1 ball
    # PAD-1290 2026-11-15, the Spike 3 card (rig slot 192, hidden, muted, s3proof.sh PROOF=mb, a mode file started on Right
    # target x3): "3 balls asked for (3 in play now) ... the game is serving" through the game's serve, the mode ran its
    # 40 s and scored 3 shots, then "ours is over (1 ball in play)"
    "star_wars_2025_le-0.96/spike3",
    "star_wars_2025_le-0.98/spike3",  # PAD-2204 2026-12-19 (slot 7, hidden, muted, s3proof.sh PROOF=mb): 3 balls asked, served by the game, "ours is over" at 1 ball
    "star_wars_2025_pro-0.84/spike3",    # PAD-1291 2026-11-15 (Spike 3 rig slot 240, hidden, muted): MB TEST served 3 balls through the game's serve, scored 3 shots (+6,000,000), "ours is over" at one ball
    "star_wars_2025_pro-0.98/spike3",  # PAD-2204 2026-12-19 (hidden, muted): MB TEST asked for 3 balls, 3 in play, 3 shots (+6,000,000), "ours is over" at 1 ball
    # PAD-1293 2026-11-16, Transformers LE 0.96 (Spike 3 rig slot 163, hidden, muted, s3proof.sh PROOF=mb
    # TITLE=transformers_mtmte_le): MB TEST on three Megatron target left hits, "3 balls asked for (3 in play now) ...
    # the game is serving", 3 shots scored, its 40 s clock ended it and "ours is over (1 ball in play)"
    "transformers_mtmte_le-0.96/spike3",
    # PAD-2204 2026-12-18, 1.00 (Spike 3 rig slot 7, hidden, muted, s3proof.sh PROOF=mb): MB TEST on three Megatron
    # target left hits had 3 balls in play, scored 3 shots, ran its 40 s and "ours is over (1 ball in play)"
    "transformers_mtmte_le-1.00/spike3",
})


def _multiball_route(sites):
    return all(n in sites for n in MULTIBALL_NEEDS)


def _multiball_cannot(key, label, sites=None):
    """The ``cannot`` entry for a multiball of the mode's own on build ``key`` (``<game>-<version>``),
    or () when it can: the port has the two sites and the build is proven."""
    if sites is not None and not _multiball_route(sites):
        return (("multiball", "The app has not found how %s serves extra balls, so a mode of yours "
                              "cannot be a multiball on it yet." % label),)
    if key in MULTIBALL_PROVEN:
        return ()
    return (("multiball", "The app has found how %s serves the balls of a multiball but has not yet "
                          "seen a mode of yours start one in the emulator, so a mode cannot be a "
                          "multiball here yet." % label),)


#: PAD-225: a ball save when a mode starts, with no multiball. The game's own one-ball saves (Godzilla's
#: Planet X hurry-up, its adjustment-timed mode-start save) go through the same framework call as its
#: multiballs, asking for no more balls than are in play (pad_mode_runtime.c pm_ball_save), so it needs
#: what a multiball needs. The builds where a mode file's `ball_save` line was seen in the emulator: the
#: game took the save, a drain inside it was served back with no end of ball, the mode scored on the
#: saved ball, and a drain after it ended the ball. Until a build is here the tab greys Ball save.
BALL_SAVE_PROVEN = frozenset({
    "metallica_spike-1.05",            # PAD-1555 2026-11-24 newbuild/bsjob.sh: ball save 10 s taken, the drain inside it served back, the next drains (a second ball out after the save) ended the ball; 1.04 the same in the run
    "dungeons_and_dragons_le-1.11",    # PAD-1555 2026-11-24 newbuild/bsjob.sh (rerun bs6, stock card, hidden, muted; the 1.10 control the same): ball save 10 s taken (the game is saving), the drain inside it served back, the third drain ended the ball; the earlier runs' missing END was those runs'
    "king_kong_le-1.00",               # PAD-1555 2026-11-24 newbuild/bsjob.sh (stock card, hidden, muted): ball save 10 s taken (the game is saving), the drain inside it served back, the next drain ended the ball: END (ball ended)
    "king_kong_le-1.01",               # PAD-1555 2026-11-24 newbuild/bsjob.sh (stock card, hidden, muted): ball save 10 s taken (the game is saving), the drain inside it served back, the next drain ended the ball: END (ball ended)
    "king_kong_pro-1.01",              # PAD-1555 2026-11-24 newbuild/bsjob.sh (stock card, hidden, muted): ball save 10 s taken (the game is saving), the drain inside it served back, the next drain ended the ball: END (ball ended)
    "avengers_infinity_le-1.12",       # PAD-1555 2026-11-24 newbuild/bsjob.sh (stock card, hidden, muted): ball save 10 s taken (the game is saving), the drain inside it served back, the next drain ended the ball: END (ball ended)
    "avengers_infinity_pro-1.12",      # PAD-1555 2026-11-24 newbuild/bsjob.sh (stock card, hidden, muted): ball save 10 s taken (the game is saving), the drain inside it served back, the next drain ended the ball: END (ball ended)
    "foo_fighters_le-1.05",            # PAD-1555 2026-11-24 newbuild/bsjob.sh (stock card, hidden, muted): ball save 10 s taken (the game is saving), the drain inside it served back, the next drain ended the ball: END (ball ended)
    "foo_fighters_pro-1.05",           # PAD-1555 2026-11-24 newbuild/bsjob.sh (stock card, hidden, muted): ball save 10 s taken (the game is saving), the drain inside it served back, the next drain ended the ball: END (ball ended)
    "dungeons_and_dragons_pro-1.11",   # PAD-1555 2026-11-24 newbuild/bsjob.sh (stock card, hidden, muted): ball save 10 s taken (the game is saving), the drain inside it served back, the next drain ended the ball: END (ball ended)
    "aerosmith_le-1.15",                # 2026-09-27 rigbatch bs_job.sh: saved drain served back, shots scored on it, next drain ended the ball; control without it ended on the first drain
    "avengers_infinity_le-1.09",        # 2026-09-27 rigbatch bs_job.sh: saved drain served back, shots scored on it, next drain ended the ball; control without it ended on the first drain
    "batman-1.13",                      # 2026-09-27 rigbatch bs_job.sh: saved drain served back, shots scored on it, next drain ended the ball; control without it ended on the first drain
    "beatles-1.29",                     # 2026-09-27 rigbatch bs_job.sh: saved drain served back, shots scored on it, next drain ended the ball; control without it ended on the first drain
    "deadpool_pro-1.16",                # 2026-09-27 rigbatch bs_job.sh: saved drain served back, shots scored on it, next drain ended the ball; control without it ended on the first drain
    "dungeons_and_dragons_le-1.00",     # 2026-09-27 rigbatch bs_job.sh: saved drain served back, shots scored on it, next drain ended the ball; control without it ended on the first drain
    "foo_fighters_le-1.04",             # 2026-09-27 rigbatch bs_job.sh: saved drain served back, shots scored on it, next drain ended the ball; control without it ended on the first drain
    "godzilla_pro-1.15",                # 2026-09-27 rigbatch bs_job.sh: saved drain served back, shots scored on it, next drain ended the ball; control without it ended on the first drain
    "godzilla_pro-1.16",                # 2026-09-27 rigbatch bs_job.sh: saved drain served back, shots scored on it, next drain ended the ball; control without it ended on the first drain
    "godzilla_pro-1.17",   # PAD-2185 2026-12-16 rigbatch, the stock 1.17 card, hidden, muted: newbuild/bsjob.sh: 10 s with 1 ball in play saving, a drain inside it served back, then BS TEST END (ball ended), 22 shots
    "guardians_le-1.14",                # 2026-09-27 rigbatch bs_job.sh: saved drain served back, shots scored on it, next drain ended the ball; control without it ended on the first drain
    "james_bond_60th_le-1.11",          # 2026-09-27 rigbatch bs_job.sh: saved drain served back, shots scored on it, next drain ended the ball; control without it ended on the first drain
    "james_bond_le-1.06",               # 2026-09-27 rigbatch bs_job.sh: saved drain served back, shots scored on it, next drain ended the ball; control without it ended on the first drain
    "jaws_le-1.02",                     # 2026-09-27 rigbatch bs_job.sh: saved drain served back, shots scored on it, next drain ended the ball; control without it ended on the first drain
    "john_wick_le-1.01",                # 2026-09-27 rigbatch bs_job.sh: saved drain served back, shots scored on it, next drain ended the ball; control without it ended on the first drain
    "jurassic_park_le-1.16",            # 2026-09-27 rigbatch bs_job.sh: saved drain served back, shots scored on it, next drain ended the ball; control without it ended on the first drain
    "jurassic_park_the_pin-1.05",       # 2026-09-27 rigbatch bs_job.sh: saved drain served back, shots scored on it, next drain ended the ball; control without it ended on the first drain
    "king_kong_le-0.97",                # 2026-09-27 rigbatch bs_job.sh: saved drain served back, shots scored on it, next drain ended the ball; control without it ended on the first drain
    "led_zeppelin_le-1.22",             # 2026-09-27 rigbatch bs_job.sh: saved drain served back, shots scored on it, next drain ended the ball; control without it ended on the first drain
    "led_zeppelin_pro-1.22",            # 2026-09-27 rigbatch bs_job.sh: saved drain served back, shots scored on it, next drain ended the ball; control without it ended on the first drain
    "mando_le-1.44",                    # 2026-09-27 rigbatch bs_job.sh: saved drain served back, shots scored on it, next drain ended the ball; control without it ended on the first drain
    "metallica_spike-1.03",             # 2026-09-27 rigbatch bs_job.sh: saved drain served back, shots scored on it, next drain ended the ball; control without it ended on the first drain
    "metallica_spike-1.04",             # 2026-10-01 PAD-306 bs_job flow (rig 3, stock card): saved drain served back, shots scored on it, next drain ended the ball; control without it ended on the first drain
    "munsters_le-1.28",                 # 2026-09-27 rigbatch bs_job.sh: saved drain served back, shots scored on it, next drain ended the ball; control without it ended on the first drain
    "rush_le-1.18",                     # 2026-09-27 rigbatch bs_job.sh: saved drain served back, shots scored on it, next drain ended the ball; control without it ended on the first drain
    "star_wars_elg-1.10",               # 2026-09-27 rigbatch bs_job.sh: saved drain served back, shots scored on it, next drain ended the ball; control without it ended on the first drain
    "star_wars_le-1.30",                # 2026-09-27 rigbatch bs_job.sh: saved drain served back, shots scored on it, next drain ended the ball; control without it ended on the first drain
    "stranger_things_le-1.12",          # 2026-09-27 rigbatch bs_job.sh: saved drain served back, shots scored on it, next drain ended the ball; control without it ended on the first drain
    "sword_of_rage_le-1.18",            # 2026-09-27 rigbatch bs_job.sh: saved drain served back, shots scored on it, next drain ended the ball; control without it ended on the first drain
    "turtles_pro-1.58",                 # 2026-09-27 rigbatch bs_job.sh: saved drain served back, shots scored on it, next drain ended the ball; control without it ended on the first drain
    "turtles_pro-1.59",                 # 2026-09-27 rigbatch bs_job.sh: saved drain served back, shots scored on it, next drain ended the ball; control without it ended on the first drain
    "uncanny_xmen_le-0.98",             # 2026-09-27 rigbatch bs_job.sh: saved drain served back, shots scored on it, next drain ended the ball; control without it ended on the first drain
    "aerosmith_le-1.16",                 # PAD-420 2026-10-07 bs_job (stock card, hidden, muted): the save taken, the drain inside it served back, the next drain ended the ball; no control run: END (ball ended): 8 shots, awarded 36000000
    "avengers_infinity_le-1.10",         # PAD-420 2026-10-07 bs_job (stock card, hidden, muted): the save taken, the drain inside it served back, the next drain ended the ball; no control run: END (ball ended): 3 shots, awarded 6000000
    "avengers_infinity_pro-1.10",        # PAD-420 2026-10-07 bs_job (stock card, hidden, muted): the save taken, the drain inside it served back, the next drain ended the ball; no control run: END (ball ended): 4 shots, awarded 10000000
    "iron_maiden_le-1.18",               # PAD-420 2026-10-07 bs_job (stock card, hidden, muted): the save taken, the drain inside it served back, the next drain ended the ball; no control run: END (ball ended): 4 shots, awarded 10000000
    "james_bond_pro-1.06",               # PAD-420 2026-10-07 bs_job (stock card, hidden, muted): the save taken, the drain inside it served back, the next drain ended the ball; no control run: END (ball ended): 4 shots, awarded 10000000
    "iron_maiden_pro-1.18",              # PAD-420 2026-10-07 bs_job (stock card, hidden, muted): the save taken, the drain inside it served back, the next drain ended the ball; no control run: END (ball ended): 4 shots, awarded 10000000
    "john_wick_le-1.02",                 # PAD-420 2026-10-07 bs_job (stock card, hidden, muted): the save taken, the drain inside it served back, the next drain ended the ball; no control run: END (ball ended): 4 shots, awarded 10000000
    "john_wick_pro-1.02",                # PAD-420 2026-10-07 bs_job (stock card, hidden, muted): the save taken, the drain inside it served back, the next drain ended the ball; no control run: END (ball ended): 4 shots, awarded 10000000
    "jurassic_park_pro-1.16",            # PAD-420 2026-10-07 bs_job (stock card, hidden, muted): the save taken, the drain inside it served back, the next drain ended the ball; no control run: END (ball ended): 4 shots, awarded 10000000
    "mando_le-1.45",                     # PAD-420 2026-10-07 bs_job (stock card, hidden, muted): the save taken, the drain inside it served back, the next drain ended the ball; no control run: END (ball ended): 4 shots, awarded 30000000
    "mando_pro-1.45",                    # PAD-420 2026-10-07 bs_job (stock card, hidden, muted): the save taken, the drain inside it served back, the next drain ended the ball; no control run: END (ball ended): 4 shots, awarded 30000000
    "munsters_pro-1.28",                 # PAD-420 2026-10-07 bs_job (stock card, hidden, muted): the save taken, the drain inside it served back, the next drain ended the ball; no control run: END (ball ended): 4 shots, awarded 10000000
    "rush_le-1.19",                      # PAD-420 2026-10-07 bs_job (stock card, hidden, muted): the save taken, the drain inside it served back, the next drain ended the ball; no control run: END (ball ended): 4 shots, awarded 10000000
    "rush_pro-1.19",                     # PAD-420 2026-10-07 bs_job (stock card, hidden, muted): the save taken, the drain inside it served back, the next drain ended the ball; no control run: END (ball ended): 4 shots, awarded 10000000
    "star_wars_le-1.31",                 # PAD-420 2026-10-07 bs_job (stock card, hidden, muted): the save taken, the drain inside it served back, the next drain ended the ball; no control run: END (ball ended): 4 shots, awarded 10000000
    "star_wars_pro-1.31",                # PAD-420 2026-10-07 bs_job (stock card, hidden, muted): the save taken, the drain inside it served back, the next drain ended the ball; no control run: END (ball ended): 4 shots, awarded 10000000
    "stranger_things-1.13",              # PAD-420 2026-10-07 bs_job (stock card, hidden, muted): the save taken, the drain inside it served back, the next drain ended the ball; no control run: END (ball ended): 4 shots, awarded 10000000
    "stranger_things_le-1.13",           # PAD-420 2026-10-07 bs_job (stock card, hidden, muted): the save taken, the drain inside it served back, the next drain ended the ball; no control run: END (ball ended): 4 shots, awarded 10000000
    "sword_of_rage_le-1.19",             # PAD-420 2026-10-07 bs_job (stock card, hidden, muted): the save taken, the drain inside it served back, the next drain ended the ball; no control run: END (ball ended): 4 shots, awarded 10000000
    "uncanny_xmen_pro-0.98",             # PAD-420 2026-10-07 bs_job (stock card, hidden, muted): the save taken, the drain inside it served back, the next drain ended the ball; no control run: END (ball ended): 4 shots, awarded 10000000
    "sword_of_rage_pro-1.19",            # PAD-420 2026-10-07 bs_job (stock card, hidden, muted): the save taken, the drain inside it served back, the next drain ended the ball; no control run: END (ball ended): 4 shots, awarded 10000000
    "aerosmith-1.16",                    # PAD-420 2026-10-07 bs_job (stock card, hidden, muted): the save taken, the drain inside it served back, the next drain ended the ball; no control run: END (ball ended): 4 shots, awarded 10000000
    "deadpool_le-1.16",                  # PAD-420 2026-10-07 bs_job (stock card, hidden, muted): the save taken, the drain inside it served back, the next drain ended the ball; no control run: END (ball ended): 2 shots, awarded 3000000
    "dungeons_and_dragons_le-1.10",      # PAD-420 2026-10-07 bs_job (stock card, hidden, muted): the save taken, the drain inside it served back, the next drain ended the ball; no control run: END (ball ended): 4 shots, awarded 10000000
    "foo_fighters_pro-1.04",             # PAD-420 2026-10-07 bs_job (stock card, hidden, muted): the save taken, the drain inside it served back, the next drain ended the ball; no control run: END (ball ended): 4 shots, awarded 10000000
    "guardians-1.15",                    # PAD-420 2026-10-07 bs_job (stock card, hidden, muted): the save taken, the drain inside it served back, the next drain ended the ball; no control run: END (ball ended): 4 shots, awarded 10000000
    "king_kong_pro-0.97",                # PAD-420 2026-10-07 bs_job (stock card, hidden, muted): the save taken, the drain inside it served back, the next drain ended the ball; no control run: END (ball ended): 4 shots, awarded 10000000
    "venom_pro-1.07",                    # PAD-420 2026-10-07 bs_job (stock card, hidden, muted): the save taken, the drain inside it served back, the next drain ended the ball; no control run: END (ball ended): 8 shots, awarded 36000000
    "dungeons_and_dragons_pro-1.10",     # PAD-420 2026-10-07 bs_job (stock card, hidden, muted): the save taken, the drain inside it served back, the next drain ended the ball; no control run: END (ball ended): 4 shots, awarded 10000000
    "godzilla_le-1.16",                  # PAD-420 2026-10-07 bs_job (stock card, hidden, muted; jackpots from its own check): the save taken, the drain inside it served back, the next drain ended the ball; no control run: END (ball ended): 3 shots, awarded 6000000
    "godzilla_le-1.17",   # PAD-2185 2026-12-16 rigbatch, the stock 1.17 card, hidden, muted: newbuild/bsjob.sh: 10 s with 1 ball in play saving, a drain inside it served back, then BS TEST END (ball ended), 22 shots
    "guardians_le-1.15",                 # PAD-420 2026-10-07 bs_job (stock card, hidden, muted; orbit jackpots, not drop targets): the save taken, the drain inside it served back, the next drain ended the ball; no control run: END (ball ended): 2 shots, awarded 3000000
    "venom_le-1.07",                     # PAD-420 2026-10-07 bs_job (stock card, hidden, muted; jackpots from its own check, NOPF: pressing every switch starts its own multiball): the save taken, the drain inside it served back, the next drain ended the ball; no control run: END (ball ended): 8 shots, awarded 36000000
    "batman-1.14",                       # PAD-420 2026-10-08 bs_job (stock card, hidden, muted; jackpot presses only, NOPF - its VUK and eject switches left alone): the save taken, the drain inside it served back (auto-launched), shots scored on it, the next drain ended the ball: END (ball ended): 14 shots, awarded 105000000
    "elvira3-1.13",                      # PAD-420 2026-10-08 bs_job (stock card, hidden, muted; fresh NVRAM, coins one at a time): the save taken, the drain inside it served back, the next drain ended the ball; no control run: END (ball ended): 4 shots, awarded 10000000
    "jaws_pro-1.02",                     # PAD-420 2026-10-08 bs_job2 (stock card, hidden, muted; past Guided Setup, coins one at a time after the tech alerts): the save taken, the drain inside it served back, the next drain ended the ball; no control run: END (ball ended): 3 shots, awarded 6000000
    "deadpool_le-1.14",                  # PAD-589 2026-10-15 bs_job (stock card, hidden, muted): the save taken, the drain inside it served back, the next drain ended the ball; no control run: END (ball ended): 2 shots, awarded 3000000
    "iron_maiden_le-1.16",               # PAD-589 2026-10-15 bs_job (stock card, hidden, muted): the save taken, the drain inside it served back, the next drain ended the ball; no control run: END (ball ended): 4 shots, awarded 10000000
    "turtles_le-1.59",                   # PAD-420 2026-10-08 bs_job3 (stock card, hidden, muted, fresh NVRAM; the rig's van stocked with two balls - PAD_BALL_VAN_STOCK=2: the TMNT LE has 8, and the game serves a saved ball from the van): the save taken, the drain inside it served back, the next drain ended the ball; no control run: END (ball ended): 4 shots, awarded 10000000
    # PAD-1286 2026-11-15 (Spike 3 rig slots 88/89, hidden, muted, C:/tmp/PAD-1286 play_bs.sh; the rig's trough
    # turned round at the game's first eject retry, so one ball in play): SAVE TEST's 15 s save taken through
    # multiball_serve, the drain 3 s in served back (eject + auto plunger), 3 shots scored 6,000,000 on that ball, the
    # drain after the save ended it; the control without ball_save ended the ball on its first drain
    "star_wars_elg-1.10/spike3",
    # PAD-1289 2026-11-15, Pokemon LE's Spike 3 card (rig slot 129, hidden, muted, s3proof.sh TITLE=pokemon_le
    # PROOF=ballsave): SAVE TEST's 15 s save taken through multiball_serve, the drain 3 s in served back (trough eject +
    # auto plunger), 3 shots scored 6,000,000 on that ball, the drain after the save ended it; SAVE CONTROL (no
    # ball_save) ended the ball on its first drain, 5.9 s in
    "pokemon_le-0.82/spike3",
    # PAD-1504 2026-11-22, Pokemon LE 0.87's Spike 3 card (rig slots 150-154, hidden, muted, the port carried from 0.82's,
    # PROOF=ballsave): SAVE TEST's 15 s save taken, the drain inside it served back (trough eject + auto plunger), 3 shots
    # scored 6,000,000 on that ball, the drain after the save ended it; SAVE CONTROL ended the ball on its first drain, 5.9 s in
    "pokemon_le-0.87/spike3",
    # PAD-1506 2026-11-24, Pokemon Pro 0.87's Spike 3 card (rig slots 171/172, hidden, muted, PROOF=ballsave): SAVE TEST's
    # 15 s save taken, the drain inside it served back (trough eject 1 s later, auto plunger), 3 shots scored 6,000,000 on
    # that ball, the drain after the save ended it; SAVE CONTROL ended the ball on its first drain, 5.9 s in
    "pokemon_pro-0.87/spike3",
    # PAD-2016 2026-12-09, Pokemon LE and Pro 0.88's Spike 3 cards (rig, hidden, muted, PROOF=ballsave): on each, SAVE
    # TEST's 15 s save taken, the drain inside it served back (trough eject, auto plunger 1 s later), 3 shots scored
    # 6,000,000 on that ball, the drain after the save ended it; SAVE CONTROL ended the ball on its first drain, 5.9 s in
    "pokemon_le-0.88/spike3",
    "pokemon_pro-0.88/spike3",
    # PAD-1288 2026-11-15 (Spike 3 rig slots 64/65, hidden, muted, s3proof.sh PROOF=ballsave TITLE=fallout_le): SAVE
    # TEST's 15 s save taken, the drain inside it served back (eject + auto plunger 1 s later), 3 shots scored 6,000,000
    # on that ball, the drain after the save ended it; the control without ball_save ended on its first drain, 5.9 s in
    "fallout_le-0.82/spike3",
    "fallout_le-0.83/spike3",      # PAD-2204 2026-12-18 (slot 9/7, hidden, muted): SAVE TEST's 15 s save; the drain inside it served (ejected, auto plunged); the control ended on its first drain, 5.8 s in
    # PAD-1290 2026-11-15 (Spike 3 rig slots 190/191, hidden, muted, s3proof.sh PROOF=ballsave): SAVE TEST's 15 s save taken
    # ("the game is saving"), the drain inside it served back (trough eject + auto plunger), 3 shots scored 6,000,000 on
    # that ball and the drain after the save ended it; SAVE CONTROL (no ball_save) ended the ball on its first drain, 5.8 s in
    "star_wars_2025_le-0.96/spike3",
    "star_wars_2025_le-0.98/spike3",  # PAD-2204 2026-12-19 (slot 8, hidden, muted): SAVE TEST's 15 s save, the game saving; the control ended on its first drain, 5.8 s in
    "star_wars_2025_pro-0.84/spike3",    # PAD-1291 2026-11-15 (Spike 3 rig slot 241, hidden, muted): SAVE TEST's 15 s save, the drain inside it served back (eject, auto plunger), 3 shots +6,000,000 on that ball, the drain after it ended the ball; SAVE CONTROL ended on its first drain (6 s)
    "star_wars_2025_pro-0.98/spike3",  # PAD-2204 2026-12-19 (hidden, muted): SAVE TEST's 15 s save, the drain inside it served back, 3 shots (+6,000,000); the control ended on its first drain
    # PAD-1292 2026-11-15, Walking Dead Remastered LE 0.92 (Spike 3 rig slot 93, hidden, muted, s3proof.sh
    # PROOF=ballsave CFG=save_wdr.cfg / savectl_wdr.cfg): SAVE TEST's 15 s save taken ("the game is saving"), the drain
    # inside it served back (eject + auto plunger), 3 shots scored 6,000,000 on that ball, the drain after the save
    # ended it; the control without ball_save ended the ball on its first drain
    "walking_dead_remastered_le-0.92/spike3",
    # PAD-2204 2026-12-18, 0.95 (slot 6, save_wdr.cfg / savectl_wdr.cfg): the drain inside the 15 s save served back
    # (eject + auto plunger), 3 shots scored 6,000,000, the drain after it ended the ball; the control ended on its first
    "walking_dead_remastered_le-0.95/spike3",
    # PAD-2378 2026-12-24 (Spike 3 rig, hidden, muted, s3proof.sh PROOF=ballsave TITLE=ac_dc_remastered): SAVE TEST's
    # drain inside the save was served back, and the control without a save ended its ball on the first drain
    "ac_dc_remastered-0.87/spike3",
    # PAD-1293 2026-11-16, Transformers LE 0.96 (Spike 3 rig slots 161/162, hidden, muted, s3proof.sh PROOF=ballsave
    # TITLE=transformers_mtmte_le): SAVE TEST's 15 s save taken, the drain inside it served back (trough eject + auto
    # plunger), 3 shots scored 6,000,000 on that ball, the drain after the save ended it; SAVE CONTROL (no ball_save)
    # ended the ball on its first drain, 5.9 s in
    "transformers_mtmte_le-0.96/spike3",
})


def _ball_save_cannot(key, label, sites=None):
    """The ``cannot`` entry for a mode's own ball save on build ``key``, or () when it can."""
    if sites is not None and not _multiball_route(sites):
        return (("ball_save", "The app has not found how %s saves a ball, so a mode of yours "
                              "cannot give a ball save on it yet." % label),)
    if key in BALL_SAVE_PROVEN:
        return ()
    return (("ball_save", "The app has found how %s saves a ball but has not yet seen a mode of "
                          "yours give a ball save in the emulator, so it cannot here yet." % label),)


#: PAD-381: holding the ball on the playfield magnet. What pad_mode_runtime.c's coils_arm needs from a port
#: before it arms pm_magnet_grab - (sites, values, texts) - with ``value magnet_shot``, the shot whose hit is the
#: ball over the magnet, which mode_file.c's ``magnet`` line grabs on. A mode only asks for a time: the runtime
#: clamps it to MAGNET_MIN_MS..MAGNET_MAX_MS, takes the powers from the operator's magnet settings, and holds
#: its own limits (MODE_SDK.md "The magnet").
MAGNET_NEEDS = (("coil_fire", "adjustment", "proc_exists", "magnet_get"), ("magnet_dev", "magnet_shot"),
                ("magnet_procs",))
MAGNET_MIN_MS = 100                    # pad_mode_runtime.c MAGNET_MIN_MS / MAGNET_MAX_MS (a test holds them equal)
MAGNET_MAX_MS = 5000
#: The builds where a mode file's ``magnet`` line was seen hold the ball in the emulator: the Godzilla target's
#: hit while the mode ran gave ONE magnet command of the operator's powers ([coildrive] on the magnet), and it
#: ended at its time. Until a build is here the tab greys Magnet.
MAGNET_PROVEN = frozenset({
    "dungeons_and_dragons_le-1.11",    # PAD-1555 2026-11-24 newbuild/magnetjob.sh (stock card, hidden, muted, PAD_COIL_PROBE=1): `magnet 2000` on the Bottom Right Orbit Opto (87): two hits, two grabs, node 9 coil 2 pulse 255 for 60 ms then held, as 1.10 in the same run
    "dungeons_and_dragons_pro-1.11",   # PAD-1555 2026-11-24 newbuild/magnetjob.sh: the same on its Bottom Right Orbit Opto (84): two grabs, node 9 coil 2 driven
    "godzilla_pro-1.16",               # 2026-10-05 rig 1, the stock card: the starting hit grabbed 2000 ms (255 for 350, then 50 for 1650, [coildrive] node 9 coil 6, held to its end), a hit mid-grab refused with no OFF from the game, a grab 6 s later held to its end, a mode stop let go 565 ms early, a drain mid-grab: the game ended the grab's process and the magnet went off 798 ms early, no abort
    "godzilla_pro-1.17",               # PAD-2185 2026-12-16 rig, the stock 1.17 card, hidden, muted, PAD_COIL_PROBE=1: the Godzilla target hit grabbed 2000 ms (255 for 350, then 50 for 1650, [coildrive] node 9 coil 6, let go when its time ran out); a hit 2 s later refused (the last grab ended less than 3 s ago)
    "godzilla_le-1.16",                # 2026-10-05 rig 1, the stock Premium/LE card: the same (held 2000 to its end, mode stop 584 ms early, drain 782 ms early, no abort); and the first hit started a magnet process of the game's, which the grab stood aside for
    "godzilla_le-1.17",                # PAD-2185 2026-12-16 rigbatch, the stock 1.17 card, hidden, muted, PAD_COIL_PROBE=1, six magnet shots: the game's own magnet took the first four (the grab stood aside, as on 1.16), the fifth held 2000 ms (255 for 350, then 50 for 1650, one command) to its end, a sixth 2 s later refused
    "godzilla_pro-1.15",               # PAD-394 2026-10-05 rig 2, the stock card: two grabs held to their end (255 for 350, then 50 for 1650, [coildrive] node 9 coil 6, the game's OFF 2017 / 2000 ms on), a hit 1 s in refused with no OFF from the game, a mode stop let go 115 ms early, no abort
    "jurassic_park_le-1.16",           # PAD-420 2026-10-08 magnet_job (stock card on its slot's own NVRAM, hidden, muted): the T-Rex mouth magnet (held coil trex_magnet, text magnet_coil); the Left ramp enter opto's hit started the mode and grabbed 2000 ms (255 for 300, then 128 for 1700, [coildrive] node 9 coil 7, the game's OFF 2010 ms on), a hit 6 s later grabbed again and a mode stop 1.4 s in let go (OFF, 635 ms of the command left); nothing else of the game's on the coil while it held; no abort
    "james_bond_le-1.06",              # PAD-420 2026-10-08 magnet_job (stock card on its slot's own NVRAM, hidden, muted): the jet pack magnet (held coil jet_pack_magnet, text magnet_coil); the Tank hood target's hit started the mode and grabbed 2000 ms (255 for 1000, then 15 for 1000, [coildrive] node 9 coil 0, ended by the board), a hit 6 s later grabbed again and a mode stop 1.3 s in let go (OFF, 734 ms of the command left); nothing else of the game's on the coil while it held; no abort
    "dungeons_and_dragons_pro-1.10",   # PAD-420 2026-10-08 magnet_job (stock card on its slot's own NVRAM, hidden, muted): the magnet (held coil magnet_hold, its cmagnet's grab: 255 for 64 ms then 128, at most 864 ms) on the bottom right orbit opto, 24.5 px away: two hits, two grabs, each ONE command of ours on node 9 coil 2 and nothing of the game's on it while it held; both ran their 864 ms (the second ended before the mode stop 1 s in); no abort
    "dungeons_and_dragons_le-1.10",    # PAD-420 2026-10-08 magnet_job (stock card on its slot's own NVRAM, hidden, muted): the magnet (held coil magnet_hold, its cmagnet's grab: 255 for 64 ms then 128, at most 864 ms) on the bottom right orbit opto, 24.5 px away: two hits, two grabs, each ONE command of ours on node 9 coil 2 and nothing of the game's on it while it held; both ran their 864 ms (the second ended before the mode stop 1 s in); no abort
    "mando_le-1.45",                   # PAD-420 2026-10-08 magnet_job (stock card on its slot's own NVRAM, hidden, muted): the Child magnet (held coil magnet_hold, its cthe_child_magnet grab: 255 for 800 ms then 20) on the Child opto (the switch named for it): the hit started the mode and grabbed 2000 ms (ONE command of ours on node 9 coil 7, ended by the board), a hit 6 s later grabbed again and a mode stop 1.4 s in let go; nothing of the game's on the coil while it held; no abort
    "uncanny_xmen_le-0.98",            # PAD-420 2026-10-08 magnet_job2 (stock card, fresh NVRAM, hidden, muted): the magnet (held coil magnet_hold) on the Right ramp tgt (the switch nearest it on the playfield picture, 67 px): the hit started the mode and grabbed 2000 ms (ONE command of ours on node 9 coil 0, 255 for 1000 ms then 82, ended by the board), a hit 6 s later grabbed again and a mode stop 1.4 s in let go; nothing of the game's on the coil while it held; no abort
    "uncanny_xmen_pro-0.98",           # PAD-420 2026-10-08 magnet_job2 (stock card, hidden, muted): the magnet (held coil magnet_hold) on the Right ramp tgt, as the LE: the hit started the mode and grabbed its own longest 1200 ms (ONE command of ours on node 9 coil 0, ended by the board), a hit 6 s later grabbed again and a mode stop 1.0 s in (STOP_IN 0.4: its 1200 ms ends before the 1 s stop of the first run) let go; nothing of the game's on the coil while it held; no abort
    "beatles-1.29",                    # PAD-420 2026-10-08 magnet_job2 (stock card, hidden, muted; SETTLE 25 s past the game's ball-start magnet release): the top magnet (held coil magnet_top) on the Top magnet opto (25 px from it; its own switch line, flags 0x1400 as the standups'): the hit started the mode and grabbed 2000 ms (ONE command of ours on node 9 coil 6, 190 for 1000 ms then 22, ended by the board), a hit 6 s later grabbed again and a mode stop 1.5 s in let go; nothing of the game's on the coil while it held; no abort
    "rush_le-1.19",                    # PAD-420 2026-10-08 magnet_job2 (stock card, hidden, muted): the Time Machine magnet (held coil magnet_hold, the game's own grab 255/80 then 100) on the Lift ramp opto (the shot the game's own magnet answers, seen in the magnet census): the hit started the mode and grabbed 2000 ms (ONE command of ours on node 9 coil 7, ended by the board), a hit 6 s later grabbed again and a mode stop 1.5 s in let go; nothing of the game's on the coil while it held; no abort
})


def _magnet_shot_name(port):
    """The name of the port's shot the magnet sits at (``value magnet_shot``), or "" when it has none."""
    mask = port["value"].get("magnet_shot", 0) if port else 0
    if not mask:
        return ""
    return next((name for name, m in port["shot"] if m == mask), "") or next(   # PAD-420: shots from switches
        (name for _sw, m, name in port.get("switch", ()) if m == mask), "")


#: PAD-420: a coil held by its BOARD ADDRESS (pad_mode_runtime.c "held coils on every generation"): the framework's
#: coil call and its coil table, the process calls, and per coil `text <name>_drive <node> <coil> <pulse power>
#: <pulse ms> <hold power> [<longest ms>]` (the game's own hold command for that coil; an `a<id>` is the operator's
#: adjustment; the last, when there, the longest ONE command of the game's own on it, which a hold never exceeds).
COIL_ROUTE_NEEDS = (("coil_fire", "proc_exists", "proc_create", "proc_sleep"), ("coil_table", "coil_count"),
                    ("magnet_proc",))


def _drive_ok(port, name):
    """Does the port hold coil `name` by its board address: a parseable `<name>_drive` line and the calls and the
    coil table the runtime needs for it?"""
    if not port:
        return False
    sites, data, values = COIL_ROUTE_NEEDS
    words = port["text"].get("%s_drive" % name, "").split("#")[0].split()
    if len(words) not in (5, 6) or not all(re.fullmatch(r"a?\d+", w) for w in words[:5]) \
            or any(w.startswith("a") for w in words[:2]) \
            or (len(words) == 6 and not (words[5].isdigit() and int(words[5]) >= COIL_MIN_MS)):
        return False
    return (all(n in port["site"] for n in sites) and all(port["data"].get(n) for n in data)
            and all(n in port["value"] for n in values))


def _magnet_ports(port):
    """Does the port name the magnet the runtime can hold: Godzilla's ControlCoil route, or by its board address
    (PAD-420), or (PAD-420) one of its held coils, `text magnet_coil <name>` (King Kong's spider_magnet: one coil,
    one set of limits, for Magnet and Mechanisms alike)?"""
    if not port:
        return False
    alias = port["text"].get("magnet_coil", "").split("#")[0].strip()
    if alias:
        return any(name == alias for name, _l in _held_coils(port))
    sites, values, texts = MAGNET_NEEDS
    route0 = (all(n in port["site"] for n in sites) and all(n in port["value"] for n in values)
              and all(port["text"].get(n) for n in texts))
    return route0 or _drive_ok(port, "magnet")


#: PAD-475: the newest builds whose magnet a mode cannot hold because of the GAME (PAD-420's magnet census, runs
#: 18-22): key -> (how, the magnet, where). "shot": the game drives the magnet itself at the shot it sits at, so a
#: mode's grab there always gives way to the game's ("the game wants it" / a command of the game's own on the coil
#: while ours held) - safe, but never a clean hold. "feature": the game uses it only inside a feature of its own,
#: never on a single switch press or at a ball's start, and it has no place on the playfield picture, so there is no
#: shot to grab on. "player": the player's own magnet (a magna-save: the button fires it while it is lit). The tab
#: says these in grey (TitleProfile.limits), not yellow.
MAGNET_GAME_LIMIT = {
    "aerosmith-1.16": ("shot", "toy box magnet", "the toy box"),
    "aerosmith_le-1.16": ("shot", "toy box magnet", "the toy box"),
    "avengers_infinity_le-1.10": ("shot", "tower magnet", "the tower optos"),
    "avengers_infinity_pro-1.10": ("shot", "tower magnet", "the tower optos"),
    "king_kong_le-0.97": ("shot", "spider magnet", "the pit targets"),      # 4 x 20 ms pulses on a pit target hit
    "king_kong_pro-0.97": ("shot", "spider magnet", "the pit targets"),
    "munsters_le-1.28": ("shot", "magnet", "the Herman opto"),             # census 2: the game pulses it there
    "munsters_pro-1.28": ("shot", "magnet", "the Herman opto"),
    "batman-1.14": ("shot", "magnet", "the Bat Phone Target"),             # and Joker target 1, nearest on the picture
    "rush_pro-1.19": ("shot", "Time Machine magnet", "the Center ramp opto"),   # a retry 30 s into the ball met the same
    "led_zeppelin_le-1.22": ("shot", "Electric Magic magnet", "the spinner"),   # an OFF 1 ms after our grab: it keeps
    #                                                                             the magnet off outside its feature
    # PAD-475 walk (8 rounds of every playfield switch, scoops held): the TOP MAGNET (9:6) only ever in the game's own
    # center drop target sequence - drop target DOWN (8:7), magnet 255 for 1000 ms, drop target UP (8:6), magnet 20 ms
    # - twice, seconds after an Orb standup hit (the LE the same, and a 10-on / 90-off pulse train with other coils
    # after one); the magnet catches a ball only while the game has the target down
    "guardians-1.15": ("feature", "top magnet", ""),
    "guardians_le-1.15": ("feature", "top magnet", ""),
    # PAD-475 walk: 255 for 3000 ms on 9:7 twice, each 0.4 s after the magna-save button (34) - the player's own
    "sword_of_rage_le-1.19": ("player", "magna-save magnet", ""),          # magnet; only OFFs while it is not lit
    "sword_of_rage_pro-1.19": ("player", "magna-save magnet", ""),
    # a feature's process (0x129860). PAD-475 walk: on the Pro, an Upper lock hit started it - the PIZZA MOTOR (9:5) on
    # for 30 s, the trough serving (8:1), the upper left flipper held, and the PIZZA MAGNET (9:6) 255 for 1200 / 2400 ms
    # then 128 for 4 s; the LE's 8 rounds (~200 shots) never met it
    "turtles_le-1.59": ("feature", "pizza magnet", ""),
    "turtles_pro-1.59": ("feature", "pizza magnet", ""),
    # PAD-475 walk: OVERLORD MAGNET (9:0; group 8 = node 9) 255 for 120 ms, OVERLORD HIT (9:1), then 90 ms, ~300 ms
    # after an Overlord opto / hit target press (2 of 16) - the census's single presses never met it
    "foo_fighters_le-1.04": ("shot", "Overlord magnet", "the Overlord"),
    # PAD-1555: Stern's November 2026 builds of the same machines - the same rules for their magnets as the earlier
    # build's (each a rules update on the same playfield: King Kong 1.01 the "Holiday Hotfix")
    "avengers_infinity_le-1.12": ("shot", "tower magnet", "the tower optos"),
    "avengers_infinity_pro-1.12": ("shot", "tower magnet", "the tower optos"),
    "king_kong_le-1.00": ("shot", "spider magnet", "the pit targets"),
    "king_kong_le-1.01": ("shot", "spider magnet", "the pit targets"),
    "king_kong_pro-1.01": ("shot", "spider magnet", "the pit targets"),
    "foo_fighters_le-1.05": ("shot", "Overlord magnet", "the Overlord"),
}


def _magnet_cannot(key, label, port=None):
    """The ``cannot`` entry for holding the ball on the magnet on build ``key``, or () when it can: the port
    names the magnet's calls, its device or its board address, and its shot, and the build is proven."""
    if key in MAGNET_GAME_LIMIT and key not in MAGNET_PROVEN:       # PAD-475: the game's own limit
        how, magnet, where = MAGNET_GAME_LIMIT[key]
        if how == "shot":
            return (("magnet", "%s uses its %s itself at the shot it sits at (%s), so a hold of a mode's there "
                               "would always give way to the game's: a mode of yours cannot hold the ball on it."
                     % (label, magnet, where)),)
        if how == "player":
            return (("magnet", "%s gives its %s to the player: the button fires it while it is lit, so a mode of yours "
                               "cannot hold the ball on it." % (label, magnet)),)
        return (("magnet", "%s uses its %s only inside a feature of its own, never at a shot of its own, so "
                           "there is no shot where a mode of yours could hold the ball on it." % (label, magnet)),)
    if not port or not (_magnet_ports(port) and _magnet_shot_name(port)):
        return (("magnet", "The app has not found how %s drives its magnet, so a mode of yours cannot "
                           "hold the ball on it." % label),)
    if key in MAGNET_PROVEN:
        return ()
    return (("magnet", "The app has found how %s drives its magnet but has not yet seen a mode of yours "
                       "hold the ball on it in the emulator, so it cannot here yet." % label),)


#: PAD-381: a ball held in the scoop for the mode, then kicked out by the game as always. What
#: pad_mode_runtime.c's scoop_arm needs - (sites, data, values): the game's handler for the scoop's ball
#: device, the pointer to it in the device's record (swapped for a wrapper), and the event a settled ball
#: is held in. The kick-out is never the mode's: nothing here fires a coil (MODE_SDK.md "The scoop").
SCOOP_NEEDS = (("scoop_handler", "proc_sleep"), ("scoop_slot",), ("scoop_event",))
SCOOP_MIN_MS = 100                     # pad_mode_runtime.c SCOOP_MIN_MS / SCOOP_MAX_MS (a test holds them equal)
SCOOP_MAX_MS = 10000
#: The builds where a mode file's ``scoop_hold`` line was seen in the emulator: a ball that settled while the
#: mode ran was held its time and then kicked out by the game (its own 64 ms kick), the same landing with no
#: mode was kicked at the game's own time, and the mode ending let it go at once.
SCOOP_PROVEN = frozenset({
    "godzilla_pro-1.16",               # 2026-10-05 rig 1, the stock card: no mode, kicked 1782 ms after landing; scoop_hold 4000, 5776 ms (held 4016); the mode stopped 1.5 s in, let go then (2998 ms); no abort
    "godzilla_pro-1.17",   # PAD-2185 2026-12-16 rigbatch, the stock 1.17 card, hidden, muted: newbuild/scoopjob.sh: a ball settled, held 4000 ms, let go after 4009-4010 ms, then the kick (node 8 coil 8, 255/255 for 60 ms)
    "godzilla_le-1.16",                # 2026-10-05 rig 1, the stock Premium/LE card: 1785 / 5770 (held 4016) / let go at the mode's end (2591 ms); a TILT during a 10 s hold ended the ball, the hold let go and the game kicked the ball out, no abort
    "godzilla_le-1.17",   # PAD-2185 2026-12-16 rigbatch, the stock 1.17 card, hidden, muted: newbuild/scoopjob.sh: a ball settled, held 4000 ms, let go after 4009-4010 ms, then the kick (node 8 coil 8, 255/255 for 60 ms)
    "godzilla_pro-1.15",               # PAD-394 2026-10-05 rig 2, the stock card: no mode, kicked 1829 ms after landing; scoop_hold 4000, 5850 ms (held 4016); the mode stopped 3 s into a hold, let go then (the kick 912 ms later); after the mode ended, 1832 ms; no abort
    "avengers_infinity_le-1.10",       # PAD-420 2026-10-07 the mechanisms helper's run (stock card, hidden, muted): no mode, kicked 1988 ms after landing; scoop_hold 4000, 6003 ms (held 4016); the mode stopped 2.5 s into a hold, kicked 1149 ms later; after the mode, 1986 ms ([coildrive] node 8 coil 7, 200 for 60 ms); no abort
    "dungeons_and_dragons_le-1.10",    # PAD-420 2026-10-07 the mechanisms helper's run (stock card, hidden, muted): its handler takes the event in its second argument (value scoop_event_arg 1): no mode, 1674 ms; scoop_hold 4000, 5698 ms (held 4016); a mode stop 2.5 s in, kicked 996 ms later; after, 1677 ms ([coildrive] node 8 coil 8, 140 for 60 ms); no abort
    "guardians_le-1.15",               # PAD-420 2026-10-07 the mechanisms helper's run (stock card, hidden, muted): no mode, 6326 ms (the game's own first landing); scoop_hold 4000, 5701 ms (held 4000); a mode stop 2.5 s in, kicked 1402 ms later; after, 1713 ms ([coildrive] node 8 coil 8, 255 for 30 ms); no abort
    "iron_maiden_le-1.18",             # PAD-420 2026-10-07 the mechanisms helper's run (stock card, hidden, muted): no mode, 2924 ms; scoop_hold 4000, 6958 ms (held 4000); a mode stop 2.5 s in, kicked 2089 ms later; after, 2928 ms ([coildrive] node 9 coil 8, 255 for 60 ms); no abort
    "aerosmith_le-1.16",               # PAD-420 2026-10-07 the mechanisms helper's run (stock card, hidden, muted): the game's own first landings settle slowly (5776 ms with no mode); scoop_hold 4000: settled, held 4000, then kicked; a mode stop 2.5 s in, kicked 1311 ms later; after, 1728 ms ([coildrive] node 8 coil 8, 255 for 30 ms); no abort
    "john_wick_le-1.02",               # PAD-420 2026-10-08 scoop_job (stock card, hidden, muted): no mode, kicked 787 ms after landing; scoop_hold 4000, 4789 ms (held 4000); a mode stop 2.5 s into a hold, kicked 158 ms later; after the mode, 781 ms ([coildrive] node 8 coil 8, 200 for 60 ms); no abort
    "king_kong_le-0.97",               # PAD-420 2026-10-08 scoop_job (stock card, hidden, muted): no mode, kicked 777 ms after landing; scoop_hold 4000, 4813 ms (held 4000); a mode stop 2.5 s into a hold, kicked 107 ms later; after the mode, 831 ms ([coildrive] node 8 coil 8, 150 for 60 ms); no abort
    "mando_le-1.45",                   # PAD-420 2026-10-08 scoop_job (stock card, hidden, muted): no mode, kicked 1715 ms after landing; scoop_hold 4000, 5708 ms (held 4016); a mode stop 2.5 s into a hold, kicked 1195 ms later; after the mode, 1715 ms ([coildrive] node 9 coil 1, 200 for 30 ms); no abort
    "mando_pro-1.45",                  # PAD-420 2026-10-08 scoop_job (stock card, hidden, muted): no mode, kicked 1711 ms after landing; scoop_hold 4000, 5700 ms (held 4016); a mode stop 2.5 s into a hold, kicked 1039 ms later; after the mode, 1712 ms ([coildrive] node 9 coil 1, 200 for 30 ms); no abort
    "munsters_le-1.28",                # PAD-420 2026-10-08 scoop_job (stock card, hidden, muted): no mode, kicked 1868 ms after landing; scoop_hold 4000, 5700 ms (held 4000); a mode stop 2.5 s into a hold, kicked 1090 ms later; after the mode, 1715 ms ([coildrive] node 9 coil 1, 196 for 40 ms); no abort
    "munsters_pro-1.28",               # PAD-420 2026-10-08 scoop_job (stock card, hidden, muted): no mode, kicked 13993 ms after landing; scoop_hold 4000, 5709 ms (held 4016); a mode stop 2.5 s into a hold, kicked 1195 ms later; after the mode, 1714 ms ([coildrive] node 9 coil 1, 196 for 40 ms); no abort
    "rush_le-1.19",                    # PAD-420 2026-10-08 scoop_job (stock card, hidden, muted): no mode, kicked 1453 ms after landing; scoop_hold 4000, 5336 ms (held 4000); a mode stop 2.5 s into a hold, kicked 834 ms later; after the mode, 1297 ms ([coildrive] node 9 coil 5, 185 for 60 ms); no abort
    "rush_pro-1.19",                   # PAD-420 2026-10-08 scoop_job (stock card, hidden, muted): no mode, kicked 1458 ms after landing; scoop_hold 4000, 5335 ms (held 4000); a mode stop 2.5 s into a hold, kicked 779 ms later; after the mode, 1295 ms ([coildrive] node 9 coil 5, 185 for 60 ms); no abort
    "stranger_things-1.13",            # PAD-420 2026-10-08 scoop_job (stock card, hidden, muted): no mode, kicked 5225 ms after landing; scoop_hold 4000, 5695 ms (held 4016); a mode stop 2.5 s into a hold, kicked 1244 ms later; after the mode, 1710 ms ([coildrive] node 8 coil 8, 255 for 10 ms); no abort
    "stranger_things_le-1.13",         # PAD-420 2026-10-08 scoop_job (stock card, hidden, muted): no mode, kicked 5334 ms after landing; scoop_hold 4000, 5703 ms (held 4000); a mode stop 2.5 s into a hold, kicked 988 ms later; after the mode, 1713 ms ([coildrive] node 8 coil 8, 255 for 10 ms); no abort
    "sword_of_rage_le-1.19",           # PAD-420 2026-10-08 scoop_job (stock card, hidden, muted): no mode, kicked 1348 ms after landing; scoop_hold 4000, 5336 ms (held 4016); a mode stop 2.5 s into a hold, kicked 830 ms later; after the mode, 1298 ms ([coildrive] node 9 coil 1, 200 for 60 ms); no abort
    "sword_of_rage_pro-1.19",          # PAD-420 2026-10-08 scoop_job (stock card, hidden, muted): no mode, kicked 1299 ms after landing; scoop_hold 4000, 5342 ms (held 4016); a mode stop 2.5 s into a hold, kicked 735 ms later; after the mode, 1298 ms ([coildrive] node 9 coil 1, 128 for 60 ms); no abort
    "venom_le-1.07",                   # PAD-420 2026-10-08 scoop_job (stock card, hidden, muted): no mode, kicked 830 ms after landing; scoop_hold 4000, 5695 ms (held 4000); a mode stop 2.5 s into a hold, kicked 1038 ms later; after the mode, 1710 ms ([coildrive] node 9 coil 4, 225 for 30 ms); no abort
    "venom_pro-1.07",                  # PAD-420 2026-10-08 scoop_job (stock card, hidden, muted): no mode, kicked 1709 ms after landing; scoop_hold 4000, 5694 ms (held 4000); a mode stop 2.5 s into a hold, kicked 934 ms later; after the mode, 1710 ms ([coildrive] node 9 coil 4, 225 for 30 ms); no abort
    "dungeons_and_dragons_pro-1.10",   # PAD-420 2026-10-08 scoop_job (stock card, hidden, muted): no mode, kicked 1713 ms after landing; scoop_hold 4000, 5700 ms (held 4000); a mode stop 2.5 s into a hold, kicked 935 ms later; after the mode, 1712 ms ([coildrive] node 8 coil 8, 140 for 60 ms); no abort
    "guardians-1.15",                  # PAD-420 2026-10-08 scoop_job (stock card, hidden, muted): no mode, kicked 4299 ms after landing; scoop_hold 4000, 5694 ms (held 4000); a mode stop 2.5 s into a hold, kicked 1040 ms later; after the mode, 1709 ms ([coildrive] node 8 coil 8, 255 for 30 ms); no abort
    "john_wick_pro-1.02",              # PAD-420 2026-10-08 scoop_job (stock card, hidden, muted): no mode, kicked 1451 ms after landing; scoop_hold 4000, 5336 ms (held 4000); a mode stop 2.5 s into a hold, kicked 623 ms later; after the mode, 1296 ms ([coildrive] node 8 coil 8, 200 for 60 ms); no abort
    "led_zeppelin_le-1.22",            # PAD-420 2026-10-08 scoop_job (stock card, hidden, muted): no mode, kicked 14070 ms after landing; scoop_hold 4000, 5349 ms (held 4016); a mode stop 2.5 s into a hold, kicked 884 ms later; after the mode, 1298 ms ([coildrive] node 8 coil 8, 100 for 60 ms); no abort
    "led_zeppelin_pro-1.22",           # PAD-420 2026-10-08 scoop_job (stock card, hidden, muted): no mode, kicked 14072 ms after landing; scoop_hold 4000, 5302 ms (held 4000); a mode stop 2.5 s into a hold, kicked 732 ms later; after the mode, 1300 ms ([coildrive] node 8 coil 8, 100 for 60 ms); no abort
    "star_wars_le-1.31",               # PAD-420 2026-10-08 scoop_job (stock card, hidden, muted): no mode, kicked 1713 ms after landing; scoop_hold 4000, 5698 ms (held 4016); a mode stop 2.5 s into a hold, kicked 1041 ms later; after the mode, 15546 ms ([coildrive] node 13 coil 7, 93 for 500 ms) (the game kept that ball itself - its own mode at the scoop; the runtime held nothing once the mode had ended); no abort
    "star_wars_pro-1.31",              # PAD-420 2026-10-08 scoop_job (stock card, hidden, muted): no mode, kicked 1716 ms after landing; scoop_hold 4000, 5688 ms (held 4000); a mode stop 2.5 s into a hold, kicked 1193 ms later; after the mode, 12739 ms ([coildrive] node 8 coil 6, 128 for 40 ms) (the game kept that ball itself - its own mode at the scoop; the runtime held nothing once the mode had ended); no abort
    "james_bond_le-1.06",              # PAD-420 2026-10-08 scoop_job4 (stock card, hidden, muted): its game reports a landed ball settled ~3 s in and then keeps it ~5 s itself (no mode: kicked 8169 ms after landing); scoop_hold 10000: settled, held 10000, let go, kicked 0.9 s later (13942 ms after landing - the hold in place of the game's own keep, so a hold under ~5 s shows nothing here); a mode stop 4.1 s into a hold let go at once, kicked 993 ms later; after the mode 15451 ms (the game kept it, nothing of ours); [coildrive] node 8 coil 8, 255 for 10 ms; no abort
    "james_bond_pro-1.06",             # PAD-420 2026-10-08 scoop_job4 (stock card, hidden, muted; James Bond LE's handler found on the Pro by its code): no mode, the game kept a landed ball and kicked it 8825 ms after landing; scoop_hold 10000: settled, held 10002 ms, let go, kicked 14002 ms after landing (the hold in place of the game's own keep, as on the LE); a mode stop 4.0 s into a hold let go at once, kicked 1023 ms later; after the mode 15597 ms (the game kept it, nothing of ours); [coildrive] node 8 coil 8, 255 for 10 ms; no abort
    "aerosmith-1.16",                  # PAD-420 2026-10-08 scoop_job4 (stock card, hidden, muted; Aerosmith LE's handler found on the Pro by its code): no mode, kicked 4336 ms after landing; scoop_hold 4000, 5735 ms (held 4016); a mode stop 2.5 s into a hold, kicked 1273 ms later; after the mode, 1700 ms ([coildrive] node 8 coil 8, 255 for 30 ms); no abort
    "batman-1.14",                     # PAD-420 2026-10-08 scoop_job4 (stock card, hidden, muted; the Penguin VUK): no mode, kicked 785 ms after landing; scoop_hold 4000, 4840 ms (held 4017); a mode stop 2.5 s into a hold, kicked 262 ms later; after the mode, 782 ms ([coildrive] node 8 coil 6, 255 for 60 ms); no abort
    "deadpool_le-1.16",                # PAD-420 2026-10-08 scoop_job4 (stock card, hidden, muted; the Hellhouse eject - the game keeps its first landing ~7.7 s itself): no mode, kicked 7716 ms after landing; scoop_hold 4000, 5293 ms (held 4000); a mode stop 2.5 s into a hold, kicked 781 ms later; after the mode, 1299 ms ([coildrive] node 8 coil 6, 255 for 60 ms); no abort
    "deadpool_pro-1.16",               # PAD-420 2026-10-08 scoop_job4 (stock card, hidden, muted; the Hellhouse eject - the game keeps its first landing ~7.7 s itself): no mode, kicked 7737 ms after landing; scoop_hold 4000, 5337 ms (held 4000); a mode stop 2.5 s into a hold, kicked 935 ms later; after the mode, 1298 ms ([coildrive] node 8 coil 6, 255 for 60 ms); no abort
    "elvira3-1.13",                    # PAD-420 2026-10-08 scoop_job6 (stock card, hidden, muted; the Crypt VUK; coins one at a time after the tech alerts): no mode, kicked 1667 ms after landing; scoop_hold 4000, 5550 ms (held 4000); a mode stop 2.5 s into a hold, let go at once (held 1834), kicked 885 ms after the stop; after the mode, 1558 ms ([coildrive] node 9 coil 1, 255 for 60 ms); no abort
    "metallica_spike-1.04",            # PAD-420 2026-10-08 scoop_job6 (stock card, hidden, muted; the RT EJECT; coins one at a time after the tech alerts - its earlier run had no game): no mode, the game kept its first landing and kicked 7690 ms after; scoop_hold 4000, 5557 ms (held 4000); a mode stop 2.5 s into a hold, let go at once (held 1967), kicked 1041 ms after the stop; after the mode, 1558 ms ([coildrive] node 8 coil 8, 255 for 30 ms); no abort
    "james_bond_60th_le-1.11",         # PAD-420 2026-10-08 scoop_job4 (stock card, hidden, muted; the TOP LEFT SCOOP): no mode, kicked 3312 ms after landing; scoop_hold 4000: settled 0.8 s after landing, held 4000 ms, the game's kick 344 ms after the let-go (5130 ms after landing - its own kick, 2.5 s after the settle, waited for the hold); a mode stop 2.5 s into a hold let go at once (held 1917), kicked 623 ms after the stop; after the mode, 3162 ms ([coildrive] node 9 coil 1, 125 for 90 ms); no abort
    # PAD-1555 2026-11-24 newbuild/scoopjob.sh (rigbatch, stock cards, hidden, muted; switch 49 held 8 s under a
    # `scoop_hold 4000` mode): a ball settled - held 4000 ms, let go after 4008 ms (its time ran out), the game's kick
    # node 8 coil 8 140/255 60 ms after it
    "dungeons_and_dragons_le-1.11", "dungeons_and_dragons_pro-1.11",
    # the same job once their ports' scoop_event_arg (D&D's, copied) was out - with it the handler waited for the event
    # in its second argument and no ball settled: King Kong's KONG CAVE VUK 49 (the kick node 8 coil 8 150/255 60 ms),
    # Avengers' 47 (node 8 coil 7 200/255 60 ms), Metallica's RT EJECT OPTO 57 (the 1.04 control the same); 4005-4015 ms
    "king_kong_le-1.00", "king_kong_le-1.01", "king_kong_pro-1.01", "avengers_infinity_le-1.12", "metallica_spike-1.05",
    "king_kong_pro-0.97",              # PAD-420 2026-10-08 scoop_job6 (stock card staged on the NVMe, hidden, muted; the KONG CAVE VUK, King Kong LE's twin handler - its run-18 segvs were the D: card stall): no mode, kicked 1723 ms after landing; scoop_hold 4000, 5724 ms (held 4016); a mode stop 2.5 s into a hold, let go at once (held 2050), kicked 1253 ms after the stop; after the mode, 1718 ms ([coildrive] node 8 coil 8, 150 for 60 ms); no abort
})


#: PAD-392: the shield targets on a platform a motor turns (Godzilla Premium/LE; a Pro's are fixed). What
#: pad_mode_runtime.c's shield_arm needs - (sites, data, values): the motor's own go-to, its object, the object's
#: vtable word, where it keeps the switch it stopped on and the one it is going to, and the two position switches.
SHIELD_NEEDS = (("shield_move",), ("shield_motor",),
                ("shield_motor_vptr", "shield_pos_at", "shield_target_at", "shield_away", "shield_toward"))
#: The builds where a mode file's ``shield toward`` line was seen in the emulator: the platform turned toward the
#: player as the mode started, was kept there through the game's ball search and the shield targets' hits, and
#: turned back when the mode ended.
SHIELD_PROVEN = frozenset({
    "godzilla_le-1.16",                # PAD-392 2026-10-06 rig 1, the stock Premium/LE card: turned 1.5 s after the start, kept toward 18.5 s through six shield-target hits (all scored), put back AWAY at the mode's end; a blocks mode's turn, keep after the ball search and put-back the same run; no abort
    "godzilla_le-1.17",                # PAD-2185 2026-12-16 rig, the stock 1.17 card, hidden, muted, PAD_COIL_PROBE=1: `shield toward`: turned toward the player (switch 86 -> 87) as the mode started, the game's own return held off while it ran, put back AWAY at the mode's end
})


#: PAD-589: a mode that takes the place of one of the game's battles on its selection screen (item 146: the port's
#: ``roster_slot`` line). What mode_file.c's roster claim needs - (sites, data, values): the battle's start and the
#: "battle over" the runtime calls at the mode's end, the battle rule, and how many slots there are.
ROSTER_NEEDS = (("roster_start", "roster_done"), ("rule_battle",), ("roster_slots",))
#: The slots' names, by game directory, in slot order (MODE_SDK.md "A monster in the roster")
ROSTER_NAMES = {
    "godzilla_pro": ("Ebirah", "Titanosaurus", "Gigan", "Megalon", "King Ghidorah", "Megalon & Gigan",
                     "King Ghidorah & Gigan"),
    "godzilla_le": ("Ebirah", "Titanosaurus", "Gigan", "Megalon", "King Ghidorah", "Megalon & Gigan",
                    "King Ghidorah & Gigan"),
}
#: The builds where a mode holding a slot was seen in the emulator: picked on the selection screen, it started instead
#: of the game's battle and, at its end, the game was told the battle was over (the ramps lit again).
ROSTER_PROVEN = frozenset({
    "godzilla_pro-1.15",               # item 146 runs 3, 4, 6, 8: MOTHRA START (roster pick) ~3000 ms after the pick, battle over at its end
    "godzilla_le-1.16",                # item 146 runs 5, 7: the same on the stock Premium/LE card
    "godzilla_pro-1.16",               # PAD-589 2026-10-15 rig 1, the stock card, hidden, muted: slot 0 claimed (its callout 1888 -> 0); ramps lit, the scoop held, BATTLE SELECTION, Action: START (roster pick) 3017 ms after the pick, the game's battle not started; END (time ran out), battle over for player 1, the pick counted for city 0; the tab's own seven files (one per battle) all claimed, Megalon picked: its mode started 3000 ms later, the same end
    "godzilla_le-1.17",                # PAD-2185 2026-12-16 rigbatch --speed 1, newbuild/rosterjob.sh, the stock card, hidden, muted: seven mode files on slots 0-6, ramps lit, the scoop held, Action: MOTHRA START (roster pick) slot 0, its clock's end: the pick ends as a WON battle (slot 0, mode id 12, the battle's own stop ran); the LE 1.16 control the same (slot 1)
    "godzilla_pro-1.17",               # PAD-2185 2026-12-16 the same on the stock Pro 1.17 card: slot 0 picked, START (roster pick), ended as a WON battle
})


def _roster_cannot(key, label, port=None):
    """The ``cannot`` entry for taking a battle slot on build ``key``, or () when it can."""
    sites, data, values = ROSTER_NEEDS
    if not port or not (all(n in port["site"] for n in sites) and all(port["data"].get(n) for n in data)
                        and all(n in port["value"] for n in values)):
        return (("roster", "%s has no battle selection a mode of yours can take a place on." % label),)
    if key in ROSTER_PROVEN:
        return ()
    return (("roster", "The app has found %s's battle selection but has not yet seen a mode of yours start from "
                       "it in the emulator, so it cannot here yet." % label),)


def _roster(game, port):
    """The names of the port's battle slots, in slot order ("Slot n" past the names known for ``game``)."""
    n = int(port["value"].get("roster_slots", 0) or 0) if port else 0
    names = ROSTER_NAMES.get(game, ())
    return tuple(names[i] if i < len(names) else "Slot %d" % i for i in range(min(n, 16)))


#: PAD-615: a mode that takes the place of one of the game's challenges in a Player Challenge game (the mode file's
#: ``challenge`` line; MODE_SDK.md "A mode in the game's Challenge list"). What pad_mode_runtime.c's challenge list
#: needs - (sites, data, values): the game flags it reads and the flag of a challenge game; and per challenge either
#: its own start (`site challenge_go_<n>`, PAD-615) or, PAD-619, its flag alone (`value challenge_flag_<n>`, taken as
#: the ball starts: the port's `event ball_start`). portchallenge.py writes them.
CHALLENGE_NEEDS = ((), ("game_flags",), ("challenge_on_flag",))
#: The builds where a mode holding a challenge was seen in the emulator: the game made a Player Challenge game with that
#: pick by its own Default Game Mode setting (AD_DEFAULT_GAME_MODE), the mode started at the first ball's start instead
#: of the game's challenge, and a control run (the same setting, no mode) started the game's own.
CHALLENGE_PROVEN = frozenset({
    "james_bond_le-1.06",              # PAD-615 2026-10-19 rig 1-2, the stock card, hidden, muted: Default Game Mode 3 (Ahoy Mr. Bond), challenge 1 claimed: YOLT TEST START (challenge pick) 8 ms after the pick, the game's Ahoy (flag 85) never set; the drain ended it, GAME OVER after the one ball. Control: the game's own Ahoy started (flag 85)
    "james_bond_pro-1.06",             # PAD-615 2026-10-19: the same on the stock Pro card (Default Game Mode = adjustment 194): START 9 ms after the pick, GAME OVER after the ball; control: the game's own Ahoy started
    "stranger_things-1.13",            # PAD-615 2026-10-19: Default Game Mode 2 (Demogorgon), challenge 0 claimed: DEMO TEST START 7 ms after the pick, the game's Demogorgon Challenge (flag 104) never set; control: it started
    "stranger_things_le-1.12",         # PAD-615 2026-10-19: the same (its Demogorgon Challenge flag 99): mode started, the game's not; control: the game's started
    "stranger_things_le-1.13",         # PAD-615 2026-10-19: the same (flag 104): mode started, the game's not; control: the game's started
    "godzilla_le-1.16",                # PAD-619 2026-10-19 rig 3: the game-play mode set to King of the Monsters (4) in attract, challenge 0 claimed by its flag: flag 40 cleared at the ball's start, START (challenge pick), the game's end-of-ball call when the mode ended, GAME OVER after the one ball
    "godzilla_le-1.17",                # PAD-2185 2026-12-16 rigbatch, the stock 1.17 card, hidden, muted, newbuild/chal2job.sh: the game-play mode set 1 -> 4 (King of the Monsters), challenge 0 claimed by its flag and picked; CH TEST START (challenge pick) at the first ball
    "godzilla_pro-1.15",               # PAD-619 2026-10-19 rig 1: the same on the stock Pro 1.15 card
    "godzilla_pro-1.16",               # PAD-619 2026-10-19 rig 2: the same on the stock Pro 1.16 card; control (no mode): flags 18 and 40 set, the game's own King of the Monsters
    "godzilla_pro-1.17",               # PAD-2185 2026-12-16 rigbatch: the same on the stock Pro 1.17 card (its GamePlayModes lines added to the port first)
    "jaws_le-1.02",                    # PAD-619 2026-10-19 rig 1: the same as Jaws Pro below on the stock LE card - 8 -> 1 at the ball's start, START (challenge pick), one ball, GAME OVER
    "venom_le-1.07",                   # PAD-619 2026-10-19 rig 2: the game-play mode set to Challenge Mode Low (11) in attract, challenge 0 claimed: 11 -> 0 (Standard) at the ball's start, START (challenge pick), one ball, GAME OVER
    "venom_pro-1.07",                  # PAD-619 2026-10-19 rig 2: the same on the stock Pro card; control (rig 4, no mode): index kept at 11, flag 18, the game's own challenge
    "jaws_pro-1.02",                   # PAD-619 2026-10-19 rig 3, the stock card, hidden, muted: the game-play mode set to 4th of July (8) in attract as the start menu's pick sets it, challenge 0 claimed: at the ball's start the index went 8 -> 1 (Standard), TAKEN BY PAD START (challenge pick), no 4th of July screen, one ball (the getter said 1), GAME OVER. Control (no mode): index kept at 8, flag 18 set, the game's own 4th OF JULY challenge on screen
    "john_wick_le-1.01",               # PAD-619 2026-10-19 rig batch_r15: the game-play mode set to Tick Tock Mr. Wick (5) in attract, challenge 0 claimed: 5 -> 1 at the ball's start, START (challenge pick), one ball, GAME OVER
    "john_wick_le-1.02",               # PAD-619 2026-10-19 rig batch_r15: the same with Red Circle Reckoning (4) on the stock LE 1.02 card
    "john_wick_pro-1.02",              # PAD-619 2026-10-19 rig 3: the game-play mode set to Red Circle Reckoning (4, wck_cm_dance_club) in attract, challenge 0 claimed: 4 -> 1 at the ball's start, TAKEN BY PAD START (challenge pick), one ball, GAME OVER. Control: index kept at 4, flag 18, the game's own DANCE CLUB challenge (60 s) on screen
    "metallica_spike-1.03",            # PAD-619 2026-10-19 rig batch_r15: the Lux Aeterna Combo Challenge (7; the challenge game's flag is 17 on 1.03), challenge 0 claimed: 7 -> 1 at the ball's start, START (challenge pick), one ball, GAME OVER
    "metallica_spike-1.04",            # PAD-619 2026-10-19 rig 3: the game-play mode set to the Lux Aeterna Combo Challenge (8) in attract, challenge 0 claimed: 8 -> 1 at the ball's start, TAKEN BY PAD START (challenge pick), one ball, GAME OVER. Control: index kept at 8, flag 18, the game's own COMBO CHALLENGE on screen
    "metallica_spike-1.05",            # PAD-1555 2026-11-24 newbuild/chal2job.sh + gpmset_mode.c (stock card, hidden, muted; the 1.04 control the same): the game-play mode set to Lux Aeterna Combo (8) in attract, as the menu's pick does; challenge 0 claimed - picked, CH TEST START (challenge pick) at the ball's start
    "rush_pro-1.19",                   # PAD-619 2026-10-19 rig 1, the stock card, hidden, muted: Default Game Mode 2 (Cygnus Book 1), challenge 0 claimed by its flag: RUSH TEST START (challenge pick) as the ball started, flag 29 cleared, the game's Cygnus intro (flag 37) never set, GAME OVER after the one ball. Control: flags 29 and 37 set, the game's own Cygnus played
})


#: PAD-615 round 2 / PAD-619: the builds whose start menu (CHOOSE YOUR MODE OF PLAY) was seen in the emulator showing
#: challenges of the modes' own after the game's (and a taken challenge under its mode's name), one picked starting
#: its mode as a one-ball challenge game - and how many entries the game's own menu took there (the room left for
#: ours is the port's challenge_menu_cap less those).
CHALLENGE_MENU_PROVEN = {
    "james_bond_le-1.06": 7,           # PAD-615 2026-10-19 rig 2, the stock card, hidden, muted: both flipper buttons in attract; YOLT WIZARD (`challenge new`) the 8th entry, DAF WIZARD (`challenge 1`) in Ahoy's place; YOLT picked: START (challenge pick) at the ball's start, the game's Ahoy not started, GAME OVER after the ball. Three of our own: 9 entries, the third "no room"; the last (DAF) picked and started. Control (no modes): 7 entries, Ahoy picked, the game's own Ahoy
    "james_bond_pro-1.06": 7,          # PAD-615 2026-10-19 rig 2: the same on the stock Pro card (flipper buttons 62/63): YOLT WIZARD the 8th entry, picked, START at the ball's start, GAME OVER after the ball
    "aerosmith_le-1.16": 2, # PAD-619 2026-10-19 rig sweep (job619*.sh), the stock card, hidden, muted: both flipper buttons in attract; PAD CHALLENGE (`challenge new`) appended after the game's 2, picked: START (challenge pick) at the ball's start, one ball, GAME OVER
    "batman-1.14": 2,       # PAD-619 2026-10-19 rig sweep (job619*.sh), the stock card, hidden, muted: both flipper buttons in attract; PAD CHALLENGE (`challenge new`) appended after the game's 2, picked: START (challenge pick) at the ball's start, one ball, GAME OVER
    "deadpool_le-1.14": 2,  # PAD-619 2026-10-19 rig sweep (job619*.sh), the stock card, hidden, muted: both flipper buttons in attract; PAD CHALLENGE (`challenge new`) appended after the game's 2, picked: START (challenge pick) at the ball's start, one ball, GAME OVER
    "deadpool_le-1.16": 2,  # PAD-619 2026-10-19 rig sweep (job619*.sh), the stock card, hidden, muted: both flipper buttons in attract; PAD CHALLENGE (`challenge new`) appended after the game's 2, picked: START (challenge pick) at the ball's start, one ball, GAME OVER
    "deadpool_pro-1.16": 2, # PAD-619 2026-10-19 rig sweep (job619*.sh), the stock card, hidden, muted: both flipper buttons in attract; PAD CHALLENGE (`challenge new`) appended after the game's 2, picked: START (challenge pick) at the ball's start, one ball, GAME OVER
    "guardians-1.15": 2,    # PAD-619 2026-10-19 rig sweep (job619*.sh), the stock card, hidden, muted: both flipper buttons in attract; PAD CHALLENGE (`challenge new`) appended after the game's 2, picked: START (challenge pick) at the ball's start, one ball, GAME OVER
    "guardians_le-1.15": 2, # PAD-619 2026-10-19 rig sweep (job619*.sh), the stock card, hidden, muted: both flipper buttons in attract; PAD CHALLENGE (`challenge new`) appended after the game's 2, picked: START (challenge pick) at the ball's start, one ball, GAME OVER
    "iron_maiden_le-1.18": 2, # PAD-619 2026-10-19 rig sweep (job619*.sh), the stock card, hidden, muted: both flipper buttons in attract; PAD CHALLENGE (`challenge new`) appended after the game's 2, picked: START (challenge pick) at the ball's start, one ball, GAME OVER
    "iron_maiden_pro-1.18": 2, # PAD-619 2026-10-19 rig sweep (job619*.sh), the stock card, hidden, muted: both flipper buttons in attract; PAD CHALLENGE (`challenge new`) appended after the game's 2, picked: START (challenge pick) at the ball's start, one ball, GAME OVER
    "mando_le-1.44": 9,               # PAD-619 2026-10-20 rig batch_r26: the live-applied menu read through registers (buttons at the loop's foot, the cursor in r6, a byte pick), PAD CHALLENGE after the game's 9, picked as Standard: START (challenge pick), the end-of-ball call, the balls getter said 1, GAME OVER on the glass after the one ball
    "mando_le-1.45": 9,               # PAD-619 2026-10-19 rig batch_r10: the live-applied menu (20-byte entries), PAD CHALLENGE after the game's 9, picked as Standard: START (challenge pick), one ball, GAME OVER
    "mando_pro-1.45": 9,              # PAD-619 2026-10-19 rig batch_r10: the same on the stock Pro card
    "munsters_le-1.28": 5,  # PAD-619 2026-10-19 rig sweep (job619*.sh), the stock card, hidden, muted: both flipper buttons in attract; PAD CHALLENGE (`challenge new`) appended after the game's 5, picked: START (challenge pick) at the ball's start, one ball, GAME OVER
    "munsters_pro-1.28": 5, # PAD-619 2026-10-19 rig sweep (job619*.sh), the stock card, hidden, muted: both flipper buttons in attract; PAD CHALLENGE (`challenge new`) appended after the game's 5, picked: START (challenge pick) at the ball's start, one ball, GAME OVER
    "avengers_infinity_le-1.10": 3, # PAD-619 2026-10-19 rig sweep (job619d.sh): PAD CHALLENGE after the game's 3, picked: START (challenge pick), the game's end-of-ball call when it ended, GAME OVER after the one ball
    "avengers_infinity_pro-1.10": 3, # PAD-619 2026-10-19 rig sweep (job619d.sh): PAD CHALLENGE after the game's 3, picked: START (challenge pick), the game's end-of-ball call when it ended, GAME OVER after the one ball
    "beatles-1.29": 4,      # PAD-619 2026-10-19 rig sweep (job619d.sh): PAD CHALLENGE after the game's 4, picked: START (challenge pick), the game's end-of-ball call when it ended, GAME OVER after the one ball
    "led_zeppelin_le-1.22": 3, # PAD-619 2026-10-19 rig sweep (job619d.sh): PAD CHALLENGE after the game's 3, picked: START (challenge pick), the game's end-of-ball call when it ended, GAME OVER after the one ball
    "led_zeppelin_pro-1.22": 3, # PAD-619 2026-10-19 rig sweep (job619d.sh): PAD CHALLENGE after the game's 3, picked: START (challenge pick), the game's end-of-ball call when it ended, GAME OVER after the one ball
    "rush_le-1.18": 6,                # PAD-619 2026-10-19 rig batch_r19 (retry; the r9 run had not opened the menu): PAD CHALLENGE after the game's 6, picked: START (challenge pick), the game's end-of-ball call when it ended, one ball, GAME OVER
    "rush_le-1.19": 6,                # PAD-619 2026-10-19 rig batch_r11: PAD CHALLENGE after the game's 6, picked: START (challenge pick), the game's end-of-ball call (the lookalike-proof site) when it ended, one ball, GAME OVER
    "rush_pro-1.19": 6,     # PAD-619 2026-10-19 rig sweep (job619d.sh): PAD CHALLENGE after the game's 6, picked: START (challenge pick), the game's end-of-ball call when it ended, GAME OVER after the one ball
    "aerosmith-1.16": 2,              # PAD-619 2026-10-20 rig batch_r27 (once the rig's switch list was the game's own numbering: 93 of 93 ids had moved): PAD CHALLENGE after the game's 2, picked: START (challenge pick), the end-of-ball call, one ball, GAME OVER
    "aerosmith_le-1.15": 2,           # PAD-619 2026-10-19 rig batch_r9: PAD CHALLENGE after the game's 2, picked: START (challenge pick) - kept past the game's own start - one ball, GAME OVER
    "avengers_infinity_le-1.09": 3,   # PAD-619 2026-10-19 rig batch_r9: PAD CHALLENGE after the game's 3, picked: START past the game's ball-start mode, the end-of-ball call, the game left after the one ball (in_game last 1 -> 0, no second ball; no game_over event in its port)
    "elvira3-1.13": 2,                # PAD-619 2026-10-19 rig batch_r9: PAD CHALLENGE after the game's 2 (the count in r5), picked: START (challenge pick), the end-of-ball call when it ended, the game left after the one ball (in_game last 1 -> 0, no second ball; no game_over event in its port)
    "foo_fighters_le-1.04": 3,        # PAD-619 2026-10-19 rig batch_r10: the live-applied menu, PAD CHALLENGE after the game's 3, picked as Standard: START (challenge pick) at the ball's start, one ball, GAME OVER
    "foo_fighters_pro-1.04": 3,       # PAD-619 2026-10-19 rig batch_r10: the same on the stock Pro card
    "guardians_le-1.14": 2,           # PAD-619 2026-10-19 rig batch_r9: PAD CHALLENGE after the game's 2, picked: START (challenge pick), one ball, GAME OVER
    "batman-1.13": 2,                 # PAD-619 2026-10-19 rig batch_r8: PAD CHALLENGE after the game's 2, picked: START (challenge pick) - the pick kept past the game's own start, which this build dispatches after the ball's - one ball, GAME OVER
    "iron_maiden_le-1.16": 2,         # PAD-619 2026-10-19 rig batch_r9: PAD CHALLENGE after the game's 2, picked: START (challenge pick) - the pick kept past the game's own start - the end-of-ball call, the game over after the one ball (in_game 1 -> 0, attract on screen; no game_over event in its port)
    "jurassic_park_le-1.16": 8,       # PAD-619 2026-10-19 rig batch_r18 (NVRAM wiped, the service splash passed with Select and Back): the live-applied menu, PAD CHALLENGE after the game's 8, picked as Standard: START (challenge pick), one ball, GAME OVER
    "jurassic_park_pro-1.16": 8,      # PAD-619 2026-10-19 rig batch_r12: the live-applied menu (20-byte entries), PAD CHALLENGE after the game's 8, picked as Standard: START (challenge pick), one ball, GAME OVER
    "jurassic_park_the_pin-1.05": 2,  # PAD-619 2026-10-19 rig batch_r8 (its buttons are L/R FLIPPER BUTTON): PAD CHALLENGE after the game's 2, picked: START (challenge pick), one ball, GAME OVER
    "sword_of_rage_le-1.18": 4,       # PAD-619 2026-10-19 rig batch_r9: PAD CHALLENGE after the game's 4, picked: START (challenge pick), one ball, GAME OVER
    "star_wars_le-1.30": 2,           # PAD-619 2026-10-20 rig batch_r23 (once the rig's switch list was the game's own numbering, mktables 70 of 103 ids moved): the compare-chain menu, PAD CHALLENGE after the game's 2, picked as Standard: START (challenge pick), one ball, HIGH SCORE initials (in_game last 1 -> 0, no second ball)
    "star_wars_elg-1.10": 2,          # PAD-619 2026-10-20 rig batch_r27: PAD CHALLENGE after the game's 2, picked: START (challenge pick), an extra ball earned in it refused (challenge_extra_ball), the balls getter said 1, GAME OVER after the one ball
    "star_wars_elg-1.10/spike3": 2,   # PAD-1330 2026-11-16 (Spike 3 rig slot 230, hidden, muted, the set spike3_modes.plan built from the library card): PAD CHALLENGE after the game's STANDARD and DJ MIXER (kinds 0 6 256), picked: START (challenge pick) as the ball started, the ball launched for the player 2 s in, the mode's clock ended the ball (0x322180 from the game's bus call), the dead ball drained: the balls read said 1, the extra-ball test refused, GAME OVER, the game's own "Player 1 - Enter Initials / PAD CHALLENGE", the champion shown in attract. Control (the port's balls sites taken out): the same game served BALL 2
    "walking_dead_remastered_le-0.92/spike3": 2,   # PAD-1369 2026-11-17 (Spike 3 rig, hidden, muted, the set spike3_modes.plan built from the library card): PAD CHALLENGE after the game's STANDARD and DJ MIXER (kinds 0 2 256), picked: START (challenge pick) as the ball started, launched for the player, the drain ended the ball with the mode, the extra-ball test refused, the balls read said 1, GAME OVER, PAD CHALLENGE's own high score filed
    "walking_dead_remastered_le-0.95/spike3": 2,   # PAD-2204 2026-12-18 (Spike 3 rig, hidden, muted; MENU_OPEN=flippers MENU_STAGGER=1): 3 entries (kinds 0 2 256), PAD CHALLENGE picked, START as the ball started, launched, its 30 s clock ended the ball, one ball, the extra ball refused, its own high score filed and shown in attract
    "ac_dc_remastered-0.87/spike3": 3,   # PAD-2378 2026-12-24 (Spike 3 rig, hidden, muted): MODE CHALLENGE, entry 4 of 4, picked with the flippers: the mode started, and its high score was saved
    "stranger_things-1.13": 6,        # PAD-619 2026-10-19 rig sweep: PAD CHALLENGE after the game's 6, picked: START (challenge pick) at the ball's start (its handler hands it over), one ball, GAME OVER
    "stranger_things_le-1.12": 6,     # PAD-619 2026-10-19 rig sweep: the same on the stock LE 1.12 card
    "stranger_things_le-1.13": 6,     # PAD-619 2026-10-19 rig sweep: the same on the stock LE 1.13 card
    "sword_of_rage_le-1.19": 4,       # PAD-619 2026-10-19 rig batch_all: PAD CHALLENGE after the game's 4, picked: START (challenge pick), one ball, GAME OVER
    "sword_of_rage_pro-1.19": 4,      # PAD-619 2026-10-19 rig batch_all: the same on the stock Pro card
    "star_wars_le-1.31": 2,           # PAD-619 2026-10-20 rig batch_r30 (the Action Button pressed at the ball start's path choice): the compare-chain menu, PAD CHALLENGE after the game's 2, picked as Standard: START (challenge pick), the balls getter said 1, ball_end, an extra ball refused, game_over
    "star_wars_pro-1.31": 2,          # PAD-619 2026-10-19 rig 2: the compare-chain menu (no challenge kind of the game's): PAD CHALLENGE appended after Standard and Competition, picked as Standard: START (challenge pick) at the ball's start, one ball, GAME OVER
    "turtles_le-1.59": 12,            # PAD-619 2026-10-20 rig batch_r53 (fresh NVRAM and NVRAM chip image, the van stocked; its game began on the 5th try of coins / Guided Setup / Start, as PAD-420's did on the 3rd): the wide-entry menu, PAD CHALLENGE after the game's 12, played as Standard: START (challenge pick), the end-of-ball call, the balls getter said 1, an extra ball refused, game_over
    "turtles_pro-1.58": 12,           # PAD-619 2026-10-20 rig batch_r40, on the event ids the rig saw fire (batch_r38: 1.59's less 4): the wide-entry menu, PAD CHALLENGE after the game's 12, played as Standard: START (challenge pick), the end-of-ball call, the balls getter said 1, an extra ball refused, attract after the one ball
    "turtles_pro-1.59": 12,           # PAD-619 2026-10-20 rig batch_r36 (fresh NVRAM; plunged once the game had served, after its turtle select): the wide-entry menu, PAD CHALLENGE after the game's 12, played as Standard (TMNT's challenges are locked until unlocked): START (challenge pick), the end-of-ball call, the balls getter said 1, an extra ball refused, attract after the one ball. Control (batch_r35): a Standard game ended its first ball and served a second
}
#: Bond's: Standard, Competition and the five challenges (Tournament and DJ Mixer when switched on take two more)
CHALLENGE_MENU_GAMES_OWN = 7
CHALLENGE_NEW = 16                   #: ModeSpec.challenge for a challenge of the mode's own (the runtime's first own slot)
#: PAD-686: the builds whose start menu lists game-mode indices (Godzilla's), seen in the emulator showing ONE MODE
#: CHALLENGE entry whose flippers step through every challenge of the modes' own, one picked starting its mode as a
#: one-ball challenge game
CHALLENGE_MENU_FRAME_PROVEN = {
    "avengers_infinity_le-1.12": "PAD-1555, 2026-11-24 (newbuild/chaljob.sh, stock card, hidden, muted, rigbatch --speed 1; credits dropped, both flipper buttons held in attract): PAD CHALLENGE (`challenge new`) - MODE CHALLENGE appended as entry 5 of 5 (Standard's game-mode index 1), lettered CHALLENGE / PAD CHALLENGE; one left step onto it, START: picked on the start menu, PAD CHALLENGE START (challenge pick) as the ball started",
    "avengers_infinity_pro-1.12": "PAD-1555, 2026-11-24 (newbuild/chaljob.sh, stock card, hidden, muted, rigbatch --speed 1; credits dropped, both flipper buttons held in attract): PAD CHALLENGE (`challenge new`) - MODE CHALLENGE appended as entry 5 of 5 (Standard's game-mode index 1), lettered CHALLENGE / PAD CHALLENGE; one left step onto it, START: picked on the start menu, PAD CHALLENGE START (challenge pick) as the ball started",
    "foo_fighters_le-1.05": "PAD-1555, 2026-11-24 (newbuild/chaljob.sh, stock card, hidden, muted, rigbatch --speed 1; credits dropped, both flipper buttons held in attract): PAD CHALLENGE (`challenge new`) - MODE CHALLENGE appended as entry 9 of 9 (Standard's game-mode index 1), lettered CHALLENGE / PAD CHALLENGE; one left step onto it, START: picked on the start menu, PAD CHALLENGE START (challenge pick) as the ball started",
    "foo_fighters_pro-1.05": "PAD-1555, 2026-11-24 (newbuild/chaljob.sh, stock card, hidden, muted, rigbatch --speed 1; credits dropped, both flipper buttons held in attract): PAD CHALLENGE (`challenge new`) - MODE CHALLENGE appended as entry 9 of 9 (Standard's game-mode index 1), lettered CHALLENGE / PAD CHALLENGE; one left step onto it, START: picked on the start menu, PAD CHALLENGE START (challenge pick) as the ball started",
    "jaws_le-1.02": "PAD-2844, 2027-01-02 (newbuild/chaljob.sh, stock card, hidden, muted, rigbatch --speed 1; credits dropped, both flipper buttons held in attract): MODE CHALLENGE appended as entry 11 of 11, lettered CHALLENGE / PAD CHALLENGE, picked; START (challenge pick) as the ball started. The Split Flipper Battle played from the same menu to GAME OVER",
    "jaws_pro-1.02": "PAD-2844, 2027-01-02 (newbuild/chaljob.sh, stock card, hidden, muted, rigbatch --speed 1; credits dropped, both flipper buttons held in attract): MODE CHALLENGE appended as entry 11 of 11, lettered CHALLENGE / PAD CHALLENGE, picked; START (challenge pick) as the ball started. The Split Flipper Battle played from the same menu to GAME OVER",
    "john_wick_le-1.02": "PAD-2844, 2027-01-02 (newbuild/chaljob.sh, stock card, hidden, muted, rigbatch --speed 1; credits dropped, both flipper buttons held in attract): MODE CHALLENGE appended as entry 8 of 8, lettered CHALLENGE / PAD CHALLENGE, picked; START (challenge pick) as the ball started. The Split Flipper Battle played from the same menu to GAME OVER",
    "john_wick_pro-1.02": "PAD-2844, 2027-01-02 (newbuild/chaljob.sh, stock card, hidden, muted, rigbatch --speed 1; credits dropped, both flipper buttons held in attract): MODE CHALLENGE appended as entry 8 of 8, lettered CHALLENGE / PAD CHALLENGE, picked; START (challenge pick) as the ball started. The Split Flipper Battle played from the same menu to GAME OVER",
    "king_kong_le-1.01": "PAD-2844, 2027-01-02 (newbuild/chaljob.sh, stock card, hidden, muted, rigbatch --speed 1; credits dropped, both flipper buttons held in attract): MODE CHALLENGE appended as entry 7 of 7, lettered CHALLENGE / PAD CHALLENGE, picked; START (challenge pick) as the ball started. The Split Flipper Battle played from the same menu to GAME OVER",
    "king_kong_pro-1.01": "PAD-2844, 2027-01-02 (newbuild/chaljob.sh, stock card, hidden, muted, rigbatch --speed 1; credits dropped, both flipper buttons held in attract): MODE CHALLENGE appended as entry 7 of 7, lettered CHALLENGE / PAD CHALLENGE, picked; START (challenge pick) as the ball started. The Split Flipper Battle played from the same menu to GAME OVER",
    "metallica_spike-1.05": "PAD-2844, 2027-01-02 (newbuild/chaljob.sh, stock card, hidden, muted, rigbatch --speed 1; credits dropped, both flipper buttons held in attract): MODE CHALLENGE appended as entry 11 of 11, lettered CHALLENGE / PAD CHALLENGE, picked; START (challenge pick) as the ball started. The Split Flipper Battle played from the same menu to GAME OVER",
    "uncanny_xmen_le-0.98": "PAD-2844, 2027-01-02 (newbuild/chaljob.sh, stock card, hidden, muted, rigbatch --speed 1; credits dropped, both flipper buttons held in attract): MODE CHALLENGE appended as entry 3 of 3, lettered CHALLENGE / PAD CHALLENGE, picked; START (challenge pick) as the ball started. The Split Flipper Battle played from the same menu to GAME OVER",
    "uncanny_xmen_pro-0.98": "PAD-2844, 2027-01-02 (newbuild/chaljob.sh, stock card, hidden, muted, rigbatch --speed 1; credits dropped, both flipper buttons held in attract): MODE CHALLENGE appended as entry 3 of 3, lettered CHALLENGE / PAD CHALLENGE, picked; START (challenge pick) as the ball started. The Split Flipper Battle played from the same menu to GAME OVER",
    "venom_le-1.07": "PAD-2844, 2027-01-02 (newbuild/chaljob.sh, stock card, hidden, muted, rigbatch --speed 1; credits dropped, both flipper buttons held in attract): MODE CHALLENGE appended as entry 13 of 13, lettered CHALLENGE / PAD CHALLENGE, picked; START (challenge pick) as the ball started. The Split Flipper Battle played from the same menu to GAME OVER",
    "venom_pro-1.07": "PAD-2844, 2027-01-02 (newbuild/chaljob.sh, stock card, hidden, muted, rigbatch --speed 1; credits dropped, both flipper buttons held in attract): MODE CHALLENGE appended as entry 13 of 13, lettered CHALLENGE / PAD CHALLENGE, picked; START (challenge pick) as the ball started. The Split Flipper Battle played from the same menu to GAME OVER",
    "dungeons_and_dragons_le-1.11": "PAD-2844, 2027-01-02 (newbuild/chaljob.sh, stock card, hidden, muted, rigbatch --speed 1; credits dropped, both flipper buttons held in attract): MODE CHALLENGE appended as entry 12 of 12, lettered CHALLENGE / PAD CHALLENGE, picked; START (challenge pick) as the ball started. The Split Flipper Battle played from the same menu to GAME OVER",
    "dungeons_and_dragons_pro-1.11": "PAD-2844, 2027-01-02 (newbuild/chaljob.sh, stock card, hidden, muted, rigbatch --speed 1; credits dropped, both flipper buttons held in attract): MODE CHALLENGE appended as entry 12 of 12, lettered CHALLENGE / PAD CHALLENGE, picked; START (challenge pick) as the ball started. The Split Flipper Battle played from the same menu to GAME OVER",
    "james_bond_60th_le-1.11": "PAD-2844, 2027-01-02 (newbuild/chaljob.sh, stock card, hidden, muted, rigbatch --speed 1; credits dropped, both flipper buttons held in attract): PAD CHALLENGE on the game's own menu object as entry 8, picked; START (challenge pick) as the ball started. The Split Flipper Battle played from the same menu to GAME OVER",
    "godzilla_le-1.16": "PAD-686, 2026-10-22: one MODE CHALLENGE entry stepped through 13 modes; JET JAGUAR, KING KONG and OXYGEN DESTROYER picked, each started as the ball did (one ball)",
    "godzilla_pro-1.16": "PAD-2004, 2026-12-09 (scripts/proof_pad2004_rig.py, Try it on the stock card, hidden, muted, slot 3; credits dropped, both flipper buttons held in attract): MODE SELECT's 25 stock modes on the one MODE CHALLENGE entry, stepped 1 to 25 and round; BATTLE VS EBIRAH picked, START: lettered CHALLENGE / BATTLE VS EBIRAH, the game's own start of it (rule 12) as the ball started",
    "godzilla_pro-1.17": "PAD-2185 2026-12-16 rigbatch, the stock 1.17 card, hidden, muted, newbuild/chaljob.sh: MODE CHALLENGE appended (entry 4 of 4, the game-mode index 4); PAD CHALLENGE picked on the start menu, its mode started as the ball did (slot 0, player 1, 30 s)",
    "godzilla_le-1.17": "PAD-2185 2026-12-16 rigbatch --speed 1, the stock Premium/LE 1.17 card, hidden, muted, newbuild/chaljob.sh: MODE CHALLENGE appended (entry 4 of 4, the game-mode index 4); PAD CHALLENGE picked on the start menu; PAD CHALLENGE START (challenge pick): slot 0, player 1, 30 s (two earlier runs at 4x missed the menu)",
    "fallout_le-0.82/spike3": "PAD-1369, 2026-11-17 (Spike 3 rig, hidden, muted, the set spike3_modes.plan built from the library card): MODE CHALLENGE appended as entry 9 of 9 (Standard's index again, lettered CHALLENGE / PAD CHALLENGE), picked; START (challenge pick) as the ball started, its ball launched for the player, its clock ended the ball (0x935490), the extra-ball test refused, one ball (the game's Standard plays 4), GAME OVER, PAD CHALLENGE's own high score filed",
    "fallout_le-0.83/spike3": "PAD-2204, 2026-12-18 (Spike 3 rig, hidden, muted, PAD CHALLENGE `challenge new` on the 0.83 card; the menu opens with both flipper buttons in attract): MODE CHALLENGE appended as entry 9 of 9 (the game-mode index 1), shown and picked; START (challenge pick), its 30 s clock ended the ball, one ball, the extra ball not played, GAME OVER, PAD CHALLENGE's own high score filed",
    "pokemon_le-0.82/spike3": "PAD-1369, 2026-11-17 (Spike 3 rig, hidden, muted, the set spike3_modes.plan built from the library card): MODE CHALLENGE appended as entry 3 of 3, picked; START (challenge pick) as the ball started, launched for the player, the drain ended the ball with the mode, the extra-ball test refused, one ball, GAME OVER, PAD CHALLENGE's own high score filed",
    "pokemon_le-0.87/spike3": "PAD-1504, 2026-11-22 (Spike 3 rig, hidden, muted, PAD CHALLENGE `challenge new` on the 0.87 card): the start menu 0.87 rebuilt for TOURNAMENT, its count kept as the last index (challenge_menu_frame_count_last); MODE CHALLENGE appended as entry 3 of 3, picked; START (challenge pick) as the ball started, launched for the player, its 30 s clock ended the ball, the extra-ball test refused, one ball, GAME OVER, PAD CHALLENGE's own high score filed; beside Prolonged Competition both appended (3 of 3, 4 of 4)",
    "pokemon_pro-0.87/spike3": "PAD-1506, 2026-11-24 (Spike 3 rig, hidden, muted, PAD CHALLENGE `challenge new` on the Pro 0.87 card; the menu opens with both flipper buttons in attract): MODE CHALLENGE appended as entry 3 of 3, shown and picked; START (challenge pick) as the ball started, launched for the player, its 30 s clock ended the ball, one ball, the extra-ball test refused, PAD CHALLENGE's own high score filed; Prolonged Competition beside it went on as entry 4 of 4 and game 1 played as Competition",
    "pokemon_le-0.88/spike3": "PAD-2016, 2026-12-09 (Spike 3 rig, hidden, muted, PAD CHALLENGE `challenge new` on the LE 0.88 card; the menu opens with both flipper buttons in attract): MODE CHALLENGE appended as entry 3 of 3 (the game-mode index 1), shown and picked; START (challenge pick) as the ball started, launched for the player, its 30 s clock ended the ball, one ball, the extra-ball test refused, PAD CHALLENGE's own high score filed. Prolonged Competition (comp.cfg 17 / 1922 / 1917): on the menu as entry 4 of 4, UNTIL POWERED OFF picked, game 1 played as Competition",
    "pokemon_pro-0.88/spike3": "PAD-2016, 2026-12-09 (Spike 3 rig, hidden, muted, PAD CHALLENGE `challenge new` on the Pro 0.88 card; the menu opens with both flipper buttons in attract): MODE CHALLENGE appended as entry 3 of 3 (the game-mode index 1), shown and picked; START (challenge pick) as the ball started, launched for the player, its 30 s clock ended the ball. Prolonged Competition (comp.cfg 17 / 1922 / 1917): on the menu as entry 4 of 4, UNTIL POWERED OFF picked, game 1 played as Competition",
    "star_wars_2025_le-0.96/spike3": "PAD-1369, 2026-11-17 (Spike 3 rig, hidden, muted, the set spike3_modes.plan built from the library card): MODE CHALLENGE appended as entry 8 of 8, picked; START (challenge pick) as the ball started, launched for the player, its clock ended the ball (0x378a30), the extra-ball test refused, one ball, GAME OVER, PAD CHALLENGE's own high score filed",
    "star_wars_2025_le-0.98/spike3": "PAD-2204, 2026-12-19 (Spike 3 rig, hidden, muted, PAD CHALLENGE `challenge new` on the 0.98 card; the menu opens with both flipper buttons in attract): MODE CHALLENGE appended as entry 8 of 8 (the game-mode index 1; TOURNAMENT joined 0.98's menu, the list at sp+440), shown and picked; START (challenge pick) as the ball started, its 30 s clock ended the ball through the game's bus call, its own high score kept apart",
    "star_wars_2025_pro-0.84/spike3": "PAD-1369, 2026-11-17 (Spike 3 rig, hidden, muted, the set spike3_modes.plan built from the library card): MODE CHALLENGE appended as entry 3 of 3 (one step left from STANDARD), picked; START (challenge pick) as the ball started, launched for the player, its clock ended the ball (0x33ea50), the extra-ball test refused, one ball, GAME OVER, PAD CHALLENGE's own high score filed",
    "star_wars_2025_pro-0.98/spike3": "PAD-2204, 2026-12-19 (Spike 3 rig, hidden, muted, PAD CHALLENGE `challenge new` on the 0.98 card; the menu opens with both flipper buttons in attract): MODE CHALLENGE appended as entry 8 of 8, as on the LE 0.98 (its caption CHALLENGE, the entry PAD CHALLENGE), picked; START, its clock ended it, and its own high score went in category 1's place",
    "transformers_mtmte_le-0.96/spike3": "PAD-1369, 2026-11-17 (Spike 3 rig, hidden, muted, the set spike3_modes.plan built from the library card): MODE CHALLENGE appended as entry 6 of 6, picked; START (challenge pick) as the ball started, launched for the player, a scoring shot awarded, the drain ended the ball with the mode, the extra-ball test refused, one ball, GAME OVER, PAD CHALLENGE's own high score filed",
    "transformers_mtmte_le-1.00/spike3": "PAD-2204, 2026-12-18 (Spike 3 rig, hidden, muted, the Try it set from the library card): MODE CHALLENGE appended as entry 7 of 7, its caption CHALLENGE, picked (challenge 16); START (challenge pick) as the ball started, launched for the player after its start clip, its clock ended the mode, the extra-ball test refused, one ball, GAME OVER, PAD CHALLENGE's own high score filed (106650)",
}
#: the runtime's room for challenges of the modes' own (N_OWN_CHALLENGE): one MODE CHALLENGE entry holds them all
#: (PAD-1715: 32, was 16 - David's 13 Heisei modes and four video modes, each a challenge of its own, are 17)
CHALLENGE_FRAME_ROOM = 32


def _challenge_menu(key, port):
    """PAD-615 round 2: how many challenges of the modes' own the build's start menu has room for (0 = none)."""
    if port and key in CHALLENGE_MENU_FRAME_PROVEN and ("challenge_menu_frame" in port["site"] or _object_menu(port)):
        return CHALLENGE_FRAME_ROOM                                  # PAD-686: one entry, every mode
    if not port or key not in CHALLENGE_MENU_PROVEN or not {"challenge_menu", "challenge_menu_pick"} <= set(port["site"]):
        return 0
    try:
        cap = int(port["value"].get("challenge_menu_cap", 0) or 0)
    except (TypeError, ValueError):
        return 0
    return max(0, cap - CHALLENGE_MENU_PROVEN[key])


def _challenge_ready(port):
    """PAD-619: the port names what the runtime needs for a challenge list (:data:`CHALLENGE_NEEDS`), and either a
    challenge (its start, or its flag with the ball's start to take it on) or a start menu of the known shape."""
    _sites, data, values = CHALLENGE_NEEDS
    if not port or not (all(port["data"].get(n) for n in data) and all(n in port["value"] for n in values)):
        return False
    return bool(_challenges(port)) or {"challenge_menu", "challenge_menu_pick"} <= set(port["site"]) \
        or _plain_index_menu(port) or _object_menu(port)


def _object_menu(port):
    """PAD-2844: Bond 60th's start menu, an object its own add function fills: an entry for each of the modes' own."""
    v = port["value"] if port else {}
    return (bool(port) and bool(v.get("challenge_menu_obj")) and v.get("challenge_menu_slot") == -1
            and bool(v.get("challenge_menu_sets_on")) and bool(v.get("challenge_menu_caption"))
            and {"comp_menu_obj_built", "comp_menu_obj_pick", "comp_menu_obj_add_fn"} <= set(port["site"]))


def _plain_index_menu(port):
    """PAD-1369: a start menu of game-mode indices with no challenge of the game's (the Spike 3 index menus): its one
    MODE CHALLENGE entry is Standard's index again, lettered CHALLENGE and the mode's name."""
    v = port["value"] if port else {}
    return bool(port) and "challenge_menu_frame" in port["site"] and v.get("challenge_menu_slot") == -1         and bool(v.get("challenge_menu_sets_on")) and bool(v.get("challenge_menu_frame_name_msg"))


def _challenge_cannot(key, label, port=None):
    """The ``cannot`` entry for a mode in the game's challenges on build ``key`` (taking one's place, or one of its
    own on the start menu), or () when it can do either."""
    if not _challenge_ready(port):
        return (("challenge", "%s's Player Challenge mode has no list of challenges a mode of yours can take a place "
                              "in, and no start menu the app can add one to." % label),)
    if key in CHALLENGE_PROVEN or key in CHALLENGE_MENU_PROVEN or key in CHALLENGE_MENU_FRAME_PROVEN:
        return ()
    return (("challenge", "The app has found %s's challenges but has not yet seen a mode of yours start from one in "
                          "the emulator, so it cannot here yet." % label),)


#: PAD-2506: the Spike 3 builds where a mode of ours was seen to hold the game's own modes off in the emulator: a mode of
#: the game's asked for by its own start while ours ran did not start, and asked for again with ours over it did
#: (tools/spike3_emu/proofs/rulesproof.sh). The Spike 2 builds need no list: every port's starts were run there.
HOLD_PROVEN = frozenset({
    "pokemon_le-0.88/spike3",            # PAD-2506 2026-12-26 rulesproof.sh (hidden, muted): rule 32 asked for while ours ran: did not start; asked for again after it: started
    "fallout_le-0.83/spike3",            # PAD-2506 2026-12-26 rulesproof.sh (hidden, muted): Find The Target (21) did not start while ours ran, started after it; held off for a whole game of ours
    "transformers_mtmte_le-1.00/spike3", # PAD-2506 2026-12-26 rulesproof.sh (hidden, muted): Soundwave (14) did not start while ours ran, started after it; held off for a whole game of ours
    "ac_dc_remastered-0.87/spike3",      # PAD-2506 2026-12-26 rulesproof.sh (hidden, muted): Oi Mania (5) did not start in a game of ours; started with nothing of ours running
    "star_wars_elg-1.10/spike3",         # PAD-2506 2026-12-26 rulesproof.sh (hidden, muted): 2026-12-26 rulesproof.sh (rig, hidden, muted): Orbits held off, placed, counted, run beside and ended with
    "star_wars_2025_le-0.98/spike3",     # PAD-2506 2026-12-26 rulesproof.sh (hidden, muted): Chewie 4 (70) asked for while ours ran: did not start, held off
    "pokemon_pro-0.88/spike3",           # PAD-2506 2026-12-26 rulesproof.sh (hidden, muted): Story Squirtle 1 did not start
    "star_wars_2025_pro-0.98/spike3",    # PAD-2506 2026-12-26 rulesproof.sh (hidden, muted): Chewie 4 did not start
    "walking_dead_remastered_le-0.95/spike3", # PAD-2506 2026-12-26 rulesproof.sh (hidden, muted): Riot did not start
})


def _hold_cannot(key, label, port=None):
    """PAD-2506: the ``cannot`` entry for keeping the game's own modes from starting on build ``key``, or ()."""
    if not key.endswith("/spike3") or key in HOLD_PROVEN:    # parity: Spike 2's ports were each proven as they were made
        return ()
    if not port or not _game_modes(port):
        return (("hold", "The app has not found how %s starts its own modes, so a mode of yours cannot hold them off "
                         "there. It gives way to them instead." % label),)
    return (("hold", "The app has found how %s starts its own modes but has not yet seen a mode of yours hold them off "
                     "in the emulator. It gives way to them instead." % label),)


#: PAD-710: a mode in the place of one of the game's own modes (the mode file's ``in_place_of``, a blocks mode's When the
#: game starts one of its modes; MODE_SDK.md "A mode in the place of one of the game's"). The builds where it was seen
#: in the emulator: the game's START of its mode (called as its rules call it) taken, the mode run in its place, and
#: at its end the game's own STOP run with the outcome (rig sweep, C:\tmp\PAD-710\rig, place_job.sh).
PLACE_PROVEN = frozenset({
    "king_kong_le-1.00",              # PAD-1555 2026-11-24 newbuild/gmjob.sh (stock card, hidden, muted): King Kombos (27): the game's start taken - this starts now in its place, completed by its clock
    "king_kong_le-1.01",              # PAD-1555 2026-11-24 newbuild/gmjob.sh (stock card, hidden, muted): King Kombos (27): the game's start taken - this starts now in its place, completed by its clock
    "king_kong_pro-1.01",             # PAD-1555 2026-11-24 newbuild/gmjob.sh (stock card, hidden, muted): King Kombos (27): the game's start taken - this starts now in its place, completed by its clock
    "avengers_infinity_le-1.12",      # PAD-1555 2026-11-24 newbuild/gmjob.sh (stock card, hidden, muted): Super Reactor (19): the game's start taken - this starts now in its place, completed by its clock
    "avengers_infinity_pro-1.12",     # PAD-1555 2026-11-24 newbuild/gmjob.sh (stock card, hidden, muted): Super Reactor (19): the game's start taken - this starts now in its place, completed by its clock
    "foo_fighters_le-1.05",           # PAD-1555 2026-11-24 newbuild/gmjob.sh (stock card, hidden, muted): Super Skill Shot (8): the game's start taken - this starts now in its place, completed by its clock
    "foo_fighters_pro-1.05",          # PAD-1555 2026-11-24 newbuild/gmjob.sh (stock card, hidden, muted): Super Skill Shot (8): the game's start taken - this starts now in its place, completed by its clock
    "dungeons_and_dragons_le-1.11",   # PAD-1555 2026-11-24 newbuild/gmjob.sh (stock card, hidden, muted): Mimic Hurry Up (12): the game's start taken - this starts now in its place, completed by its clock
    "dungeons_and_dragons_pro-1.11",  # PAD-1555 2026-11-24 newbuild/gmjob.sh (stock card, hidden, muted): Map Choosen Ritual Singleball (53): the game's start taken - this starts now in its place, completed by its clock
    "metallica_spike-1.05",           # PAD-1555 2026-11-24 newbuild/gmjob.sh (stock card, hidden, muted): Battery (0): the game's start taken - this starts now in its place, completed by its clock
    "avengers_infinity_le-1.10",     # PAD-710 run all2: Super Reactor (19): the game's start taken, starts 0 -> 1, completed by its clock: stopped 1
    "avengers_infinity_pro-1.10",    # PAD-710 run all2: Super Reactor (19): the game's start taken, starts 0 -> 1, completed by its clock: stopped 1
    "deadpool_le-1.16",              # PAD-710 run all2: Disco Loops (19): the game's start taken, starts 0 -> 1, completed by its clock: stopped 1
    "deadpool_pro-1.16",             # PAD-710 run all2: Disco Loops (19): the game's start taken, starts 0 -> 1, completed by its clock: stopped 1
    "dungeons_and_dragons_le-1.10",  # PAD-713 (the rig starts its games since the dragon hold fills from HOLD 1): Mimic Hurry Up (12): the game's start taken, starts 0 -> 1, completed by its clock: stopped 0 -> 1, wins 0 -> 1, the game played on
    "dungeons_and_dragons_pro-1.10", # PAD-710 run all2: Map Choosen Ritual Singleball (53): the game's start taken, starts 0 -> 1, completed by its clock: stopped 1, wins 0 -> 1
    "foo_fighters_le-1.04",          # PAD-710 run all2: Super Skill Shot (8): the game's start taken, starts 0 -> 1, completed by its clock: stopped 1, wins 0 -> 1
    "foo_fighters_pro-1.04",         # PAD-710 run all2: Super Skill Shot (8): the game's start taken, starts 0 -> 1, completed by its clock: stopped 1, wins 0 -> 1
    "godzilla_le-1.16",              # PAD-710 run all2: Jet Fighter Attack (21): the game's start taken, starts 0 -> 1, completed by its clock: stopped 1, reason 1, STARTED audit 0 -> 1, COMPLETED 0 -> 1
    "godzilla_le-1.17",   # PAD-2185 2026-12-16 rigbatch, the stock 1.17 card, hidden, muted: newbuild/gmjob.sh: the game started its Jet Fighter Attack (21) and the mode started in its place
    "godzilla_pro-1.16",             # PAD-710 run all2: Jet Fighter Attack (21): the game's start taken, starts 0 -> 1, completed by its clock: stopped 1, reason 1, STARTED audit 0 -> 1, COMPLETED 0 -> 1
    "godzilla_pro-1.17",   # PAD-2185 2026-12-16 rigbatch, the stock 1.17 card, hidden, muted: newbuild/gmjob.sh: the game started its Jet Fighter Attack (21) and the mode started in its place
    "iron_maiden_le-1.18",           # PAD-710 run all2: Rime of the Ancient Mariner Hurry Up (5): the game's start taken, starts 0 -> 1, completed by its clock: stopped 1
    "iron_maiden_pro-1.18",          # PAD-710 run all2: Rime of the Ancient Mariner Hurry Up (5): the game's start taken, starts 0 -> 1, completed by its clock: stopped 1. PAD-716: Soul Shard Hurry Up (0) under a running Fear of the Dark: the song records it won, it sets itself back
    "jaws_le-1.02",                  # PAD-710 run all2: Super Buoys (29): the game's start taken, starts 0 -> 1, completed by its clock: stopped 1, reason 1
    "jaws_pro-1.02",                 # PAD-710 run all2: Super Buoys (29): the game's start taken, starts 0 -> 1, completed by its clock: stopped 1, reason 1
    "john_wick_le-1.02",             # PAD-710 run all2: Lights Out (0): the game's start taken, starts 0 -> 1, completed by its clock: stopped 1, wins 0 -> 1
    "john_wick_pro-1.02",            # PAD-710 run all2: Lights Out (0): the game's start taken, starts 0 -> 1, completed by its clock: stopped 1, wins 0 -> 1
    "jurassic_park_le-1.16",         # PAD-710 run all2: Chaos Hurry Up (4): the game's start taken, starts 0 -> 1, completed by its clock: stopped 1. PAD-716: its six T-Rex and Ctrl Room modes (7-12), taken twice in a game: COMPLETED audit 0 -> 2
    "king_kong_le-0.97",             # PAD-710 run all2: King Kombos (27): the game's start taken, starts 0 -> 1, completed by its clock: stopped 1, reason 1
    "king_kong_pro-0.97",            # PAD-710 run all2: King Kombos (27): the game's start taken, starts 0 -> 1, completed by its clock: stopped 1, reason 1
    "led_zeppelin_le-1.22",          # PAD-710 run all2: Black Dog (1): the game's start taken, starts 0 -> 1, completed by its clock: stopped 1, wins 0 -> 1
    "led_zeppelin_pro-1.22",         # PAD-710 run all2: Black Dog (1): the game's start taken, starts 0 -> 1, completed by its clock: stopped 1, wins 0 -> 1
    "mando_le-1.45",                 # PAD-710 run all2: Super Skill Shot (10): the game's start taken, starts 0 -> 1, completed by its clock: stopped 1, wins 0 -> 1
    "mando_pro-1.45",                # PAD-710 run all2: Super Skill Shot (10): the game's start taken, starts 0 -> 1, completed by its clock: stopped 1, wins 0 -> 1
    "munsters_le-1.28",              # PAD-710 run all2: Lily Mode (3): the game's start taken, starts 0 -> 1, completed by its clock: stopped 1, wins 0 -> 1
    "munsters_pro-1.28",             # PAD-710 run all2: Lily Mode (3): the game's start taken, starts 0 -> 1, completed by its clock: stopped 1, wins 0 -> 1
    "rush_le-1.19",                  # PAD-710 run all2: La Villa Strangiato (2): the game's start taken, starts 0 -> 1, completed by its clock: stopped 1, wins 0 -> 1
    "rush_pro-1.19",                 # PAD-710 run all2: La Villa Strangiato (2): the game's start taken, starts 0 -> 1, completed by its clock: stopped 1, wins 0 -> 1
    "star_wars_le-1.31",             # PAD-710 run all2: Hoth I (0): the game's start taken, starts 0 -> 1, completed by its clock: stopped 1, wins 0 -> 1
    "star_wars_pro-1.31",            # PAD-710 run all2: Hoth I (0): the game's start taken, starts 0 -> 1, completed by its clock: stopped 1, wins 0 -> 1
    "sword_of_rage_le-1.19",         # PAD-710 run all2: Sand Worm (0): the game's start taken, starts 0 -> 1, completed by its clock: stopped 1, wins 0 -> 1
    "sword_of_rage_pro-1.19",        # PAD-710 run all2: Sand Worm (0): the game's start taken, starts 0 -> 1, completed by its clock: stopped 1, wins 0 -> 1
    "turtles_le-1.59",               # PAD-710 run all2: Training Level Two (0): the game's start taken, starts 0 -> 1, completed by its clock: stopped 1, wins 0 -> 1
    "turtles_pro-1.59",              # PAD-710 run all2: Training Level Two (0): the game's start taken, starts 0 -> 1, completed by its clock: stopped 1, wins 0 -> 1
    "venom_le-1.07",                 # PAD-710 run r3: Mini Mode 01 (19) - the game started it itself as the ball started and the mode took it; the test's start completed it by its clock: stopped 1, wins 0 -> 1
    "venom_pro-1.07",                # PAD-710 run r3: the same on the stock Pro card: stopped 1, wins 0 -> 1
    "jurassic_park_pro-1.16",        # PAD-710 run r3: Escape Nublar (127): starts 0 -> 1, completed by its clock: stopped 1. PAD-716: Trex Chase (119), Trex Rampage (120), Ctrl Room Virus Attack (121) and Restore Power (122) keep their own stopped byte (v[32] / v[55]): taken twice in a game, COMPLETED audit 0 -> 2
    "aerosmith-1.16",                # PAD-710 run plain2: Super Scoring (0): its books, the game played on: STARTED audit 0 -> 1. PAD-714 run fplainall: Super Scoring (0): its books: STARTED audit 0 -> 1; the game played on (the game's own audit ids)
    "aerosmith_le-1.16",             # PAD-710 run plain2: Super Scoring (0): its books, the game played on: STARTED audit 0 -> 1. PAD-714 run fplainall: Super Scoring (0): its books: STARTED audit 0 -> 1; the game played on (the game's own audit ids)
    "batman-1.14",                   # PAD-710 run plain2: Catwoman (episodes 19-20) (1): its books, the game played on: STARTED audit 0 -> 1, COMPLETED audit 0 -> 1. PAD-714 run fplainall: Catwoman (episodes 19-20) (1): its books: STARTED audit 0 -> 1, COMPLETED audit 0 -> 1; the game played on (the game's own audit ids)
    "beatles-1.29",                  # PAD-710 run plain2: All My Loving (0): its books, the game played on: STARTED audit 0 -> 1, COMPLETED audit 0 -> 1. PAD-714 run fplainall: All My Loving (0): its books: STARTED audit 0 -> 1, COMPLETED audit 0 -> 1; the game played on (the game's own audit ids)
    "elvira3-1.13",                  # PAD-710 run plain2: Houses (whichever House is selected) (0): its books, the game played on: STARTED audit 0 -> 1. PAD-714 run fplainall: Houses (whichever House is selected) (0): its books: STARTED audit 0 -> 1; the game played on (the game's own audit ids)
    "guardians-1.15",                # PAD-710 run plain2: Super Scoring (0): its books, the game played on: STARTED audit +1. PAD-714 run fplainall: Super Scoring (0): its books: STARTED audit 0 -> 1; the game played on (the game's own audit ids)
    "guardians_le-1.15",             # PAD-710 run plain2: Super Scoring (0): its books, the game played on: STARTED audit 0 -> 1. PAD-714 run fplainall: Super Scoring (0): its books: STARTED audit 0 -> 1; the game played on (the game's own audit ids)
    "james_bond_le-1.06",            # PAD-710 run plain2: Ahoy Mr Bond Wizard Mode (6): its books, the game played on: STARTED audit 0 -> 1, PLAYED flag set, COMPLETED flag set. Challenge 1 (Ahoy Mr. Bond) taken by a mode file: STARTED audit 180, PLAYED flag 86, won: COMPLETED flag 89. PAD-715 place715.sh: Jetpack (28) and Bird One (29) Multiballs taken at their own starts on the last lock only (not at the lamps' lock check, not at an earlier lock): STARTED audit 0 -> 1, PLAYED flag set, no multiball served. PAD-714 run fplainall: Ahoy Mr Bond Wizard Mode (6): its books: STARTED audit 0 -> 1, PLAYED flag set, COMPLETED flag set; the game played on (the game's own audit ids)
    "james_bond_pro-1.06",           # PAD-710 run plain2: Ahoy Mr Bond Wizard Mode (6): its books, the game played on: STARTED audit 0 -> 1, PLAYED flag set, COMPLETED flag set. PAD-715 place715.sh: Jetpack (28) and Bird One (29) Multiballs as on LE. PAD-714 run fplainall: Ahoy Mr Bond Wizard Mode (6): its books: STARTED audit 0 -> 1, PLAYED flag set, COMPLETED flag set; the game played on (the game's own audit ids)
    "jurassic_park_the_pin-1.05",    # PAD-710 run plain2: Stegosaurus (0): its books, the game played on: STARTED audit 0 -> 1, COMPLETED audit 0 -> 1. PAD-715: Restore Power (5): STARTED audit 189 0 -> 1. PAD-714 run fplainall: Stegosaurus (0): its books: STARTED audit 0 -> 1, COMPLETED audit 0 -> 1; the game played on (the game's own audit ids)
    "metallica_spike-1.04",          # PAD-710 run plain2: Battery (0): its books, the game played on: STARTED audit 0 -> 1, COMPLETED audit 0 -> 1. PAD-714 run fplainall: Battery (0): its books: STARTED audit 0 -> 1, COMPLETED audit 0 -> 1; the game played on (the game's own audit ids)
    "star_wars_elg-1.10",            # PAD-710 run plain2: Orbits (1): no audit add, its flags only: COMPLETED flag 67 set, read back by the runtime
    "star_wars_elg-1.10/spike3",     # PAD-1286 2026-11-15 (Spike 3 rig slot 88, hidden, muted, C:/tmp/PAD-1286 place_probe_mode.c): Orbits (1): the game's start called as its rules call it taken, PLACE TEST ran its 8 s, ended WON: COMPLETED flag 67 set; the game played on to the cap
    "stranger_things-1.13",          # PAD-710 run plain2: Bullshit Scoring (0): its books, the game played on: STARTED audit 0 -> 1, PLAYED flag set. PAD-714 run fplainall: Bullshit Scoring (0): its books: STARTED audit 0 -> 1, PLAYED flag set; the game played on (the game's own audit ids)
    "stranger_things_le-1.13",       # PAD-710 run plain2: Bullshit Scoring (0): its books, the game played on: STARTED audit 0 -> 1, PLAYED flag set. PAD-714 run fplainall: Bullshit Scoring (0): its books: STARTED audit 0 -> 1, PLAYED flag set; the game played on (the game's own audit ids)
    "uncanny_xmen_le-0.98",          # PAD-710 run plain2: Fastball Special (0): its books, the game played on: STARTED audit 0 -> 1, COMPLETED audit 0 -> 1. PAD-714 run fplainall: Fastball Special (0): its books: STARTED audit 0 -> 1, COMPLETED audit 0 -> 1; the game played on (the game's own audit ids)
    "uncanny_xmen_pro-0.98",         # PAD-710 run plain2: Fastball Special (0): its books, the game played on: STARTED audit 0 -> 1, COMPLETED audit 0 -> 1. PAD-714 run fplainall: Fastball Special (0): its books: STARTED audit 0 -> 1, COMPLETED audit 0 -> 1; the game played on (the game's own audit ids)
    # PAD-714: the older builds (and Bond 60th 1.11), each build's own port - shipped, or derived as on a card - with
    # a mode file in the place of one of its game modes (C:\tmp\PAD-714\rig, place_job2c.sh / place_job4b.sh)
    "aerosmith_le-1.15",             # PAD-714 run fplainall: Super Scoring (0): its books: STARTED audit 0 -> 1; the game played on
    "avengers_infinity_le-1.09",     # PAD-714 run fcpp: Super Reactor (19): won: stopped 0 -> 1, STARTED audit 0 -> 1; the game played on
    "batman-1.13",                   # PAD-714 run fplainall: Catwoman (episodes 19-20) (1): its books: STARTED audit 0 -> 1, COMPLETED audit 0 -> 1; the game played on
    "deadpool_le-1.14",              # PAD-714 run fcpp: Disco Loops (19): won: stopped 0 -> 1, STARTED audit 0 -> 1; the game played on
    "foo_fighters_le-1.03",          # PAD-714 run f2cpp: Super Skill Shot (8): starts 0 -> 1, won: stopped 0 -> 1, wins 0 -> 1; the game played on
    "godzilla_le-1.13",              # PAD-714 run fcpp: Hedorah (25): won: stopped 0 -> 1, STARTED audit 0 -> 1; the game played on
    "godzilla_pro-1.15",             # PAD-714 run fcpp: Hedorah (25): won: stopped 0 -> 1, STARTED audit 0 -> 1; the game played on
    "guardians_le-1.14",             # PAD-714 run fplainall: Super Scoring (0): its books: STARTED audit 0 -> 1; the game played on
    "iron_maiden_le-1.16",           # PAD-714 run fcpp: Rime of the Ancient Mariner Hurry Up (5): won: stopped 0 -> 1; the game played on
    "james_bond_60th_le-1.11",       # PAD-714 run take1: Villain Mode (0): taken, counting only as ours (the Villain Mode keeps no books), won; the game played on
    "jaws_le-1.01",                  # PAD-714 run fcpp: Super Buoys (29): starts 0 -> 1, won: stopped 0 -> 1, STARTED audit 0 -> 1, COMPLETED audit 0 -> 1; the game played on
    "john_wick_le-1.01",             # PAD-714 run f2cpp: Lights Out (0): starts 0 -> 1, won: stopped 0 -> 1, wins 0 -> 1; the game played on
    "jurassic_park_le-1.15",         # PAD-714 run f2cpp: Trex Chase (119): starts 0 -> 1, won: stopped 0 -> 1; the game played on
    "king_kong_le-0.96",             # PAD-714 run fcpp: King Kombos (27): won: stopped 0 -> 1, STARTED audit 0 -> 1; the game played on
    "led_zeppelin_le-1.21",          # PAD-714 run fcpp: Black Dog (1): starts 0 -> 1, won: stopped 0 -> 1, wins 0 -> 1; the game played on
    "mando_le-1.44",                 # PAD-714 run fcpp: Super Skill Shot (10): starts 0 -> 1, won: stopped 0 -> 1, wins 0 -> 1; the game played on
    "metallica_spike-1.03",          # PAD-714 run fplainall: Battery (0): its books: STARTED audit 0 -> 1, COMPLETED audit 0 -> 1; the game played on
    "munsters_le-1.27",              # PAD-714 run f2cpp: Lily Mode (3): starts 0 -> 1, won: stopped 0 -> 1, wins 0 -> 1; the game played on
    "rush_le-1.18",                  # PAD-714 run fcpp: La Villa Strangiato (2): starts 0 -> 1, won: stopped 0 -> 1, wins 0 -> 1; the game played on
    "star_wars_le-1.30",             # PAD-714 run fcpp: Hoth I (0): starts 0 -> 1, won: stopped 0 -> 1, wins 0 -> 1; the game played on
    "stranger_things_le-1.12",       # PAD-714 run fplainall: Where's Barb (11): its books: STARTED audit 0 -> 1, COMPLETED audit 0 -> 1; the game played on
    "sword_of_rage_le-1.18",         # PAD-714 run fcpp: Sand Worm (0): starts 0 -> 1, won: stopped 0 -> 1, wins 0 -> 1; the game played on
    "turtles_pro-1.58",              # PAD-714 run fcpp: Training Level Two (0): starts 0 -> 1, won: stopped 0 -> 1, wins 0 -> 1; the game played on
    "uncanny_xmen_le-0.97",          # PAD-714 run f2plain: Fastball Special (0): its books: STARTED audit 0 -> 1, COMPLETED audit 0 -> 1; the game played on
    "pokemon_le-0.88/spike3",            # PAD-2506 2026-12-26 rulesproof.sh (hidden, muted): rule 26: ran in its place, STARTED audit 164 and COMPLETED 165 counted
    "fallout_le-0.83/spike3",            # PAD-2506 2026-12-26 rulesproof.sh (hidden, muted): Gulper (22): ran in its place, STARTED audit 261 and COMPLETED 262 counted
    "transformers_mtmte_le-1.00/spike3", # PAD-2506 2026-12-26 rulesproof.sh (hidden, muted): Stunt Loop (7): ran in its place, its two audits counted
    "ac_dc_remastered-0.87/spike3",      # PAD-2506 2026-12-26 rulesproof.sh (hidden, muted): Super Loops (3): ran in its place, STARTED audit 217 counted (it keeps no COMPLETED)
    "star_wars_2025_le-0.98/spike3",     # PAD-2506 2026-12-26 rulesproof.sh (hidden, muted): Sarlacc Escape (60): ours ran in its place and counted as it
    "pokemon_pro-0.88/spike3",           # PAD-2506 2026-12-26 rulesproof.sh (hidden, muted): ours in place of rule 26
    "star_wars_2025_pro-0.98/spike3",    # PAD-2506 2026-12-26 rulesproof.sh (hidden, muted): ours in place of rule 60
    "walking_dead_remastered_le-0.95/spike3", # PAD-2506 2026-12-26 rulesproof.sh (hidden, muted): a mode of ours in a game mode's place
})
#: PAD-710: what counting as the game's mode needs: the game's own mode framework (mode_framework.py)
PLACE_COUNT_NEEDS = (("mode_player",), (), ("mode_slot_stop", "mode_stopped_at"))


def _seen_running(port, i):
    """PAD-2506: True when the 64-bit runtime can ask whether the game's mode ``i`` runs (pad_mode_runtime.c's
    gm_running64): its `rule` row's running virtual on a C++ title, and on a plain-C one the flag, process or byte of
    the `gmode` row with the same start. Spike 3 only: the 32-bit runtime hooks the modes' stops instead."""
    if not port or port.get("arch") != "a64":       # parity: Spike 2's runtime sees a mode end by its stop
        return False
    if i in port["rule"]:
        return "stock_slot_running" in port["value"]
    start = port["site"].get("block_start_%d" % i)
    for site, at in port["site"].items():
        n = site[len("gmode_start_"):] if site.startswith("gmode_start_") else ""
        if n.isdigit() and start and at[0] == start[0]:
            return any("gmode_%s_%s" % (k, n) in port[kind] for k in ("flag", "proc", "on", "is")
                       for kind in ("value", "data", "site"))
    return False


def _place_counts(port):
    """PAD-710: 1 when the port names the game's own mode framework (a mode in one's place counts as it). PAD-714: the
    player getter, or on an older build that reads the player up inline the byte itself (``data mode_player_at``)."""
    sites, _data, values = PLACE_COUNT_NEEDS
    return (bool(port) and (all(n in port["site"] for n in sites) or bool(port["data"].get("mode_player_at")))
            and all(n in port["value"] for n in values))


def _plain_books(port, i):
    """PAD-710: 1 when a plain-C port names the books of its mode ``i`` (its STARTED / COMPLETED audits, its PLAYED /
    COMPLETED flags) and the framework's audit add: a mode in its place counts as it."""
    if not port:
        return False
    audits = "audit_add" in port["site"] and any("place_%s_%d" % (k, i) in port["value"]
                                                 for k in ("audit_started", "audit_completed"))
    flags = bool(port["data"].get("game_flags")) and any("place_%s_%d" % (k, i) in port["value"]
                                                         for k in ("flag_played", "flag_completed"))
    return audits or flags


def _places(port):
    """PAD-710: ``((id, name, counts), ...)``, in id order: the game's own modes a mode may run in the place of - the
    ones whose START the port names (PAD-363's block lines: with the mode's object on a C++ title; on a plain-C title
    the ones whose own books the port names), and not one of the battle selection's battles where the build has one
    (those are the battle hat's, PAD-706). ``counts``: the mode counts as the game's (the C++ framework, or the plain-C
    mode's books)."""
    if not port:
        return ()
    counts = _place_counts(port)
    roster = "roster_start" in port["site"]
    out = []
    for i, name, _on in _game_modes(port):
        if port["data"].get("block_obj_%d" % i):
            c = counts
        elif _plain_books(port, i):
            c = True
        elif _seen_running(port, i):                 # PAD-2506: Spike 3's modes with no books of their own
            c = False
        else:
            continue
        if roster and name.startswith("Battle vs"):
            continue
        out.append((i, name, c))
    return tuple(out)


def _places_plain(port):
    """PAD-2005: the ids of :func:`_places` with no mode object (a plain-C title's starts take arguments of their own,
    so the runtime cannot run one for a mode handing its place back)."""
    return tuple(i for i, _n, _c in _places(port) if not port["data"].get("block_obj_%d" % i))


def _place_cannot(key, label, port=None):
    """PAD-710: the ``cannot`` entry for a mode in the place of one of the game's own modes on build ``key``, or ()."""
    if not _places(port):
        return (("place", "%s names none of its own modes' starts with the mode they start, so a mode of yours cannot "
                          "run in the place of one there yet." % label),)
    if key in PLACE_PROVEN:
        return ()
    return (("place", "The app has found %s's own modes' starts but has not yet seen a mode of yours run in the place "
                      "of one in the emulator, so it cannot here yet." % label),)


#: PAD-747: a mode that starts once the player has completed some of the game's own modes (the mode file's
#: ``starts_on completed``, a blocks mode's When the player has completed some of the game's modes; MODE_SDK.md "The
#: game's modes completed"). The builds where it was seen in the emulator: one of the game's modes completed - the
#: game's own STOP of it entered with "completed" on a C++ title, its COMPLETED audit or flag on a plain-C one - and a
#: mode file waiting for that one started (rig sweep, C:\tmp\PAD-747\rig).
DONE_PROVEN = frozenset({
    "king_kong_le-1.00",              # PAD-1555 2026-11-24 newbuild/gmjob.sh (stock card, hidden, muted): King Kombos (27) completed in a mode's place, and a mode file waiting for 1 started on it
    "king_kong_le-1.01",              # PAD-1555 2026-11-24 newbuild/gmjob.sh (stock card, hidden, muted): King Kombos (27) completed in a mode's place, and a mode file waiting for 1 started on it
    "king_kong_pro-1.01",             # PAD-1555 2026-11-24 newbuild/gmjob.sh (stock card, hidden, muted): King Kombos (27) completed in a mode's place, and a mode file waiting for 1 started on it
    "avengers_infinity_le-1.12",      # PAD-1555 2026-11-24 newbuild/gmjob.sh (stock card, hidden, muted): Super Reactor (19) completed in a mode's place, and a mode file waiting for 1 started on it
    "avengers_infinity_pro-1.12",     # PAD-1555 2026-11-24 newbuild/gmjob.sh (stock card, hidden, muted): Super Reactor (19) completed in a mode's place, and a mode file waiting for 1 started on it
    "foo_fighters_le-1.05",           # PAD-1555 2026-11-24 newbuild/gmjob.sh (stock card, hidden, muted): Super Skill Shot (8) completed in a mode's place, and a mode file waiting for 1 started on it
    "foo_fighters_pro-1.05",          # PAD-1555 2026-11-24 newbuild/gmjob.sh (stock card, hidden, muted): Super Skill Shot (8) completed in a mode's place, and a mode file waiting for 1 started on it
    "dungeons_and_dragons_le-1.11",   # PAD-1555 2026-11-24 newbuild/gmjob.sh (stock card, hidden, muted): Mimic Hurry Up (12) completed in a mode's place, and a mode file waiting for 1 started on it
    "dungeons_and_dragons_pro-1.11",  # PAD-1555 2026-11-24 newbuild/gmjob.sh (stock card, hidden, muted): Map Choosen Ritual Singleball (53) completed in a mode's place, and a mode file waiting for 1 started on it
    "metallica_spike-1.05",           # PAD-1555 2026-11-24 newbuild/gmjob.sh (stock card, hidden, muted): Battery (0) completed in a mode's place, and a mode file waiting for 1 started on it
    "aerosmith-1.16",               # PAD-747 sweep: Medley Multiball (128) completed - its COMPLETED flag - and a mode file waiting for 1 started on it
    "aerosmith_le-1.15",            # PAD-747 sweep: Medley Multiball (128) completed - its COMPLETED flag - and a mode file waiting for 1 started on it
    "aerosmith_le-1.16",            # PAD-747 sweep: Medley Multiball (128) completed - its COMPLETED flag - and a mode file waiting for 1 started on it
    "avengers_infinity_le-1.09",    # PAD-747 sweep: Super Reactor (19) completed - its stop, completed - and a mode file waiting for 1 started on it
    "avengers_infinity_le-1.10",    # PAD-747 sweep: Super Reactor (19) completed - its stop through its vtable, completed - and a mode file waiting for 1 started on it
    "avengers_infinity_pro-1.10",   # PAD-747 sweep: Super Reactor (19) completed - its stop, completed - and a mode file waiting for 1 started on it
    "batman-1.13",                  # PAD-747 sweep: Catwoman (episodes 19-20) (1) completed - its COMPLETED audit - and a mode file waiting for 1 started on it
    "batman-1.14",                  # PAD-747 sweep: Catwoman (episodes 19-20) (1) completed - its COMPLETED audit - and a mode file waiting for 1 started on it
    "beatles-1.29",                 # PAD-747 sweep: All My Loving (0) completed - its COMPLETED audit - and a mode file waiting for 1 started on it
    "deadpool_le-1.14",             # PAD-747 sweep: Disco Loops (19) completed - its stop, completed - and a mode file waiting for 1 started on it
    "deadpool_le-1.16",             # PAD-747 sweep: Disco Loops (19) completed - its stop, completed - and a mode file waiting for 1 started on it
    "deadpool_pro-1.16",            # PAD-747 sweep: Disco Loops (19) completed - its stop, completed - and a mode file waiting for 1 started on it
    "dungeons_and_dragons_le-1.00", # PAD-747 sweep: Mimic Hurry Up (12) completed - its stop, completed - and a mode file waiting for 1 started on it
    "dungeons_and_dragons_le-1.10", # PAD-747 sweep: Mimic Hurry Up (12) completed - its stop, completed - and a mode file waiting for 1 started on it
    "dungeons_and_dragons_pro-1.10", # PAD-747 sweep: Map Choosen Ritual Singleball (53) completed - its stop, completed - and a mode file waiting for 1 started on it
    "elvira3-1.13",                 # PAD-747 sweep: ABOB (128) completed - its COMPLETED audit - and a mode file waiting for 1 started on it
    "foo_fighters_le-1.03",         # PAD-747 sweep: Super Skill Shot (8) completed - its stop, completed - and a mode file waiting for 1 started on it
    "foo_fighters_le-1.04",         # PAD-747 sweep: Super Skill Shot (8) completed - its stop, completed - and a mode file waiting for 1 started on it
    "foo_fighters_pro-1.04",        # PAD-747 sweep: Super Skill Shot (8) completed - its stop, completed - and a mode file waiting for 1 started on it
    "godzilla_le-1.13",             # PAD-747 sweep: Hedorah (25) completed - its stop through its vtable, completed - and a mode file waiting for 1 started on it
    "godzilla_le-1.16",             # PAD-747 sweep: Super Train (18) completed - its stop, completed - and a mode file waiting for 1 started on it
    "godzilla_le-1.17",   # PAD-2185 2026-12-16 rigbatch, the stock 1.17 card, hidden, muted: newbuild/gmjob.sh: player 1 completed the game's Jet Fighter Attack (21), and the mode waiting for 1 started
    "godzilla_pro-1.15",            # PAD-747 sweep: Hedorah (25) completed - its stop through its vtable, completed - and a mode file waiting for 1 started on it
    "godzilla_pro-1.16",            # PAD-747 sweep: Jet Fighter Attack (21) completed - its stop, completed - and a mode file waiting for 1 started on it
    "godzilla_pro-1.17",   # PAD-2185 2026-12-16 rigbatch, the stock 1.17 card, hidden, muted: newbuild/gmjob.sh: player 1 completed the game's Jet Fighter Attack (21), and the mode waiting for 1 started
    "guardians-1.15",               # PAD-747 sweep: Cherry Bomb Multiball (128) completed - its COMPLETED flag - and a mode file waiting for 1 started on it
    "guardians_le-1.14",            # PAD-747 sweep: Cherry Bomb Multiball (128) completed - its COMPLETED flag - and a mode file waiting for 1 started on it
    "guardians_le-1.15",            # PAD-747 sweep: Cherry Bomb Multiball (128) completed - its COMPLETED flag - and a mode file waiting for 1 started on it
    "iron_maiden_le-1.16",          # PAD-747 sweep: Rime of the Ancient Mariner Hurry Up (5) completed - its stop through its vtable, completed - and a mode file waiting for 1 started on it
    "iron_maiden_le-1.18",          # PAD-747 sweep: Rime of the Ancient Mariner Hurry Up (5) completed - its stop through its vtable, completed - and a mode file waiting for 1 started on it
    "iron_maiden_pro-1.18",         # PAD-747 sweep: Rime of the Ancient Mariner Hurry Up (5) completed - its stop through its vtable, completed - and a mode file waiting for 1 started on it
    "james_bond_le-1.06",           # PAD-747 sweep: Ahoy Mr Bond Wizard Mode (6) completed - its COMPLETED flag - and a mode file waiting for 1 started on it
    "james_bond_pro-1.06",          # PAD-747 sweep: Ahoy Mr Bond Wizard Mode (6) completed - its COMPLETED flag - and a mode file waiting for 1 started on it
    "jaws_le-1.01",                 # PAD-747 sweep: Super Buoys (29) completed - its stop through its vtable, completed - and a mode file waiting for 1 started on it
    "jaws_le-1.02",                 # PAD-747 sweep: Super Buoys (29) completed - its stop through its vtable, completed - and a mode file waiting for 1 started on it
    "jaws_pro-1.02",                # PAD-747 sweep: Cast N Catch 1 (12) completed - its stop through its vtable, completed - and a mode file waiting for 1 started on it
    "john_wick_le-1.01",            # PAD-747 sweep: Lights Out (0) completed - its stop through its vtable, completed - and a mode file waiting for 1 started on it
    "john_wick_le-1.02",            # PAD-747 sweep: Lights Out (0) completed - its stop through its vtable, completed - and a mode file waiting for 1 started on it
    "john_wick_pro-1.02",           # PAD-747 sweep: Lights Out (0) completed - its stop through its vtable, completed - and a mode file waiting for 1 started on it
    "jurassic_park_le-1.15",        # PAD-747 sweep: Trex Chase (119) completed - its stop, completed - and a mode file waiting for 1 started on it
    "jurassic_park_le-1.16",        # PAD-747 sweep: Chaos Hurry Up (4) completed - its stop, completed - and a mode file waiting for 1 started on it
    "jurassic_park_pro-1.16",       # PAD-747 sweep: Escape Nublar (127) completed - its stop through its vtable, completed - and a mode file waiting for 1 started on it
    "jurassic_park_the_pin-1.05",   # PAD-747 sweep: Stegosaurus (0) completed - its COMPLETED audit - and a mode file waiting for 1 started on it
    "king_kong_le-0.96",            # PAD-747 sweep: King Kombos (27) completed - its stop through its vtable, completed - and a mode file waiting for 1 started on it
    "king_kong_le-0.97",            # PAD-747 sweep: King Kombos (27) completed - its stop through its vtable, completed - and a mode file waiting for 1 started on it
    "king_kong_pro-0.97",           # PAD-747 sweep: King Kombos (27) completed - its stop through its vtable, completed - and a mode file waiting for 1 started on it
    "led_zeppelin_le-1.21",         # PAD-747 sweep: Black Dog (1) completed - its stop, completed - and a mode file waiting for 1 started on it
    "led_zeppelin_le-1.22",         # PAD-747 sweep: Black Dog (1) completed - its stop, completed - and a mode file waiting for 1 started on it
    "led_zeppelin_pro-1.22",        # PAD-747 sweep: Black Dog (1) completed - its stop, completed - and a mode file waiting for 1 started on it
    "mando_le-1.44",                # PAD-747 sweep: Super Skill Shot (10) completed - its stop, completed - and a mode file waiting for 1 started on it
    "mando_le-1.45",                # PAD-747 sweep: Super Skill Shot (10) completed - its stop, completed - and a mode file waiting for 1 started on it
    "mando_pro-1.45",               # PAD-747 sweep: Super Skill Shot (10) completed - its stop, completed - and a mode file waiting for 1 started on it
    "metallica_spike-1.03",         # PAD-747 sweep: Battery (0) completed - its COMPLETED audit - and a mode file waiting for 1 started on it
    "metallica_spike-1.04",         # PAD-747 sweep: Battery (0) completed - its COMPLETED audit - and a mode file waiting for 1 started on it
    "munsters_le-1.27",             # PAD-747 sweep: Lily Mode (3) completed - its stop, completed - and a mode file waiting for 1 started on it
    "munsters_le-1.28",             # PAD-747 sweep: Lily Mode (3) completed - its stop, completed - and a mode file waiting for 1 started on it
    "munsters_pro-1.28",            # PAD-747 sweep: Lily Mode (3) completed - its stop, completed - and a mode file waiting for 1 started on it
    "rush_le-1.18",                 # PAD-747 sweep: La Villa Strangiato (2) completed - its stop, completed - and a mode file waiting for 1 started on it
    "rush_le-1.19",                 # PAD-747 sweep: La Villa Strangiato (2) completed - its stop, completed - and a mode file waiting for 1 started on it
    "rush_pro-1.19",                # PAD-747 sweep: La Villa Strangiato (2) completed - its stop, completed - and a mode file waiting for 1 started on it
    "star_wars_elg-1.10",           # PAD-747 sweep: Orbits (1) completed - its COMPLETED flag - and a mode file waiting for 1 started on it
    "star_wars_elg-1.10/spike3",    # PAD-1286 2026-11-15 (Spike 3 rig slot 88, the same run): Orbits (1) completed by a mode in its place - its COMPLETED flag 67 - and DONE TEST (starts_on completed 1 1) started on it 16 ms later
    "star_wars_le-1.30",            # PAD-747 sweep: Hoth I (0) completed - its stop, completed - and a mode file waiting for 1 started on it
    "star_wars_le-1.31",            # PAD-747 sweep: Hoth I (0) completed - its stop, completed - and a mode file waiting for 1 started on it
    "star_wars_pro-1.31",           # PAD-747 sweep: Hoth I (0) completed - its stop, completed - and a mode file waiting for 1 started on it
    "stranger_things-1.13",         # PAD-747 sweep: Wheres Barb (128) completed - its COMPLETED audit - and a mode file waiting for 1 started on it
    "stranger_things_le-1.12",      # PAD-747 sweep: Where's Barb (11) completed - its COMPLETED audit - and a mode file waiting for 1 started on it
    "stranger_things_le-1.13",      # PAD-747 sweep: Wheres Barb (128) completed - its COMPLETED audit - and a mode file waiting for 1 started on it
    "sword_of_rage_le-1.18",        # PAD-747 sweep: Sand Worm (0) completed - its stop, completed - and a mode file waiting for 1 started on it
    "sword_of_rage_le-1.19",        # PAD-747 sweep: Sand Worm (0) completed - its stop, completed - and a mode file waiting for 1 started on it
    "sword_of_rage_pro-1.19",       # PAD-747 sweep: Sand Worm (0) completed - its stop, completed - and a mode file waiting for 1 started on it
    "turtles_le-1.59",              # PAD-747 sweep: Training Level Two (0) completed - its stop, completed - and a mode file waiting for 1 started on it
    "turtles_pro-1.58",             # PAD-747 sweep: Training Level Two (0) completed - its stop, completed - and a mode file waiting for 1 started on it
    "turtles_pro-1.59",             # PAD-747 sweep: Training Level Two (0) completed - its stop, completed - and a mode file waiting for 1 started on it
    "uncanny_xmen_le-0.97",         # PAD-747 sweep: Fastball Special (0) completed - its COMPLETED audit - and a mode file waiting for 1 started on it
    "uncanny_xmen_le-0.98",         # PAD-747 run x1: A Fiery Assault (3), a mission, completed in its place - its COMPLETED audit - and MINI WIZ (starts_on completed 1 of the eight missions) started 16 ms later; sweep: Fastball Special (0) completed - its COMPLETED audit - and a mode file waiting for 1 started on it
    "uncanny_xmen_pro-0.98",        # PAD-747 sweep: Fastball Special (0) completed - its COMPLETED audit - and a mode file waiting for 1 started on it
    "venom_le-1.07",                # PAD-747 sweep: Riot Mode (12) completed - its stop through its vtable, completed - and a mode file waiting for 1 started on it
    "venom_pro-1.07",               # PAD-747 sweep: Riot Mode (12) completed - its stop through its vtable, completed - and a mode file waiting for 1 started on it
    "pokemon_le-0.88/spike3",            # PAD-2506 2026-12-26 rulesproof.sh (hidden, muted): rule 26 completed (its COMPLETED audit): a mode waiting for 1 started
    "fallout_le-0.83/spike3",            # PAD-2506 2026-12-26 rulesproof.sh (hidden, muted): Gulper (22) completed (its COMPLETED audit): a mode waiting for 1 started
    "transformers_mtmte_le-1.00/spike3", # PAD-2506 2026-12-26 rulesproof.sh (hidden, muted): Stunt Loop (7) completed (its COMPLETED audit): a mode waiting for 1 started
    "ac_dc_remastered-0.87/spike3",      # PAD-2506 2026-12-26 rulesproof.sh (hidden, muted): Jam Multiball's 21 jackpots, then DONE TEST began
    "star_wars_2025_le-0.98/spike3",     # PAD-2506 2026-12-26 rulesproof.sh (hidden, muted): Sarlacc Escape (60) completed: a mode waiting for it began
    "pokemon_pro-0.88/spike3",           # PAD-2506 2026-12-26 rulesproof.sh (hidden, muted): started after 1 completed
    "star_wars_2025_pro-0.98/spike3",    # PAD-2506 2026-12-26 rulesproof.sh (hidden, muted): started after 1 completed
    "walking_dead_remastered_le-0.95/spike3", # PAD-2506 2026-12-26 rulesproof.sh (hidden, muted): started after 1 completed
})
#: PAD-747: the ids of a plain-C build's modes with books and no start (pad_mode_runtime.c's DONE_EXTRA + n), at most
DONE_EXTRA, DONE_EXTRA_MAX = 128, 128


def _done_modes(port):
    """PAD-747: ``((id, name), ...)``, in id order: the game's own modes whose completion the runtime sees - on a C++
    title each mode object's (the framework's STOP, PAD-710's lines), on a plain-C title the ones whose COMPLETED audit
    (with the framework's audit add) or COMPLETED flag (with the flag bitmap) the port names, and after them (ids
    DONE_EXTRA + n) the modes the game keeps such books of that the port names no start of (`text done_name_<n>`)."""
    if not port:
        return ()
    counts = _place_counts(port)
    audits = "audit_add" in port["site"]
    flags = bool(port["data"].get("game_flags"))
    out = []
    for i, name, _on in _game_modes(port):
        if port["data"].get("block_obj_%d" % i):
            if counts:
                out.append((i, name))
        elif (audits and "place_audit_completed_%d" % i in port["value"]) or (
                flags and "place_flag_completed_%d" % i in port["value"]):
            out.append((i, name))
    n = 0                                            # the modes with books and no start (mode_framework.done_lines)
    while port["text"].get("done_name_%d" % n, "").strip() and n < DONE_EXTRA_MAX:
        if (audits and "done_audit_%d" % n in port["value"]) or (flags and "done_flag_%d" % n in port["value"]):
            out.append((DONE_EXTRA + n, port["text"]["done_name_%d" % n].strip()))
        n += 1
    return tuple(out)


def _done_cannot(key, label, port=None):
    """PAD-747: the ``cannot`` entry for a mode started by the game's own modes completed on build ``key``, or ()."""
    if not _done_modes(port):
        return (("done", "The app cannot tell when %s's own modes are completed, so a mode of yours cannot start on "
                         "them there yet." % label),)
    if key in DONE_PROVEN:
        return ()
    return (("done", "The app has found how %s records its own modes completed but has not yet seen a mode of yours "
                     "start on them in the emulator, so it cannot here yet." % label),)


#: PAD-1537: a mode that runs WITH one of the game's own modes - starts as the game's START of it goes ahead, ends as its
#: STOP runs - for an intro and an outro of the player's own (the mode file's ``starts_on with_game``; MODE_SDK.md "An
#: intro and an outro for one of the game's own modes"). The builds where it was seen in the emulator: a mode file
#: following one of the game's modes started with it and ended with it (C:\tmp\PAD-1537).
WITH_PROVEN = frozenset({
    "metallica_spike-1.05",          # PAD-1555 2026-11-24 newbuild/gmjob.sh (plain C, PAD_TEST_PLAIN_START): Battery (0) - started with it, ended with it as the ball ended
    "king_kong_le-1.00",              # PAD-1555 2026-11-24 newbuild/gmjob.sh (stock card, hidden, muted): King Kombos (27): started with the game's start, ended with its stop
    "king_kong_le-1.01",              # PAD-1555 2026-11-24 newbuild/gmjob.sh (stock card, hidden, muted): King Kombos (27): started with the game's start, ended with its stop
    "king_kong_pro-1.01",             # PAD-1555 2026-11-24 newbuild/gmjob.sh (stock card, hidden, muted): King Kombos (27): started with the game's start, ended with its stop
    "avengers_infinity_le-1.12",      # PAD-1555 2026-11-24 newbuild/gmjob.sh (stock card, hidden, muted): Super Reactor (19): started with the game's start, ended with its stop
    "avengers_infinity_pro-1.12",     # PAD-1555 2026-11-24 newbuild/gmjob.sh (stock card, hidden, muted): Super Reactor (19): started with the game's start, ended with its stop
    "foo_fighters_le-1.05",           # PAD-1555 2026-11-24 newbuild/gmjob.sh (stock card, hidden, muted): Super Skill Shot (8): started with the game's start, ended with its stop
    "foo_fighters_pro-1.05",          # PAD-1555 2026-11-24 newbuild/gmjob.sh (stock card, hidden, muted): Super Skill Shot (8): started with the game's start, ended with its stop
    "dungeons_and_dragons_le-1.11",   # PAD-1555 2026-11-24 newbuild/gmjob.sh (stock card, hidden, muted): Mimic Hurry Up (12): started with the game's start, ended with its stop
    "dungeons_and_dragons_pro-1.11",  # PAD-1555 2026-11-24 newbuild/gmjob.sh (stock card, hidden, muted): Map Choosen Ritual Singleball (53): started with the game's start, ended with its stop
    "aerosmith-1.16",                # PAD-1537 rig (plain C, PAD_TEST_PLAIN_START): Super Scoring (0) - started with it, its clock ended it
    "aerosmith_le-1.16",             # PAD-1537 rig (plain C, PAD_TEST_PLAIN_START): Super Scoring (0) - started with it, its clock ended it
    "avengers_infinity_le-1.10",     # PAD-1537 rig: Super Reactor (19) followed twice
    "avengers_infinity_pro-1.10",    # PAD-1537 rig: Super Reactor (19) followed twice
    "batman-1.14",                   # PAD-1537 rig (plain C, PAD_TEST_PLAIN_START): Batphone Hurry Up (0) - started with it, its clock ended it
    "beatles-1.29",                  # PAD-1537 rig (plain C, PAD_TEST_PLAIN_START): All My Loving (0) - started with it, its clock ended it
    "deadpool_le-1.16",              # PAD-1537 rig: Disco Loops (19) followed once, its second START refused by the game
    "deadpool_pro-1.16",             # PAD-1537 rig: Disco Loops (19) followed once, its second START refused by the game
    "dungeons_and_dragons_le-1.10",  # PAD-1537 rig: Mimic Hurry Up (12) followed twice
    "dungeons_and_dragons_pro-1.10", # PAD-1537 rig: Map Choosen Ritual Singleball (53) followed twice
    "elvira3-1.13",                  # PAD-1541 rig (plain C, through the game - House Lock started a House): Houses (0) - started with it, its clock ended it
    "foo_fighters_le-1.04",          # PAD-1537 rig: Super Skill Shot (8) followed twice
    "foo_fighters_pro-1.04",         # PAD-1537 rig: Super Skill Shot (8) followed twice
    "godzilla_le-1.16",              # PAD-1537 rig: Jet Fighter Attack (21) followed twice
    "godzilla_le-1.17",   # PAD-2185 2026-12-16 rigbatch, the stock 1.17 card, hidden, muted: newbuild/gmjob.sh: WITH TEST started with the game's Jet Fighter Attack (21) and ended with it
    "godzilla_pro-1.16",             # PAD-1537 rig: Jet Fighter Attack (21) followed twice
    "godzilla_pro-1.17",   # PAD-2185 2026-12-16 rigbatch, the stock 1.17 card, hidden, muted: newbuild/gmjob.sh: WITH TEST started with the game's Jet Fighter Attack (21) and ended with it
    "guardians-1.15",                # PAD-1537 rig (plain C, PAD_TEST_PLAIN_START): Super Scoring (0) - started with it, its clock ended it
    "guardians_le-1.15",             # PAD-1537 rig (plain C, PAD_TEST_PLAIN_START): Super Scoring (0) - started with it, its clock ended it
    "iron_maiden_le-1.18",           # PAD-1537 rig: Fear of the Dark (1) followed once, its second START refused by the game
    "iron_maiden_pro-1.18",          # PAD-1537 rig: Fear of the Dark (1) followed once, its second START refused by the game
    "james_bond_60th_le-1.11",       # PAD-1537 rig (plain C, PAD_TEST_PLAIN_START): Villain Mode (0) - started with it, its clock ended it
    "james_bond_le-1.06",            # PAD-1537 rig (plain C, PAD_TEST_PLAIN_START): Bullshit Scoring (0) - started with it, its clock ended it
    "james_bond_pro-1.06",           # PAD-1537 rig (plain C, PAD_TEST_PLAIN_START): Bullshit Scoring (0) - started with it, its clock ended it
    "jaws_le-1.02",                  # PAD-1537 rig: Super Buoys (29) followed twice
    "jaws_pro-1.02",                 # PAD-1537 rig: Super Buoys (29) followed twice
    "john_wick_le-1.02",             # PAD-1537 rig: Job Assassination (6) followed twice
    "john_wick_pro-1.02",            # PAD-1537 rig: Job Assassination (6) followed twice
    "jurassic_park_le-1.16",         # PAD-1537 rig: Chaos Hurry Up (4) followed twice
    "jurassic_park_pro-1.16",        # PAD-1537 rig: Escape Nublar (127) followed twice
    "jurassic_park_the_pin-1.05",    # PAD-1537 rig (plain C, PAD_TEST_PLAIN_START): Stegosaurus (0) - started with it, its clock ended it
    "king_kong_le-0.97",             # PAD-1537 rig: King Kombos (27) followed twice
    "king_kong_pro-0.97",            # PAD-1537 rig: King Kombos (27) followed twice
    "led_zeppelin_le-1.22",          # PAD-1537 rig: Black Dog (1) followed twice
    "led_zeppelin_pro-1.22",         # PAD-1537 rig: Black Dog (1) followed twice
    "mando_le-1.45",                 # PAD-1537 rig: Super Skill Shot (10) followed twice
    "mando_pro-1.45",                # PAD-1537 rig: Super Skill Shot (10) followed twice
    "metallica_spike-1.04",          # PAD-1537 rig (plain C, PAD_TEST_PLAIN_START): Battery (0) - started with it, its clock ended it
    "munsters_le-1.28",              # PAD-1537 rig: Lily Mode (3) followed twice
    "munsters_pro-1.28",             # PAD-1537 rig: Lily Mode (3) followed twice
    "rush_le-1.19",                  # PAD-1537 rig: La Villa Strangiato (2) followed twice
    "rush_pro-1.19",                 # PAD-1537 rig: La Villa Strangiato (2) followed twice
    "star_wars_elg-1.10",            # PAD-1537 rig (plain C, PAD_TEST_PLAIN_START): Inner Loop (0) - started with it, its clock ended it
    "star_wars_le-1.31",             # PAD-1537 rig: Shooting Gallery (29) followed once (a second START in a ball leaves a mode its STOP cannot stop)
    "star_wars_pro-1.31",            # PAD-1537 rig: Shooting Gallery (29) followed once (a second START in a ball leaves a mode its STOP cannot stop)
    "stranger_things-1.13",          # PAD-1537 rig (plain C, PAD_TEST_PLAIN_START): Bullshit Scoring (0) - started with it, its clock ended it
    "stranger_things_le-1.13",       # PAD-1537 rig (plain C, PAD_TEST_PLAIN_START): Bullshit Scoring (0) - started with it, its clock ended it
    "sword_of_rage_le-1.19",         # PAD-1537 rig: Sand Worm (0) followed twice
    "sword_of_rage_pro-1.19",        # PAD-1537 rig: Sand Worm (0) followed twice
    "turtles_le-1.59",               # PAD-1537 rig: Training Level Two (0) followed twice
    "turtles_pro-1.59",              # PAD-1537 rig: Training Level Two (0) followed twice
    "uncanny_xmen_le-0.98",          # PAD-1537 rig (plain C): Sentinel Hurry Up (1) - its start seen; a test call cannot run it (it takes the mode's object)
    "uncanny_xmen_pro-0.98",         # PAD-1537 rig (plain C): Sentinel Hurry Up (1) - its start seen; a test call cannot run it (it takes the mode's object)
    "venom_le-1.07",                 # PAD-1537 rig: Mini Mode 01 (19) followed twice
    "venom_pro-1.07",                # PAD-1537 rig: Mini Mode 01 (19) followed once, its second START refused by the game
    "pokemon_le-0.88/spike3",            # PAD-2506 2026-12-26 rulesproof.sh (hidden, muted): rule 32: started with it, ended with it as the ball ended
    "ac_dc_remastered-0.87/spike3",      # PAD-2506 2026-12-26 rulesproof.sh (hidden, muted): Oi Mania (5): started with it, ended with it as the ball ended
    "star_wars_elg-1.10/spike3",         # PAD-2506 2026-12-26 rulesproof.sh (hidden, muted): 2026-12-26 rulesproof.sh (rig, hidden, muted): Orbits held off, placed, counted, run beside and ended with
    "pokemon_pro-0.88/spike3",           # PAD-2506 2026-12-26 rulesproof.sh (hidden, muted): beside Story Squirtle 1, ended with it
    "star_wars_2025_le-0.98/spike3",     # PAD-2506 2026-12-26 rulesproof.sh (hidden, muted): beside Falcon Lightspeed, ended with it
    "walking_dead_remastered_le-0.95/spike3", # PAD-2506 2026-12-26 rulesproof.sh (hidden, muted): Riot, ended with it
    "fallout_le-0.83/spike3",            # PAD-2506 2026-12-26 rulesproof.sh (hidden, muted): rule 9, Radaway Hurry Up, start and end
    "transformers_mtmte_le-1.00/spike3", # PAD-2506 2026-12-26 rulesproof.sh (hidden, muted): WITH TEST beside Soundwave Hurry Up, ended with it
    "star_wars_2025_pro-0.98/spike3",    # PAD-2506 2026-12-26 rulesproof.sh (hidden, muted): Falcon Lightspeed (45) - started with it, ended with it as the turn ended
})


def _follows(port):
    """PAD-1537: ``((id, name, ends), ...)``, in id order: the game's own modes a mode can run with - the ones whose
    START the runtime hooks (PAD-363's block lines; a check's mode by its own start, PAD-715) - and how it sees one
    end: "stop" on a C++ title whose mode framework the port names (the STOP of every mode object, any outcome),
    "completed" where only its completion is seen (a plain-C title's COMPLETED audit or flag), else "clock"."""
    if not port:
        return ()
    counts = _place_counts(port)
    done = {i for i, _nm in _done_modes(port)}
    out = []
    for i, name, _on in _game_modes(port):
        if (port["data"].get("block_obj_%d" % i) and counts) or _seen_running(port, i):
            ends = "stop"
        elif i in done:
            ends = "completed"
        else:
            ends = "clock"
        out.append((i, name, ends))
    return tuple(out)


def _with_cannot(key, label, port=None):
    """PAD-1537: the ``cannot`` entry for a mode that runs with one of the game's own modes on build ``key``, or ()."""
    if not _follows(port):
        return (("with", "%s names none of its own modes' starts, so a mode of yours cannot run with one there yet."
                 % label),)
    if key in WITH_PROVEN:
        return ()
    return (("with", "The app has found %s's own modes' starts but has not yet seen a mode of yours run with one in "
                     "the emulator, so it cannot here yet." % label),)


def _challenges(port):
    """The names of the port's challenges, in the game's menu order, from 0 with no gap: each one's own start
    (``challenge_go_<n>``) or, PAD-619, its flag - or its game-play mode's index (``challenge_mode_<n>``, the
    GamePlayModes builds) - where the port has the ball's start to take it on."""
    out = []
    ball = any(e[0] == "ball_start" for e in (port or {}).get("event", ()))
    while port and len(out) < 8:
        n = len(out)
        by_mode = ball and port["data"].get("game_play_modes")             and str(port["value"].get("challenge_mode_%d" % n, "")).strip() not in ("", "-1")   # the mode's index
        if not ("challenge_go_%d" % n in port["site"] or by_mode
                or ball and str(port["value"].get("challenge_flag_%d" % n, "0")).strip() not in ("", "0")):
            break
        out.append(port["text"].get("challenge_name_%d" % n, "").strip() or "Challenge %d" % (n + 1))
    return tuple(out)


#: PAD-589: Godzilla Premium/LE's building on its stepper (a Pro has none). What pad_mode_runtime.c's building_arm
#: needs - (sites, data, values): the game's own move by floor and its "not now", the stepper object, its vtable
#: word, where it keeps the floor it is at and the one it is going to, and how many floors there are.
BUILDING_NEEDS = (("building_move", "building_busy"), ("building_stepper",),
                  ("building_vptr", "building_at", "building_target_at", "building_floors"))
#: The floors a mode may send the building to: the game's own 1-3 (0 is where it rests, and where the runtime puts it
#: back), as the tab names them.
#: The game's own feature that locks balls in the building (its port's `text block_rule_name_<n>`): a mode moves the
#: building only while it sees no shots, so no lock of the game's is lit or made while the building is off its floor.
BUILDING_RULES = ("Building Locks",)
BUILDING_FLOORS = {1: "Floor 1", 2: "Floor 2", 3: "Floor 3 (the furthest)"}
#: The builds where a mode file's ``building`` line was seen in the emulator: the building went to the floor as the
#: mode started (or on its shot) and was put back where it was when the mode ended.
BUILDING_PROVEN = frozenset({
    "godzilla_le-1.16",                # PAD-589 2026-10-15 rigs 1-2, the stock Premium/LE card, hidden, muted: `building 3` - floor 0 -> 3 1.5 s after the start (the stepper -150 -> -7650, 1.5 s), kept there 18 s, put back on floor 0 at the mode's end; `building 2 0x08000000` - floor 0 -> 2 on the Maser target's hit, kept to the end, put back on 0. A hit on the Building Hit Opto itself had the game send it home 2.3 s later (the runtime then stood aside)
    "godzilla_le-1.17",                # PAD-2185 2026-12-16 rig, the stock 1.17 card, hidden, muted, PAD_COIL_PROBE=1: `building 3` - floor 0 -> 3 as the mode started; `building 2 0x08000000` - floor 0 -> 2 on the Maser target's hit; at each mode's end the game had sent it to floor 0 itself
})


def _building_cannot(key, label, port=None):
    """The ``cannot`` entry for moving the building on build ``key``, or () when it can."""
    sites, data, values = BUILDING_NEEDS
    if not port or not (all(n in port["site"] for n in sites) and all(port["data"].get(n) for n in data)
                        and all(n in port["value"] for n in values)):
        return (("building", "The app has not found a building that moves on %s, so a mode of yours cannot "
                             "move it." % label),)
    if key in BUILDING_PROVEN:
        return ()
    return (("building", "The app has found how %s moves its building but has not yet seen a mode of yours "
                         "move it in the emulator, so it cannot here yet." % label),)


def _shield_cannot(key, label, port=None):
    """The ``cannot`` entry for turning the shield targets on build ``key``, or () when it can."""
    sites, data, values = SHIELD_NEEDS
    if not port or not (all(n in port["site"] for n in sites) and all(port["data"].get(n) for n in data)
                        and all(n in port["value"] for n in values)):
        return (("shield", "The app has not found a shield platform on %s, so a mode of yours cannot turn its "
                           "shield targets." % label),)
    if key in SHIELD_PROVEN:
        return ()
    return (("shield", "The app has found how %s turns its shield platform but has not yet seen a mode of yours "
                       "turn it in the emulator, so it cannot here yet." % label),)


#: PAD-414: the cabinet's shaker motor (Godzilla Premium/LE: optional on a Premium, fitted on an LE). What
#: pad_mode_runtime.c's shake_arm needs - (sites, values, texts): the game's own shake, the drive's time left, the
#: adjustment reader; the SHAKER MOTOR setting and the drive; the game's longest shake per strength and the longest
#: each setting allows. PAD-474: and a stop - the game's own (`site shake_stop`) or its OFF on the drive (`site
#: coil_fire`); a "drive" build (its shake takes a kind, not a time) the coil call and its power too.
SHAKER_NEEDS = (("shake", "drive_left", "adjustment"), ("shake_adj", "shake_drive"),
                ("shake_max_ms", "shake_setting_ms"))
#: PAD-474: the shapes of the game's shake call the runtime knows (`text shake_call`; none = the first), and what
#: each needs besides SHAKER_NEEDS - (sites, values: any one of them; a drive's power is the game's own, or the
#: operator's adjustment that holds it on Metallica)
SHAKE_CALLS = {"ms strength force": ((), ()), "ms force": ((), ()),
               "drive": (("coil_fire",), ("shake_power", "shake_power_adj"))}
#: The builds where a mode file's ``shake`` lines were seen reach the board in the emulator (PAD-474: every
#: latest build with a shaker, C:/tmp/PAD-474/shake_job.sh through rigbatch.sh, docs/plans/pad474_shaker.md).
SHAKER_PROVEN = frozenset({
    # PAD-2074 2026-12-12 s3proof.sh PROOF=coil (rig, hidden, muted; a mode with coil_hold pikachu_post 3000, a medium shake on Left orbit, the
    # balloon down as it starts and up on the Action button): every Left orbit hit shook once through the game's own
    # medium shake (334 ms, drive 7, the Shaker Motor setting read), LE and Pro 0.88
    "pokemon_le-0.88/spike3", "pokemon_pro-0.88/spike3",
    "foo_fighters_le-1.05",           # PAD-1555 2026-11-24 newbuild/shakejob.sh (stock card, hidden, muted, PAD_COIL_PROBE=1): shake 1500 ms at 2, the game's table caps it at 1200: node 1 coil 0 pulse 31/255 for 1200 ms
    "foo_fighters_pro-1.05",          # PAD-1555 2026-11-24 newbuild/shakejob.sh (stock card, hidden, muted, PAD_COIL_PROBE=1): shake 1500 ms at 2, the game's table caps it at 1200: node 1 coil 0 pulse 31/255 for 1200 ms
    "king_kong_le-1.00",              # PAD-1555 2026-11-24 newbuild/shakejob.sh (stock card, hidden, muted, PAD_COIL_PROBE=1, its own SHAKER MOTOR adjustment re-read off the build): shake 1500 ms at 2: node 1 coil 0 pulse 31/255 for 1500 ms
    "king_kong_le-1.01",              # PAD-1555 2026-11-24 newbuild/shakejob.sh (stock card, hidden, muted, PAD_COIL_PROBE=1, its own SHAKER MOTOR adjustment re-read off the build): shake 1500 ms at 2: node 1 coil 0 pulse 31/255 for 1500 ms
    "king_kong_pro-1.01",             # PAD-1555 2026-11-24 newbuild/shakejob.sh (stock card, hidden, muted, PAD_COIL_PROBE=1, its own SHAKER MOTOR adjustment re-read off the build): shake 1500 ms at 2: node 1 coil 0 pulse 31/255 for 1500 ms
    "avengers_infinity_le-1.12",      # PAD-1555 2026-11-24 newbuild/shakejob.sh (stock card, hidden, muted, PAD_COIL_PROBE=1, its own SHAKER MOTOR adjustment re-read off the build): shake 1500 ms at 2: node 1 coil 0 pulse 23/255 for 1500 ms
    "avengers_infinity_pro-1.12",     # PAD-1555 2026-11-24 newbuild/shakejob.sh (stock card, hidden, muted, PAD_COIL_PROBE=1, its own SHAKER MOTOR adjustment re-read off the build): shake 1500 ms at 2: node 1 coil 0 pulse 23/255 for 1500 ms
    "dungeons_and_dragons_le-1.11",   # PAD-1555 2026-11-24 newbuild/shakejob.sh (stock card, hidden, muted, PAD_COIL_PROBE=1, its own SHAKER MOTOR adjustment re-read off the build): one power: shake 484 ms at 0: node 1 coil 0 pulse 51/255 for 480 ms
    "dungeons_and_dragons_pro-1.11",  # PAD-1555 2026-11-24 newbuild/shakejob.sh (stock card, hidden, muted, PAD_COIL_PROBE=1, its own SHAKER MOTOR adjustment re-read off the build): one power: shake 484 ms at 0: node 1 coil 0 pulse 51/255 for 480 ms
    "metallica_spike-1.05",           # PAD-1555 2026-11-24 newbuild/shakejob.sh (stock card, hidden, muted, PAD_COIL_PROBE=1, its own SHAKER MOTOR adjustment re-read off the build): one power: shake 1024 ms at 0: node 1 coil 0 pulse 40/255 for 1020 ms
    "godzilla_le-1.16",                # PAD-414 2026-10-06 rig 1, the stock Premium/LE card, PAD_COIL_PROBE=1: shake start 1500 2 -> node 1 coil 0 31/255 for 1500 ms; the game's jackpot shake on each left ramp (51/255, 500 ms), a hit while it ran refused; shake end 1000 3 ran out after the mode (no OFF); pm_end mid-shake sent the game's OFF with 4001 ms left
    "godzilla_le-1.17",   # PAD-2185 2026-12-16 rigbatch, the stock 1.17 card, hidden, muted: newbuild/shakejob.sh: shake 1500 ms at 2 through the game's own shake (setting 4): node 1 coil 0, 31/255 for 1500 ms
    "aerosmith-1.16",                  # PAD-474 2026-10-09 stock card, PAD_COIL_PROBE=1: node 1 coil 0, setting 3: start 32/255 1020 ms, OFF at the stop (524 ms left); its short shake 32/255 200 ms on a hit; end 32/255 600 ms ran out
    "aerosmith_le-1.16",               # PAD-474 2026-10-09 stock card, PAD_COIL_PROBE=1: node 1 coil 0, setting 3: start 32/255 1020 ms, OFF at the stop (524 ms left); its short shake 32/255 200 ms on a hit; end 32/255 600 ms ran out
    "avengers_infinity_le-1.10",       # PAD-474 2026-10-09 stock card, PAD_COIL_PROBE=1: node 1 coil 0, setting 4: start 51/255 500 ms, OFF at the stop (351 ms left); its short shake 51/255 200 ms on a hit; end 23/255 600 ms ran out
    "avengers_infinity_pro-1.10",      # PAD-474 2026-10-09 stock card, PAD_COIL_PROBE=1: node 1 coil 0, setting 4: start 51/255 500 ms, OFF at the stop (288 ms left); its short shake 51/255 200 ms on a hit; end 23/255 600 ms ran out
    "batman-1.14",                     # PAD-474 2026-10-09 stock card, PAD_COIL_PROBE=1: node 1 coil 0, setting 3: start 42/255 1020 ms, OFF at the stop (521 ms left); its short shake 42/255 200 ms on a hit; end 42/255 600 ms ran out
    "beatles-1.29",                    # PAD-474 2026-10-09 stock card, PAD_COIL_PROBE=1: node 1 coil 0, setting 3: start 42/255 1020 ms, OFF at the stop (523 ms left); its short shake 42/255 200 ms on a hit; end 42/255 600 ms ran out
    "deadpool_le-1.16",                # PAD-474 2026-10-09 stock card, PAD_COIL_PROBE=1: node 1 coil 0, setting 3: start 42/255 1020 ms, OFF at the stop (526 ms left); its short shake 42/255 200 ms on a hit; end 42/255 600 ms ran out
    "deadpool_pro-1.16",               # PAD-474 2026-10-09 stock card, PAD_COIL_PROBE=1: node 1 coil 0, setting 3: start 42/255 1020 ms, OFF at the stop (524 ms left); its short shake 42/255 200 ms on a hit; end 42/255 600 ms ran out
    "dungeons_and_dragons_le-1.10",    # PAD-713 2026-10-24 stock card, PAD_COIL_PROBE=1 (after PAD-658: a mode's end lets its shake run out): node 1 coil 0, setting 4: start 51/255 480 ms (on a hit, run out past a stop); end 51/255 480 ms ran out; the game's own 51/255 200 ms on the hits
    "dungeons_and_dragons_pro-1.10",   # PAD-474 2026-10-09 stock card, PAD_COIL_PROBE=1: node 1 coil 0, setting 4: start 51/255 480 ms, OFF at the stop (351 ms left); its short shake 51/255 200 ms on a hit; end 51/255 480 ms ran out
    "elvira3-1.13",                    # PAD-474 2026-10-09 stock card, PAD_COIL_PROBE=1: node 1 coil 0, setting 2: start 42/255 1020 ms, OFF at the stop (524 ms left); its short shake 42/255 200 ms on a hit; end 42/255 600 ms ran out
    "foo_fighters_le-1.04",            # PAD-474 2026-10-09 stock card, PAD_COIL_PROBE=1: node 1 coil 0, setting 4: start 51/255 330 ms, OFF at the stop (134 ms left); its short shake 23/255 200 ms on a hit; end 23/255 600 ms ran out
    "foo_fighters_pro-1.04",           # PAD-474 2026-10-09 stock card, PAD_COIL_PROBE=1: node 1 coil 0, setting 4: start 51/255 330 ms, OFF at the stop (184 ms left); its short shake 23/255 200 ms on a hit; end 23/255 600 ms ran out
    "godzilla_pro-1.16",               # PAD-474 2026-10-09 stock card, PAD_COIL_PROBE=1: node 1 coil 0, setting 4: start 51/255 1000 ms, OFF at the stop (500 ms left); its hit shake 51/255 200 ms on a hit; end 23/255 600 ms ran out
    "godzilla_pro-1.17",   # PAD-2185 2026-12-16 rigbatch, the stock 1.17 card, hidden, muted: newbuild/shakejob.sh: shake 1500 ms at 2 through the game's own shake (setting 4): node 1 coil 0, 31/255 for 1500 ms
    "guardians-1.15",                  # PAD-474 2026-10-09 stock card, PAD_COIL_PROBE=1: node 1 coil 0, setting 3: start 32/255 1020 ms, OFF at the stop (526 ms left); its short shake 32/255 200 ms on a hit; end 32/255 600 ms ran out
    "guardians_le-1.15",               # PAD-474 2026-10-09 stock card, PAD_COIL_PROBE=1: node 1 coil 0, setting 3: start 32/255 1020 ms, OFF at the stop (527 ms left); its short shake 32/255 200 ms on a hit; end 32/255 600 ms ran out
    "iron_maiden_le-1.18",             # PAD-474 2026-10-09 stock card, PAD_COIL_PROBE=1: node 1 coil 0, setting 4: start 51/255 500 ms, OFF at the stop (283 ms left); its short shake 51/255 200 ms on a hit; end 32/255 600 ms ran out
    "iron_maiden_pro-1.18",            # PAD-474 2026-10-09 stock card, PAD_COIL_PROBE=1: node 1 coil 0, setting 4: start 51/255 500 ms, OFF at the stop (232 ms left); its short shake 51/255 200 ms on a hit; end 32/255 600 ms ran out
    "james_bond_le-1.06",              # PAD-474 2026-10-09 stock card, PAD_COIL_PROBE=1: node 1 coil 0, setting 3: start 32/255 1020 ms, OFF at the stop (524 ms left); its short shake 32/255 200 ms on a hit; end 32/255 600 ms ran out
    "james_bond_pro-1.06",             # PAD-474 2026-10-09 stock card, PAD_COIL_PROBE=1: node 1 coil 0, setting 3: start 32/255 1020 ms, OFF at the stop (525 ms left); its short shake 32/255 200 ms on a hit; end 32/255 600 ms ran out
    "jaws_le-1.02",                    # PAD-474 2026-10-09 stock card, PAD_COIL_PROBE=1: node 1 coil 0, setting 4: start 51/255 500 ms, OFF at the stop (217 ms left); its short shake 51/255 200 ms on a hit; end 23/255 100 ms ran out
    "jaws_pro-1.02",                   # PAD-474 2026-10-09 stock card, PAD_COIL_PROBE=1: node 1 coil 0, setting 4: start 51/255 500 ms, OFF at the stop (166 ms left); its short shake 51/255 200 ms on a hit; end 23/255 100 ms ran out
    "john_wick_le-1.02",               # PAD-474 2026-10-09 stock card, PAD_COIL_PROBE=1: node 1 coil 0, setting 3: start 42/255 1020 ms, OFF at the stop (525 ms left); its short shake 42/255 200 ms on a hit; end 42/255 600 ms ran out
    "john_wick_pro-1.02",              # PAD-474 2026-10-09 stock card, PAD_COIL_PROBE=1: node 1 coil 0, setting 3: start 42/255 1020 ms, OFF at the stop (525 ms left); its short shake 42/255 200 ms on a hit; end 42/255 600 ms ran out
    "jurassic_park_le-1.16",           # PAD-474 2026-10-09 stock card, PAD_COIL_PROBE=1: node 1 coil 0, setting 4: start 51/255 500 ms, OFF at the stop (183 ms left); its short shake 51/255 200 ms on a hit; end 23/255 600 ms ran out
    "jurassic_park_pro-1.16",          # PAD-474 2026-10-09 stock card, PAD_COIL_PROBE=1: node 1 coil 0, setting 4: start 51/255 500 ms, OFF at the stop (233 ms left); its short shake 51/255 200 ms on a hit; end 23/255 600 ms ran out
    "king_kong_le-0.97",               # PAD-474 2026-10-09 stock card, PAD_COIL_PROBE=1: node 1 coil 0, setting 4: start 51/255 500 ms, OFF at the stop (167 ms left); its short shake 51/255 200 ms on a hit; end 23/255 200 ms ran out
    "king_kong_pro-0.97",              # PAD-474 2026-10-09 stock card, PAD_COIL_PROBE=1: node 1 coil 0, setting 4: start 51/255 500 ms, OFF at the stop (100 ms left); its short shake 51/255 200 ms on a hit; end 23/255 200 ms ran out
    "led_zeppelin_le-1.22",            # PAD-474 2026-10-09 stock card, PAD_COIL_PROBE=1: node 1 coil 0, setting 4: start 42/255 1000 ms, OFF at the stop (501 ms left); its short shake 42/255 200 ms on a hit; end 31/255 600 ms ran out
    "led_zeppelin_pro-1.22",           # PAD-474 2026-10-09 stock card, PAD_COIL_PROBE=1: node 1 coil 0, setting 4: start 42/255 1000 ms, OFF at the stop (499 ms left); its short shake 42/255 200 ms on a hit; end 31/255 600 ms ran out
    "mando_le-1.45",                   # PAD-474 2026-10-09 stock card, PAD_COIL_PROBE=1: node 1 coil 0, setting 4: start 51/255 1020 ms, OFF at the stop (525 ms left); its short shake 51/255 200 ms on a hit; end 51/255 600 ms ran out
    "mando_pro-1.45",                  # PAD-474 2026-10-09 stock card, PAD_COIL_PROBE=1: node 1 coil 0, setting 4: start 51/255 1020 ms, OFF at the stop (524 ms left); its short shake 51/255 200 ms on a hit; end 51/255 600 ms ran out
    "metallica_spike-1.04",            # PAD-474 2026-10-09 stock card, PAD_COIL_PROBE=1: node 1 coil 0, setting 3: start 40/255 1020 ms, OFF at the stop (525 ms left); its short shake 40/255 250 ms on a hit; end 40/255 600 ms ran out
    "munsters_le-1.28",                # PAD-474 2026-10-09 stock card, PAD_COIL_PROBE=1: node 1 coil 0, setting 4: start 51/255 1530 ms, OFF at the stop (1035 ms left); its short shake 51/255 200 ms on a hit; end 51/255 600 ms ran out
    "munsters_pro-1.28",               # PAD-474 2026-10-09 stock card, PAD_COIL_PROBE=1: node 1 coil 0, setting 4: start 51/255 1530 ms, OFF at the stop (1037 ms left); its short shake 51/255 200 ms on a hit; end 51/255 600 ms ran out
    "rush_le-1.19",                    # PAD-474 2026-10-09 stock card, PAD_COIL_PROBE=1: node 1 coil 0, setting 4: start 42/255 500 ms, OFF at the stop (300 ms left); its short shake 31/255 200 ms on a hit; end 23/255 500 ms ran out
    "rush_pro-1.19",                   # PAD-474 2026-10-09 stock card, PAD_COIL_PROBE=1: node 1 coil 0, setting 4: start 42/255 500 ms, OFF at the stop (316 ms left); its short shake 31/255 200 ms on a hit; end 23/255 500 ms ran out
    "star_wars_le-1.31",               # PAD-474 2026-10-09 stock card, PAD_COIL_PROBE=1: node 1 coil 0, setting 4: start 51/255 2040 ms, OFF at the stop (1548 ms left); its short shake 51/255 200 ms on a hit; end 51/255 600 ms ran out
    "star_wars_pro-1.31",              # PAD-474 2026-10-09 stock card, PAD_COIL_PROBE=1: node 1 coil 0, setting 4: start 51/255 2040 ms, OFF at the stop (1548 ms left); its short shake 51/255 200 ms on a hit; end 51/255 600 ms ran out
    "stranger_things-1.13",            # PAD-474 2026-10-09 stock card, PAD_COIL_PROBE=1: node 1 coil 0, setting 3: start 32/255 2810 ms, OFF at the stop (2316 ms left); its short shake 32/255 200 ms on a hit; end 32/255 600 ms ran out
    "stranger_things_le-1.13",         # PAD-474 2026-10-09 stock card, PAD_COIL_PROBE=1: node 1 coil 0, setting 3: start 32/255 2810 ms, OFF at the stop (2316 ms left); its short shake 32/255 200 ms on a hit; end 32/255 600 ms ran out
    "sword_of_rage_le-1.19",           # PAD-474 2026-10-09 stock card, PAD_COIL_PROBE=1: node 1 coil 0, setting 3: start 42/255 2000 ms, OFF at the stop (1499 ms left); its short shake 42/255 200 ms on a hit; end 42/255 600 ms ran out
    "sword_of_rage_pro-1.19",          # PAD-474 2026-10-09 stock card, PAD_COIL_PROBE=1: node 1 coil 0, setting 3: start 42/255 2000 ms, OFF at the stop (1500 ms left); its short shake 42/255 200 ms on a hit; end 42/255 600 ms ran out
    "turtles_le-1.59",                 # PAD-474 2026-10-09 stock card, PAD_COIL_PROBE=1: node 1 coil 0, setting 4: start 51/255 1530 ms, OFF at the stop (1034 ms left); its short shake 51/255 200 ms on a hit; end 51/255 600 ms ran out
    "turtles_pro-1.59",                # PAD-474 2026-10-09 stock card, PAD_COIL_PROBE=1: node 1 coil 0, setting 4: start 51/255 1530 ms, OFF at the stop (1037 ms left); its short shake 51/255 200 ms on a hit; end 51/255 600 ms ran out
    "uncanny_xmen_le-0.98",            # PAD-474 2026-10-09 stock card, PAD_COIL_PROBE=1: node 1 coil 0, setting 4: start 51/255 2500 ms, OFF at the stop (2000 ms left); its short shake 23/255 200 ms on a hit; end 23/255 600 ms ran out
    "uncanny_xmen_pro-0.98",           # PAD-474 2026-10-09 stock card, PAD_COIL_PROBE=1: node 1 coil 0, setting 4: start 51/255 1000 ms, OFF at the stop (500 ms left); its short shake 23/255 200 ms on a hit; end 23/255 600 ms ran out
    "venom_le-1.07",                   # PAD-474 2026-10-09 stock card, PAD_COIL_PROBE=1: node 1 coil 0, setting 4: start 51/255 1530 ms, OFF at the stop (1037 ms left); its short shake 51/255 200 ms on a hit; end 51/255 600 ms ran out
    "venom_pro-1.07",                  # PAD-474 2026-10-09 stock card, PAD_COIL_PROBE=1: node 1 coil 0, setting 4: start 51/255 1530 ms, OFF at the stop (1036 ms left); its short shake 51/255 200 ms on a hit; end 51/255 600 ms ran out
    "star_wars_2025_le-0.98/spike3",     # PAD-2506 2026-12-26 rulesproof.sh (hidden, muted): 1000 ms at strength 0, the only one it takes
    "ac_dc_remastered-0.87/spike3",      # PAD-2506 2026-12-26 rulesproof.sh (hidden, muted): 1 s at its start and 0.3 s on its shots
    "walking_dead_remastered_le-0.95/spike3", # PAD-2506 2026-12-26 rulesproof.sh (hidden, muted): 1 s at its start and 0.3 s on its shots
    "transformers_mtmte_le-1.00/spike3", # PAD-2506 2026-12-26 rulesproof.sh (hidden, muted): 1 s medium at its start, 0.3 s strong on its shots
    "star_wars_2025_pro-0.98/spike3",    # PAD-2506 2026-12-26 rulesproof.sh (hidden, muted): 300 ms at the one strength, on each shot, through the game's own shake
    "fallout_le-0.83/spike3",            # PAD-2506 2026-12-26 rulesproof.sh (hidden, muted): 200 ms at 0 and 1000 ms at 3, through the game's own shake
})
#: a shake's strength: the game's own power steps, 0 the hardest (its battle hits and jackpots)
SHAKE_STRENGTHS = {0: "hard", 1: "strong", 2: "medium", 3: "soft"}
SHAKE_MIN_MS = 100
SHAKE_WHEN = {"start": "as it starts", "shot": "on a shot", "end": "as it ends"}
SHAKES_MAX = 4                                 # mode_file.c holds 4 shake lines
#: what the app calls the game's own shakes (the port's `text shake_<name>`); one the port names but this does not
#: is shown by its name
SHAKE_LABELS = {"hit": "the game's hit (0.2 s)", "big_hit": "the game's big hit (0.33 s)",
                "jackpot": "the game's jackpot (0.5 s)", "rumble": "the game's rumble (3 s)",
                "multiball_start": "the game's multiball start (4 s)"}
#: PAD-474: the names shaker_lines.py gives the game's own shakes by length (the one it calls most in each band);
#: their label carries the build's own length
SHAKE_LENGTH_WORDS = {"tap": "tap", "short": "short shake", "medium": "medium shake", "long": "long shake",
                      "rumble": "rumble"}


def _shaker_lines_found(port):
    """PAD-474: does ``port`` carry every line the runtime's shaker needs for its shape of the game's call?"""
    sites, values, texts = SHAKER_NEEDS
    extra = SHAKE_CALLS.get(port["text"].get("shake_call") or "ms strength force")
    if extra is None:
        return False
    sites = sites + extra[0]
    return (all(n in port["site"] for n in sites) and all(n in port["value"] for n in values)
            and (not extra[1] or any(n in port["value"] for n in extra[1]))
            and all(port["text"].get(n) for n in texts)
            and ("shake_stop" in port["site"] or "coil_fire" in port["site"]))


def _shaker_cannot(key, label, port=None):
    """The ``cannot`` entry for the shaker on build ``key``, or () when it can."""
    if not port or not _shaker_lines_found(port):
        return (("shaker", "The app has not found how %s shakes its cabinet, so a mode of yours cannot shake it."
                           % label),)
    if key in SHAKER_PROVEN:
        return ()
    return (("shaker", "The app has found how %s shakes its cabinet but has not yet seen a mode of yours shake it "
                       "in the emulator, so it cannot here yet." % label),)


def _shake_secs(steps):
    """PAD-474: how long a `text shake_<name>` line's steps run, in seconds as the app writes them ("0.2", "1.5")."""
    try:
        end = max(int(at) + int(ms) for at, ms, _s in (s.split(":") for s in steps.split()))
    except ValueError:
        return ""
    return ("%.2f" % (end / 1000.0)).rstrip("0").rstrip(".")


def _shakes(port):
    """((name, label), ...) the game's own shakes the port names, in the port's order."""
    out = []
    for k, v in port["text"].items():
        if k.startswith("shake_") and k not in ("shake_max_ms", "shake_setting_ms", "shake_call",
                                                      "shake_power_steps"):
            name = k[len("shake_"):]
            if name in SHAKE_LENGTH_WORDS and _shake_secs(v):                      # PAD-474: its own length
                label = "the game's %s (%s s)" % (SHAKE_LENGTH_WORDS[name], _shake_secs(v))
            elif name in SHAKE_LABELS:
                label = SHAKE_LABELS[name]
            else:
                label = "the game's %s shake" % name.replace("_", " ")
            out.append((name, label))
    return tuple(out)


def _shake_max_ms(port):
    try:
        v = tuple(int(x) for x in port["text"].get("shake_max_ms", "").split())
    except ValueError:
        return ()
    return v if len(v) == len(SHAKE_STRENGTHS) else ()
#: PAD-418: the game's own light shows (PAD-411, MODE_SDK.md "The game's own light shows"). What pad_mode_runtime.c's
#: shows_arm needs besides the `site show_<n>` lines before it plays one - (sites, values) - and the kinds a show is.
#: PAD-420: and the game's clean-up of a show's lamp groups as it ends (pad_mode_runtime.c show_exit_hook): without
#: it every show played kept a lamp group until the game's pool ran out
SHOWS_NEEDS = (("proc_create", "proc_exists", "event_cancel", "lamp_free_owner"),
               ("show_proc", "proc_exit_hooks", "proc_exit_slots"))
SHOW_KINDS = ("flashy", "subdued", "accent")
#: mode_file.c's show_start / show_end hold this many bytes, the end included
SHOW_NAME_MAX = 40


def _game_shows(port):
    """PAD-418: ``((name, kind, secs), ...)`` in number order: the port's shows as the runtime arms them - `site
    show_<n>` numbered from 1 with no gaps, each named by `text show_name_<n>` (a show with no name is one a mode
    file cannot ask for, so it is left out), its kind `text show_kind_<n>`, its length `value show_secs_<n>`. ()
    when the port lacks the process lines the runtime needs."""
    if not port:
        return ()
    sites, values = SHOWS_NEEDS
    if not (all(n in port["site"] for n in sites) and all(n in port["value"] for n in values)):
        return ()
    out, n = [], 1
    while "show_%d" % n in port["site"]:
        name = port["text"].get("show_name_%d" % n, "").strip()
        kind = port["text"].get("show_kind_%d" % n, "").strip().lower()
        if name and len(name) < SHOW_NAME_MAX:
            out.append((name, kind if kind in SHOW_KINDS else "accent", port["value"].get("show_secs_%d" % n, 0)))
        n += 1
    return tuple(out)


#: PAD-1476: the port lines that play any of the game's light shows by its own number (port_show_numbers.py)
SHOW_NUMBER_SITES = ("show_start", "show_stop_number")


def _show_numbers(port):
    """PAD-1476: how many numbers the game's show table has (``value show_count``), where the port has its show
    starter and its "stop every show with this number" too; else 0."""
    if not port or not all(n in port["site"] for n in SHOW_NUMBER_SITES):
        return 0
    try:
        n = int(port["value"].get("show_count", 0))
    except (TypeError, ValueError):
        return 0
    return n if 1 < n <= 4096 else 0


def _show_lit(port):
    """PAD-1476: the show numbers the show reel saw light the playfield on their own (``text show_lit``, written by
    port_show_numbers.py from an emulator run), or None where the build was not measured. Many of a game's mode shows
    light only that mode's own shots, and only while it runs (Godzilla LE 1.16: Hedorah's 211 checks Hedorah is
    running and stops at once otherwise), so a mode of the user's playing one would show nothing."""
    if not port or "show_lit" not in port.get("text", {}):
        return None
    return tuple(sorted({int(w) for w in port["text"]["show_lit"].split("#")[0].split() if w.isdigit()}))


def _show_reeled(port):
    """PAD-1475 reopened: the numbers the show reel played on this build (``text show_reeled``: numbers and ranges,
    ``1-537``), or None where the port does not say (its reel played the shows the game's own modes start)."""
    if not port or "show_reeled" not in port.get("text", {}):
        return None
    return tuple(sorted(parse_numbers(port["text"]["show_reeled"].split("#")[0])))


#: PAD-1719: the framework's light shows that stop the game when one of ours starts them by its number, on every
#: Spike 2 title - the show reel (2026-11-30) played each alone on every title's newest build and the game stopped
#: after its "on" every time (James Bond LE 1.06 first, PAD-1475), but for Jurassic Park LE/Pro 1.16's 12 (their
#: ports' ``text show_plays``). Older builds and the ports the app derives on the user's machine share the
#: framework's numbering, so they are refused there too, with no line in the port.
FRAMEWORK_SHOW_HANGS = (12, 19)


def _show_hangs(port):
    """PAD-1475 reopened: the show numbers that stop the game when one of ours starts them: the framework's
    (:data:`FRAMEWORK_SHOW_HANGS`, PAD-1719) but the ones the port's ``text show_plays`` says its build plays, and the
    port's own ``text show_hangs`` (the show reel's finding: Batman's 293, Guardians LE 1.15's 229); () where there
    is no port."""
    if not port:
        return ()
    text = port.get("text", {})
    own = parse_numbers(text.get("show_hangs", "").split("#")[0])
    plays = parse_numbers(text.get("show_plays", "").split("#")[0])
    return tuple(sorted(own | (set(FRAMEWORK_SHOW_HANGS) - plays)))


def parse_numbers(text):
    """``"1-5 9 12-13"`` -> {1, 2, 3, 4, 5, 9, 12, 13} (words that are neither are skipped)."""
    out = set()
    for w in text.replace(",", " ").split():
        a, dash, b = w.partition("-")
        if a.isdigit() and (b.isdigit() if dash else True):
            out.update(range(int(a), int(b or a) + 1))
    return out


def show_checked(p, num, mode_nums=()):
    """PAD-1475 reopened: what the show reel saw of the game's show *num* on profile *p*'s build: "lit" (it lit the
    playfield on its own), "dark" (it played and lit nothing on its own: a show that lights only while its mode
    runs), "hangs" (it stops the game: the port's ``show_hangs``) or "" (not played by the reel). *mode_nums* are the numbers the game's own modes start, the ones a port
    with no ``show_reeled`` line was reeled for."""
    if num in (getattr(p, "show_hangs", ()) or ()):
        return "hangs"                              # it stops the game: never played
    lit = getattr(p, "show_lit", None)
    if lit is None:
        return ""
    if num in lit:
        return "lit"
    reeled = getattr(p, "show_reeled", None)
    return "dark" if num in (reeled if reeled is not None else mode_nums) else ""


def show_number(v):
    """PAD-1476: the game's number of a show asked for by it (``"#211"`` -> 211), else 0 (a port's name, or none)."""
    if isinstance(v, str) and len(v) > 1 and v[0] == "#" and v[1:].isdigit():
        return int(v[1:])
    return 0


def show_words(v):
    """A show as the page says it: a port's name as it is, a number as "light show 211"."""
    n = show_number(v)
    return "light show %d" % n if n else str(v)


def game_show_ok(p, v):
    """Whether the build of profile *p* can play the show *v*: one the port names (PAD-418), or one of the game's
    numbers its table has (PAD-1476)."""
    if not isinstance(v, str) or not v:
        return False
    n = show_number(v)
    if n:
        return 0 < n < int(getattr(p, "show_numbers", 0) or 0) and n not in (getattr(p, "show_hangs", ()) or ())
    return v in {name for name, _k, _s in getattr(p, "game_shows", ())}


def _shows_cannot(label, port=None):
    """The ``cannot`` entry for the game's own light shows, or () when the port names at least one, or can play
    them by the game's own number (PAD-1476)."""
    if _game_shows(port) or _show_numbers(port):
        return ()
    return (("shows", "The app has not found %s's own light shows, so a mode of yours cannot play one at its "
                      "start or end." % label),)


#: PAD-436: the game's own mini-wizards (James Bond LE 1.06: MODE_SDK.md "The game's own mini-wizards"). What
#: pad_mode_runtime.c's wizards_arm needs besides the `text wizard_name_<n>` lines - (sites, data).
WIZARD_NEEDS = (("wizard_start",), ("wizard_state", "wizard_table", "lamps_dirty"))
#: The builds where a mode file's ``game_wizard`` line was seen hand the player the game's own mode in the emulator.
WIZARDS_PROVEN = frozenset({
    "king_kong_le-1.00",   # PAD-1555 2026-11-24 newbuild/wizjob.sh (stock card, hidden, muted; the objects placed in this program): Crash the Gate started (its own start); T-Rex Battle waited while it ran (cmode_crash_the_gate in its way)
    "king_kong_le-1.01",   # PAD-1555 2026-11-24 newbuild/wizjob.sh (stock card, hidden, muted; the objects placed in this program): Crash the Gate started (its own start); T-Rex Battle waited while it ran (cmode_crash_the_gate in its way)
    "king_kong_pro-1.01",   # PAD-1555 2026-11-24 newbuild/wizjob.sh (stock card, hidden, muted; the objects placed in this program): Crash the Gate started (its own start); T-Rex Battle waited while it ran (cmode_crash_the_gate in its way)
    "avengers_infinity_le-1.12",   # PAD-1555 2026-11-24 newbuild/wizjob.sh (stock card, hidden, muted; the objects placed in this program): Soul Gem Quest started; Black Order Multiball waited while it ran (cmode_soul_gem in its way)
    "avengers_infinity_pro-1.12",   # PAD-1555 2026-11-24 newbuild/wizjob.sh (stock card, hidden, muted; the objects placed in this program): Soul Gem Quest started; Black Order Multiball waited while it ran (cmode_soul_gem in its way)
    "foo_fighters_le-1.05",   # PAD-1555 2026-11-24 newbuild/wizjob.sh (stock card, hidden, muted; the objects placed in this program): Austin started; D.C. waited while it ran (a multiball, cmode_austin_wizard, in its way)
    "foo_fighters_pro-1.05",   # PAD-1555 2026-11-24 newbuild/wizjob.sh (stock card, hidden, muted; the objects placed in this program): Austin started; D.C. waited while it ran (a multiball, cmode_austin_wizard, in its way)
    "dungeons_and_dragons_le-1.11",   # PAD-1555 2026-11-24 newbuild/wizjob.sh (stock card, hidden, muted; the objects placed in this program): Tiny's Dice Game started; Tavern Brawl waited while it ran (ctinys_dice_game in its way)
    "dungeons_and_dragons_pro-1.11",   # PAD-1555 2026-11-24 newbuild/wizjob.sh (stock card, hidden, muted; the objects placed in this program): Tiny's Dice Game started; Tavern Brawl waited while it ran (ctinys_dice_game in its way)
    "metallica_spike-1.05",   # PAD-1555 2026-11-24 newbuild/wizjob.sh (stock card, hidden, muted; the objects placed in this program): Blackened Multiball started (its start said so); The End of the Line waited while its multiball ran
    # PAD-436 2026-10-07 rig 2, the stock card: From Russia With Love completed through the game's own collect fired
    # film_frwl and a `game_wizard start Ahoy Mr. Bond` file started the game's Ahoy Mr. Bond (its start, played 0x2, its
    # running query 1, flags 85 86, its intro on the glass); Goldfinger then `light`ed Goldfinger's Jackpot (selected 2,
    # lit 0x4) while Ahoy ran
    "james_bond_le-1.06",
    # PAD-473 2026-10-09 rig 1, the stock James Bond Pro 1.06 card (hidden, muted): a `game_wizard light Goldfinger's
    # Jackpot` file lit it (selected 2, lit 0x4, the game's ready check 1), the Right ramp's switches started it
    # (played 0x4, its running query 1, GOLDFINGER'S JACKPOT on the glass), and a `game_wizard start Ahoy Mr. Bond`
    # file while it ran left Ahoy lit for the ramp (selected 1, lit 0x2: the game's own check said one was running)
    "james_bond_pro-1.06",
    # PAD-473 2026-10-09, the C++ titles' mode route (rigbatch, stock cards, hidden, muted; C:/tmp/PAD-473/gen): a
    # `game_wizard start` file started the game's mini-wizard by its own START (ACTIVE 1, its intro on the glass),
    # and a second file while it ran waited ("... is in its way"); no abort
    "avengers_infinity_le-1.10",   # Soul Gem Quest started (ACTIVE 1); Black Order Multiball waited while it ran
    "avengers_infinity_pro-1.10",   # Soul Gem Quest started (ACTIVE 1); Black Order Multiball waited while it ran
    "deadpool_le-1.16",   # Megakrakolodonus Rex started (ACTIVE 1); Clone Multiball waited while it ran
    "deadpool_pro-1.16",   # Megakrakolodonus Rex started (ACTIVE 1); Clone Multiball waited while it ran
    "dungeons_and_dragons_le-1.10",    # PAD-713: Tiny's Dice Game started (ACTIVE 1, the mode's own start); Tavern Brawl waited while it ran (ctinys_dice_game in its way)
    "dungeons_and_dragons_pro-1.10",   # Tiny's Dice Game started (ACTIVE 1); Tavern Brawl waited while it ran
    "godzilla_le-1.16",   # Monster Zero started (ACTIVE 1); Terror of Mechagodzilla waited while it ran
    "godzilla_le-1.17",   # PAD-2185 2026-12-16 rigbatch, the stock 1.17 card, hidden, muted: newbuild/wizjob.sh: Monster Zero started for player 1, Terror of Mechagodzilla waited while it ran
    "godzilla_pro-1.16",   # Monster Zero started (ACTIVE 1); Terror of Mechagodzilla waited while it ran
    "godzilla_pro-1.17",   # PAD-2185 2026-12-16 rigbatch, the stock 1.17 card, hidden, muted: newbuild/wizjob.sh: Monster Zero started for player 1, Terror of Mechagodzilla waited while it ran
    "iron_maiden_le-1.18",   # 2 Minutes to Midnight started (ACTIVE 1); Number of the Beast waited while it ran
    "iron_maiden_pro-1.18",   # 2 Minutes to Midnight started (ACTIVE 1); Number of the Beast waited while it ran
    "jaws_le-1.02",   # 4th of July started (ACTIVE 1); Super Cast 'n Catch waited while it ran
    "jaws_pro-1.02",   # 4th of July started (ACTIVE 1); Super Cast 'n Catch waited while it ran
    "john_wick_le-1.02",   # The Staircase started (ACTIVE 1); The Duel waited while it ran
    "john_wick_pro-1.02",   # The Staircase started (ACTIVE 1); The Duel waited while it ran
    "king_kong_le-0.97",   # Crash the Gate started (ACTIVE 1); T-Rex Battle waited while it ran
    "king_kong_pro-0.97",   # Crash the Gate started (ACTIVE 1); T-Rex Battle waited while it ran
    "led_zeppelin_le-1.22",   # Mothership Multiball started (ACTIVE 1, 4 balls); World Tour waited while it ran
    "led_zeppelin_pro-1.22",   # Mothership Multiball started (ACTIVE 1, 4 balls); World Tour waited while it ran
    "mando_le-1.45",   # Precious Cargo started (ACTIVE 1, 4 balls); You Have What I Want waited while it ran
    "mando_pro-1.45",   # Precious Cargo started (ACTIVE 1, 4 balls); You Have What I Want waited while it ran
    # Star Wars, Light as well: `game_wizard light Lightsaber Duel` started the game's own clightsaber_duel_ready
    # (ACTIVE 1), and the Left ramp opto then started Lightsaber Duel (ready 0, duel ACTIVE 1), LE and Pro
    "star_wars_le-1.31",   # Lightsaber Duel started (ACTIVE 1); Escape from Hoth waited while it ran
    "star_wars_pro-1.31",   # Lightsaber Duel started (ACTIVE 1); Escape from Hoth waited while it ran
    "sword_of_rage_le-1.19",   # KNIGHT Multiball started (ACTIVE 1, 3 balls); The King's Ransom waited while it ran
    "sword_of_rage_pro-1.19",   # KNIGHT Multiball started (ACTIVE 1, 3 balls); The King's Ransom waited while it ran
    "turtles_le-1.59",   # Team-Up Multiball started (ACTIVE 1, 2 balls)
    "turtles_pro-1.59",   # Team-Up Multiball started (ACTIVE 1, 2 balls)
    "venom_le-1.07",   # Toxin Team-Up started (ACTIVE 1)
    "venom_pro-1.07",   # Toxin Team-Up started (ACTIVE 1)
    # Foo Fighters: its START needs the mode enabled first (`value wizard_slot_enable 42`, run 1b)
    "foo_fighters_le-1.04",   # Austin started (ACTIVE 1, 4 balls); D.C. waited while it ran
    "foo_fighters_pro-1.04",   # Austin started (ACTIVE 1, 4 balls); D.C. waited while it ran
    "jurassic_park_le-1.16",   # Visitor's Center started (ACTIVE 1, 2 balls); Museum Mayhem waited while it ran
    "jurassic_park_pro-1.16",   # Visitor's Center started (ACTIVE 1, 2 balls); Museum Mayhem waited while it ran
    # Rush: with the ball not in the Time Machine, Book 1's own start waits for it to drain (the game's mode mask
    # 0x202 meanwhile) before its intro plays; the rig's drain (plunge.py) let it run on (sweep p6)
    "rush_le-1.19",   # Cygnus X-1 Book 1 started (ACTIVE 1, CHOOSE A PLANET on the glass); Book 2 waited while it ran
    "rush_pro-1.19",   # Cygnus X-1 Book 1 started (ACTIVE 1, CHOOSE A PLANET on the glass); Book 2 waited while it ran
    # the plain-C titles' function route (rigbatch p8, stock cards, hidden, muted): a `game_wizard start` file called
    # the mini-wizard's own start, its ACTIVE game flag rose and its balls were served; a second one waited ("a
    # multiball is in its way") - the game's own starts would have started it on top (the probe, p7)
    "batman-1.14",   # Batusi Multiball started (flag 84, 6 balls, 5 MORE SHOTS); Gas Attack Multiball waited
    "metallica_spike-1.04",   # Blackened Multiball started (flag 50, 4 balls, BLACKENED on the glass); The End of the Line waited
    "stranger_things-1.13",   # Season One Wizard Mode started (flag 72, 3 balls); Season Two waited while it ran
    "stranger_things_le-1.13",   # Season One Wizard Mode started (flag 72, 3 balls); Season Two waited while it ran
    # earned, and only between the game's own modes: Aerosmith's songs and Guardians' modes run from a ball's launch, so
    # the file was started with the ball in the shooter lane (sweep p12); `site wizard_earned_1` answered for the player
    "aerosmith_le-1.16",   # Medley Tour Multiball started (flag 57, 3 balls, MEDLEY TOUR MULTIBALL), no song played
    "guardians-1.15",   # Cherry Bomb Multiball started (flag 52, 6 balls, its TIME REMAINING), no mode completed
    "guardians_le-1.15",   # Cherry Bomb Multiball started (flag 52, 6 balls, its TIME REMAINING), no mode completed
    "aerosmith-1.16",   # Medley Tour Multiball started (flag 57, 3 balls), on PAD-420's NVRAM past Guided Setup (sweep p13)
    "beatles-1.29",   # Beatlemania Multiball started (flag 81, 4 balls, TAXMAN PLAYED BEFORE BEATLEMANIA) (p13)
    "jurassic_park_the_pin-1.05",   # Escape Nublar started (its +0x4c, 4 balls, BREAKING NEWS); Restore Power waited (p13)
    # X-Men: its own enable-and-start on the mode singleton (r0), the object's running byte (sweep p13)
    "uncanny_xmen_le-0.98",   # The Future started (+0xdc, HELP KITTY PRYDE ESCAPE); Save Senator Kelly waited behind it
    "uncanny_xmen_pro-0.98",   # The Future started (+0xdc); Save Senator Kelly waited behind it
    # Elvira: its rules' own start (v[22]) on the rule object, the rule's +0x32 its own running test reads (sweep p15,
    # PAD-420's NVRAM past Guided Setup); the probe p14 started They Came From Space the same way, 6 balls
    "elvira3-1.13",   # House Party started (+0x32, 4 balls, the House lit up); They Came From Space waited
    "star_wars_2025_le-0.98/spike3",     # PAD-2506 2026-12-26 rulesproof.sh (hidden, muted): Not A Jedi Yet handed over by a shot: started for player 1 by its own start
    "star_wars_2025_pro-0.98/spike3",    # PAD-2506 2026-12-26 rulesproof.sh (hidden, muted): Not A Jedi Yet handed over
    "ac_dc_remastered-0.87/spike3",      # PAD-2506 2026-12-26 rulesproof.sh (hidden, muted): Encore
    "transformers_mtmte_le-1.00/spike3", # PAD-2506 2026-12-26 rulesproof.sh (hidden, muted): Dinobot Wizard, by its own start
    "pokemon_le-0.88/spike3",            # PAD-2506 2026-12-26 rulesproof.sh (hidden, muted): Battle Wizard, by its own start
    "pokemon_pro-0.88/spike3",           # PAD-2506 2026-12-26 rulesproof.sh (hidden, muted): the Battle Wizard started for player 1 by its own start (mode 49)
    "walking_dead_remastered_le-0.95/spike3", # PAD-2506 2026-12-26 rulesproof.sh (hidden, muted): Horde started for player 1 by its own start (mode 14)
})
#: how a mode hands one over: lit for the game's start shot, or started at once
WIZARD_HOW = ("light", "start")
#: mode_file.c's wizard name holds this many bytes, the end included
WIZARD_NAME_MAX = 40


#: PAD-473: the C++ titles' route (pad_mode_runtime.c wizm_arm): each mini-wizard's mode object (`data
#: wizard_obj_<n>`), started by the title's START virtual and asked its ACTIVE one - these values; a `data
#: wizard_ready_<n>` is the game's own mode that lights it for a start shot
WIZARD_MODE_NEEDS = ("stock_slot_start", "stock_slot_active")


def _wizard_route(port):
    """PAD-473: 1 James Bond's wizard table (WIZARD_NEEDS), 2 the C++ titles' mode objects, 3 the plain-C titles'
    start functions (`site wizard_go_<n>`), 0 none complete."""
    sites, data = WIZARD_NEEDS
    if all(n in port["site"] for n in sites) and all(n in port["data"] for n in data):
        return 1
    if "wizard_obj_1" in port["data"] and all(n in port["value"] for n in WIZARD_MODE_NEEDS):
        return 2
    if "wizard_go_1" in port["site"] or "wizard_mode_1" in port["value"]:      # PAD-2506: Spike 3 names its modes
        return 3
    return 0


def _wizard_whole(port, route, n):
    """PAD-473: the lines mini-wizard ``n`` needs on its route: its mode object (2); its start and how it says it runs
    - a game flag where the port names the flag bitmap, a process of its own where it names proc_exists, or a byte of
    its own (3)."""
    if route == 2:
        return "wizard_obj_%d" % n in port["data"]
    if route == 3:
        if "wizard_mode_%d" % n in port["value"]:           # PAD-2506: started and watched as the mode it is
            return True
        if "wizard_go_%d" % n not in port["site"]:
            return False
        if "wizard_flag_%d" % n in port["value"]:
            return "game_flags" in port["data"]
        if "wizard_proc_%d" % n in port["value"]:
            return "proc_exists" in port["site"]
        return "wizard_running_%d" % n in port["data"]
    return True


def _game_wizards(port):
    """PAD-436: ``((name, film), ...)`` in number order: the port's mini-wizards as the runtime arms them -
    `text wizard_name_<n>` numbered from 1 with no gaps, each with its film (`text wizard_film_<n>`, "" when not
    named; PAD-473: on the mode and function routes, what earns it), each with the lines its route needs
    (_wizard_whole). () when the port lacks the lines the runtime needs."""
    if not port:
        return ()
    route = _wizard_route(port)
    if not route:
        return ()
    out, n = [], 1
    while port["text"].get("wizard_name_%d" % n, "").strip():
        if not _wizard_whole(port, route, n):
            break
        name = port["text"]["wizard_name_%d" % n].strip()
        if len(name) < WIZARD_NAME_MAX:
            out.append((name, port["text"].get("wizard_film_%d" % n, "").strip()))
        n += 1
    return tuple(out)


def _wizard_lights(port):
    """PAD-473: the names of the mini-wizards a mode can LIGHT for the game's start shot: all of Bond's table; on the
    mode route, the ones the game lights through a mode of its own (`data wizard_ready_<n>`); none on the function
    route. The rest are started."""
    names = _game_wizards(port)
    if not names or _wizard_route(port) == 1:
        return tuple(n for n, _f in names)
    return tuple(n for k, (n, _f) in enumerate(names, 1) if "wizard_ready_%d" % k in port["data"])


#: PAD-473: the games with no mini-wizard of their own, by game directory (the same game on every version), and
#: what they have instead: read from each newest build's own modes and its rules (docs/plans/pad473_mini_wizards.md).
#: The Modes tab leaves the section out on them, as it does a machine part a machine does not have
#: (MACHINE_HARDWARE).
NO_GAME_WIZARDS = {
    # its one wizard, Munster Madness (cmunster_madness, _ii, _ready), is the final one: every family member a level
    "munsters_le": "Munster Madness is its final wizard mode",
    "munsters_pro": "Munster Madness is its final wizard mode",
    # the Home Edition's own rules (not the 2017 game's): Jedi Multiball, all four characters done, is its only one
    "star_wars_elg": "Jedi Multiball is its only wizard mode",
    # a game of its own (not the 2022 Bond's films): 007 Mode, its three multiballs started, is its only one
    "james_bond_60th_le": "007 Mode is its only wizard mode",
    # PAD-2506: Spike 3; its program's own modes are multiballs, vaults, features and radio songs, none a wizard
    "fallout_le": "no wizard mode is in its program yet",
}


#: PAD-1672: newest builds the video mode sweep found cannot play one for a reason of the title's own (beyond the
#: sites :func:`_video_cannot` reads), keyed "<game>-<version>": the sentence the Modes tab and Write give.
VIDEO_CANNOT = {
    # PAD-1728: its screen game's lines are found (and parked), but in the emulator none of its flipper or Start presses
    # reach the game's switch drain, so a video mode holding its buttons cannot be proven (video_mode_spike3.md)
    "transformers_mtmte_le-0.96/spike3": "A video mode cannot play on %(label)s yet: the app has not been able to "
                                         "test how a video mode keeps its flipper and Start buttons from the game.",
    "transformers_mtmte_le-1.00/spike3": "A video mode cannot play on %(label)s yet: the app has not been able to "
                                         "test how a video mode keeps its flipper and Start buttons from the game.",   # PAD-2204: as 0.96
}

#: PAD-1656: what a screen game needs of a Spike 2 port to keep the pinball game waiting while a video mode plays: the
#: flipper, Action and Start buttons hidden from the game (the switch drain, read on its own level), the flippers off,
#: the auto plunger's launches held (the device kinds' fire handlers) and the game's own add a player answered no. A
#: port without one of them would let the game play on under the mode.
VIDEO_SITES = ("switch_edge", "flippers_off", "flippers_on", "coop_add_player", "device_fire_1")


#: PAD-1728: the Spike 3 builds whose screen game the rig proved (docs/plans/video_mode_spike3.md, "Verdict per Spike 3
#: build": sgrun.sh / sgbatch.sh, hidden and muted, every press once, the hider's takes and give-backs, the flipper
#: rules cleared and armed again, the ball kept in the lane, and the control: a Start after it adds player 2), keyed
#: as :func:`table_key` keys a Spike 3 build. The drawing route (drmModePageFlip) is the same on every build, the
#: whole video mode was played through on Star Wars ELG 1.10 (stage 4). Transformers LE 0.96 is not here: none of its
#: flipper or Start presses reach its switch drain in the emulator, so its buttons cannot be proven.
VIDEO_PROVEN_SPIKE3 = frozenset((
    "star_wars_elg-1.10/spike3",                 # PAD-1673 stages 2 and 4: 15/15, the control, Night Harbour played
    "star_wars_2025_le-0.96/spike3",             # PAD-1673: 16/16 (Action is its LOCKDOWN BUTTON)
    "star_wars_2025_le-0.98/spike3",             # PAD-2204: 16/16, the control with a coin first
    "star_wars_2025_pro-0.84/spike3",            # PAD-1673: 16/16
    "star_wars_2025_pro-0.98/spike3",            # PAD-2204: 16/16, the control with a coin first
    "walking_dead_remastered_le-0.92/spike3",    # PAD-1673: 16/16
    "walking_dead_remastered_le-0.95/spike3",    # PAD-2204: 16/16 (slot 7)
    "pokemon_le-0.82/spike3",                    # PAD-1673: 16/16
    "pokemon_pro-0.87/spike3",                   # PAD-1673: 16/16
    "ac_dc_remastered-0.87/spike3",              # PAD-2378: 15/15; the control 14/15 (the busy rig ran two presses together)
    "fallout_le-0.82/spike3",                    # PAD-1673: 15/15, and begun with the ball in play 15/15
    "fallout_le-0.83/spike3",                    # PAD-2204: 15/15 begun with the ball in play, the control 15/15
                                                 # (a coin first: the game is not on free play)
    "pokemon_le-0.87/spike3",                    # PAD-1722: 16/16, the control 16/16, a flipper held across it 16/16
    "pokemon_le-0.88/spike3",                    # PAD-2016: 16/16; the control 15/16 (no 2nd player), as Pro 0.87 today
    "pokemon_pro-0.88/spike3",                   # PAD-2016: 16/16; the control 15/16 (no 2nd player), as Pro 0.87 today
))

#: PAD-1728: what a screen game needs of a Spike 3 port: VIDEO_SITES but the add a player wrap, which Spike 2 keeps
#: for Godzilla LE's second way in (PAD-1656); on Spike 3 the edge point's hider keeps Start from the game, and the
#: rig's control runs proved a Start in it adds no one on builds without the wrap (Pokemon, Star Wars 2025).
VIDEO_SITES_SPIKE3 = tuple(n for n in VIDEO_SITES if n != "coop_add_player")


def _video_cannot(key, label, port, arch="arm"):
    """PAD-1672: ``[("video", why)]`` when a video mode cannot play on this build, else ``[]``."""
    # parity: dispatch, Spike 3 has its own video check
    if arch == "a64":
        return _video_cannot_spike3(key, label, port)
    if key in VIDEO_CANNOT:
        return [("video", VIDEO_CANNOT[key] % dict(label=label))]
    sites, values, data = port["site"], port["value"], port["data"]
    hides = ("switch_edge" in sites and "switch_desc_via" in values
             and not int(str(values.get("switch_level_before", 0)).split()[0] or 0))
    if not hides or not all(n in sites for n in VIDEO_SITES) or not data.get("plunger_device"):
        return [("video", "The app has not found how %s keeps the ball, the flippers and the buttons from the game "
                          "while a video mode plays (each title's newest version has it: update the machine's game "
                          "to play one)." % label)]
    return []


def _video_cannot_spike3(key, label, port):
    """PAD-1728: :func:`_video_cannot` for a Spike 3 build: the screen game's sites (the 64-bit hider at the drain's edge
    point, as pad_mode_runtime.c pm_screen_game reads it: no level-before test there) and a rig proof of the build."""
    if key in VIDEO_CANNOT:
        return [("video", VIDEO_CANNOT[key] % dict(label=label))]
    sites, values, data = port["site"], port["value"], port["data"]
    hides = "switch_edge" in sites and "switch_desc_via" in values
    if not hides or not all(n in sites for n in VIDEO_SITES_SPIKE3) or not data.get("plunger_device"):
        return [("video", "The app has not found how %s keeps the ball, the flippers and the buttons from the game "
                          "while a video mode plays, so one cannot play on it yet." % label)]
    if key not in VIDEO_PROVEN_SPIKE3:
        return [("video", "The app has found how %s keeps the ball, the flippers and the buttons from the game but "
                          "has not yet seen it hold them for a video mode in the emulator, so one cannot play on it "
                          "yet." % label)]
    return []


def _wizards_cannot(key, label, port=None):
    """The ``cannot`` entry for the game's own mini-wizards on build ``key``, or () when a mode can hand one over."""
    game = key.rsplit("-", 1)[0]
    if game in NO_GAME_WIZARDS and not _game_wizards(port):
        return (("wizard", "%s has no mini-wizards of its own (%s), so there is none for a mode of yours to hand to "
                           "the player." % (label, NO_GAME_WIZARDS[game])),)
    if not _game_wizards(port):
        return (("wizard", "The app has not found %s's own mini-wizards, so a mode of yours cannot hand one to the "
                           "player." % label),)
    if key in WIZARDS_PROVEN:
        return ()
    return (("wizard", "The app has found %s's own mini-wizards but has not yet seen a mode of yours hand one over in "
                       "the emulator, so it cannot here yet." % label),)


#: PAD-381: the port's other HELD COILS (`text held_coils`, besides "magnet", which has its own part): each held
#: like the magnet - one command at the coil's own powers from a process of the runtime's that controls it, at
#: most COIL_MAX_MS - by a mode file's ``coil_hold <name> <ms> [mask]``. The (build, coil) pairs seen held in
#: the emulator; a coil not here is not offered.
COIL_MIN_MS = 100
COIL_MAX_MS = 5000                     # pad_mode_runtime.c MAGNET_MAX_MS: every held coil's cap
#: PAD-621: the longest hold of any held coil: a post the game holds the ball with for longer than COIL_MAX_MS may be
#: held as long as the game's own longest there (`value <name>_max_ms`: James Bond's right return up post, 14 s at a
#: mini-wizard's start); never above this
COIL_LONGEST_MS = 14000
#: PAD-1406: held coils only the mode that has the whole game may hold, proven in the emulator: 2026-11-19 coiljob.sh
#: (C:/tmp/PAD-1406, stock cards, hidden, muted, PAD_COIL_PROBE): each held as one command at the game's own powers on its
#: board address, capped at the game's own longest (Cerebro post 3500 ms, Sentinel jaw 5000 (4000 asked), hand and finger
#: 3000), [coildrive] node 9 coils 6, 2, 7, 8; refused once the mode gave the game its rules back
OWN_GAME_COILS_PROVEN = frozenset({
    ("uncanny_xmen_le-0.98", "cerebro_post"), ("uncanny_xmen_le-0.98", "sentinel_jaw"),
    ("uncanny_xmen_le-0.98", "sentinel_hand"), ("uncanny_xmen_le-0.98", "sentinel_finger"),
    ("uncanny_xmen_pro-0.98", "cerebro_post"), ("uncanny_xmen_pro-0.98", "sentinel_jaw"),
})
#: PAD-1406: the game's own one-shot devices (pm_coil_pulse), proven the same run: the Sentinel kicking target fired
#: through the game's own function (LE 0x337dc, Pro 0x30148): [coildrive] node 9 coil 3, 255 for 60 ms, twice; a second
#: fire at once refused (1 s apart); refused outside the whole game
PULSE_COILS_PROVEN = frozenset({("uncanny_xmen_le-0.98", "sentinel_kick"), ("uncanny_xmen_pro-0.98", "sentinel_kick")})


def _own_game_coils(port, key):
    """PAD-1406: ``((name, label), ...)``: the port's held coils marked `value <name>_own_game 1`, proven ones only."""
    return tuple((n, lab) for n, lab in _held_coils(port)
                 if port["value"].get("%s_own_game" % n) and (key, n) in OWN_GAME_COILS_PROVEN)


#: PAD-1406: virtual ball devices (the game's own bookkeeping: vapor, a jam) a mode is never offered
_VIRTUAL_DEVICE = re.compile(r"VAPOR|JAM|REMOVED|LOADER")


def _ball_devices(port):
    """PAD-1406: ``((name, label), ...)``: the port's `text ball_device_names` where it names the framework's keep call."""
    if not port or "ball_device_keep" not in port["site"] or not port["data"].get("ball_devices"):
        return ()
    return tuple((n, n.replace("_", " ").title()) for n in port["text"].get("ball_device_names", "").split()
                 if not _VIRTUAL_DEVICE.search(n.upper()))


#: PAD-1406: toys whose moves were proven in the emulator: Uncanny X-Men LE 0.98's Sentinel head (2026-11-19 toyjob.sh:
#: the game's own up command ran its head motor, node 9 coil 5 at 86/255, stopped by the game's own logic)
TOYS_PROVEN = frozenset({("uncanny_xmen_le-0.98", "sentinel_head")})
#: PAD-2074: toys whose moves were proven from an ordinary mode (the mode file's `toy` lines) in the emulator
#: (PAD-2074 2026-12-12 s3proof.sh PROOF=coil, rig, hidden, muted: Pokemon 0.88's Meowth balloon, held by a process
#: of ours - down as the mode started, held there the whole 40 s, back up by the game's own hook as it ended on LE; down
#: as it started and up on the first Action press on Pro, the motor running to MEOWTH DOWN / MEOWTH UP each time)
TOYS_PROVEN = TOYS_PROVEN | frozenset({("pokemon_le-0.88/spike3", "meowth_balloon"),
                                       ("pokemon_pro-0.88/spike3", "meowth_balloon")})


def _toys(port, key):
    """PAD-1406: ``((name, label, actions), ...)``: the port's `text toys` with every move's `site <name>_<move>`."""
    if not port:
        return ()
    out = []
    for n in port["text"].get("toys", "").split():
        acts = tuple(a for a in port["text"].get("%s_actions" % n, "").split() if ("%s_%s" % (n, a)) in port["site"])
        if acts and port["data"].get("%s_obj" % n) and (key, n) in TOYS_PROVEN:
            out.append((n, port["text"].get("%s_label" % n, n), acts))
    return tuple(out)


def _drop_targets(port):
    """PAD-2681: ``((name, label, targets, knock), ...)``: the port's `text drop_banks` (dropbanks.py). The runtime calls
    the game's method only when its fingerprint is the one in the line, so every build with the line has them."""
    from .dropbanks import read
    text = port["text"] if port else {}
    banks = [(n, read(text.get("drop_%s" % n))) for n in text.get("drop_banks", "").split()]
    return tuple((n, b["label"], b["targets"], b["knock"]) for n, b in banks if b)


def _disc_dirs(port):
    """PAD-2742: how many ways this game's spinning disc turns, 0 when it has none a mode can drive. Only The Beatles and
    Teenage Mutant Ninja Turtles are built with a motor under a disc (a census of 95 Spike 2 programs)."""
    port = port or {}
    if not port.get("text", {}).get("disc_magnet"):
        return 0
    return int(port.get("value", {}).get("disc_dirs", 1))


def _drop_names(port):
    """PAD-2739: ``((name, (target, ...)), ...)``: the banks whose targets' switches the port places, a name a target."""
    from .dropbanks import read_switches
    text = port["text"] if port else {}
    rows = [(n, read_switches(text.get("drop_%s_sw" % n), t)) for n, _l, t, _k in _drop_targets(port)]
    return tuple((n, names) for n, names in rows if names)


def _pop_bumpers(port):
    """PAD-2682: ``(names, none)``: the port's pop bumpers by name, and whether the game is known to have none. A port
    with the names alone (an older build's) counts: Write reads the two calls from the card's own program."""
    from . import portpops
    names = tuple(n for _m, n in portpops.parse_names((port or {}).get("text", {}).get("pop_bumpers", "")))
    rows = (port or {}).get("value", {}).get("pop_rows")
    return names, not names and rows is not None and int(rows) == 0


def _slingshots(port):
    """PAD-2741: the port's slingshots by name."""
    from . import portpops
    return tuple(n for _m, n in portpops.parse_names((port or {}).get("text", {}).get("slingshots", "")))


def _pulse_coils(port, key):
    """PAD-1406: ``((name, label), ...)``: the port's `text pulse_coils` with their `site <name>_fire`, proven ones only."""
    if not port:
        return ()
    return tuple((n, port["text"].get("%s_label" % n, n)) for n in port["text"].get("pulse_coils", "").split()
                 if ("%s_fire" % n) in port["site"] and (key, n) in PULSE_COILS_PROVEN)


HELD_COILS_PROVEN = frozenset({
    # PAD-2074 2026-12-12 s3proof.sh PROOF=coil (rig, hidden, muted; a mode with coil_hold pikachu_post 3000, a medium shake on Left orbit, the
    # balloon down as it starts and up on the Action button): HOLD 3000 ms
    # on node 9 coil 6 (the game's device 15 on LE, 12 on Pro), 255 for 32 ms then 56, let go as its time ran out
    ("pokemon_le-0.88/spike3", "pikachu_post"), ("pokemon_pro-0.88/spike3", "pikachu_post"),
    # PAD-1555 2026-11-24 newbuild/coiljob.sh (PAD_COIL_PROBE=1, the object's own powers): coil_hold 2000 - HOLD, the
    # command on its own board address, and the hold ran its 2000 ms ("its time ran out") once the runtime read the
    # object's on-time word at +32 (`value ccoil_ontime_at`; at +36 every hold was let go 13 ms in); LE 1.00 twice
    ("king_kong_le-1.00", "spider_magnet"),   # node 9 coil 0, 255 for 500 ms then 30
    ("king_kong_le-1.00", "log_diverter"),   # node 9 coil 1, 180 for 200 ms then 48
    ("king_kong_le-1.00", "ramp_diverter"),   # node 9 coil 7, 255 for 60 ms then 48
    ("king_kong_le-1.01", "spider_magnet"),   # node 9 coil 0, 255 for 500 ms then 30
    ("king_kong_le-1.01", "log_diverter"),   # node 9 coil 1, 180 for 200 ms then 48
    ("king_kong_le-1.01", "ramp_diverter"),   # node 9 coil 7, 255 for 60 ms then 48
    ("king_kong_pro-1.01", "spider_magnet"),   # node 9 coil 0, 255 for 500 ms then 30
    ("king_kong_pro-1.01", "river_diverter"),   # node 9 coil 1, 180 for 200 ms then 48
    ("avengers_infinity_le-1.12", "tower_magnet"),   # PAD-1555 2026-11-24 newbuild/coiljob.sh (PAD_COIL_PROBE=1; the 0x70 coil record): coil_hold 2000 - HOLD, one command on its board address
    ("avengers_infinity_le-1.12", "tower_post"),   # PAD-1555 2026-11-24 newbuild/coiljob.sh (PAD_COIL_PROBE=1; the 0x70 coil record): coil_hold 2000 - HOLD, one command on its board address
    ("avengers_infinity_pro-1.12", "tower_magnet"),   # PAD-1555 2026-11-24 newbuild/coiljob.sh (PAD_COIL_PROBE=1; the 0x70 coil record): coil_hold 2000 - HOLD, one command on its board address
    ("avengers_infinity_pro-1.12", "tower_post"),   # PAD-1555 2026-11-24 newbuild/coiljob.sh (PAD_COIL_PROBE=1; the 0x70 coil record): coil_hold 2000 - HOLD, one command on its board address
    ("foo_fighters_le-1.05", "outlane_up_post"),   # PAD-1555 2026-11-24 newbuild/coiljob.sh (PAD_COIL_PROBE=1; the 0x70 coil record): coil_hold 2000 - HOLD, one command on its board address
    ("foo_fighters_le-1.05", "up_pf_diverter"),   # PAD-1555 2026-11-24 newbuild/coiljob.sh (PAD_COIL_PROBE=1; the 0x70 coil record): coil_hold 2000 - HOLD, one command on its board address
    ("foo_fighters_le-1.05", "van_up_post"),   # PAD-1555 2026-11-24 newbuild/coiljob.sh (PAD_COIL_PROBE=1; the 0x70 coil record): coil_hold 2000 - HOLD, one command on its board address
    ("foo_fighters_pro-1.05", "van_up_post"),   # PAD-1555 2026-11-24 newbuild/coiljob.sh (PAD_COIL_PROBE=1; the 0x70 coil record): coil_hold 2000 - HOLD, one command on its board address
    ("metallica_spike-1.05", "loop_up_post"),   # PAD-1555 2026-11-24 newbuild/coiljob.sh (PAD_COIL_PROBE=1; the 0x70 coil record): coil_hold 2000 - HOLD, one command on its board address
    ("dungeons_and_dragons_le-1.11", "diverter"),   # PAD-1555 2026-11-24 newbuild/coiljob.sh (stock card, hidden, muted, PAD_COIL_PROBE=1): coil_hold 2000 - HOLD, one command on its board address
    ("dungeons_and_dragons_le-1.11", "up_post"),   # PAD-1555 2026-11-24 newbuild/coiljob.sh (stock card, hidden, muted, PAD_COIL_PROBE=1): coil_hold 2000 - HOLD, one command on its board address
    ("dungeons_and_dragons_le-1.11", "magnet_hold"),   # PAD-1555 2026-11-24 newbuild/coiljob.sh (stock card, hidden, muted, PAD_COIL_PROBE=1): coil_hold 2000 - HOLD, one command on its board address
    ("dungeons_and_dragons_pro-1.11", "up_post"),   # PAD-1555 2026-11-24 newbuild/coiljob.sh (stock card, hidden, muted, PAD_COIL_PROBE=1): coil_hold 2000 - HOLD, one command on its board address
    ("dungeons_and_dragons_pro-1.11", "magnet_hold"),   # PAD-1555 2026-11-24 newbuild/coiljob.sh (stock card, hidden, muted, PAD_COIL_PROBE=1): coil_hold 2000 - HOLD, one command on its board address
    ("godzilla_le-1.16", "mg_magnet"),  # 2026-10-05 rig 1, the stock Premium/LE card: held 2000 ms as the mode started (255 for 250, then 80 for 1750: its own adjustments), OFF at its end
    ("godzilla_le-1.16", "bridge"),     # the same run: held 2000 ms on the left ramp (255 for 300, then 25 for 1700), a hit mid-hold refused, held again, a mode stop let go 617 ms early; no abort
    ("godzilla_le-1.17", "mg_magnet"),  # PAD-2185 2026-12-16 rig, the stock 1.17 card, hidden, muted, PAD_COIL_PROBE=1: held 2000 ms as the mode started (255 for 250, then 80 for 1750, node 9 coil 7), let go when its time ran out
    ("godzilla_le-1.17", "bridge"),     # the same day: held 2000 ms on the left ramp (255 for 300, then 25 for 1700, node 9 coil 3), a hit mid-hold refused
    # PAD-394 2026-10-05 rig 2, the stock King Kong LE 0.97 card, the three held 2000 ms as the mode started, each
    # ONE command at the object's own powers and the game's OFF 2016 ms on ([coildrive] node 9 coils 0, 1, 7), then
    # a mode stop 1.5 s into a second hold let all three go with 490-500 ms of it left; no abort
    ("king_kong_le-0.97", "spider_magnet"),   # 255 for 500 ms, then 30
    ("king_kong_le-0.97", "log_diverter"),    # 180 for 200 ms, then 48
    ("king_kong_le-0.97", "ramp_diverter"),   # 255 for 64 ms, then 48
    # PAD-394 2026-10-05 rig 2, the stock Jaws LE 1.02 card: both posts up 2000 ms as the mode started (255 for 128 ms,
    # then 51; [coildrive] node 9 coils 6 and 7, the game's OFF 2015 ms on), a mode stop 1.5 s into a second hold let
    # both down with 489 ms left; no abort
    ("jaws_le-1.02", "left_post"),
    ("jaws_le-1.02", "right_post"),
    # PAD-420 2026-10-08 coil_job_g (stock Jaws Pro 1.02 card, hidden, muted; Jaws LE's getters found by their code):
    # both posts up 2000 ms as the mode started (255 for 128 ms, then 51; [coildrive] node 9 coils 6 and 7, the game's
    # OFF 2016 ms on), a mode stop 1.5 s into a second hold let both down with 490 ms left; no abort
    ("jaws_pro-1.02", "left_post"),
    ("jaws_pro-1.02", "right_post"),
    ("led_zeppelin_pro-1.22", "control_gates"),  # PAD-420 2026-10-07 coil_job (stock card, hidden, muted): node 9 coil 5, 255 for 60 ms then 96 (its own); OFF 2015 ms on; a mode stop 1.5 s in let go 1499 ms on; no abort
    ("star_wars_elg-1.10", "right_gate"),        # PAD-420 2026-10-07 coil_job (stock card, hidden, muted): node 8 coil 2, 255 for 60 ms then 128 (its own); OFF 2014 ms on; a mode stop 1.5 s in let go 1500 ms on; no abort
    # PAD-1285 2026-11-14, the Spike 3 card (rig slots 85/87, hidden, muted): node 8 coil 2 is the game's device 9, its object
    # (0x711730) taken through coil_take; held 2000 ms at the start and 1500 ms on shots, each ONE command on the bus
    # (`40 02 ff 06 00 80 c1 00`: 255 for ~60 ms, then 128 for 1.93 s), given back at its time or 483 ms early when the mode
    # ended; refused while the game's own 20 s commands held it; no abort
    ("star_wars_elg-1.10/spike3", "right_gate"),
    ("sword_of_rage_le-1.19", "control_gates"),  # PAD-420 2026-10-07 coil_job (stock card, hidden, muted): node 9 coil 0, 255 for 60 ms then 96 (its own); OFF 2015 ms on; a mode stop 1.5 s in let go 1500 ms on; no abort
    ("sword_of_rage_pro-1.19", "control_gates"), # PAD-420 2026-10-07 coil_job (stock card, hidden, muted): node 9 coil 0, 255 for 60 ms then 96 (its own); OFF 2015 ms on; a mode stop 1.5 s in let go 1499 ms on; no abort
    ("deadpool_le-1.16", "control_gates"),       # PAD-420 2026-10-07 coil_job (stock card, hidden, muted): node 9 coil 6, 255 for 60 ms then 96 (its own); OFF 2015 ms on; a mode stop 1.5 s in let go 1500 ms on; no abort
    ("deadpool_pro-1.16", "control_gate"),       # PAD-420 2026-10-07 coil_job (stock card, hidden, muted): node 9 coil 6, 255 for 60 ms then 96 (its own); OFF 2015 ms on; a mode stop 1.5 s in let go 1501 ms on; no abort
    ("led_zeppelin_le-1.22", "control_gates"),   # PAD-420 2026-10-07 coil_job (stock card, hidden, muted): node 9 coil 5, 255 for 60 ms then 96 (its own); OFF 2014 ms on; a mode stop 1.5 s in let go 1500 ms on; no abort
    ("jurassic_park_le-1.16", "trex_magnet"),    # PAD-420 2026-10-07 coil_job (stock card, hidden, muted): node 9 coil 7, 255 for 300 ms then 128 (its own); OFF 2014 ms on; a mode stop 1.5 s in let go 1499 ms on; no abort
    ("jurassic_park_le-1.16", "raptor_post"),    # PAD-420 2026-10-07 coil_job (stock card, hidden, muted): node 9 coil 5, 255 for 120 ms then 64 (its own); OFF 2014 ms on; a mode stop 1.5 s in let go 1499 ms on; no abort
    ("jurassic_park_le-1.16", "orbit_post"),     # PAD-420 2026-10-07 coil_job (stock card, hidden, muted): node 9 coil 8, 255 for 60 ms then 64 (its own); OFF 2014 ms on; a mode stop 1.5 s in let go 1499 ms on; no abort
    ("jurassic_park_le-1.16", "room_post"),      # PAD-420 2026-10-07 coil_job (stock card, hidden, muted): node 9 coil 6, 255 for 60 ms then 64 (its own); OFF 2014 ms on; a mode stop 1.5 s in let go 1499 ms on; no abort
    ("iron_maiden_le-1.18", "left_post"),        # PAD-420 2026-10-07 coil_job (stock card, hidden, muted): node 9 coil 5, 200 for 60 ms then 64 (its own); OFF 2015 ms on; a mode stop 1.5 s in let go 1501 ms on; no abort
    ("iron_maiden_le-1.18", "right_post"),       # PAD-420 2026-10-07 coil_job (stock card, hidden, muted): node 9 coil 0, 200 for 60 ms then 64 (its own); OFF 2015 ms on; a mode stop 1.5 s in let go 1501 ms on; no abort
    ("iron_maiden_pro-1.18", "left_post"),       # PAD-420 2026-10-07 coil_job (stock card, hidden, muted): node 9 coil 5, 200 for 60 ms then 64 (its own); OFF 2015 ms on; a mode stop 1.5 s in let go 1499 ms on; no abort
    ("iron_maiden_pro-1.18", "right_post"),      # PAD-420 2026-10-07 coil_job (stock card, hidden, muted): node 9 coil 0, 200 for 60 ms then 64 (its own); OFF 2015 ms on; a mode stop 1.5 s in let go 1500 ms on; no abort
    ("avengers_infinity_le-1.10", "tower_magnet"), # PAD-420 2026-10-07 coil_job (stock card, hidden, muted): node 9 coil 0, 255 for 300 ms then 100 (its own); OFF 2014 ms on; a mode stop 1.5 s in let go 1500 ms on; no abort
    ("avengers_infinity_le-1.10", "tower_post"), # PAD-420 2026-10-07 coil_job (stock card, hidden, muted): node 9 coil 5, 255 for 120 ms then 64 (its own); OFF 2014 ms on; a mode stop 1.5 s in let go 1500 ms on; no abort
    ("guardians_le-1.15", "orbit_gates"),        # PAD-420 2026-10-08 coil_job_c (stock card, hidden, muted): node 9 coil 0, 255 for 250 ms then 255 (the game's own), at most 1488 ms; held 1480 ms to its end; when the game raised it mid-hold, let go with no OFF of its own; no abort
    ("mando_le-1.45", "center_ramp_gat"),        # PAD-420 2026-10-08 coil_job_c (stock card, hidden, muted): node 9 coil 5, 255 for 64 ms then 128 (the game's own), at most 1564 ms; held 1560 ms to its end; a mode stop 0.7 s in sent the game's OFF; no abort
    ("mando_le-1.45", "diverter_mini_p"),        # PAD-420 2026-10-08 coil_job_c (stock card, hidden, muted): node 9 coil 6, 255 for 64 ms then 64 (the game's own), at most 1564 ms; held 1560 ms to its end; a mode stop 0.7 s in sent the game's OFF; no abort
    ("mando_le-1.45", "top_up_post"),            # PAD-420 2026-10-08 coil_job_c (stock card, hidden, muted): node 9 coil 8, 255 for 64 ms then 128 (the game's own), at most 1564 ms; held 1560 ms to its end; a mode stop 0.7 s in sent the game's OFF; no abort
    ("mando_pro-1.45", "center_ramp_gat"),       # PAD-420 2026-10-08 coil_job_c (stock card, hidden, muted): node 9 coil 5, 255 for 64 ms then 128 (the game's own), at most 1564 ms; held 1560 ms to its end; a mode stop 0.7 s in sent the game's OFF; no abort
    ("mando_pro-1.45", "diverter_mini_p"),       # PAD-420 2026-10-08 coil_job_c (stock card, hidden, muted): node 9 coil 6, 255 for 64 ms then 64 (the game's own), at most 1564 ms; held 1560 ms to its end; a mode stop 0.7 s in sent the game's OFF; no abort
    ("mando_pro-1.45", "top_up_post"),           # PAD-420 2026-10-08 coil_job_c (stock card, hidden, muted): node 9 coil 8, 255 for 64 ms then 128 (the game's own), at most 1564 ms; held 1560 ms to its end; a mode stop 0.7 s in sent the game's OFF; no abort
    ("munsters_le-1.28", "up_post"),             # PAD-420 2026-10-08 coil_job_c (stock card, hidden, muted): node 9 coil 0, 255 for 150 ms then 64 (the game's own); held 2000 ms to its end; a mode stop 0.7 s in sent the game's OFF; no abort
    ("munsters_le-1.28", "magnet_hold"),         # PAD-420 2026-10-08 coil_job_c (stock card, hidden, muted): node 9 coil 7, 255 for 1200 ms then 18 (the game's own); held 2000 ms to its end; a mode stop 0.7 s in sent the game's OFF; no abort
    ("avengers_infinity_pro-1.10", "tower_magnet"), # PAD-420 2026-10-08 coil_job (re-run 3) (stock card, hidden, muted): node 9 coil 0, 255 for 300 ms then 100 (its own); OFF 2014 ms on; a mode stop 1.5 s in let go 1501 ms on; no abort
    ("avengers_infinity_pro-1.10", "tower_post"), # PAD-420 2026-10-08 coil_job (re-run 3) (stock card, hidden, muted): node 9 coil 5, 255 for 120 ms then 64 (its own); OFF 2014 ms on; a mode stop 1.5 s in let go 1501 ms on; no abort
    ("munsters_pro-1.28", "up_post"),            # PAD-420 2026-10-08 coil_job_c (stock card, hidden, muted): node 9 coil 0, 255 for 150 ms then 64 (the game's own); held 2000 ms to its end; a mode stop 0.7 s in sent the game's OFF; no abort
    ("munsters_pro-1.28", "magnet_hold"),        # PAD-420 2026-10-08 coil_job_c (stock card, hidden, muted): node 9 coil 7, 255 for 1200 ms then 18 (the game's own); held 2000 ms to its end; a mode stop 0.7 s in sent the game's OFF; no abort
    ("jurassic_park_pro-1.16", "orbit_post"),    # PAD-420 2026-10-08 coil_job (re-run 3) (stock card, hidden, muted): node 9 coil 8, 255 for 60 ms then 64 (its own); OFF 2016 ms on; a mode stop 1.5 s in let go 1500 ms on; no abort
    ("jurassic_park_pro-1.16", "room_post"),     # PAD-420 2026-10-08 coil_job (re-run 3) (stock card, hidden, muted): node 9 coil 6, 255 for 60 ms then 64 (its own); OFF 2016 ms on; a mode stop 1.5 s in let go 1500 ms on; no abort
    ("jurassic_park_pro-1.16", "inlane_post"),   # PAD-420 2026-10-08 coil_job (re-run 3) (stock card, hidden, muted): node 8 coil 6, 255 for 120 ms then 64 (its own); OFF 2016 ms on; a mode stop 1.5 s in let go 1500 ms on; no abort
    ("king_kong_pro-0.97", "spider_magnet"),  # PAD-420 2026-10-08 coil_job_k0 (stock card on its slot's own NVRAM, hidden, muted): node 9 coil 0, 255 for 500 ms then 30 (the object's own); held 2000 ms as the mode started, the game's OFF 2016 ms on; a mode stop 0.7 s into a second hold let go; no abort
    ("king_kong_pro-0.97", "river_diverter"), # PAD-420 2026-10-08 coil_job_k0 (stock card on its slot's own NVRAM, hidden, muted): node 9 coil 1, 180 for 200 ms then 48 (the object's own); held 2000 ms as the mode started, the game's OFF 2016 ms on; a mode stop 0.7 s into a second hold let go; no abort
    ("star_wars_le-1.31", "gates"),              # PAD-420 2026-10-08 coil_job_c (stock card, hidden, muted): node 9 coil 5, 255 for 250 ms then 255 (the game's own), at most 1488 ms; held 1480 ms to its end; a mode stop 0.7 s in sent the game's OFF; no abort
    ("star_wars_le-1.31", "outlane_gate"),       # PAD-420 2026-10-08 coil_job_c (stock card, hidden, muted): node 9 coil 8, 255 for 500 ms then 56 (the game's own); held 2000 ms to its end; a mode stop 0.7 s in sent the game's OFF; no abort
    ("star_wars_pro-1.31", "gates"),             # PAD-420 2026-10-08 coil_job_c (stock card, hidden, muted): node 9 coil 5, 255 for 250 ms then 255 (the game's own), at most 1488 ms; held 1480 ms to its end; a mode stop 0.7 s in sent the game's OFF; no abort
    ("stranger_things-1.13", "left_down_post"),  # PAD-420 2026-10-08 coil_job_c (stock card, hidden, muted): node 8 coil 6, 255 for 16 ms then 95 (the game's own), at most 416 ms; held 410 ms to its end (the game's own longest, 416 ms, ends before a stop could); no abort
    ("stranger_things_le-1.13", "left_down_post"), # PAD-420 2026-10-08 coil_job_c (stock card, hidden, muted): node 8 coil 6, 255 for 16 ms then 95 (the game's own), at most 416 ms; held 410 ms to its end; the game's own longest ends before a mode stop could; no abort
    ("venom_le-1.07", "up_post"),                # PAD-420 2026-10-08 coil_job_c (stock card, hidden, muted): node 9 coil 1, 255 for 32 ms then 48 (the game's own), at most 1032 ms; held 1030 ms to its end; a mode stop 0.7 s in sent the game's OFF; no abort
    ("james_bond_le-1.06", "jet_pack_magnet"),   # PAD-420 2026-10-08 coil_job_c (stock card, hidden, muted): node 9 coil 0, 255 for 1000 ms then 15 (the game's own); held 2000 ms to its end; a mode stop 0.7 s in sent the game's OFF; no abort
    ("james_bond_le-1.06", "gate"),              # PAD-420 2026-10-08 coil_job_c (stock card, hidden, muted): node 9 coil 6, 255 for 64 ms then 96 (the game's own); held 1990 ms to its end; a mode stop 0.7 s in sent the game's OFF; no abort
    ("james_bond_le-1.06", "right_return_up"),  # PAD-621 2026-10-19 (stock card, hidden, muted; a mode started on the Right ramp exit, `coil_hold right_return_up 6000 wait`): process 13187 took control, ONE command node 8 coil 7 255 for 60 ms then 48 for 5930 ms (the game's own, AD_BOTTOM_LANE_UP_POST_POWER), no OFF of the game's through slingshot hits, let go at 6011 ms, the clock 20 s from then; the game's modes held off and stacked alike; no abort
    ("james_bond_pro-1.06", "gate"),             # PAD-420 2026-10-08 coil_job_c (stock card, hidden, muted): node 9 coil 6, 255 for 64 ms then 96 (the game's own); held 1990 ms to its end; a mode stop 0.7 s in sent the game's OFF; no abort
    ("james_bond_pro-1.06", "right_return_up"), # PAD-621 2026-10-19 (stock card, hidden, muted; a mode started on the Right ramp exit, `coil_hold right_return_up 9000 wait`): process 13186 took control, ONE command node 8 coil 7 255 for 60 ms then 48 for 8930 ms (past the 5 s: the post's own longest is 14 s), let go at 9011 ms, the clock 20 s from then; no abort
    ("elvira3-1.13", "gate"),                    # PAD-420 2026-10-08 coil_job_c2 (stock card, hidden, muted; coins one at a time): node 9 coil 5, 255 for 64 ms then 96 (the game's own); held 1990 ms to its end; a mode stop 0.7 s in sent the game's OFF; no abort
    ("aerosmith_le-1.16", "upper_gate"),         # PAD-420 2026-10-08 coil_job_c (stock card, hidden, muted): node 10 coil 0, 255 for 250 ms then 255 (the game's own), at most 1488 ms; held 1480 ms to its end; when the game raised it mid-hold, let go with no OFF of its own; no abort
    ("aerosmith_le-1.16", "toy_box_magnet"),     # PAD-420 2026-10-08 coil_job_c (stock card, hidden, muted): node 9 coil 0, 255 for 1000 ms then 16 (the game's own, its ToyBoxMagnet's grab - device 17 by its static object; its hold runs 5 s, so the runtime's 5 s cap); held 2000 ms to its end; a mode stop 0.7 s in sent the game's OFF; no abort
    ("guardians-1.15", "orbit_gates"),           # PAD-420 2026-10-08 coil_job_c (stock card, hidden, muted): node 9 coil 0, 255 for 250 ms then 255 (the game's own), at most 1488 ms; held 1480 ms to its end; a mode stop 0.7 s in sent the game's OFF; no abort
    ("foo_fighters_le-1.04", "outlane_up_post"), # PAD-420 2026-10-08 coil_job_c (stock card, hidden, muted): node 8 coil 8, 255 for 64 ms then 64 (the game's own), at most 2064 ms; held 1990 ms to its end; a mode stop 0.7 s in sent the game's OFF; no abort
    ("foo_fighters_le-1.04", "up_pf_diverter"),  # PAD-420 2026-10-08 coil_job_c (stock card, hidden, muted): node 9 coil 6, 255 for 32 ms then 64 (the game's own); held 1990 ms to its end; a mode stop 0.7 s in sent the game's OFF; no abort
    ("foo_fighters_le-1.04", "van_up_post"),     # PAD-420 2026-10-08 coil_job_c (stock card, hidden, muted): node 9 coil 7, 255 for 32 ms then 128 (the game's own); held 1990 ms to its end; a mode stop 0.7 s in sent the game's OFF; no abort
    ("foo_fighters_pro-1.04", "van_up_post"),    # PAD-420 2026-10-08 coil_job_c3 (stock card, hidden, muted; coins one at a time): node 9 coil 7 (device 12), 255 for 32 ms then 128 (the game's own); held 1990 ms to its end; a mode stop 0.7 s in sent the game's OFF; no abort
    ("beatles-1.29", "magnet_top"),             # PAD-420 2026-10-08 coil_job_c3 (stock card, hidden, muted; the holds 25 s into the game - run 18's 8 s met the game's own ball-start OFF): node 9 coil 6 (device 15), 190 for 1000 ms then 22 (its TopMagnet's own hold); held 2000 ms to its end; a mode stop 0.7 s in sent the game's OFF; no abort
    ("jurassic_park_the_pin-1.05", "gate"),      # PAD-420 2026-10-08 coil_job_c (stock card, hidden, muted): node 8 coil 7, 255 for 250 ms then 255 (the game's own), at most 1488 ms; held 1480 ms to its end; a mode stop 0.7 s in sent the game's OFF; no abort
    ("turtles_pro-1.59", "pizza_magnet"),        # PAD-420 2026-10-08 coil_job_c (stock card, hidden, muted): node 9 coil 6, 255 for 1200 ms then 128 (the game's own); held 2000 ms to its end; a mode stop 0.7 s in sent the game's OFF; no abort
    ("james_bond_60th_le-1.11", "left_gate"),    # PAD-420 2026-10-08 coil_job_c (stock card, hidden, muted): node 9 coil 0, 255 for 40 ms then 96 (the game's own), at most 940 ms; held 940 ms to its end; the game's own longest ends before a mode stop could; no abort
    ("james_bond_60th_le-1.11", "right_gate"),   # PAD-420 2026-10-08 coil_job_c (stock card, hidden, muted): node 9 coil 5, 255 for 40 ms then 96 (the game's own), at most 940 ms; held 940 ms to its end; the game's own longest ends before a mode stop could; no abort
    ("john_wick_le-1.02", "diverter"),           # PAD-420 2026-10-08 coil_job_c (stock card, hidden, muted): node 9 coil 0, a209 for 150 ms then a210 (the game's own, its RampDiverter's; 150 and 16 on the stock card); held 2000 ms to its end; a mode stop 0.7 s in sent the game's OFF; no abort
    ("rush_le-1.19", "up_post"),                 # PAD-420 2026-10-08 coil_job_c (stock card, hidden, muted): node 8 coil 6, a171 for 64 ms then a172 (the game's own, its DoubleUpPost's; 255 and 64 on the stock card); held 1990 ms to its end; a mode stop 0.7 s in sent the game's OFF; no abort
    ("rush_le-1.19", "magnet_hold"),             # PAD-420 2026-10-08 coil_job_c3 (stock card, hidden, muted): node 9 coil 7 (device 19, its TimeMachineMagnet), 255 for 80 ms then 100 (the game's own grab, seen in the magnet census on the Lift ramp opto); held 2000 ms to its end; a mode stop 0.7 s in sent the game's OFF; no abort
    ("rush_pro-1.19", "magnet_hold"),            # PAD-420 2026-10-08 coil_job_c3 (stock card, hidden, muted): node 9 coil 7 (device 15, its TimeMachineMagnet), 255 for 80 ms then 100 (the game's own grab, seen in the magnet census on the Center ramp opto); held 2000 ms to its end; a mode stop 0.7 s in sent the game's OFF; no abort
    ("batman-1.14", "diverter_power"),           # PAD-420 2026-10-08 coil_job_c (stock card, hidden, muted): node 9 coil 6, 255 for 64 ms then 16 (the game's own, its TurntableDiverter's - device 13 by its constructor); held 1990 ms to its end; a mode stop 0.7 s in sent the game's OFF; no abort
    ("batman-1.14", "gate"),                     # PAD-420 2026-10-08 coil_job_c (stock card, hidden, muted): node 9 coil 7, 255 for 64 ms then 96 (the game's own, its LeftControlGate's - device 16 by its constructor); held 1990 ms to its end; a mode stop 0.7 s in sent the game's OFF; no abort
    ("batman-1.14", "magnet_hold"),              # PAD-420 2026-10-08 coil_job_c3 (stock card, hidden, muted): node 9 coil 0 (device 14, its TurntableMagnet), 255 for 1000 ms then 16 (the game's own grab, seen in the magnet census on the Bat Phone Target); held 2000 ms to its end; a mode stop 0.7 s in sent the game's OFF; no abort
    ("uncanny_xmen_pro-0.98", "right_return_up"), # PAD-420 2026-10-08 coil_job_c (stock card, hidden, muted): node 8 coil 7, a169 for 0 ms then a169 (the game's own hold-only command - 0 for 0, then adj 169: 82 on the stock card), at most 1250 ms; held 1250 ms to its end; a mode stop 0.7 s in sent the game's OFF; no abort
    ("uncanny_xmen_pro-0.98", "magnet_hold"),    # PAD-420 2026-10-08 coil_job_c (stock card, hidden, muted): node 9 coil 0, 255 for a182 ms then 82 (the game's own, its magnet's - device 13 by its constructor; 1000 ms on the stock card), at most 1200 ms; held 1200 ms to its end; a mode stop 0.7 s in sent the game's OFF; no abort
    ("uncanny_xmen_le-0.98", "right_return_up"), # PAD-420 2026-10-08 coil_job_c (stock card, hidden, muted): node 8 coil 7, a169 for 0 ms then a169 (the game's own hold-only command: 82 on the stock card), at most 1250 ms; held 1250 ms to its end; a mode stop 0.7 s in sent the game's OFF; no abort
    ("uncanny_xmen_le-0.98", "magnet_hold"),     # PAD-420 2026-10-08 coil_job_c (stock card, hidden, muted): node 9 coil 0, 255 for a196 ms then 82 (the game's own; 1000 ms on the stock card), at most 2500 ms; held 2000 ms to its end; a mode stop 0.7 s in sent the game's OFF; no abort
    ("uncanny_xmen_le-0.98", "diverter"),        # PAD-420 2026-10-08 coil_job_c (stock card, hidden, muted): node 9 coil 1, a163 for a164 ms then a165 (the game's own; 180 for 60 ms then 64 on the stock card), at most 1250 ms; held 1240 ms to its end; a mode stop 0.7 s in sent the game's OFF; no abort
    ("dungeons_and_dragons_pro-1.10", "up_post"), # PAD-420 2026-10-08 coil_job_c (stock card, hidden, muted): node 9 coil 6, 255 for 64 ms then 128 (the game's own, its cup_post's - device 11 by its constructor), at most 1564 ms; held 1560 ms to its end; a mode stop 0.7 s in sent the game's OFF; no abort
    ("dungeons_and_dragons_pro-1.10", "magnet_hold"), # PAD-420 2026-10-08 coil_job_c (stock card, hidden, muted): node 9 coil 2, 255 for 64 ms then 128 (the game's own, its cmagnet's grab - device 13 by its constructor), at most 864 ms; held 860 ms to its end; the game's own longest ends before a mode stop could; no abort
    ("dungeons_and_dragons_le-1.10", "diverter"), # PAD-420 2026-10-08 coil_job_c (stock card, hidden, muted): node 9 coil 0, 255 for 64 ms then 128 (the game's own, its cdiverter's - device 14 by its constructor), at most 1564 ms; held 1560 ms to its end; a mode stop 0.7 s in sent the game's OFF; no abort
    ("dungeons_and_dragons_le-1.10", "up_post"), # PAD-420 2026-10-08 coil_job_c (stock card, hidden, muted): node 9 coil 6, 255 for 64 ms then 128 (the game's own, its cup_post's - device 11 by its constructor), at most 1564 ms; held 1560 ms to its end; a mode stop 0.7 s in sent the game's OFF; no abort
    ("dungeons_and_dragons_le-1.10", "magnet_hold"), # PAD-420 2026-10-08 coil_job_c (stock card, hidden, muted): node 9 coil 2, 255 for 64 ms then 128 (the game's own, its cmagnet's grab - device 13 by its constructor), at most 864 ms; held 860 ms to its end; a mode stop 0.7 s in sent the game's OFF; no abort
    ("venom_pro-1.07", "top_post"),              # PAD-420 2026-10-08 coil_job_c (stock card, hidden, muted): node 9 coil 7, 255 for 64 ms then 128 (the game's own, its ctop_post_device's - device 13 by its constructor), at most 1564 ms; held 1560 ms to its end; a mode stop 0.7 s in sent the game's OFF; no abort
    ("led_zeppelin_le-1.22", "electric_magic"),  # PAD-420 2026-10-08 coil_job_c (stock card, hidden, muted): node 9 coil 7, 255 for 2000 ms then 64 (the game's own, its ElectricMagicMagnet's grab - device 17 by its static object), at most 2500 ms; held 2000 ms to its end (the draw alone: the board's hold phase empty); a mode stop 0.7 s in sent the game's OFF; no abort
    ("mando_le-1.45", "magnet_hold"),            # PAD-420 2026-10-08 coil_job_c (stock card, hidden, muted): node 9 coil 7, 255 for 800 ms then 20 (the game's own, its cthe_child_magnet's grab - device 14 by its constructor; its hold runs 10 s, so the runtime's 5 s cap); held 2000 ms to its end; a mode stop 0.7 s in sent the game's OFF; no abort
    ("metallica_spike-1.04", "loop_up_post"),    # PAD-420 2026-10-08 coil_job_c (stock card, hidden, muted): node 11 coil 2, 170 for 32 ms then 68 (the game's own, its cdevice_loop_diverter's - device 22; the coins dropped one at a time, 1 s apart - Metallica counted 3 of 8 dropped 0.7 s apart), at most 1032 ms; held 1030 ms to its end; a mode stop 0.7 s in sent the game's OFF; no abort
    ("turtles_le-1.59", "pizza_magnet"),         # PAD-420 2026-10-08 coil_job_c (stock card, hidden, muted): node 9 coil 6, 255 for 1200 ms then 128 (the game's own; the coins dropped one at a time and the title's NVRAM fresh - its earlier runs on the slot's own NVRAM never got a second game); held 2000 ms to its end; a mode stop 0.7 s in sent the game's OFF; no abort
    ("fallout_le-0.83/spike3", "up_post"),     # PAD-2506 2026-12-26 rulesproof.sh (hidden, muted): held 3 s as one command
    ("ac_dc_remastered-0.87/spike3", "top_gate"), ("ac_dc_remastered-0.87/spike3", "left_ramp_div"),      # as above
    ("ac_dc_remastered-0.87/spike3", "right_ramp_div"),
    ("walking_dead_remastered_le-0.95/spike3", "prison_doors"),
    ("walking_dead_remastered_le-0.95/spike3", "bicycle_ramp"),
    ("transformers_mtmte_le-1.00/spike3", "soundwave_div"), ("transformers_mtmte_le-1.00/spike3", "combiner_post"),
})


def _held_coils(port):
    """The port's held coils besides the magnet, ``((name, label), ...)``: each with its getter and device, or
    (PAD-420) its board address and the game's own hold command."""
    out = []
    for name in (port["text"].get("held_coils", "") if port else "").split():
        if name == "magnet":
            continue
        if _drive_ok(port, name) or (("%s_get" % name) in port["site"] and port["value"].get("%s_dev" % name)):
            out.append((name, port["text"].get("%s_label" % name, name)))
    return tuple(out)


def _coil_caps(port, names):
    """PAD-420: ``((name, ms), ...)`` for the held coils whose `_drive` line names the game's own longest command
    on the coil, where that is shorter than COIL_MAX_MS: a hold of it is never longer (pad_mode_runtime.c).
    PAD-621: and a coil whose port names `value <name>_max_ms`: the game's own longest hold there (a post the game
    holds the ball with longer than COIL_MAX_MS), up to COIL_LONGEST_MS."""
    out = []
    for name in names:
        words = port["text"].get("%s_drive" % name, "").split("#")[0].split() if port else []
        top = port["value"].get("%s_max_ms" % name) if port else None
        if isinstance(top, int) and COIL_MIN_MS <= top:
            out.append((name, min(top, COIL_LONGEST_MS)))
        elif len(words) == 6 and words[5].isdigit() and int(words[5]) < COIL_MAX_MS:
            out.append((name, int(words[5])))
    return tuple(out)


def coil_max_ms(p, name):
    """PAD-621: the longest hold of held coil ``name`` on title ``p``: its own cap (shorter or, for a post the game
    keeps up itself, longer), else COIL_MAX_MS."""
    return dict(getattr(p, "coil_caps", ()) or ()).get(name, COIL_MAX_MS)


def _coils_cannot(key, label, port=None):
    """The ``cannot`` entry for the other held coils on build ``key``, or () when at least one is proven."""
    held = _held_coils(port)
    if not held:
        return (("coils", "The app has not found any other mechanism of %s's a mode can hold." % label),)
    if any((key, name) in HELD_COILS_PROVEN for name, _l in held):
        return ()
    return (("coils", "The app has found %s on %s but has not yet seen a mode of yours hold it in the emulator, "
                      "so it cannot here yet." % (", ".join(lab for _n, lab in held), label)),)


def _scoop_cannot(key, label, port=None):
    """The ``cannot`` entry for holding a ball in the scoop on build ``key``, or () when it can."""
    sites, data, values = SCOOP_NEEDS
    if not port or not (all(n in port["site"] for n in sites) and all(port["data"].get(n) for n in data)
                        and all(n in port["value"] for n in values)):
        return (("scoop", "The app has not found how %s runs its scoop, so a mode of yours cannot hold a "
                          "ball in it." % label),)
    if key in SCOOP_PROVEN:
        return ()
    return (("scoop", "The app has found how %s runs its scoop but has not yet seen a mode of yours hold a "
                      "ball in it in the emulator, so it cannot here yet." % label),)


#: item 167: the hand-written profile carries the same verdict as its port (its port names the
#: framework's serve call; the tab offers Multiball once the build is in MULTIBALL_PROVEN). PAD-381's magnet,
#: scoop and held coils are judged from its port once that is read (PAD-394, below).
GODZILLA_PRO_1_15 = replace(GODZILLA_PRO_1_15, cannot=_multiball_cannot("godzilla_pro-1.15", "Godzilla Pro 1.15")
                            + _ball_save_cannot("godzilla_pro-1.15", "Godzilla Pro 1.15")
                            + _magnet_cannot("godzilla_pro-1.15", "Godzilla Pro 1.15")
                            + _scoop_cannot("godzilla_pro-1.15", "Godzilla Pro 1.15")
                            + _coils_cannot("godzilla_pro-1.15", "Godzilla Pro 1.15")
                            + _shield_cannot("godzilla_pro-1.15", "Godzilla Pro 1.15")
                            + _building_cannot("godzilla_pro-1.15", "Godzilla Pro 1.15")
                            + _roster_cannot("godzilla_pro-1.15", "Godzilla Pro 1.15")
                            + _challenge_cannot("godzilla_pro-1.15", "Godzilla Pro 1.15")
                            + _shaker_cannot("godzilla_pro-1.15", "Godzilla Pro 1.15")
                            + _shows_cannot("Godzilla Pro 1.15")
                            + _wizards_cannot("godzilla_pro-1.15", "Godzilla Pro 1.15"))
PROFILES = {p.key: p for p in (GODZILLA_PRO_1_15,)}

#: item 164: the builds where a ``stack no`` mode was seen held back by a multiball that count showed, and
#: started again once it ended
STACK_BALLS_PROVEN = frozenset({
    "beatles-1.29", "james_bond_60th_le-1.11", "james_bond_le-1.06", "metallica_spike-1.03",
    "star_wars_elg-1.10", "stranger_things_le-1.12", "uncanny_xmen_le-0.98", "batman-1.13",
    "guardians_le-1.14", "aerosmith_le-1.15", "elvira3-1.13", "jurassic_park_the_pin-1.05",
    "metallica_spike-1.04",           # PAD-306 2026-10-01: the framework's serve asked for two (0x3e3008), the
                                      # stack no mode refused ("a multiball"); one drained, started
    "metallica_spike-1.05",           # PAD-1555 2026-11-24 newbuild/stjob.sh WIZ=1 (stock card, hidden, muted; the 1.04 control the
                                      # same): the game's own Blackened Multiball handed over (game_wizard start), a stack no
                                      # mode refused ("a multiball is running") through 5 drains, started at the 6th
    "aerosmith_le-1.16",                 # PAD-420 2026-10-07 st_job (stock card, hidden, muted): our own multiball stopped with its three balls in play, a stack no mode refused (a multiball is running), then started at one ball: WAITER not started (trigger file): a multiball is running
    "guardians-1.15",                    # PAD-420 2026-10-07 st_job (stock card, hidden, muted): our own multiball stopped with its three balls in play, a stack no mode refused (a multiball is running), then started at one ball: WAITER not started (trigger file): a multiball is running
    "guardians_le-1.15",                 # PAD-420 2026-10-07 st_job (stock card, hidden, muted): our own multiball stopped with its three balls in play, a stack no mode refused (a multiball is running), then started at one ball: WAITER not started (trigger file): a multiball is running
    "james_bond_pro-1.06",               # PAD-420 2026-10-07 st_job (stock card, hidden, muted): our own multiball stopped with its three balls in play, a stack no mode refused (a multiball is running), then started at one ball: WAITER not started (trigger file): a multiball is running
    "stranger_things-1.13",              # PAD-420 2026-10-07 st_job (stock card, hidden, muted): our own multiball stopped with its three balls in play, a stack no mode refused (a multiball is running), then started at one ball: WAITER not started (trigger file): a multiball is running
    "stranger_things_le-1.13",           # PAD-420 2026-10-07 st_job (stock card, hidden, muted): our own multiball stopped with its three balls in play, a stack no mode refused (a multiball is running), then started at one ball: WAITER not started (trigger file): a multiball is running
    "uncanny_xmen_pro-0.98",             # PAD-420 2026-10-07 st_job (stock card, hidden, muted): our own multiball stopped with its three balls in play, a stack no mode refused (a multiball is running), then started at one ball: WAITER not started (trigger file): a multiball is running
    "aerosmith-1.16",                    # PAD-420 2026-10-07 st_job (stock card, hidden, muted): our own multiball stopped with its three balls in play, a stack no mode refused (a multiball is running), then started at one ball: WAITER not started (trigger file): a multiball is running
    "batman-1.14",                       # PAD-420 2026-10-08 st_job (stock card, hidden, muted; the port's 22 block lines in): our own multiball stopped with its three balls in play, a stack no mode refused (a multiball is running), then started at one ball: WAITER not started (trigger file): a multiball is running
    "star_wars_elg-1.10/spike3",         # PAD-1285 2026-11-14 stackmb (Spike 3 rig slot 86, hidden, muted): the game's own Death Star multiball held a stack no mode back twice (a multiball is running); two drains later it started on its trigger
    "star_wars_2025_pro-0.84/spike3",    # PAD-1291 2026-11-15 stackmb (Spike 3 rig slot 240, hidden, muted): six centre (jump) ramp shots started the game's own 2-ball multiball; a stack no mode was held back (a multiball is running) and started on its trigger after the drain to one ball
    "star_wars_2025_pro-0.98/spike3",    # PAD-2204 2026-12-19 stackmb (hidden, muted): a stack no mode was held back (a multiball is running), then started on its trigger and ended on its clock
    # PAD-2505 2026-12-26 partsproof.sh (Spike 3 rig, stock cards, hidden, muted): one of the game's own multiballs,
    # started by its rule, held a stack no mode back ("a multiball is running"), and it started once one ball was left
    "ac_dc_remastered-0.87/spike3", "fallout_le-0.83/spike3", "pokemon_le-0.88/spike3", "pokemon_pro-0.88/spike3",
    "star_wars_2025_le-0.98/spike3", "transformers_mtmte_le-1.00/spike3", "walking_dead_remastered_le-0.95/spike3",
})


def end_sound_carried(game, version, arch="arm"):
    """item 164: a title whose time-up callout is not known can still end a mode with a sound
    of its own - on a CARRIER, swapped in while the mode plays (item 163's key swap, the route
    its start and shot sounds take); mode_file.c's ``sound_end`` plays it when time runs out.
    True when the title has swap carriers measured (mode_sounds; *arch* "a64": its Spike 3 build's)."""
    from . import mode_sounds as MS
    c = MS.carriers(game, version, arch)
    return bool(c and c.swap and c.calls)


#: PAD-479: builds whose voice has no "time is up" line: every request's first five clips (mono and stereo,
#: <= 4.5 s; PAD-420's run had read mono only, and Star Wars speaks in stereo) transcribed (C:/tmp/PAD-479/t2
#: voices.py + pick_tu.py, 2026-10-14) and no request says the time is up in every clip it may play, so the game's
#: own call cannot end a mode there - a game limit, said in grey. A mode's own end sound still can
#: (end_sound_carried). Near misses: Deadpool's "Time's up!" is one of request 261's 25 random lines; X-Men's
#: 565 "... nine, Time!" is a count to ten like 557-567 (a misheard "Ten"); the "almost out of time" lines are
#: the ten-seconds calls. The requests whose records the resolver could not name are the music block (Deadpool
#: 62-177, John Wick 112-126) or name no record on the card (every descriptor site was named on each build).
TIME_UP_NONE = frozenset({
    "beatles-1.29", "deadpool_le-1.16", "deadpool_pro-1.16", "elvira3-1.13", "john_wick_le-1.02",
    "john_wick_pro-1.02", "jurassic_park_the_pin-1.05", "led_zeppelin_le-1.22", "led_zeppelin_pro-1.22",
    "star_wars_elg-1.10", "star_wars_le-1.31", "star_wars_pro-1.31", "turtles_le-1.59", "turtles_pro-1.59",
    "uncanny_xmen_le-0.98", "uncanny_xmen_pro-0.98",
})


def own_music_none(game, version, arch="arm"):
    """PAD-479: True when a mode's own music cannot ride on title ``game`` ``version`` because the game
    has no spare music: its carriers were measured (item 163's census) and every stereo music request is
    one the game plays, and no music bed is free either (The Beatles, Deadpool) - a game limit."""
    from . import mode_sounds as MS
    c = MS.carriers(game, version, arch)
    return bool(c is not None and c.swap and not c.music and not c.beds)


#: item 164: the plain-C titles whose OTHER modes a ``stack no`` mode was seen wait for in the emulator:
#: the framework's game flags (``data game_flags``) and each mode's own flag (``value mode_flag_1`` ..),
#: set by the mode's start function. Until a build is here its note says multiballs only.
STACK_FLAGS_PROVEN = frozenset({
    "jurassic_park_the_pin-1.05",     # 2026-09-25: Stegosaurus (flag 40) held a stack no mode back
    "star_wars_elg-1.10",             # Inner loop (flag 86)
    "star_wars_elg-1.10/spike3",      # PAD-1285 2026-11-14 (Spike 3 rig slot 86): the game's Ramps start (flag 87, called as its rules call it) held a stack no mode back 21 times; with nothing running the same start had run
    "stranger_things_le-1.12",        # Bust out (flag 78)
    "james_bond_le-1.06",             # Bust out (flag 102), and the flag cleared when it ended
    "batman-1.13",                    # Shame (flag 71, its start takes one argument), cleared when it ended
    "james_bond_pro-1.06",            # PAD-420 2026-10-08 st3_job16 (stock card, hidden, muted; James Bond LE 1.06's mode flags, the same version): Bullshit Scoring started through its block start set flag 141 and a stack no mode was refused for it; with nothing running it had started
    "stranger_things-1.13",           # PAD-420 2026-10-08 st3_job18 (stock card, hidden, muted; Stranger Things LE 1.12's flags + 5, each read off its start here): with nothing running a stack no mode started; Bullshit Scoring's block start set flags 116 and 136 and the mode was refused (flag 136)
    "stranger_things_le-1.13",        # PAD-420 2026-10-08 st3_job18 (stock card, hidden, muted; Stranger Things LE 1.12's flags + 5, each read off its start here): with nothing running a stack no mode started; Bullshit Scoring's block start set flags 116 and 136 and the mode was refused (flag 136)
    "batman-1.14",                    # PAD-420 2026-10-08 st3_job18 (stock card, hidden, muted; its own flags, 1.13's + 5 and the episodes', each read off its start here - the draft's 86 / 88 were not modes'): with nothing running a stack no mode started; Catwoman (episodes 19-20)'s start set flag 51 and the mode was refused
})


def _stack_flags(data, values):
    return bool(data.get("game_flags")) and "mode_flag_1" in values


#: item 165: the plain-C titles whose TIMED modes a ``stack no`` mode was seen wait for in the emulator: the
#: framework's live records (``site live_records``, the check every timed mode's start begins with) asked
#: about each mode's own record ids (``value mode_records_1`` ..). Until a build is here its note says
#: multiballs only.
STACK_RECORDS_PROVEN = frozenset({
    "metallica_spike-1.05",           # PAD-1555 2026-11-24 newbuild/recjob.sh (stock card, hidden, muted; the 1.04 control
                                      # the same): its mode_records read off its song starts (1.04's + 1); a stack no mode
                                      # started with nothing of the game's running, then the game's Enter Sandman (1) started
                                      # and it was refused: "one of the game's modes (a song mode) is running"
    "aerosmith_le-1.15",              # 2026-09-26: Double Scoring (ids 237..238) held a stack no mode back, and
                                      # 60 s later its records were gone and the mode started
    "guardians_le-1.14",              # the same with its Double Scoring (ids 232..233)
    # later the same day: each title's Headphone Hurryup (its start creates the record without asking first;
    # Aerosmith 235..236, Guardians 230..231) was named and held the mode back, and was gone after its kill
    "metallica_spike-1.03",           # a song mode (Battery's first start 0xc5248 creates 182): named and
                                      # refused; the framework's kill 182..184 -> nothing, started
    "metallica_spike-1.04",           # PAD-306 2026-10-01: Battery's first start 0xc5718 creates 182 (and 0xc7d4c
                                      # 187): named and refused; the framework's kill 0x1fd9bc 182..184 (187..189)
                                      # -> nothing, started
    "james_bond_60th_le-1.11",        # a Villain Mode (its start 0x9bb10 runs game timer 2, records 137..138):
                                      # named and refused; the framework's kill 137..138 -> nothing, started
    "aerosmith-1.16",                 # PAD-420 2026-10-08 st3_job16 (stock card, hidden, muted; Aerosmith LE 1.15's record ids + 4, read off each start's mov r0): with nothing running a stack no mode started; Super Scoring's block start (ids 243..245) was named running and the mode refused
    "aerosmith_le-1.16",              # PAD-420 2026-10-08 st3_job16 (stock card, hidden, muted; Aerosmith LE 1.15's record ids + 4, read off each start's mov r0): with nothing running a stack no mode started; Super Scoring's block start (ids 243..245) was named running and the mode refused
    "guardians_le-1.15",              # PAD-420 2026-10-08 st3_job16 (stock card, hidden, muted; Guardians LE 1.14's record ids + 4, read off each start's mov r0): with nothing running a stack no mode started; Super Scoring's block start (ids 238..240) was named running and the mode refused
    "guardians-1.15",                 # PAD-420 2026-10-08 st3_job18 (stock card, hidden, muted; Guardians LE 1.14's record ids + 4, read off each start's mov r0): with nothing running a stack no mode started; Super Scoring's block start (ids 238..240) was named running and the mode refused
})


def _stack_records(sites, values):
    return "live_records" in sites and "mode_records_1" in values


#: item 165: the titles whose modes are C++ singletons with a RUNNING byte of their own (``data mode_running_1``
#: .., set by the mode's start, cleared by its stop): the builds where a ``stack no`` mode was seen held back by
#: one of them in the emulator, and started again once it stopped
STACK_BYTES_PROVEN = frozenset({
    "uncanny_xmen_le-0.98",           # 2026-09-26: nothing running -> started; A Fiery Assault's start called ->
                                      # "one of the game's modes (A Fiery Assault)", refused; its own stop called
                                      # -> nothing, started (the score shows Fiery Assault's 500,000 had paid)
    "uncanny_xmen_pro-0.98",          # PAD-420 2026-10-08 st3_job16 (stock card, hidden, muted; each battle's object through its own class's constructor, as on X-Men LE 0.98): with nothing running a stack no mode started; A Fiery Assault's start, called with its object, was named running from its byte (object + 0x74) and the mode refused
})


def _stack_bytes(data):
    return bool(data.get("mode_running_1"))


#: item 165: the titles whose modes are C++ RULE OBJECTS that answer for themselves (``data mode_rule_1`` .. and
#: ``value mode_rule_slot``: the runtime calls each object's own running test, as the game does): the builds where
#: a ``stack no`` mode was seen held back by one of them in the emulator, and started again once it ended
STACK_OBJECTS_PROVEN = frozenset({
    "elvira3-1.13",                   # 2026-09-26: nothing running -> started; a House started (0xdd12c) ->
                                      # "one of the game's modes (The Werewolf of Washington)", refused; the ball's
                                      # end closed the House -> nothing, started
})


def _stack_objects(data, values):
    return bool(data.get("mode_rule_1")) and bool(values.get("mode_rule_slot"))


#: item 165: a multiballs-only title where the app DOES see the other modes but waiting for them would keep a
#: mode from ever starting - the note says why instead of "cannot yet see" (``%s`` is the title's label)
STACK_NOTE_WHY = {
    # measured 2026-09-26: a song's framework record is alive from the ball's start (It Won't Be Long in one
    # game, Ticket to Ride in another), each song start adds its own, and all of them clear at the ball's end
    "beatles-1.29": ("On %s a mode of yours waits only for the game's multiballs: one of its songs is always "
                     "running, so waiting for the songs too would keep it from ever starting."),
}


def _stack_balls(sites):
    return all(n in sites for n in STACK_BALLS_NEEDS)


def _stack_table(data, values):
    d, v = STACK_TABLE_NEEDS
    return all(data.get(n) for n in d) and all(n in values for n in v)

#: What pad_mode_runtime.c needs before it arms each capability (pad_mode_start):
#: (sites, data, values), copied, in the order its "armed: ... can ..." line prints them.
#: item 164: CLIP V2 - the newer builds' clips, played on the video bank's VideoSurface itself (no
#: clip_play / video_player / video_surface function to name; the game draws the surface), as
#: pad_mode_runtime.c's capability check reads it; plus the bank's scene id, or the game's own
#: ``video_surface`` getter (it loads a demand_loaded bank: JP LE)
CLIP_V2_NEEDS = (("surface_find", "surface_set_video", "surface_play", "surface_stop", "surface_state",
                  "string_new", "resource_get", "dynamic_cast"),
                 ("resource_manager", "typeinfo_resource", "typeinfo_scene_player"),
                 ("surface_playing", "scene_player_scene"))


#: item 164: CLIP LAYER - the game's full-screen video layer (Deadpool), as the runtime's clip3 check reads it
CLIP_LAYER_NEEDS = (("layer_add", "layer_remove", "layer_video", "layer_playing", "string_new"),
                    ("layer_stack", "video_layer"),
                    ("clip_layer_priority", "layer_video_at"))


def _clip_layer(sites, data, values):
    s, d, v = CLIP_LAYER_NEEDS
    return all(n in sites for n in s) and all(data.get(n) for n in d) and all(n in values for n in v)


def _clip_v2(sites, data, values, scenes):
    s, d, v = CLIP_V2_NEEDS
    return (all(n in sites for n in s) and all(data.get(n) for n in d) and all(n in values for n in v)
            and (bool(scenes.get("video_bank")) or "video_surface" in sites))


RUNTIME_NEEDS = {
    "callout": (("callout", "callout_nth"), (), ()),
    "lights": (("light_run", "lamp_group", "show_priority"), ("event_head", "event_current"),
               ("event_next", "event_flags", "event_show_flag", "event_show_id", "light_owner")),
    "screens": (("string_new", "resource_get", "dynamic_cast", "find_node", "find_text", "set_text"),
                ("resource_manager", "typeinfo_resource", "typeinfo_scene_player"),
                ("scene_player_scene", "node_visible_vfn")),
    "clips": (("clip_play", "clip_stop", "video_player", "video_surface", "surface_state",
               "player_advance", "display_draw"), ("display_holder",), ("display_at", "surface_playing")),
    "own-sound": (("sound_lookup", "callout"), (), ()),
    "messages": ((), ("message_count", "message_remap", "message_table"), ()),
    "award-screen": (("award_screen",), ("award_screen_arg",),
                     ("award_message_at", "award_value_at", "award_count_at")),
}
#: without these the runtime logs NOT THIS GAME'S PORT and hooks nothing: the reference title's
#: core. A port may name an alternative for three of them (pad_mode_runtime.c core_of_port), which
#: :func:`core_missing` applies: a switch_edge (the framework's switch drain) or switch_hit site
#: with `switch` lines for shot_dispatch, value ball_end_event with site hook_dispatch for ball_end,
#: and the 32-bit scoring pair.
RUNTIME_CORE = (("tick", "shot_dispatch", "ball_end", "score_add"), ("cur_player", "scores"))
#: item 166: the Insider Connected score gate - the request header constructor and the message-begin
#: thunk (pad_mode_runtime.c insider_arm). A port without both arms nothing, and no mode goes on a card
#: whose port lacks them: a mode scores through the game's own scoring, and the card grades itself
#: valid, so Insider Connected would take a mode's points as real scores.
INSIDER_GATE_SITES = ("agent_header", "agent_begin")
#: what the Modes page and a Write say about a card that carries modes
INSIDER_NOTE = ("Insider Connected: players still log in, and standard games are sent as usual. When one of "
                "your modes starts, or a shot rule you changed counts, the rest of that game stays on the machine: no scores, no high scores and no "
                "achievements are sent. The next game is sent as usual again.")

#: PAD-1204: the Modes tab's Insider Connected note (PAD-2065: a chip on the head's line, this in its tooltip). David: "users see the banner at the top and assume they lose IC access which is
#: important to a lot of users" - so it says standard games still count (PAD-2422: held back per game, not
#: per card), and which things hold nothing back
INSIDER_TAB_NOTE = ("Standard games still go to Insider Connected with modes or co-op play on the card. When one of "
                    "your modes starts, or a shot rule you changed counts, the rest of that game stays on the machine: no scores, high scores or "
                    "achievements are sent. Co-op, team and practice games stay on the machine too. The Play options "
                    "tab's options and the Network tab's score feed change no score, so they hold nothing back.")
#: PAD-1204: the Play options tab's note, the options that change no score
KEEPS_IC_HEAD = "Insider Connected keeps working"
KEEPS_IC_NOTE = ("Nothing on this tab changes a score, so a card carrying only these stays on Insider Connected: "
                 "players' scores, high scores and achievements reach it as before.")


def insider_gate_words(label):
    """Why modes cannot go on *label*'s card: its port lacks the score gate."""
    return ("%s's port has no Insider Connected score gate (agent_header and agent_begin), so "
            "modes cannot be put on its card: a mode's points would reach Insider Connected as "
            "real scores. Work the port out again (MODE_SDK.md, \"Insider Connected\")." % label)
#: the 32-bit scoring pair (The Beatles 1.29: score_add(u8 player r0, u32 points r1), u32 scores)
RUNTIME_CORE_32 = ("score_add32", "scores32")
#: ids below this are the game's event bus ids (pad_mode_runtime.c N_BUS_IDS)
BUS_IDS = 208

#: Ports whose shots from switches (`switch` lines through a switch_hit site) were seen reaching a
#: mode in the emulator, as ``<game>-<version>``. Until a port is here the tab says they are not
#: proven (:attr:`TitleProfile.switch_shots_note`).
#: beatles-1.29: emulator-proven 2026-09-23, each of 73-76 and 48-51 gave exactly one shot in play, the
#: slingshots none, and a mode file started on Target 1 and scored on Target 2-4 and the return lanes.
#: The Spike 3 ports have no shot dispatch: every shot is a switch line through the two switch_hit sites
#: (PAD-1289 2026-11-15, the banner was still up on all three):
#: star_wars_elg-1.10/spike3: PAD-1271 (slot 41) TRENCH RUN started on its third trigger hit and scored five shots;
#: walking_dead_remastered_le-0.92/spike3: PAD-1287 (slot 37) TARGET RUSH started on the third Tower target hit
#: (switch 54) and scored 6 shots; walking_dead_remastered_le-0.95/spike3: PAD-2204 (slot 6, edge_wdr.cfg) EDGE TEST
#: started on the third Tower target hit and scored 6 shots on Left loop, Right loop and Right spinner;
#: pokemon_le-0.82/spike3: PAD-1289 (slot 129, `value switch_hit_log`) Berry target left 36, Left orbit 48, Rear ramp
#: made 50, Captive ball-target 71 each one hit and one shot, a mode started on Berry target left x3 and scored on the
#: other three, and the written card's mode scored on Left outlane and Left return lane.
#: pokemon_le-0.87/spike3: PAD-1504 (slot 150) its switch lines came out as 0.82's; POKE TEST started on the third Berry
#: target left hit and scored 6 shots (Left orbit, Rear ramp made, Captive ball-target) through score_add.
#: pokemon_pro-0.87/spike3: PAD-1506 (slot 170) the census (s3census.sh) measured 38 of its 43 switch lines reaching the
#: modes, each on its device-table rank (the slingshots, pop bumpers and Right eject send none); POKE TEST started on the
#: third Berry target left hit and scored 6 shots (Left orbit, Rear ramp made, Captive ball-target) through score_add.
#: pokemon_le-0.88/spike3, pokemon_pro-0.88/spike3: PAD-2016 (2026-12-09) the switch lines are 0.87's, each build's own;
#: POKE TEST started on the third Berry target left hit and scored 6 shots through score_add on both.
#: PAD-1290 (2026-11-15, Spike 3 rig slot 190, hidden, muted): Star Wars 2025 LE 0.96's - proofs/s3census.sh pressed
#: each of its 32 drafted switches in a game, 27 reached the modes on ids of their own (the port's lines are those ids:
#: the table's ranks were wrong from its RIGHT TARGET on), and a mode file started on Right target x3 and scored on Left
#: orbit, At-at target and Right orbit.
#: star_wars_2025_pro-0.84/spike3: PAD-1291 2026-11-15 (Spike 3 rig slot 240, hidden, muted): a mode file with all
#: 27 of its port's switch lines as shots (proofs/modes/allshots.cfg) took 54 shots for 54 presses (each switch twice)
#: and ended on its clock; its ids are the ones the game sent in a census (proofs/titles/star_wars_2025_pro-0.84.switch_ids).
#: transformers_mtmte_le-0.96/spike3: PAD-1293 2026-11-16 (Spike 3 rig slot 160, hidden, muted): the census pressed all
#: 37 of its switch lines in a game and every one reached the modes from the switch drain's edges, each id 3 below its
#: device-table rank (proofs/titles/transformers_mtmte_le-0.96.switch_ids); a mode file started on Megatron target left
#: x3 and scored 6 shots on Right orbit, Center loop and Left orbit.
#: transformers_mtmte_le-1.00/spike3: PAD-2204 2026-12-18 (slot 6): the census gave 0.96's ids for all 37 lines; CLOCK TEST
#: (slot 7) started on Megatron target left x3 and scored 6 shots (+21,000,000) before its 25 s ran out.
#: star_wars_2025_le-0.98/spike3: PAD-2204 2026-12-19 (slot 6): the census gave 0.96's ids for all 27 lines; CLOCK TEST
#: started on Right spinner opto x3 and scored 6 shots (+21,000,000) on Left orbit, At-at target and Right orbit.
#: star_wars_2025_pro-0.98/spike3: PAD-2204 2026-12-19: the census gave 0.84's ids for all 27 lines; CLOCK TEST
#: scored 6 shots (+21,000,000) before its clock ran out.
SWITCH_SHOTS_PROVEN = frozenset({"beatles-1.29", "star_wars_elg-1.10/spike3", "walking_dead_remastered_le-0.92/spike3",
                                 "ac_dc_remastered-0.87/spike3",   # PAD-2378: started on the Detonator target, scored on the orbits
                                 "walking_dead_remastered_le-0.95/spike3",
                                 "pokemon_le-0.82/spike3", "pokemon_le-0.87/spike3", "pokemon_pro-0.87/spike3",
                                 "pokemon_le-0.88/spike3", "pokemon_pro-0.88/spike3",
                                 "star_wars_2025_le-0.96/spike3",
                                 "star_wars_2025_le-0.98/spike3",
                                 "star_wars_2025_pro-0.84/spike3", "star_wars_2025_pro-0.98/spike3",
                                 "transformers_mtmte_le-0.96/spike3",
                                 "transformers_mtmte_le-1.00/spike3"})
#: Builds whose shots from the framework's switch drain (site switch_edge, `switch` lines) were seen
#: reaching a mode in the emulator, each switch once, as ``<game>-<version>`` (2026-09-23: The Beatles
#: 1.29 and Star Wars ELG 1.10 of generation B, Batman 66 1.13 and Rush LE 1.18 of generation A).
#: PAD-228 (2026-09-27, rig 2): the Godzilla builds' cabinet buttons - Action 34, left flipper 60, right
#: flipper 59 - one hit per press on the press edge (the game's mode mask is 0 in play), a mode scored the
#: flipper buttons +1M and +2M and served its multiball on the Action button, and the shim's LED view had
#: the Action button solid red for the whole run of the mode (the game's own animation before it).
#: PAD-306 (2026-10-01, rig 3): Metallica Remastered 1.04, the stock card, the Modes tab's Check this game
#: (modes/gamecheck.sh play) and the switches it leaves out pressed after it: 37 of its 40 switch lines gave exactly
#: one shot per press, in play, each on its own bit (the outlanes 59 and 62 too); Coffin lock 1-3 (89-91) gave none,
#: even held 2.5 s - their descriptor flags are 0x0020 (the playfield's 0x0003), which the drain does not pass in
#: play, the same switch table as 1.03's.
#: PAD-1322 (2026-11-15, Spike 3 rig slots 91 / 92, PROOF=edge): the two Spike 3 ports that carry the 64-bit switch_edge
#: source - Star Wars ELG 1.10 (Top lane center x3 started EDGE TEST, Center / Hidden target and Left Luke orbit scored
#: one hit per press, the slingshots and Right pop bumper too) and Walking Dead Remastered LE 0.92 (Tower target x3
#: started it, Left loop / Right loop / Right spinner scored six shots); keyed here by PAD-1289, whose merge found the
#: "not seen reaching a mode" banner back on both once their shots came from the edges.
#: PAD-1293 (2026-11-16, Spike 3 rig slots 160-163): Transformers LE 0.96's shots come from the same edges ("the switch
#: drain's edges (switch_edge ... the record in x19, the game's mode mask applied)"): the census above and four modes
#: started on Megatron target left x3 and scored on Right orbit, Center loop and Left orbit.
#: PAD-1555 (2026-11-24, newbuild/checkjob.sh + edgecheck.py, stock cards, hidden, muted): Metallica 1.05 - each of the
#: 49 playfield switches gamecheck presses (twice), 35 gave one shot a press on a bit of its own and the same 14 none
#: (the Coffin locks 88-93 and the like), exactly as the 1.04 control in the same run.
#: PAD-2185 (2026-12-16, newbuild/checkjob.sh + edgecheck.py, the stock 1.17 cards, hidden, muted): Godzilla 1.17
#: Premium/LE gave 3 of 36 switches one shot a press and Pro 2 of 30, as the 1.16 controls; a toy mode started on the
#: Right scoop (53) and scored it three times on each (the 1.17 ports had taken shots from switch_hit sites until then).
SWITCH_EDGE_PROVEN = frozenset({"beatles-1.29", "star_wars_elg-1.10", "batman-1.13", "rush_le-1.18",
                                "godzilla_pro-1.15", "godzilla_pro-1.16", "godzilla_le-1.16",
                                "godzilla_le-1.17", "godzilla_pro-1.17",
                                "metallica_spike-1.04", "metallica_spike-1.05",
                                "star_wars_elg-1.10/spike3", "walking_dead_remastered_le-0.92/spike3",
                                "walking_dead_remastered_le-0.95/spike3",   # PAD-2204: the slingshots and pops (0x2400) came as edges
                                "transformers_mtmte_le-0.96/spike3",
                                "ac_dc_remastered-0.87/spike3",   # PAD-2378 2026-12-24: one hit a press, slingshots and pops too
                                "transformers_mtmte_le-1.00/spike3"})   # PAD-2204: the census, all 37 switch lines as edges

#: PAD-1403: builds whose cabinet button shots (cabinet_buttons.py: presses, releases, holds, combos, from buttons.cfg)
#: were seen reaching a mode in the emulator, as ``<game>-<version>``. 2026-11-18 (C:/tmp/PAD-1403: mkset.py built each
#: card through engine.write_overrides with a blocks mode logging every button shot and starting on Left flipper +
#: Action; job.sh at speed 1 pressed, held and combined the buttons; verify_all.py re-read every log): every newest
#: library build, 53 of 53, gave each button shot its card carries exactly as often as pressed, in the runtime's log
#: and the mode's, none in attract, and Left flipper + Action started the mode on every title with an Action button.
BUTTON_SHOTS_PROVEN = frozenset({
    "aerosmith-1.16", "aerosmith_le-1.16", "avengers_infinity_le-1.10", "avengers_infinity_pro-1.10", "batman-1.14",
    "beatles-1.29", "deadpool_le-1.16", "deadpool_pro-1.16", "dungeons_and_dragons_le-1.10",
    "dungeons_and_dragons_pro-1.10", "elvira3-1.13", "foo_fighters_le-1.04", "foo_fighters_pro-1.04",
    "godzilla_le-1.16", "godzilla_pro-1.16", "guardians-1.15", "guardians_le-1.15", "iron_maiden_le-1.18",
    "godzilla_le-1.17", "godzilla_pro-1.17",   # PAD-2185 2026-12-16 rigbatch, the stock 1.17 card, hidden, muted, newbuild/btnjob.sh with each card's Try it buttons.cfg: none in attract; 15 of 15 button shots once each at their own action
    "iron_maiden_pro-1.18", "james_bond_60th_le-1.11", "james_bond_le-1.06", "james_bond_pro-1.06", "jaws_le-1.02",
    "jaws_pro-1.02", "john_wick_le-1.02", "john_wick_pro-1.02", "jurassic_park_le-1.16", "jurassic_park_pro-1.16",
    "jurassic_park_the_pin-1.05", "king_kong_le-0.97", "king_kong_pro-0.97", "led_zeppelin_le-1.22",
    "led_zeppelin_pro-1.22", "mando_le-1.45", "mando_pro-1.45", "metallica_spike-1.04", "munsters_le-1.28",
    "munsters_pro-1.28", "rush_le-1.19", "rush_pro-1.19", "star_wars_elg-1.10", "star_wars_le-1.31",
    "star_wars_pro-1.31", "stranger_things-1.13", "stranger_things_le-1.13", "sword_of_rage_le-1.19",
    "sword_of_rage_pro-1.19", "turtles_le-1.59", "turtles_pro-1.59", "uncanny_xmen_le-0.98", "uncanny_xmen_pro-0.98",
    # PAD-1555 2026-11-24 newbuild/btnjob.sh (rigbatch --speed 1, stock cards, hidden, muted; each card's own buttons.cfg
    # as Write puts it, an idle mode): none in attract; in a game every line's shot exactly once at its own action
    # (a press / release, a hold its ms, a combo) - 9 of 9 on King Kong, 18 of 18 on the rest
    "king_kong_le-1.00", "king_kong_le-1.01", "king_kong_pro-1.01", "avengers_infinity_le-1.12",
    "avengers_infinity_pro-1.12", "foo_fighters_le-1.05", "foo_fighters_pro-1.05", "metallica_spike-1.05",
    "dungeons_and_dragons_le-1.11", "dungeons_and_dragons_pro-1.11",
    "venom_le-1.07", "venom_pro-1.07",
    # PAD-2074 2026-12-12 s3proof.sh PROOF=coil (rig, hidden, muted, the card's buttons.cfg): Spike 3's edge point feeds
    # the buttons as Spike 2's does - each Action press one shot, its release one, none in attract; LE and Pro 0.88
    "pokemon_le-0.88/spike3", "pokemon_pro-0.88/spike3"})


def button_shots_proven(tkey):
    """PAD-1403: True when build *tkey*'s button shots are proven: it, or another build of its title (the same game
    folder: an older build the sweeps never boot runs the same drain on the same buttons, its ids read off its own
    program), is in :data:`BUTTON_SHOTS_PROVEN`."""
    if tkey in BUTTON_SHOTS_PROVEN:
        return True
    game = tkey.rsplit("-", 1)[0]
    return "/" not in tkey and any(k.rsplit("-", 1)[0] == game for k in BUTTON_SHOTS_PROVEN)


def _core_names(port):
    """The core sites and data one port uses, as pad_mode_runtime.c's core_of_port picks them."""
    sites, values = port["site"], port["value"]
    s32 = RUNTIME_CORE_32[0] in sites
    shots = ("switch_edge" if "shot_dispatch" not in sites and "switch_edge" in sites and port.get("switch")
             else "switch_hit" if "shot_dispatch" not in sites and "switch_hit" in sites and port.get("switch")
             else "shot_dispatch")
    event = values.get("ball_end_event", -1)
    ball_end = "hook_dispatch" if "ball_end" not in sites and 0 <= event < BUS_IDS else "ball_end"
    return (("tick", shots, ball_end, RUNTIME_CORE_32[0] if s32 else "score_add"),
            ("cur_player", RUNTIME_CORE_32[1] if s32 else "scores"))


def core_missing(port):
    """What a port (:func:`read_port`'s dict) lacks of the runtime's core, as a list of entry
    names; [] when the runtime would hook it. The runtime's rule, pad_mode_runtime.c
    core_of_port."""
    sites, data = _core_names(port)
    return [n for n in sites if n not in port["site"]] + [n for n in data if not port["data"].get(n)]

#: The stock scene files behind each port's ``scene hud`` / ``scene video_bank``, measured
#: READ-ONLY off the card images (item 148, 2026-09-16): each file's md5, then
#: ``scene_write.profile_for`` on the HUD and a ``video_bank.parse`` + ``add_clip`` round
#: trip on the bank. A screen needs its HUD file to have a measured scene_write profile;
#: a clip needs its bank to walk AND an added clip to have been seen on the glass.
#:
#: - Godzilla Pro 1.15 and Premium/LE 1.16 carry the SAME two files: HUD f9daed5a
#:   (profiled), bank fe35b5b8 (598 clips; the added clip played, items 132 and 127).
#: - Jaws LE 1.02: its score panel 9d578751 is 11,987,106 B, md5 27142809, and has no
#:   profile; its bank walks (635 clips, add_clip round trips), and an added clip PLAYED
#:   (item 148 run2, 2026-09-17: a 6 s title card built with render_title_clip + add_clip,
#:   put on a card copy with ext4_grow's debugfs path, was on the glass at 1, 2 and 4 s
#:   and the game's own screen was back at 10 s).
#: - TMNT Pro 1.58 and 1.59 share bank cf92bc5a (344 clips), Deadpool Pro 1.16 and LE 1.14
#:   bank e0e29301 (84 clips); both walk, and neither port has clip functions.
#: item 164: titles whose voice never says a lone number - every callout on the card transcribed
#: (t2/numscan.py, 2026-09-26) - so no countdown can be made of the game's own voice
#: PAD-420: Aerosmith Pro and LE 1.16 and John Wick Pro and LE 1.02 - every short mono clip their requests name
#: (<= 1.3 s, the ones numscan.py transcribed) is one of 1.15's / 1.01's, length for length (174 and 131 of them,
#: none new), so their voices say no lone number either
COUNTDOWN_NO_NUMBERS = frozenset({"aerosmith_le-1.15", "john_wick_le-1.01", "elvira3-1.13",
                                  "aerosmith-1.16", "aerosmith_le-1.16", "john_wick_le-1.02", "john_wick_pro-1.02"})

TITLE_SCENES = {
    # PAD-1555: Stern's November 2026 builds - each scene.radium's md5 read off the card (read-only); proven once our
    # screen and clip are seen on the glass (newbuild/mediajob.sh)
    # PAD-2378 2026-12-24 (Spike 3 rig, hidden, muted, clipproof.sh): a clip over the concert film, which came back after
    "ac_dc_remastered-0.87/spike3": dict(bank="19cdebd90a3fc254f51ac65038fbae2b", clip_proven=True),
    "king_kong_le-1.00": dict(screen_proven=True, hud="4f934c4419b2e9a771b0deb8ffd11bc7", bank="87f625eac25ca72dc73696167bcbc01b", clip_proven=True),   # PAD-1555 2026-11-24 newbuild/mediajob.sh + mediacheck.py (stock card + its Try it set, hidden, muted): clip "played", own screen "found"; magenta 61.9% clip, 8.9% screen, 0.0% before and after
    "king_kong_le-1.01": dict(screen_proven=True, hud="6552d9a4d023ccc7b23225c5dc8504ac", bank="87f625eac25ca72dc73696167bcbc01b", clip_proven=True),   # PAD-1555 2026-11-24 newbuild/mediajob.sh + mediacheck.py (stock card + its Try it set, hidden, muted): clip "played", own screen "found"; magenta 61.7% clip, 8.9% screen, 0.0% before and after
    "king_kong_pro-1.01": dict(screen_proven=True, hud="80f43b73ad1de7f7aca4988c03f61a01", bank="87f625eac25ca72dc73696167bcbc01b", clip_proven=True),   # PAD-1555 2026-11-24 newbuild/mediajob.sh + mediacheck.py (stock card + its Try it set, hidden, muted): clip "played", own screen "found"; magenta 61.9% clip, 8.9% screen, 0.0% before and after
    "avengers_infinity_le-1.12": dict(screen_proven=True, hud="72bb8788254c99a686700ace0c6e2084", bank="0a433b8e07933efcc8704ca469036c97", bank_tree="demand_loaded", clip_proven=True),   # PAD-1555 2026-11-24 newbuild/mediajob.sh + mediacheck.py (stock card + its Try it set, hidden, muted): clip "played", own screen "found"; magenta 55.5% clip, 8.9% screen, 0.0% before and after
    "avengers_infinity_pro-1.12": dict(screen_proven=True, hud="72bb8788254c99a686700ace0c6e2084", bank="0a433b8e07933efcc8704ca469036c97", bank_tree="demand_loaded", clip_proven=True),   # PAD-1555 2026-11-24 newbuild/mediajob.sh + mediacheck.py (stock card + its Try it set, hidden, muted): clip "played", own screen "found"; magenta 55.5% clip, 8.9% screen, 0.0% before and after
    "foo_fighters_le-1.05": dict(screen_proven=True, hud="3f34991c6809a039dd47b2086a12937a", bank="92f0b52f8ec5d17924a75ad81c222b9b", clip_proven=True),   # PAD-1555 2026-11-24 newbuild/mediajob.sh + mediacheck.py (stock card + its Try it set, hidden, muted): clip "played", own screen "found"; magenta 59.5% clip, 8.9% screen, 0.0% before and after
    "foo_fighters_pro-1.05": dict(screen_proven=True, hud="3f34991c6809a039dd47b2086a12937a", bank="92f0b52f8ec5d17924a75ad81c222b9b", clip_proven=True),   # PAD-1555 2026-11-24 newbuild/mediajob.sh + mediacheck.py (stock card + its Try it set, hidden, muted): clip "played", own screen "found"; magenta 59.6% clip, 8.9% screen, 0.0% before and after
    "metallica_spike-1.05": dict(screen_proven=True, hud="1499e2bbf970aac375c9f73faefb1c92", bank="1499e2bbf970aac375c9f73faefb1c92", clip_proven=True),   # PAD-1555 2026-11-24 newbuild/mediajob.sh + mediacheck.py (stock card + its Try it set, hidden, muted): clip "played", own screen "found"; magenta 95.1% clip, 8.9% screen, 0.0% before and after
    "dungeons_and_dragons_le-1.11": dict(screen_proven=True, hud="e8bbe9670a9a212f18408a602d7b187b", bank="046915f6ff0a53b5608c8e7c4c2a976f", clip_proven=True),   # PAD-1555 2026-11-24 newbuild/mediajob.sh PICK=1 + mediacheck.py (stock card + its Try it set, hidden, muted; the PLAYER 1 SELECT A CHARACTER screen stays until the ball makes a switch): clip "played", own screen "found"; magenta 62.5% clip, 8.9% screen, 0.0% before and after
    "dungeons_and_dragons_pro-1.11": dict(screen_proven=True, hud="76ac5e79ac7d5f8f3b916d925041f266", bank="046915f6ff0a53b5608c8e7c4c2a976f", clip_proven=True),   # PAD-1555 2026-11-24 newbuild/mediajob.sh PICK=1 + mediacheck.py (stock card + its Try it set, hidden, muted; the PLAYER 1 SELECT A CHARACTER screen stays until the ball makes a switch): clip "played", own screen "found"; magenta 63.4% clip, 8.9% screen, 0.0% before and after
    "godzilla_pro-1.15": dict(hud="f9daed5a19aafc807bf9eb3c2def6c27", screen_proven=True,
                              bank="fe35b5b897c2b0df6fe583b0168a6cda", clip_proven=True),
    "godzilla_le-1.16": dict(hud="f9daed5a19aafc807bf9eb3c2def6c27", screen_proven=True,
                             bank="fe35b5b897c2b0df6fe583b0168a6cda", clip_proven=True),
    "godzilla_le-1.17": dict(screen_proven=True, hud="f9daed5a19aafc807bf9eb3c2def6c27", bank="fe35b5b897c2b0df6fe583b0168a6cda", clip_proven=True),   # PAD-2185 2026-12-16 rigbatch, the stock 1.17 card, hidden, muted, newbuild/mediajob.sh + mediacheck.py (the card + its Try it set): our clip PadMode_media_test_Clip played at the mode's start and our screen PadMode_media_test_Screen was found on the glass
    "godzilla_pro-1.17": dict(screen_proven=True, hud="f9daed5a19aafc807bf9eb3c2def6c27", bank="fe35b5b897c2b0df6fe583b0168a6cda", clip_proven=True),   # PAD-2185 2026-12-16 rigbatch, the stock 1.17 card, hidden, muted, newbuild/mediajob.sh + mediacheck.py (the card + its Try it set): our clip PadMode_media_test_Clip played at the mode's start and our screen PadMode_media_test_Screen was found on the glass
    "jaws_le-1.02": dict(screen_proven=True, hud="2714280910e8768b6a17dba50fb150f7", 
                         bank="908389471bb1044c57d8ad25b0471ca8", clip_proven=True),
    "turtles_pro-1.58": dict(bank="cf92bc5a7a4bb06fcd90a3bb90d55baa", clip_proven=False),
    "turtles_pro-1.59": dict(screen_proven=True, hud="e9a5916df0d6c41510453c83e1dd6fb8", bank="cf92bc5a7a4bb06fcd90a3bb90d55baa", clip_proven=True),   # item 164: our clip seen on the glass
    "deadpool_pro-1.16": dict(screen_proven=True, hud="2039fc21e598c672fa4d45df2283178b", bank="e0e293019ac1e6977049c83dc8485496", clip_proven=True),   # item 164: our clip seen on the glass
    "deadpool_le-1.14": dict(screen_proven=True, hud="2ce488d819e6f9d8b02e2e28ebc284e0", bank="e0e293019ac1e6977049c83dc8485496", clip_proven=True),   # item 164: our clip seen on the glass
    "venom_le-1.07": dict(screen_proven=True, hud="2a91907fb78f42cb8eb224ba4322548d", bank="6a9b1862ee06252a137dacc7bb099d78", clip_proven=True),   # item 164: our clip seen on the glass
    "led_zeppelin_le-1.22": dict(screen_proven=True, hud="52c8fb8417a3ee2442bc31e12563b6fa", bank="549616e1c38dbf636eae575c75f376ff", clip_proven=True),   # item 164: our clip seen on the glass, on the background bank 914f6bd9
    "beatles-1.29": dict(screen_proven=True, hud="fe7ab9c3143f1db4ebf9c917df8b47fe", bank="e9101ee9059414046aec49f7ccb4613c", clip_proven=True),   # item 164: our clip seen on the glass
    "dungeons_and_dragons_le-1.00": dict(screen_proven=True, hud="e8bbe9670a9a212f18408a602d7b187b", bank="62d7aa522a27805655b6819750a0df75", clip_proven=True),   # item 164: our clip seen on the glass
    "foo_fighters_le-1.04": dict(screen_proven=True, hud="3f34991c6809a039dd47b2086a12937a", bank="469deda43d1ebfe2c5d371d5a800d0a9", clip_proven=True),   # item 164: our clip seen on the glass
    "godzilla_pro-1.16": dict(screen_proven=True, hud="f9daed5a19aafc807bf9eb3c2def6c27", bank="fe35b5b897c2b0df6fe583b0168a6cda", clip_proven=True),   # item 164: our clip seen on the glass
    "james_bond_60th_le-1.11": dict(screen_proven=True, hud="37d90179d849daf5afcbe4db0cf1cf1d", bank="37d90179d849daf5afcbe4db0cf1cf1d", clip_proven=True),   # item 164: our clip seen on the glass, in a Video grafted into the HUD
    "james_bond_le-1.06": dict(screen_proven=True, hud="832c77c669803d557c730a3be09fb9e5", bank="63f6bc13a70ee6f16f24fa6ab6e908fa", clip_proven=True),   # item 164: our clip seen on the glass, on the nested bank 6fb39344/60ed7e50
    "avengers_infinity_le-1.09": dict(screen_proven=True, hud="62614053077f96e15d4d3d89a88d8a20", bank="0a433b8e07933efcc8704ca469036c97", bank_tree="demand_loaded", clip_proven=True),   # item 164: our clip seen on the glass
    "jurassic_park_le-1.16": dict(screen_proven=True, hud="5a57df0fc5f2f441faf8f5a6b012c277", bank="3e222871d6c38b6b493fdfe59f788133", bank_tree="demand_loaded", clip_proven=True),   # item 164: our clip seen on the glass
    "king_kong_le-0.97": dict(screen_proven=True, hud="cf8da03fa56cd71e414702db70b6aa3d", bank="ed379c6514e73bead614fee25e93d862", clip_proven=True),   # item 164: our clip seen on the glass
    "led_zeppelin_pro-1.22": dict(screen_proven=True, hud="b8745c86480a44976d95068a7dc773f2", bank="549616e1c38dbf636eae575c75f376ff", clip_proven=True),   # item 164: our clip seen on the glass, on the background bank 914f6bd9
    "metallica_spike-1.03": dict(screen_proven=True, hud="809cbf843c36555ddbda41c3b4909543", bank="809cbf843c36555ddbda41c3b4909543", clip_proven=True),   # item 164: our clip seen on the glass, in a Video grafted into the HUD
    "metallica_spike-1.04": dict(screen_proven=True, hud="5fa968f413d7e188cac4045da9e76781", bank="5fa968f413d7e188cac4045da9e76781", clip_proven=True),   # PAD-306: screen and clip seen on the glass, in a Video grafted into the HUD
    "turtles_le-1.59": dict(screen_proven=True, hud="a337459aee72b3ec5dc9b0a50981e16d", bank="cf92bc5a7a4bb06fcd90a3bb90d55baa", clip_proven=True),   # item 164: our clip seen on the glass
    "uncanny_xmen_le-0.98": dict(screen_proven=True, hud="0d31df0d25052d0ec251c18d5b8b33a1", bank="4c5e3bd248dc09f1373c91111543f92e", clip_proven=True),   # item 164: our clip seen on the glass
    "aerosmith_le-1.15": dict(screen_proven=True, hud="53c9a69e39abf2dbb54fd134afe68b01", bank="dab80a17b8977c603e9094be6f072a58", clip_proven=True),   # item 164: our clip seen on the glass
    "guardians_le-1.14": dict(screen_proven=True, hud="f1b87fa9a6f94cddc4aca6268dcd96ea", bank="a0683942e100705db906181685dd842e", clip_proven=True),   # item 164: our clip seen on the glass
    "mando_le-1.44": dict(screen_proven=True, hud="7b8d6f595c97a76e16bf54bee5d10007", bank="390b28f5b7ef5b5e3f49edcee3088a29", clip_proven=True),   # item 164: our clip seen on the glass
    "rush_le-1.18": dict(screen_proven=True, hud="a516ede995deda83619a4d57469a8760", bank="99a73567ccfa371c44c861579d8362d4", clip_proven=True),   # item 164: our clip seen on the glass, on the background bank 914f6bd9
    "stranger_things_le-1.12": dict(screen_proven=True, hud="315de4afdec66df3ea56cc64b5673a95", bank="a6c50224ebf14f37444b84bb632c1b68", clip_proven=True),   # item 164: our clip seen on the glass
    "sword_of_rage_le-1.18": dict(screen_proven=True, hud="ff7ed4a354fd8f5565250ea1411ef2ed", bank="ca3bab9c0f7e7f02272fddb8ac269dfb", clip_proven=True),   # item 164: our clip seen on the glass
    "iron_maiden_le-1.16": dict(screen_proven=True, hud="9b6a1b230e2dcfe050606a7d7bb4c283", bank="9b6a1b230e2dcfe050606a7d7bb4c283", clip_proven=True),   # item 164: our clip seen on the glass, in a Video grafted into the HUD
    "john_wick_le-1.01": dict(screen_proven=True, hud="aa4caf7b0c0a142f39d8c62388601dd1", bank="e9fee788468383dacf1ad315b89bfdb8", clip_proven=True),   # item 164: our clip seen on the glass, on the bank it draws in play (08a4e1ca)
    "munsters_le-1.28": dict(screen_proven=True, hud="9869621883a18ce97bd3446d67dfbbff", bank="9869621883a18ce97bd3446d67dfbbff", clip_proven=True),   # item 164: our clip seen on the glass, in a Video grafted into the HUD
    "star_wars_le-1.30": dict(screen_proven=True, hud="6ad2d6fb45a03892f43675a9faf8d1ac", bank="8d984a6a6e50a1d50241c80c0edab0b5", clip_proven=True),   # item 164: our clip seen on the glass (its bank read with the marked-clips list)
    "elvira3-1.13": dict(screen_proven=True, hud="fda0fad4bd0931e1412872f85a232834", bank="fda0fad4bd0931e1412872f85a232834", clip_proven=True),   # item 164: our clip seen on the glass, in a Video grafted into the HUD
    "star_wars_elg-1.10": dict(hud="354935f6d901c89105d1a97edd4a559e", screen_proven=True, bank="895f74e53622cf5acfa55a1df89a8fc8", clip_proven=True),   # item 164: our clip seen on the glass (its bank read with the marked-clips list)
    "batman-1.13": dict(screen_proven=True, hud="322b14238d0351d6e6ddeb6333e07c8a", bank="322b14238d0351d6e6ddeb6333e07c8a", clip_proven=True),   # item 164: our clip seen on the glass, in a Video grafted into the HUD
    "jurassic_park_the_pin-1.05": dict(screen_proven=True, hud="6f3c2dbd6a176794ca54794f41f699fd", bank="6f3c2dbd6a176794ca54794f41f699fd", clip_proven=True),   # item 164: our clip and screen seen on the glass, one scene is both its HUD and its video bank
    "aerosmith-1.16": dict(screen_proven=True, hud="025316286cba4a960ef130421f7dacdd", bank="dab80a17b8977c603e9094be6f072a58", clip_proven=True),   # PAD-420 2026-10-07 media proof (stock card, hidden, muted): our screen and clip seen on the glass (magenta 48% clip, 47.7% screen, 0.0% before)
    "aerosmith_le-1.16": dict(screen_proven=True, hud="19d3c55effef1206080481e7e7faa16c", bank="dab80a17b8977c603e9094be6f072a58", clip_proven=True),   # PAD-420 2026-10-08 media proof (round 3) (stock card, hidden, muted): our screen and clip seen on the glass (magenta 48% clip, 47.4% screen, 0.0% before)
    "avengers_infinity_le-1.10": dict(screen_proven=True, hud="72bb8788254c99a686700ace0c6e2084", bank="0a433b8e07933efcc8704ca469036c97", bank_tree="demand_loaded", clip_proven=True),   # PAD-420 2026-10-07 media proof (stock card, hidden, muted): our screen and clip seen on the glass (magenta 55% clip, 6.5% screen, 0.0% before)
    "avengers_infinity_pro-1.10": dict(screen_proven=True, hud="72bb8788254c99a686700ace0c6e2084", bank="0a433b8e07933efcc8704ca469036c97", bank_tree="demand_loaded", clip_proven=True),   # PAD-420 2026-10-07 media proof (stock card, hidden, muted): our screen and clip seen on the glass (magenta 50% clip, 6.5% screen, 0.0% before)
    "batman-1.14": dict(screen_proven=True, hud="e16ea0837bc81a0381884c70d0c29d2e", bank="e16ea0837bc81a0381884c70d0c29d2e", clip_proven=True),   # PAD-420 2026-10-08 media proof (round 6: straight to the mode game - its census game ended at the first drain and no second game started) (stock card, hidden, muted): our screen and clip seen on the glass (magenta 70% clip, 6.5% screen, 0.0% before), the clip in a Video grafted into the HUD
    "deadpool_le-1.16": dict(screen_proven=True, hud="93e0751c2a35c8c46fc31dba43ed5eae", bank="e0e293019ac1e6977049c83dc8485496", clip_proven=True),   # PAD-420 2026-10-07 media proof (stock card, hidden, muted): our screen and clip seen on the glass (magenta 65% clip, 6.5% screen, 0.0% before)
    "dungeons_and_dragons_le-1.10": dict(screen_proven=True, hud="e8bbe9670a9a212f18408a602d7b187b", bank="046915f6ff0a53b5608c8e7c4c2a976f", clip_proven=True),   # PAD-420 2026-10-08 media proof (round 3) (stock card, hidden, muted): our screen and clip seen on the glass (magenta 41% clip, 41.7% screen, 0.0% before)
    "dungeons_and_dragons_pro-1.10": dict(screen_proven=True, hud="76ac5e79ac7d5f8f3b916d925041f266", bank="046915f6ff0a53b5608c8e7c4c2a976f", clip_proven=True),   # PAD-420 2026-10-08 media proof (round 3) (stock card, hidden, muted): our screen and clip seen on the glass (magenta 43% clip, 42.7% screen, 0.0% before)
    "foo_fighters_pro-1.04": dict(screen_proven=True, hud="3f34991c6809a039dd47b2086a12937a", bank="469deda43d1ebfe2c5d371d5a800d0a9", clip_proven=True),   # PAD-420 2026-10-08 media proof (round 3) (stock card, hidden, muted): our screen and clip seen on the glass (magenta 52% clip, 54.2% screen, 0.0% before)
    "guardians-1.15": dict(screen_proven=True, hud="987ea6e129780ab93e8c704ac7ac3d1b", bank="a0683942e100705db906181685dd842e", clip_proven=True),   # PAD-420 2026-10-07 media proof (stock card, hidden, muted): our screen and clip seen on the glass (magenta 47% clip, 47.0% screen, 0.0% before)
    "guardians_le-1.15": dict(screen_proven=True, hud="a252085d6b75ad25f754abda30430f6d", bank="a0683942e100705db906181685dd842e", clip_proven=True),   # PAD-420 2026-10-07 media proof (stock card, hidden, muted): our screen and clip seen on the glass (magenta 47% clip, 47.3% screen, 0.0% before)
    "iron_maiden_le-1.18": dict(screen_proven=True, hud="efbfca7eef8fac5676abf224aa407d30", bank="efbfca7eef8fac5676abf224aa407d30", clip_proven=True),   # PAD-420 2026-10-07 media proof (stock card, hidden, muted): our screen and clip seen on the glass (magenta 88% clip, 6.5% screen, 0.0% before)
    "iron_maiden_pro-1.18": dict(screen_proven=True, hud="dd66e6b1892401e2f70c79cfd3372965", bank="dd66e6b1892401e2f70c79cfd3372965", clip_proven=True),   # PAD-420 2026-10-07 media proof (stock card, hidden, muted): our screen and clip seen on the glass (magenta 85% clip, 6.5% screen, 0.0% before)
    "james_bond_pro-1.06": dict(screen_proven=True, hud="832c77c669803d557c730a3be09fb9e5", bank="63f6bc13a70ee6f16f24fa6ab6e908fa", clip_proven=True),   # PAD-420 2026-10-07 media proof (stock card, hidden, muted): our screen and clip seen on the glass (magenta 32% clip, 31.8% screen, 0.0% before)
    "jaws_pro-1.02": dict(screen_proven=True, hud="ca1567f39874d2cc3496216d132a4645", bank="908389471bb1044c57d8ad25b0471ca8", clip_proven=True),   # PAD-420 2026-10-08 media proof (stock card, hidden, muted, past Guided Setup): our screen and clip seen on the glass (magenta 62% clip, 6.5% screen, 0.0% before)
    "john_wick_le-1.02": dict(screen_proven=True, hud="3987a174e6faee23ca3cc20f1be66a70", bank="89fb64f9687944a2fd1eaeea22acfe01", clip_proven=True),   # PAD-420 2026-10-08 media proof (round 3) (stock card, hidden, muted): our screen and clip seen on the glass (magenta 74% clip, 73.9% screen, 0.0% before)
    "john_wick_pro-1.02": dict(screen_proven=True, hud="b61de78dc2e3379ec56f4922d55b1fc6", bank="89fb64f9687944a2fd1eaeea22acfe01", clip_proven=True),   # PAD-420 2026-10-08 media proof (round 3) (stock card, hidden, muted): our screen and clip seen on the glass (magenta 74% clip, 73.9% screen, 0.0% before)
    "jurassic_park_pro-1.16": dict(screen_proven=True, hud="40102c9e31901712d3534f1389c7666e", bank="3e222871d6c38b6b493fdfe59f788133", bank_tree="demand_loaded", clip_proven=True),   # PAD-420 2026-10-07 media proof (stock card, hidden, muted): our screen and clip seen on the glass (magenta 53% clip, 53.2% screen, 0.0% before)
    "king_kong_pro-0.97": dict(screen_proven=True, hud="729b8fa01c630d32c25eecb7d9cf074a", bank="ed379c6514e73bead614fee25e93d862", clip_proven=True),   # PAD-420 2026-10-08 media proof (round 3) (stock card, hidden, muted): our screen and clip seen on the glass (magenta 56% clip, 74.9% screen, 0.0% before)
    "mando_le-1.45": dict(screen_proven=True, hud="35ae0bc3d1a5b4decda4c3717a7c0774", bank="390b28f5b7ef5b5e3f49edcee3088a29", clip_proven=True),   # PAD-420 2026-10-07 media proof (stock card, hidden, muted): our screen and clip seen on the glass (magenta 40% clip, 39.5% screen, 0.0% before)
    "mando_pro-1.45": dict(screen_proven=True, hud="987328afe511ff4e5c7030d194ddc806", bank="390b28f5b7ef5b5e3f49edcee3088a29", clip_proven=True),   # PAD-420 2026-10-07 media proof (stock card, hidden, muted): our screen and clip seen on the glass (magenta 40% clip, 39.5% screen, 0.0% before)
    "munsters_pro-1.28": dict(screen_proven=True, hud="056ab46ff95f247af8217f23eae382df", bank="056ab46ff95f247af8217f23eae382df", clip_proven=True),   # PAD-420 2026-10-07 media proof (stock card, hidden, muted): our screen and clip seen on the glass (magenta 87% clip, 6.5% screen, 0.0% before)
    "rush_le-1.19": dict(screen_proven=True, hud="85f8f187e7bffe0d434076d406d7366c", bank="85f8f187e7bffe0d434076d406d7366c", clip_proven=True),   # PAD-420 2026-10-07 media proof (stock card, hidden, muted): our screen seen on the glass (magenta 6.5% screen, 0.0% before); the clip not yet; PAD-420 2026-10-08 media proof (round 7, no census): the clip seen on the glass over the song video (magenta 73%) in a Video grafted into the HUD
    "rush_pro-1.19": dict(screen_proven=True, hud="4509258cd7d67da57a14d337ae421721", bank="4509258cd7d67da57a14d337ae421721", clip_proven=True),   # PAD-420 2026-10-08 media proof (round 3) (stock card, hidden, muted): our screen seen on the glass (magenta 6.5% screen, 0.0% before); the clip not yet; PAD-420 2026-10-08 media proof (round 7, no census): the clip seen on the glass over the song video (magenta 73%) in a Video grafted into the HUD
    # PAD-1284: the Spike 3 build. Its video bank is the Spike 2 build's file; its HUD differs from it in 3 bytes of
    # one texture block (scene_write.PROFILES carries it as its own)
    "star_wars_elg-1.10/spike3": dict(hud="be374b87996e190f23897bd33dffbf23", screen_proven=True,
                                      bank="895f74e53622cf5acfa55a1df89a8fc8", clip_proven=True),
    # PAD-1380: the drafted Spike 3 ports' video bank (the file as each card carries it); the screens wait on each
    # title's HUD measured. Proofs: Spike 3 rig, hidden, muted, a Try it set (spike3_modes.plan) with CLIP TEST, its
    # magenta title clip at the mode's start, on one trigger shot; the share of the glass it covered
    "walking_dead_remastered_le-0.92/spike3": dict(bank="537bf7815a04a655b5388f11c4762664", clip_proven=True),   # its in-play bank 71e39c43; 2026-11-18: 38-40% of the glass at 0-8 s, 0% before; on 60ed7e50 the same clip played unseen
    "walking_dead_remastered_le-0.95/spike3": dict(bank="f76026959e64d43e0223035b79a83bdf", clip_proven=True),   # PAD-2204 2026-12-18 clipproof.sh: 41.5% of the glass at 1-8 s, 0% before
    "star_wars_2025_le-0.96/spike3": dict(bank="f4eba4baa564300f00bd2a6c0b484ce7", clip_proven=True),   # its in-play bank 3a9d7db5; 2026-11-18: 49% at 1 s (the game's skill-shot video back by 3 s), 0% before; an attract item 47%; on 60ed7e50 the clip played unseen
    "star_wars_2025_le-0.98/spike3": dict(bank="f4eba4baa564300f00bd2a6c0b484ce7", clip_proven=True),   # PAD-2204 2026-12-19: the bank 0.96's; 53% after the start, 0% before
    "star_wars_2025_pro-0.84/spike3": dict(bank="4b0834ccf5aac497528a805d5f6b35a4", clip_proven=True),   # its in-play bank 3a9d7db5, as the LE; 2026-11-18: 49% at 0-3 s, 0% before and at 8 s; an attract item 47%
    "star_wars_2025_pro-0.98/spike3": dict(bank="4b0834ccf5aac497528a805d5f6b35a4", clip_proven=True),   # PAD-2204 2026-12-19: the bank 0.84's; 53% after the start, 0% before
    "pokemon_le-0.82/spike3": dict(bank="8b0ceb32002a4c661217be7019bdbb11", clip_proven=True),   # 60ed7e50, its only bank; 2026-11-18: 72% at 0-3 s of the 6 s clip, 0% before and at 8 s
    "pokemon_le-0.87/spike3": dict(bank="32eb5f813905cf4b00a0304c7195bbb4", clip_proven=True),   # PAD-1504: 60ed7e50 again, its scene.radium changed in 0.87; 2026-11-22: 72-75% from 1.7 s to 9.5 s after the trigger, 0% before and after
    "pokemon_pro-0.87/spike3": dict(bank="32eb5f813905cf4b00a0304c7195bbb4", clip_proven=True),   # PAD-1506: the LE 0.87's bank byte for byte (60ed7e50); 2026-11-24: 72-75% for the 6 s clip, 0% before; an attract item 88% for its 8 s
    "pokemon_le-0.88/spike3": dict(bank="ff9a569d6051d790a26da3ca1174e493", clip_proven=True),   # PAD-2016: 60ed7e50 again, its scene.radium changed in 0.88 (285 clips); 2026-12-09: CLIP TEST's JUKEBOX_LOOP4 played from the tick, still drawing 1 s on
    "pokemon_pro-0.88/spike3": dict(bank="ff9a569d6051d790a26da3ca1174e493", clip_proven=True),   # PAD-2016: the LE 0.88's bank byte for byte; 2026-12-09: the same clip, the game decoding it (s3vid) as the mode began
    "fallout_le-0.82/spike3": dict(bank="4ccd1a8c8814e7db01666271105f6cc7", clip_proven=True),   # 60ed7e50, its only bank; 2026-11-18: 64% at 1-3 s, 0% before and at 8 s
    "fallout_le-0.83/spike3": dict(bank="c1e465960f9bf365b3831e6150ecaba4", clip_proven=True),   # PAD-2204 2026-12-18: 0.83 rewrote 60ed7e50; 74% after the start, 0% before
    "transformers_mtmte_le-0.96/spike3": dict(bank="26d398bdc2be14090caf149bb4d34210", clip_proven=True),   # 60ed7e50, its only bank; 2026-11-18: 33-35% at 0-3 s (the play screen's video), 0% before and at 8 s
    "transformers_mtmte_le-1.00/spike3": dict(bank="af6607879614762af86c0ab83651a167", clip_proven=True),   # PAD-2204: 60ed7e50 rewritten; 2026-12-18 clipproof.sh: 38.9% of the glass
    "star_wars_le-1.31": dict(screen_proven=True, hud="9183de0da4e6ed603f16064ec7a8493b", bank="8d984a6a6e50a1d50241c80c0edab0b5", clip_proven=True),   # PAD-420 2026-10-08 media proof (stock card, hidden, muted; the ball-start hero / path choice confirmed with the Action Button first): our screen and clip seen on the glass (magenta 44% clip, 45% screen, 0.0% before)
    "star_wars_pro-1.31": dict(screen_proven=True, hud="101c344663e5acdcf0e9e5d42ef0f2ae", bank="8d984a6a6e50a1d50241c80c0edab0b5", clip_proven=True),   # PAD-420 2026-10-08 media proof (round 4: two playfield switches first, its ball-start path/hero choice off the glass) (stock card, hidden, muted): our screen and clip seen on the glass (magenta 44% clip, 45.1% screen, 0.0% before)
    "stranger_things-1.13": dict(screen_proven=True, hud="e3bb429535838471027451e9f6f86950", bank="e3bb429535838471027451e9f6f86950", clip_proven=True),   # PAD-420 2026-10-07 media proof (stock card, hidden, muted): our screen seen on the glass (magenta 6.5% screen, 0.0% before); the clip not yet; PAD-420 2026-10-08 media proof (round 7, no census): the clip seen on the glass (magenta 75%) in a Video grafted into the HUD - its HUD draws no video bank in play
    "stranger_things_le-1.13": dict(screen_proven=True, hud="667b28929132f94722c28268ce559de8", bank="a6c50224ebf14f37444b84bb632c1b68", clip_proven=True),   # PAD-420 2026-10-08 media proof (round 3) (stock card, hidden, muted): our screen and clip seen on the glass (magenta 70% clip, 69.5% screen, 0.0% before)
    "sword_of_rage_le-1.19": dict(screen_proven=True, hud="20774409779b6a580c751be1b10f1767", bank="ca3bab9c0f7e7f02272fddb8ac269dfb", clip_proven=True),   # PAD-420 2026-10-08 media proof (round 3) (stock card, hidden, muted): our screen and clip seen on the glass (magenta 65% clip, 66.2% screen, 0.0% before)
    "sword_of_rage_pro-1.19": dict(screen_proven=True, hud="d21160f53c007b8147a3d1961efc498d", bank="ca3bab9c0f7e7f02272fddb8ac269dfb", clip_proven=True),   # PAD-420 2026-10-07 media proof (stock card, hidden, muted): our screen and clip seen on the glass (magenta 66% clip, 66.2% screen, 0.0% before)
    "uncanny_xmen_pro-0.98": dict(screen_proven=True, hud="9d96a539bb3e5fda93d0429f3c7845ad", bank="4c5e3bd248dc09f1373c91111543f92e", clip_proven=True),   # PAD-420 2026-10-07 media proof (stock card, hidden, muted): our screen and clip seen on the glass (magenta 44% clip, 44.0% screen, 0.0% before)
    "venom_pro-1.07": dict(screen_proven=True, hud="a9f8dc36cc2d7f144dcb00bd3e1adf71", bank="a9f8dc36cc2d7f144dcb00bd3e1adf71", clip_proven=True),   # PAD-420 2026-10-07 media proof (stock card, hidden, muted): our screen seen on the glass (magenta 6.5% screen, 0.0% before); the clip not yet; PAD-420 2026-10-08 media proof (round 7, no census): the clip seen on the glass (magenta 84%) in a Video grafted into the HUD - its HUD draws no video bank in play
}

#: Titles whose callouts ran in the emulator but were never HEARD (the rig is always
#: muted), in words the Modes tab shows under Sound; the countdown and a sound of the
#: mode's own stay live there. From the port's own comment on its callouts.
TITLE_SOUND_UNHEARD = {}      # item 163: Jaws's and The Beatles' callouts are heard now

#: The game's name for each Spike 2 game directory (the part before an edition word), as the
#: backglass says it. Every latest Spike 2 build is here; a directory not listed is written
#: out from its words (``_title_words``).
_TITLE_NAMES = {
    "ac_dc_remastered": "AC/DC Remastered",          # PAD-2150: the Spike 3 build
    "aerosmith": "Aerosmith",
    "avengers_infinity": "Avengers: Infinity Quest",
    "batman": "Batman 66",
    "beatles": "The Beatles",
    "deadpool": "Deadpool",
    "dungeons_and_dragons": "Dungeons & Dragons",
    "elvira3": "Elvira",
    "foo_fighters": "Foo Fighters",
    "godzilla": "Godzilla",
    "guardians": "Guardians of the Galaxy",
    "iron_maiden": "Iron Maiden",
    "james_bond": "James Bond 007",
    "james_bond_60th": "James Bond 60th",
    "jaws": "Jaws",
    "john_wick": "John Wick",
    "jurassic_park": "Jurassic Park",
    "jurassic_park_the_pin": "Jurassic Park Pin",
    "king_kong": "King Kong",
    "led_zeppelin": "Led Zeppelin",
    "mando": "The Mandalorian",
    "metallica_spike": "Metallica Remastered",
    "munsters": "The Munsters",
    "rush": "Rush",
    "star_wars": "Star Wars",
    "star_wars_elg": "Star Wars ELG",
    "transformers_mtmte": "Transformers",            # PAD-1293: the Spike 3 card's stem
    "stranger_things": "Stranger Things",
    "sword_of_rage": "Sword of Rage",
    "turtles": "TMNT",
    "uncanny_xmen": "Uncanny X-Men",
    "venom": "Venom",
}
_EDITION_NAMES = {"pro": "Pro", "le": "LE", "prem": "Premium", "premium": "Premium", "se": "SE"}
#: one card image that serves two models
_SHARED_EDITIONS = {"godzilla_le": "Premium/LE"}
#: short words kept lower case inside a name written out from its directory
_SMALL_WORDS = ("of", "the", "and", "a", "in", "on")
#: a port whose opening comment says this was drafted and never run
UNPROVEN_MARK = "NOT RUN"


def _title_words(base):
    """A game directory with no entry in :data:`_TITLE_NAMES`, written out: ``x_men`` ->
    ``X Men``, ``house_of_horrors`` -> ``House of Horrors``; a word of up to three
    consonants reads as letters (``elg`` -> ``ELG``)."""
    out = []
    for i, w in enumerate(w for w in base.split("_") if w):
        if i and w in _SMALL_WORDS:
            out.append(w)
        elif len(w) <= 3 and not re.search(r"[aeiouy]", w):
            out.append(w.upper())
        elif re.match(r"^\d+(st|nd|rd|th)$", w):
            out.append(w)
        else:
            out.append(w[:1].upper() + w[1:])
    return " ".join(out)


def clip_frame(title, default=(1360, 768)):
    """PAD-562: ``(w, h)`` a mode's own clip is made at on ``title`` (a profile key): the size of
    the game's own clips in its bank (:data:`.video_bank.CLIP_FRAMES`, Bond's 920x416 TV), else
    ``default``, the bank Video's size on every other title. For a cut made before the build
    (From a film), so it is already the shape the game shows."""
    from . import video_bank as VB
    try:
        prof = profile(title)
    except ModeProjectError:
        return default
    bank = TITLE_SCENES.get("%s-%s" % (prof.game_dir, prof.version), {}).get("bank")
    return VB.CLIP_FRAMES.get(bank, default)


def title_label(game, version=""):
    """``godzilla_pro``, ``1.15`` -> ``Godzilla Pro 1.15``; ``beatles`` -> ``The Beatles``.

    ONE LABEL PER BUILD: the version is spelled as a port names it (``1.29.0``, ``1_29_0`` and
    ``1.29`` all read ``1.29``; a nonzero third part is kept, ``1.15.1``), so the head, the
    read panel, a game mode's page and every sentence name one card the same way."""
    version = _label_version(version)
    words = (game or "").lower().split("_")
    edition = ""
    if len(words) > 1 and words[-1] in _EDITION_NAMES:
        edition = _SHARED_EDITIONS.get(game.lower(), _EDITION_NAMES[words[-1]])
        words = words[:-1]
    base = "_".join(words)
    name = _TITLE_NAMES.get(base) or _title_words(base)
    return " ".join(x for x in (name, edition, version) if x)


def _label_version(version):
    """``1.29.0`` / ``1_29_0`` -> ``1.29``; ``1.15.1`` stays; text that is not a version is
    kept as it is."""
    text = str(version or "").strip()
    if not re.match(r"^\d+([._]\d+)*$", text):
        return text
    parts = re.split(r"[._]", text)
    while len(parts) > 2 and int(parts[-1]) == 0:
        parts.pop()
    return ".".join(parts)


def _port_number(text):
    t = text.strip().lower()
    return int(t, 16) if t.startswith("0x") else int(t, 10)


def read_port(path):
    """A port file the way pad_mode_runtime.c reads it: a dict of ``game``, ``version``,
    ``site`` {name: (addr, w0, w1)}, ``data`` / ``value`` / ``callout`` {name: number},
    ``shot`` [(name, mask)], ``scene`` / ``text`` {name: words}, and ``header`` (the
    opening comment lines). Raises OSError when it cannot be read."""
    out = dict(game="", version="", site={}, data={}, value={}, callout={}, shot=[],
               scene={}, text={}, header=[], event=[])
    out["lamp"] = []                      # item mode-leds: [(name, (r, g, b) light ids, shot mask)]
    out["cablamp"] = []                   # PAD-1040: the cabinet's expression lights [(name, (r, g, b), u)]
    out["switch"] = []                    # shots from switches: [(switch id, shot mask, name)]
    out["rule"] = {}                      # PAD-2506: {id: name} the C++ titles' own modes (`rule <id> <ptr> [@obj] <name>`)
    from . import mode_runtime
    out["arch"] = mode_runtime.port_arch(path)
    body = False
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        for raw in f:
            s = raw.strip()
            if not s:
                continue
            if s.startswith("#"):
                if not body:
                    out["header"].append(s[1:].strip())
                continue
            body = True
            key, _, rest = s.partition(" ")
            rest = rest.strip()
            try:
                if key in ("game", "version"):
                    out[key] = rest
                elif key == "site":
                    w = rest.split()
                    out["site"][w[0]] = tuple(_port_number(x) for x in w[1:4])
                elif key in ("data", "value", "callout"):
                    w = rest.split()
                    out[key][w[0]] = _port_number(w[1])
                elif key == "shot":
                    mask, _, name = rest.partition(" ")
                    mask, name = _port_number(mask), name.strip()
                    if mask and name:
                        out["shot"].append((name, mask))
                elif key in ("scene", "text"):
                    name, _, words = rest.partition(" ")
                    out[key][name] = words.strip()
                elif key == "rule":
                    n, _ptr, name = rest.split(None, 2)
                    out["rule"][int(n)] = re.sub(r"^@\S+\s+", "", name).strip()
                elif key == "event":              # item 147: `event <name> <bus id>` or `event <name> site <site>`
                    w = rest.split("#", 1)[0].split()
                    if len(w) >= 3 and w[1] == "site":
                        out["event"].append((w[0], "site", w[2]))
                    elif _port_number(w[1]) < 208:
                        out["event"].append((w[0], "bus", "hook_dispatch"))
                elif key == "lamp":               # item mode-leds: `lamp <R,G,B | one id> <shot mask> <name>`
                    lamp = _port_lamp(rest)
                    if lamp:
                        out["lamp"].append(lamp)
                elif key == "cablamp":            # PAD-1040: `cablamp <R,G,B> <u> <name>`, as the runtime's cab_line
                    lamp = _port_lamp(rest)
                    if lamp:
                        out["cablamp"].append(lamp)
                elif key == "switch":             # `switch <id> <shot mask> <name>`: a switch's hit is a shot
                    sw, mask, name = rest.split(None, 2)
                    sw, mask, name = _port_number(sw), _port_number(mask), name.strip()
                    if mask and name and 0 <= sw < 256:
                        out["switch"].append((sw, mask, name))
            except (IndexError, ValueError):
                continue                  # the runtime skips a line it cannot read, too
    return out


def _port_lamp(rest):
    """A ``lamp`` line's words, read as pad_mode_runtime.c's lamp_line reads them: up to three light ids
    joined by commas (a 0 = the fixture lacks that colour; one id = a single-colour insert), the shot
    mask, then the insert's name to the end of the line, a `` #`` comment dropped. ``(name, (r, g, b),
    mask)``, or None for a line the runtime would skip."""
    m = re.match(r"(\d+(?:\s*,\s*\d+){0,2})\s+(0[xX][0-9a-fA-F]+|\d+)\s+(.*)$", rest)
    if not m:
        return None
    ids = [int(x) for x in m.group(1).split(",")]
    name = re.split(r"\s+#", m.group(3), maxsplit=1)[0].strip()
    if not name or not any(ids):
        return None
    return name, tuple(ids + [0] * (3 - len(ids))), _port_number(m.group(2))


def _hud_is_profiled(md5):
    try:
        from . import scene_write
    except ImportError:                   # pragma: no cover - numpy is a hard dependency
        return False
    return md5 in scene_write.PROFILES


#: PAD-1277: a Spike 3 profile's key ends in this, after the version (``star_wars_elg_1_10_spike3``):
#: Star Wars ELG 1.10 is a Spike 2 build AND a Spike 3 build, and a project's modes name their
#: title by key, so the two must never share one.
SPIKE3_KEY = "_spike3"
#: ... and its label ends in this, so the two builds read apart wherever both are named.
SPIKE3_LABEL = " (Spike 3)"


def profile_key(game, version, arch="arm"):
    """A profile's key: the game dir and the version with its dots as underscores
    (``turtles_pro_1_59``), and :data:`SPIKE3_KEY` after it for a Spike 3 build."""
    # parity: dispatch, a Spike 3 build has its own profile key
    return "%s_%s%s" % (game, str(version).replace(".", "_"), SPIKE3_KEY if arch == "a64" else "")


def table_key(game, version, arch="arm"):
    """The key the proven-in-the-emulator tables (LAMPS_PROVEN, TITLE_SCENES ...) use for a
    build: ``<game>-<version>``, with ``/spike3`` after it for a Spike 3 build."""
    # parity: dispatch, a Spike 3 build has its own table key
    return "%s-%s%s" % (game, version, "/spike3" if arch == "a64" else "")


def _key_build(key):
    """A profile key with :data:`SPIKE3_KEY` taken off (the game dir + version that are left)."""
    key = str(key or "")
    return key[:-len(SPIKE3_KEY)] if key.endswith(SPIKE3_KEY) else key


#: what a shipped Spike 3 port's name starts with in a profile (:func:`_port_name`)
SPIKE3_PORT_PREFIX = "spike3/"


def _port_name(path):
    """What a profile records as its port (:func:`port_path` joins it back): the file name for
    a shipped Spike 2 port, ``spike3/<name>`` for a shipped Spike 3 one, else the whole path."""
    from . import mode_runtime
    d = os.path.normcase(os.path.dirname(os.path.abspath(path)))
    base = os.path.basename(path)
    if d == os.path.normcase(os.path.abspath(PORTS_DIR)):
        return base
    if d == os.path.normcase(os.path.abspath(mode_runtime.spike3_ports_dir())):
        return SPIKE3_PORT_PREFIX + base
    return path


def profile_from_port(path):
    """A :class:`TitleProfile` derived from one SDK port file (item 148): its shots,
    callout ids, light owner and set, scenes and example shot, what the runtime would arm
    with, and which of :data:`PARTS` the title cannot do - each with the reason. Raises
    :class:`ModeProjectError` for a file that is not a usable port."""
    try:
        port = read_port(path)
    except OSError as e:
        raise ModeProjectError("cannot read the port %s: %s" % (path, e)) from None
    base = os.path.basename(path)
    game, version = port["game"].strip(), port["version"].strip()
    if not game or not version:
        raise ModeProjectError("%s names no game and version" % base)
    from . import mode_runtime
    arch = mode_runtime.port_arch(path)
    # PAD-1277: what the emulator proved of a build is keyed "<game>-<version>"; a Spike 3
    # build of a game folder and version Spike 2 also has is another program, so its proofs
    # are its own ("<game>-<version>/spike3") and none of the Spike 2 build's carry over.
    tkey = table_key(game, version, arch)
    sites, data, values = port["site"], port["data"], port["value"]
    missing = core_missing(port)
    if missing:
        raise ModeProjectError("%s lacks what every mode needs (%s): the runtime would hook "
                               "nothing" % (base, ", ".join(missing)))
    shots, switch_shots = _shots_with_switches(port)
    shots, button_shots = _CB.with_button_shots(                       # PAD-1403
        shots, game, arch, reserved=sum({int(m) for _sw, m, _n in port.get("switch", ())}),
        proven=button_shots_proven(tkey))                                # PAD-2074: Spike 3, proven builds only
    if not shots:
        raise ModeProjectError("%s names no shots" % base)
    # PAD-1284: the 64-bit runtime builds its std::strings itself (the program's are the C++11 ABI and it
    # imports no constructor), so a Spike 3 port's screens and clips need no string_new site
    # parity: the 64-bit runtime builds its own strings, no string_new site
    have = set(sites) | ({"string_new"} if arch == "a64" else set())
    runtime = tuple(cap for cap, (s, d, v) in RUNTIME_NEEDS.items()
                    if all(n in have for n in s) and all(data.get(n) for n in d)
                    and all(n in values for n in v))
    if "clips" not in runtime and (_clip_layer(have, data, values) or _clip_v2(have, data, values, port["scene"])):
        runtime = tuple(c for c in RUNTIME_NEEDS if c in runtime or c == "clips")
    # parity: dispatch, a Spike 3 build has its own label
    label = title_label(game, version) + (SPIKE3_LABEL if arch == "a64" else "")
    callouts, scenes = port["callout"], port["scene"]
    measured = TITLE_SCENES.get(tkey, {})
    cannot = []
    limits = []

    def no(part, why):
        cannot.append((part, why % dict(label=label)))

    if "callout" not in runtime:
        no("countdown", "The app has not found how %(label)s plays its callouts, so the game's "
                        "own voice cannot count down.")
    elif not callouts.get("countdown") and tkey in COUNTDOWN_NO_NUMBERS:
        no("countdown", "%(label)s's voice never says a number on its own (every callout on the "
                        "card was checked), so the game's own voice cannot count down.")
        limits.append("countdown")                 # PAD-479: the game's, and no number is pushed in instead
    elif not callouts.get("countdown"):         # ten_seconds is optional: the count is 5..1 without it
        no("countdown", "The app does not know which of %(label)s's callouts count down, so the "
                        "game's own voice cannot count down.")
    key = tkey
    stack_note = ""
    inserts_ok = _lamp_route(port) and key in LAMPS_PROVEN
    light_route = ""
    if "lights" in runtime and values.get("light_lts"):
        light_route = "language"
    elif inserts_ok:
        light_route = "inserts"          # item 164: every insert in the mode's colour (light_all)
    elif _lamp_route(port):
        no("lights", "The app has found %(label)s's inserts but has not yet seen a mode light "
                     "them in the emulator, so a mode's lights stay off.")
    elif "lights" not in runtime:
        if all(n in sites for n in RUNTIME_NEEDS["lights"][0]):
            no("lights", "The app has found %(label)s's light shows but not yet which of the "
                         "game's own rules may run one, so its lights cannot be driven.")
        else:
            no("lights", "The app has not found how %(label)s runs its light shows, so a mode "
                         "cannot sweep the playfield yet.")
    elif not values.get("light_lts"):
        no("lights", "The app does not know a light show of %(label)s's to sweep a color "
                     "with.")
    hud = scenes.get("hud", "")
    grafted = ("screens" in runtime and hud and measured.get("hud") and _hud_is_profiled(measured["hud"])
               and measured.get("screen_proven"))
    # PAD-2152: on Spike 3 the runtime draws the modes' screens over the display. Star Wars ELG's HUD did take a
    # grafted screen, but its scene is drawn at twice the glass's scale: meters ran off the edge, unseen, and
    # the game's own portraits covered the screen. Drawn, it matches the other Spike 3 titles.
    # parity: Spike 3 runtime draws the modes' screens over the display
    drawn_screens = arch == "a64"
    grafted = grafted and not drawn_screens
    if grafted or drawn_screens:
        pass
    elif "screens" not in runtime:
        no("screen", "The app has not found how %(label)s draws its screens, so a mode cannot "
                     "show one of its own yet.")
    elif not hud:
        no("screen", "The app does not know which of %(label)s's scenes a mode's screen goes "
                     "in, so a mode cannot show one yet.")
    elif not measured.get("hud") or not _hud_is_profiled(measured["hud"]):
        no("screen", "The scene a mode's screen goes in on %(label)s has not been measured yet, "
                     "so a screen cannot be added to it.")
    elif not measured.get("screen_proven"):
        no("screen", "A screen added to %(label)s's HUD scene has not been seen on the glass in "
                     "the emulator yet.")
    bank = scenes.get("video_bank", "")
    if measured.get("clip_hidden"):
        no("clip", "A clip added to %(label)s's video bank plays in the emulator but never "
                   "reaches the screen: the game shows another video there.")
    elif "clips" not in runtime:
        no("clip", "The app has not found where %(label)s plays its clips, so a mode cannot "
                   "add one yet.")
    elif not bank:
        no("clip", "The app does not know which of %(label)s's video banks a clip goes in, so "
                   "a mode cannot add one yet.")
    elif not measured.get("bank"):
        no("clip", "%(label)s's video bank has not been measured yet, so a clip cannot be "
                   "added to it.")
    elif not measured.get("clip_proven"):
        no("clip", "A clip added to %(label)s's video bank has not been seen on the screen in "
                   "the emulator yet.")
    # parity: every Spike 3 title's newest build carries them (PAD-2505); an older build says so until it is measured
    if arch == "a64" and not end_sound_carried(game, version, arch):
        # PAD-1296: spike3_modes appends a mode's own sounds to the card's image.bin, swapped in on carriers
        no("own_sound", "The app has not found spare sounds on %(label)s to carry a sound of the mode's own "
                        "yet. The game's own callouts and sounds play.")
    elif "own-sound" not in runtime:
        no("own_sound", "The app has not found how %(label)s looks up its sounds, so a sound of "
                        "the mode's own cannot play.")
    elif not callouts.get("time_up") and not end_sound_carried(game, version, arch):
        no("own_sound", "The app does not know %(label)s's time-up callout, the one a sound of "
                        "the mode's own plays in place of.")
    if all(n in sites for n in STACK_NEEDS[0]) and all(data.get(n) for n in STACK_NEEDS[1]):
        pass
    elif _stack_table(data, values) and key in STACK_PROVEN:
        pass
    elif _stack_balls(sites) and key in STACK_BALLS_PROVEN and _stack_flags(data, values)             and key in STACK_FLAGS_PROVEN:
        pass                                  # item 164: its other modes too, from their flags
    elif _stack_balls(sites) and key in STACK_BALLS_PROVEN and _stack_records(sites, values) \
            and key in STACK_RECORDS_PROVEN:
        pass                                  # item 165: its timed modes too, from the framework's live records
    elif _stack_balls(sites) and key in STACK_BALLS_PROVEN and _stack_bytes(data) and key in STACK_BYTES_PROVEN:
        pass                                  # item 165: its modes too, from their own running bytes
    elif _stack_balls(sites) and key in STACK_BALLS_PROVEN and _stack_objects(data, values)             and key in STACK_OBJECTS_PROVEN:
        pass                                  # item 165: its modes too, from their own rule objects
    elif _stack_balls(sites) and key in STACK_BALLS_PROVEN:
        if key in STACK_NOTE_WHY:
            limits.append("stack")                 # PAD-479: Beatles' songs always run
        stack_note = (STACK_NOTE_WHY.get(key) or
                      "On %s a mode of yours waits only for the game's multiballs: the app cannot yet "
                      "see its other modes.") % label
    elif _stack_balls(sites):
        no("stack", "The app has found how %(label)s tells a multiball is running but has not yet "
                    "seen a mode of yours wait for one in the emulator, so it always runs beside them.")
    elif _stack_table(data, values):
        no("stack", "The app has found %(label)s's own modes but has not yet seen a mode of "
                    "yours wait for one in the emulator, so it always runs beside them.")
    else:
        no("stack", "The app has not found how %(label)s tells that one of its own modes is "
                    "running, so a mode of yours cannot wait for them and always runs beside "
                    "them.")
    cannot += list(_multiball_cannot(key, label, sites))     # item 167
    cannot += list(_ball_save_cannot(key, label, sites))     # PAD-225
    cannot += list(_magnet_cannot(key, label, port))         # PAD-381
    cannot += list(_scoop_cannot(key, label, port))          # PAD-381
    cannot += list(_coils_cannot(key, label, port))          # PAD-381
    cannot += list(_shield_cannot(key, label, port))         # PAD-392
    cannot += list(_building_cannot(key, label, port))       # PAD-589
    cannot += list(_roster_cannot(key, label, port))         # PAD-589
    cannot += list(_challenge_cannot(key, label, port))      # PAD-615
    held = () if _hold_cannot(key, label, port) else _game_modes(port)
    cannot += list(_hold_cannot(key, label, port))           # PAD-2506
    cannot += list(_place_cannot(key, label, port))          # PAD-710
    cannot += list(_done_cannot(key, label, port))           # PAD-747
    cannot += list(_with_cannot(key, label, port))           # PAD-1537
    cannot += list(_shaker_cannot(key, label, port))         # PAD-414
    cannot += list(_shows_cannot(label, port))               # PAD-418
    cannot += list(_wizards_cannot(key, label, port))        # PAD-436
    cannot += _video_cannot(key, label, port, arch)          # PAD-1672
    events = tuple(name for name, _kind, needs in port["event"] if needs in sites)
    if not events:
        no("events", "The app does not know any of %(label)s's events yet (a ball starting, a "
                     "multiball), so a mode starts on its shot and ends on its clock or the "
                     "drain.")
    proven =not any(UNPROVEN_MARK in line for line in port["header"])
    switch_note = ""
    # PAD-645: the drain hands the switch lines on unless the port says it is there for the flipper
    # buttons' sounds in attract alone (`value switch_edge_shots 0`, the runtime's switches_arm)
    by_edge = ("switch_edge" in port["site"] and (port["value"].get("switch_edge_shots", 1) != 0
                                                  or not any(s.startswith("switch_hit") for s in port["site"])))
    seen = SWITCH_EDGE_PROVEN if by_edge else SWITCH_SHOTS_PROVEN
    if switch_shots and tkey not in seen:
        switch_note = ("%s's shots from switches (%s) have not been seen reaching a mode in the "
                       "emulator yet." % (label, ", ".join(switch_shots)))
    if button_shots and not button_shots_proven(tkey):                 # PAD-1403
        switch_note = (switch_note + " " if switch_note else "") + (
            "%s's cabinet button shots (presses, releases, holds and combos) have not been seen reaching a mode in "
            "the emulator yet." % label)
    return TitleProfile(
        key=profile_key(game, version, arch),
        label=label,
        game_dir=game,
        shots=shots,
        callout_countdown=callouts.get("countdown", 0),
        callout_ten_seconds=callouts.get("ten_seconds", 0),
        callout_time_up=callouts.get("time_up", 0),
        light_owner=values.get("light_owner", 0),
        light_lts=values.get("light_lts", 0),
        hud_scene=hud,
        bank_scene=bank,
        version=version,
        port=_port_name(path),
        arch=arch,
        proven=proven,
        proven_note="" if proven else (
            "what the app knows of %s was drafted and has never run in the emulator, so a mode "
            "made here may not work." % label),
        example_start_shot=port["text"].get("example_start_shot", ""),
        shot_mask_bits=values.get("shot_mask_bits", 64),
        runtime_can=runtime,
        cannot=tuple(cannot),
        insider_gate=all(n in sites for n in INSIDER_GATE_SITES),
        own_game=own_game_sites(sites) and bool(held),                         # PAD-1400
        flippers=all(n in sites for n in FLIPPER_SITES),                       # PAD-1406
        pop_bumpers=_pop_bumpers(port)[0], no_pops=_pop_bumpers(port)[1],      # PAD-2682
        disc_dirs=_disc_dirs(port),                                            # PAD-2742
        slingshots=_slingshots(port),      # PAD-2741
        # item 147's events, as pad_mode_runtime.c's events_arm would arm them: a bus event
        # needs hook_dispatch, a site event its site. What each run measured is in the port.
        events=events,
        sound_note=TITLE_SOUND_UNHEARD.get(tkey, ""),
        score_bits=32 if RUNTIME_CORE_32[0] in sites else 64,
        switch_shots=switch_shots,
        button_shots=button_shots,
        switch_shots_note=switch_note,
        drain_shot=DRAIN_SHOT if DRAIN_SHOT in _internal_shots(port) else "",
        stack_note=stack_note,
        limits=tuple(limits) + (("end_game",) if not callouts.get("time_up") and key in TIME_UP_NONE else ())
        + (("own_music",) if own_music_none(game, version, arch) else ())
        + (("magnet",) if key in MAGNET_GAME_LIMIT and key not in MAGNET_PROVEN else ()),   # PAD-475
        game_modes=held,
        game_rules=_game_rules(port),                        # PAD-398
        lamps=_lit_inserts(port) if key in LAMPS_PROVEN else 0,
        inserts=_named_inserts(port) if key in LAMPS_PROVEN else (),       # PAD-503
        white_shots=_white_shots(port) if key in LAMPS_PROVEN else (),     # PAD-733
        one_colour=_one_colour(port) if key in LAMPS_PROVEN else (),       # PAD-2521
        light_route=light_route,
        bank_tree=measured.get("bank_tree", "auto_loaded"),
        hud_tree=measured.get("hud_tree", "auto_loaded"),
        drawn_screens=drawn_screens,                                         # PAD-2152
        magnet_shot=_magnet_shot_name(port),                 # PAD-381
        held_coils=tuple((n, lab) for n, lab in _held_coils(port) if (key, n) in HELD_COILS_PROVEN),
        coil_caps=_coil_caps(port, [n for n, _l in _held_coils(port) if (key, n) in HELD_COILS_PROVEN]
                             + [n for n, _l in _own_game_coils(port, key)]),   # PAD-420; PAD-1406
        own_game_coils=_own_game_coils(port, key),                           # PAD-1406
        pulse_coils=_pulse_coils(port, key),                                 # PAD-1406
        drop_targets=_drop_targets(port),                                    # PAD-2681
        drop_names=_drop_names(port),                                        # PAD-2739
        ball_devices=_ball_devices(port),                                    # PAD-1406
        toys=_toys(port, key),                                               # PAD-1406
        mode_toys=tuple(t for t in _toys(port, key) if port["value"].get("%s_modes" % t[0])),   # PAD-2074
        kickbacks="kickback_set" in sites and bool(port["data"].get("kickback_count")),   # PAD-1406
        shield_rule=port["text"].get("shield_rule", "").strip(),             # PAD-392
        building_rule=next((n for _i, n in _game_rules(port) if n in BUILDING_RULES), ""),   # PAD-589
        roster=_roster(game, port) if not any(c[0] == "roster" for c in cannot) else (),   # PAD-589
        roster_counts=bool(port and "battle_stop" in port["site"]),          # PAD-706
        challenges=_challenges(port) if key in CHALLENGE_PROVEN and not any(c[0] == "challenge" for c in cannot) else (),   # PAD-615
        challenge_menu=_challenge_menu(key, port) if not any(c[0] == "challenge" for c in cannot) else 0,
        places=_places(port) if not any(c[0] == "place" for c in cannot) else (),   # PAD-710
        places_plain=_places_plain(port) if port else (),                    # PAD-2005
        done_modes=_done_modes(port) if not any(c[0] == "done" for c in cannot) else (),   # PAD-747
        follows=_follows(port) if not any(c[0] == "with" for c in cannot) else (),   # PAD-1537
        # PAD-619: not where a challenge is the game-play mode's index or a game-mode table's (Jaws, Godzilla, Venom:
        # their Default Game Mode cannot select one) - only by its handler or its flag (Bond, Stranger Things, Rush)
        challenge_by_default=bool(port) and not any(k.startswith(("challenge_mode_", "challenge_name_msg_"))
                                                    for k in port["value"]),
        shakes=_shakes(port),                                                # PAD-414
        shake_max_ms=_shake_max_ms(port),                                    # PAD-414
        game_shows=_game_shows(port),                        # PAD-418
        show_numbers=_show_numbers(port),                    # PAD-1476
        show_lit=_show_lit(port),
        show_reeled=_show_reeled(port),
        show_hangs=_show_hangs(port),
        # PAD-420: a machine part this build can do is never hidden, whatever MACHINE_HARDWARE read off its coils
        absent=tuple(a for a in machine_absent(game) if a in dict(cannot))
        + (("wizard",) if game in NO_GAME_WIZARDS and not _game_wizards(port) else ()),    # PAD-473: a port's win
        game_wizards=_game_wizards(port),                    # PAD-436
        wizard_shot=port["text"].get("wizard_shot", "").strip(),
        wizard_lights=_wizard_lights(port),                  # PAD-473
        wizard_claims=_wizard_route(port) == 1 and "wizard_light" in port["site"],
        status_bar=all(n in port["site"] for n in ("status_bar", "set_text", "string_new")),   # PAD-521
        bond_women="bond_women_mult" in port["site"],                       # PAD-889
        info_at=_info_at(port),                              # PAD-547
        spare=_spare(port, key),                             # PAD-826
    )


#: PAD-826: the builds whose spare inputs and outputs a mode used in the emulator (C:/tmp/PAD-826/spare_sweep_job.sh
#: on the stock card, hidden, muted: the switch struct checked out, a spare input set through /dump/spare_in came to the
#: mode as its shot in a game, and the spare output it then pulsed went out on the bus as [coildrive] node N coil O)
SPARE_IO_PROVEN = frozenset({
    "godzilla_pro-1.16",   # 2026-10-29 rig 1 spare_job.sh: 9:24 -> shot "Spare 9:24" -> 9:4 255/40 then 128/500 on the bus;
                           # the trough (8:1) refused; a 4 s hold OFF at the mode's end with 2500 ms left; 5 s in 10 s held;
                           # and as a Blocks mode (blocks_job.sh, the app's own C): 9:24 started it and drove 9:4 twice
    # 2026-10-29 spare_sweep_job.sh (rigbatch sweep3 + the rerun of rig 2's ten, whose NVRAM refused every game start; the
    # final runtime and shim, stock cards, hidden, muted): the struct checked out against every entry, the mode's own spare
    # input (the first spare bit from 8 on the board with the most switches) closed by /dump/spare_in in a game came as its
    # shot, and the spare output it then pulsed (1:1, the cabinet board's) went out as [coildrive] node 1 coil 1 200/30 ms;
    # in 105 runs the game itself never sent that output anything
    "aerosmith-1.16", "aerosmith_le-1.16", "avengers_infinity_le-1.10", "avengers_infinity_pro-1.10", "batman-1.14",
    "beatles-1.29", "deadpool_le-1.14", "deadpool_le-1.16", "deadpool_pro-1.16", "dungeons_and_dragons_le-1.00",
    "dungeons_and_dragons_le-1.10", "dungeons_and_dragons_pro-1.10", "elvira3-1.13", "foo_fighters_le-1.04",
    "foo_fighters_pro-1.04", "godzilla_le-1.16", "godzilla_pro-1.15", "guardians-1.15", "guardians_le-1.15",
    "iron_maiden_le-1.18", "iron_maiden_pro-1.18", "james_bond_60th_le-1.11", "james_bond_le-1.06",
    "james_bond_pro-1.06", "jaws_le-1.02", "jaws_pro-1.02", "john_wick_le-1.01", "john_wick_le-1.02",
    "john_wick_pro-1.02", "jurassic_park_le-1.16", "jurassic_park_pro-1.16", "jurassic_park_the_pin-1.05",
    "king_kong_le-0.97", "king_kong_pro-0.97", "led_zeppelin_le-1.22", "led_zeppelin_pro-1.22", "mando_le-1.45",
    "mando_pro-1.45", "metallica_spike-1.03", "metallica_spike-1.04", "munsters_le-1.28", "munsters_pro-1.28",
    "rush_le-1.19", "rush_pro-1.19", "star_wars_elg-1.10", "star_wars_le-1.30", "star_wars_le-1.31",
    "star_wars_pro-1.31", "stranger_things-1.13", "stranger_things_le-1.13", "sword_of_rage_le-1.19",
    "sword_of_rage_pro-1.19", "turtles_le-1.59", "turtles_pro-1.59", "uncanny_xmen_le-0.98",
    "uncanny_xmen_pro-0.98", "venom_le-1.07", "venom_pro-1.07",
    # PAD-2185 2026-12-16 newbuild/sparejob.sh (rigbatch, the stock 1.17 cards, hidden, muted): input 8:21 closed came
    # as the instrument's pulse, and the spare output 1:1 went out as [coildrive] node 1 coil 1 200/255 for 30 ms
    "godzilla_le-1.17", "godzilla_pro-1.17",
    # 2026-10-29 run 3, the OLDER framework (the listener table, the board table, the game's coil query; rerun.sh on rigs
    # 1 and 4, the same job): each listener table checked out (93-110 switches, as each switch list), the spare input
    # closing came as the mode's shot in a game and the spare output 1:1 went out on the bus; the game never drove it
    "aerosmith_le-1.15", "avengers_infinity_le-1.09", "batman-1.13", "guardians_le-1.14", "iron_maiden_le-1.16",
    "mando_le-1.44", "rush_le-1.18", "stranger_things_le-1.12", "sword_of_rage_le-1.18", "turtles_pro-1.58",
    # PAD-1555, Stern's November 2026 builds (2026-11-24 newbuild/sparejob.sh, rigbatch, stock cards, hidden, muted, 11/11
    # with the Avengers LE 1.10 control): the spare input closed through /dump/spare_in in a game came as the
    # instrument's pulse, and the spare output 1:1 went out as [coildrive] node 1 coil 1 200/30 ms (16-coil boards:
    # spare_io's FRAME16 / OFF16)
    "king_kong_le-1.00", "king_kong_le-1.01", "king_kong_pro-1.01",          # input 8:39
    "avengers_infinity_le-1.12", "avengers_infinity_pro-1.12",               # 8:11, 8:8
    "dungeons_and_dragons_le-1.11", "dungeons_and_dragons_pro-1.11",         # 8:8
    "foo_fighters_le-1.05", "foo_fighters_pro-1.05", "metallica_spike-1.05",  # 8:23, 8:14, 8:14
    # PAD-1329, Spike 3 (64-bit: the switch struct's entries and node blocks of their own, the fire and OFF read off each
    # program; tools/spike3_emu/proofs PROOF=spare, spare_sweep_mode.c, rig slot 97, hidden, muted, 2026-11-16):
    "star_wars_elg-1.10/spike3",   # the struct checked out (69 switches), spare input 8:37 closed on the board came as
                                   # the mode's shot twice; no spare output: the game uses all nine of its one driver board's
    "fallout_le-0.82/spike3",      # struct 110 switches; input 8:15 -> shot twice; 9:1 on the bus as n9 40 01 c8 03 (200,
                                   # 30 ms), a held 200/30 + 60/3000 command (.. 3c 2c 01), its OFF 1 s in (n9 4d 01);
                                   # board 0's records (no node of the bus) refused: the fire answered 0
    # the same run on rig slots 97-99: each struct checked out, its spare input closed twice came as the mode's shot
    # twice, and the first spare output of every driver board went out as the pulse, the held command and its OFF;
    # the game sent none of them anything
    "pokemon_le-0.82/spike3",          # 98 switches; 8:13; outputs 1:1 9:1 10:0 13:1
    "pokemon_le-0.87/spike3",          # PAD-1504: the same - 98 switches; 8:13 -> shot twice; outputs 1:1 9:1 10:0 13:1 (pulse, held, OFF)
    "pokemon_pro-0.87/spike3",         # PAD-1506: 96 switches; 9:12 -> shot twice; outputs 1:1 8:6 9:1 13:1 (pulse, held, OFF)
    "pokemon_le-0.88/spike3",          # PAD-2016: 98 switches; 8:13 -> shot twice; output 9:1 (pulse, held, OFF)
    "pokemon_pro-0.88/spike3",         # PAD-2016: 96 switches; 9:12 -> shot twice; output 9:0 (pulse, held, OFF)
    "star_wars_2025_le-0.96/spike3",   # 87 switches; 9:15; outputs 1:1 8:6 9:0 13:0
    "star_wars_2025_le-0.98/spike3",   # PAD-2204 2026-12-19: 87 switches; 9:15 (hit); outputs 1:1 8:6 9:0 13:0 fired and let go
    "star_wars_2025_pro-0.84/spike3",  # 84 switches; 9:13; outputs 1:1 8:6 9:5
    "star_wars_2025_pro-0.98/spike3",  # PAD-2204 2026-12-19: 84 switches; 9:13; outputs 1:1 8:6 9:5, one command each
    "transformers_mtmte_le-0.96/spike3",   # 96 switches; 9:14; outputs 1:1 9:0 13:1
    "transformers_mtmte_le-1.00/spike3",   # PAD-2204: 96 switches; 9:14; output 9:0
    "fallout_le-0.83/spike3",      # PAD-2204: 110 switches; 8:15 -> shot twice; 9:1 as n9 40 01 c8 03, the held .. 3c 2c 01, OFF n9 4d 01
    "walking_dead_remastered_le-0.92/spike3",   # 90 switches; 8:12; output 1:1
    "ac_dc_remastered-0.87/spike3",   # PAD-2378 2026-12-24: 101 switches; 8:21 -> shot twice; output 10:1 fired, held and let go
    "walking_dead_remastered_le-0.95/spike3",   # PAD-2204: 90 switches; 8:12; output 9:1
})

#: PAD-1329: proven builds with no spare driver output at all (every output of every driver board is the game's), so a
#: mode is never offered one: Star Wars ELG's Spike 3 program has one driver board (node 8) and uses outputs 0-8
SPARE_NO_OUTPUTS = frozenset({"star_wars_elg-1.10/spike3"})


def _spare(port, key):
    """PAD-826: ("in", "out") as far as this build has them: the switch struct (`data sw_struct`), or on the older
    framework the listener and board tables, for spare inputs; the node-bus fire (`site coil_frame`) with the OFF and the
    coil table, or on the older framework the game's coil query (`site coil_used`), for spare outputs."""
    if not port or key not in SPARE_IO_PROVEN:
        return ()
    out = ()
    if (port["data"].get("sw_struct") and (not key.endswith("/spike3") or port["data"].get("sw_blocks"))) or (
            port["data"].get("sw_listen") and port["data"].get("sw_boards")):
        out += ("in",)                       # the struct (Spike 3's node blocks too, PAD-1329), or the older listeners
    if key not in SPARE_NO_OUTPUTS and "coil_frame" in port["site"] and (
            ("coil_off" in port["site"] and all(port["data"].get(n) for n in ("coil_table", "coil_count")))
            or ("coil_used" in port["site"] and (                                       # the older framework, whose
                not port["data"].get("coil_table") or port["value"].get("coil_rec_old")))):   # table may be named (PAD-2742)
        out += ("out",)
    return out


def _info_at(port):
    """PAD-547: the port's ``text info_line_at <x> <y>`` (glass pixels, the middle of the line) as (x, y); () when the
    port names none or a line that does not read as two numbers on the glass."""
    words = port["text"].get("info_line_at", "").split("#")[0].replace(",", " ").split()
    try:
        x, y = (float(w) for w in words)
    except ValueError:
        return ()
    return (x, y) if 0.0 <= x <= 4096.0 and 0.0 <= y <= 4096.0 else ()


#: what pad_mode_runtime.c's lamps_arm needs besides the `lamp` lines before it lights an insert
LAMP_NEEDS = (("lamp_group",), ("lamp_layers", "light_count"),
              ("lamp_slot_size", "lamp_slot_level", "lamp_slot_alpha", "lamp_slot_fade",
               "lamp_slot_used", "lamp_group_prio", "lamp_group_next"))


#: item 164: the builds whose named inserts a mode has held in the emulator - the node bus (or the
#: shim's LED view) carried the held colour on the inserts' channels. Until a build is here its
#: inserts light nothing from the tab: Lights and "Light the shots that score" stay greyed.
LAMPS_PROVEN = frozenset((
    "godzilla_le-1.16", "godzilla_pro-1.15", "godzilla_pro-1.16",    # item mode-leds RUN 5/6
    # PAD-2185 2026-12-16 newbuild/lightsjob.sh (rigbatch, the stock 1.17 cards, hidden, muted): every RGB insert 13/13
    # and every single-colour one (LE 69/69, Pro 67/67) lit while the mode ran, none before or after; the same seven
    # (the building fire lamps and the Action button) are not in led_io
    "godzilla_le-1.17", "godzilla_pro-1.17",
    # item 164 (2026-09-25): a mode file's light_all held every insert in magenta; the shim's LED
    # view (dump/padled) had the addressed inserts in it while the mode ran, not before or after
    "beatles-1.29", "deadpool_le-1.14", "deadpool_pro-1.16", "dungeons_and_dragons_le-1.00", "elvira3-1.13",
    "foo_fighters_le-1.04", "james_bond_60th_le-1.11", "james_bond_le-1.06", "jaws_le-1.02",
    "john_wick_le-1.01", "jurassic_park_le-1.16", "jurassic_park_the_pin-1.05", "king_kong_le-0.97",
    "led_zeppelin_le-1.22", "led_zeppelin_pro-1.22", "metallica_spike-1.03", "munsters_le-1.28",
    "star_wars_elg-1.10", "star_wars_le-1.30", "turtles_le-1.59", "turtles_pro-1.59",
    "uncanny_xmen_le-0.98", "venom_le-1.07",
    # PAD-306 (2026-10-01, rig 3): the stock Metallica 1.04 card - light_all ff00ff held its 200 named inserts (1.03's
    # 198 and 1.04's two sling skulls, whose lights it names -R/-G/-B), and the shim's LED view had every playfield RGB
    # insert magenta while the mode ran (18 of 18 with the skulls), none before or after, and 85 of 85 single-colour
    # inserts lit (18-20 before and after); the expressive-lighting strip (node 2) took no colour, another output path
    "metallica_spike-1.04",
    # the SWELF generation, item 165 (2026-09-26): the lamp lines are LIGHT-table ids now (the earlier
    # device indices lit the wrong inserts, and the topper), and the proof is id-exact - light_all held
    # every insert in magenta AND light_insert held three named ones in grey, and the shim's LED view
    # (its enumeration gate gone, its 0x84/0x85 single-lamp writes read) had exactly that on the boards
    # it reads while the mode ran, not before or after: Aerosmith 104/104, Avengers 121/121, Guardians
    # 112/112, Iron Maiden 112/114, Mando 92/92, Rush 151/151 (its expressive-lighting strip past bank 0
    # is not in the plane), Stranger Things 92/92, Sword of Rage, and Batman 121/125 once the runtime dropped
    # the four ids past its 179 counted lights instead of every lamp - each with three named inserts at grey
    "aerosmith_le-1.15", "batman-1.13", "guardians_le-1.14", "mando_le-1.44", "rush_le-1.18",
    "avengers_infinity_le-1.09", "sword_of_rage_le-1.18", "iron_maiden_le-1.16",
    "stranger_things_le-1.12",
    # PAD-420 2026-10-07 (lights/lights_job.sh, stock card, hidden, muted): a mode file's light_all ff00ff held every
    # insert the port names; the shim's LED view had every addressed insert magenta while it ran and none before:
    #   aerosmith-1.16: 12/12 RGB, 68/68 single
    #   aerosmith_le-1.16: 18/18 RGB, 74/74 single
    #   deadpool_le-1.16: 7/7 RGB, 80/80 single
    #   dungeons_and_dragons_le-1.10: 36/36 RGB, 54/54 single
    #   dungeons_and_dragons_pro-1.10: 36/36 RGB, 54/54 single
    #   guardians-1.15: 10/10 RGB, 75/75 single
    #   iron_maiden_le-1.18: 42/42 RGB, 150/150 single
    "aerosmith-1.16",
    "aerosmith_le-1.16",
    "deadpool_le-1.16",
    "dungeons_and_dragons_le-1.10",
    "dungeons_and_dragons_pro-1.10",
    "guardians-1.15",
    "iron_maiden_le-1.18",
    # PAD-420 2026-10-07 (lights/lights_job.sh, stock card, hidden, muted): a mode file's light_all ff00ff held every
    # insert the port names; the shim's LED view had every addressed insert magenta while it ran and none before:
    #   guardians_le-1.15: 76/76 RGB, 39/39 single
    #   iron_maiden_pro-1.18: 16/16 RGB, 138/138 single
    #   james_bond_pro-1.06: 10/10 RGB, 78/78 single
    #   jurassic_park_pro-1.16: 9/9 RGB, 76/76 single
    #   star_wars_le-1.31: 15/15 RGB, 85/85 single
    "guardians_le-1.15",
    "iron_maiden_pro-1.18",
    "james_bond_pro-1.06",
    "jurassic_park_pro-1.16",
    "star_wars_le-1.31",
    # PAD-420 2026-10-07 (lights/lights_job.sh, stock card, hidden, muted): a mode file's light_all ff00ff held every
    # insert the port names; the shim's LED view had every addressed insert magenta while it ran and none before:
    #   star_wars_pro-1.31: 15/15 RGB, 82/82 single
    #   stranger_things-1.13: 8/8 RGB, 78/78 single
    #   stranger_things_le-1.13: 8/8 RGB, 78/78 single
    #   sword_of_rage_le-1.19: 48/48 RGB, 102/102 single
    #   sword_of_rage_pro-1.19: 44/44 RGB, 84/84 single
    #   uncanny_xmen_pro-0.98: 15/15 RGB, 70/70 single
    #   venom_pro-1.07: 57/57 RGB, 70/70 single
    "star_wars_pro-1.31",
    "stranger_things-1.13",
    "stranger_things_le-1.13",
    "sword_of_rage_le-1.19",
    "sword_of_rage_pro-1.19",
    "uncanny_xmen_pro-0.98",
    "venom_pro-1.07",
    # PAD-420 2026-10-08, the same proof on Batman 66 1.14's new port (its 22 block lines in): 6/6 RGB, 82/82 single
    # (8 and 7 single lit before and after: the game's own)
    "batman-1.14",
    # PAD-420 2026-10-08 run 16, the ball launched and 15 s settled first: Munsters Pro 1.28 5/5 RGB, 60/60 single
    # (9 lit before and after: the game's own); light_shots lit its 4 tied RGB and 10 tied single inserts
    "munsters_pro-1.28",
    # PAD-420 2026-10-08 (lights/lights_job2.sh + judge2.py, stock card, hidden, muted): a mode file's light_all ff00ff held
    # every insert the port names; the shim's LED view had every readable playfield insert magenta while it ran and
    # none before, and light_shots held every tied insert cyan. The cabinet's own lighting (the expressive-lighting
    # strip on node 2, the speaker lights on node 7) took no colour of ours - only the game's own shows; they are
    # not inserts, as Rush 1.18's proof counted:
    #   rush_le-1.19: 17/17 RGB, 79/79 single; shots 16/16
    #   rush_pro-1.19: 17/17 RGB, 64/64 single; shots 14/14
    "rush_le-1.19",
    "rush_pro-1.19",
    # PAD-420 2026-10-08 (lights/lights_job3.sh with PAD_NB_TRACE=1, lights/busjudge.py; stock card, hidden, muted) -
    # judged on the NODE BUS, the observable item mode-leds proved Godzilla's lights on: the shim's LED view misses
    # the bulk frames these games send when a mode holds every insert (it showed King Kong Pro's shot inserts in
    # the game's blue while the wire had them in ours). Each frame to the insert boards decoded with leddecode;
    # light_all ff00ff held every playfield insert in magenta (single-colour ones lit) while it ran, not before
    # nor 1.5 s after; light_shots held every tied insert cyan and no untied one. The cabinet's own lighting
    # (expressive strip, speaker, topper) is no insert, as above:
    #   avengers_infinity_le-1.10: 50/50 RGB, 132/132 single; shots 18/18
    #   avengers_infinity_pro-1.10: 44/44 RGB, 132/132 single; shots 18/18
    #   foo_fighters_pro-1.04: 24/24 RGB, 64/64 single; shots 8/8
    #   john_wick_le-1.02: 8/8 RGB, 98/98 single; shots 8/8
    #   john_wick_pro-1.02: 8/8 RGB, 97/97 single; shots 7/7
    #   king_kong_pro-0.97: 9/9 RGB, 100/100 single; shots 9/9
    #   mando_le-1.45: 15/15 RGB, 65/65 single; shots 11/11
    #   mando_pro-1.45: 13/13 RGB, 56/56 single; shots 9/9
    "avengers_infinity_le-1.10",
    "avengers_infinity_pro-1.10",
    "foo_fighters_pro-1.04",
    "john_wick_le-1.02",
    "john_wick_pro-1.02",
    "king_kong_pro-0.97",
    "mando_le-1.45",
    "mando_pro-1.45",
    # PAD-420 2026-10-08 (lights/lights_job4.sh with PAD_NB_TRACE=1, past Guided Setup; stock card, hidden, muted): light_all
    # in the LED view AND on the node bus - 13/13 RGB magenta, 94/94 single lit, none before or after; light_shots on
    # the bus only (the LED view showed none: the bulk frames it misses), 6/6 tied RGB inserts cyan, no untied one
    "jaws_pro-1.02",
    # PAD-1283 2026-11-14 (the Spike 3 rig, slot 1, hidden, muted; the bridge's dump/padled): the Spike 3 card of Star
    # Wars ELG 1.10 with the 64-bit runtime - a mode file's light_insert held DEATH STAR (X2), LEFT OUTLANE and RAMP 6
    # blinking on the playfield board (board 8, indices 51 / 3 / 64) from its start to its end, LEFT OUTLANE and RAMP 6
    # dark before and after, DEATH STAR (X2) back to the game's own blink; light_all ff00ff held all 67 named inserts at
    # 255 for the whole 12 s (4 lit throughout before, 7 after); light_shots cyan blink blinked the three inserts tied to
    # the mode's scoring shots at 255 (TOP LANE LEFT and YODA MYSTERY dark before and after, LEFT LUKE ARROW the game's
    # own 192 blink before and after); the game's layer list (pm_lamp_layers) had the runtime's layer on top
    "star_wars_elg-1.10/spike3",
    # PAD-1555 2026-11-24 newbuild/lightsjob.sh + lightcheck.py (rigbatch, stock cards, hidden, muted; the King Kong LE
    # 0.97 control the same): a mode file's light_all ff00ff solid, 12 s; the shim's LED view copied before, 3 s and 8 s
    # in, 4 s after - every insert the port names that the rig's led_io places magenta (R >= 200, G <= 40, B >= 200) in
    # both copies while it ran, single-colour ones at >= 200; none before or after (Avengers Pro: 3 / 4 of the game's own)
    #   king_kong_le-1.00 / -1.01 / king_kong_pro-1.01: 8/8 RGB, 97/97 single
    #   avengers_infinity_pro-1.12: 22/22 RGB, 63/63 single
    #   metallica_spike-1.05: 18/18 RGB, 77/77 single
    #   dungeons_and_dragons_le-1.11 / _pro-1.11: 36/36 RGB, 50/50 single
    #   foo_fighters_le-1.05: 30/30 RGB, 74/74 single (its topper's TOPPER FRONT RAMI / TAYLOR / CHRIS are the cabinet's
    #   own lights, no inserts, as in the earlier proofs)
    "foo_fighters_le-1.05",
    #   foo_fighters_pro-1.05: 25/25 RGB, 65/65 single - once its port had the RGB OVERLORD line (REVISION 16; the first
    #   run left it dark: the port addressed only the single OVERLORD, twice)
    "foo_fighters_pro-1.05",
    #   avengers_infinity_le-1.12: 22/25 RGB, 62/62 single, our layer on top (255) - LEFT ORBIT, LEFT RAMP and POPS GEM
    #   stay the game's: 1.12 sets them itself (white before and through the mode, green after) past the light layers,
    #   where the 1.10 control (the same job, NB=1) held all 25 magenta, those three dark before and after - as
    #   Deadpool LE's arrows (23 of 30) above
    "avengers_infinity_le-1.12",
    "king_kong_le-1.00", "king_kong_le-1.01", "king_kong_pro-1.01", "avengers_infinity_pro-1.12", "metallica_spike-1.05",
    "dungeons_and_dragons_le-1.11", "dungeons_and_dragons_pro-1.11",
    # PAD-2505 2026-12-26 partsproof.sh (Spike 3 rig, stock cards, hidden, muted), read off the node boards' own bytes
    # (dump/padled): while the mode ran every named insert pulsed in its colour and the inserts at the lit shots
    # blinked in theirs (s3ties.py has which insert is at which shot); they went back to the game at its end
    "ac_dc_remastered-0.87/spike3", "fallout_le-0.83/spike3", "pokemon_le-0.88/spike3", "pokemon_pro-0.88/spike3",
    "star_wars_2025_le-0.98/spike3", "star_wars_2025_pro-0.98/spike3", "transformers_mtmte_le-1.00/spike3",
    "walking_dead_remastered_le-0.95/spike3",
))


def _lamp_route(port):
    """The port has the lamp layer and names inserts (what pm_lamp_all needs)."""
    sites, data, values = LAMP_NEEDS
    return (all(n in port["site"] for n in sites) and all(port["data"].get(n) for n in data)
            and all(n in port["value"] for n in values) and bool(port.get("lamp")))


def _lit_inserts(port):
    """How many of the port's named inserts the runtime would light for a shot that scores:
    `lamp` lines tied to a shot, when the port also has the lamp layer (LAMP_NEEDS); else 0."""
    sites, data, values = LAMP_NEEDS
    if not (all(n in port["site"] for n in sites) and all(port["data"].get(n) for n in data)
            and all(n in port["value"] for n in values)):
        return 0
    return sum(1 for _name, _ids, mask in port.get("lamp", ()) if mask)


def _named_inserts(port):
    """PAD-503: the names of the port's `lamp` lines, shot or not, in the port's order, when the port has the lamp
    layer (LAMP_NEEDS); else (). A name with a comma could not be named alone (pm_lamp_set takes a list)."""
    sites, data, values = LAMP_NEEDS
    if not (all(n in port["site"] for n in sites) and all(port["data"].get(n) for n in data)
            and all(n in port["value"] for n in values)):
        return ()
    out = []
    for name, _ids, _mask in port.get("lamp", ()):
        if name and "," not in name and name not in out:
            out.append(name)
    return tuple(out)


def _one_colour(port):
    """PAD-2521: the :func:`_named_inserts` whose every `lamp` line is ONE light (one id): the board gives it a level
    and no colour, so a block only turns it on or off."""
    rgb = {name for name, ids, _mask in port.get("lamp", ()) if sum(1 for i in ids if i) > 1}
    return tuple(n for n in _named_inserts(port) if n not in rgb)


def _white_shots(port):
    """PAD-733 (David: "For custom mode shots then, we should use shots that can be colored. Exceptions are for shots
    that are named on the screen"): the port's shots whose inserts are all ONE light (a `lamp` line with one id) - a
    mode's colour does not show on them, only a white light (Godzilla's Powerlines, Maser, Magna Grab). A shot no
    insert names is not one of them (nothing of it is lit)."""
    out = []
    for name, mask in port.get("shot", ()):
        lit = [ids for _n, ids, m in port.get("lamp", ()) if m & mask]
        if lit and all(sum(1 for i in ids if i) < 2 for ids in lit) and name not in out:
            out.append(name)
    return tuple(out)


def _game_modes(port):
    """PAD-363: ``((id, name, held off by default), ...)``, in id order: the game's own modes the port lets
    a mode keep from starting - a `site block_start_<id>` (with its `data block_obj_<id>` on a C++ title; a
    plain-C title's start is the mode's own), as pad_mode_runtime.c's block_arm hooks them, named by `text
    block_name_<id>`. PAD-398 (David, 2026-10-05: "when our custom modes start, we should ONLY be in those
    modes"): every one is held off by default, as the runtime does with a mode that lists none."""
    text = port["text"]
    out = []
    for site in port["site"]:
        tail = site[len("block_start_"):] if site.startswith("block_start_") else ""
        if tail.isdigit() and int(tail) < 128:
            i = int(tail)
            out.append((i, text.get("block_name_" + tail, "").strip() or "mode %d" % i, True))
    return tuple(sorted(out))


def _game_rules(port):
    """PAD-398: ``((n, name), ...)``, in number order: the game's rules - its features (Godzilla's Destruction
    Jackpot, building locks, bridge, cities...) - the port names (`site block_rule_<n>`, `text
    block_rule_name_<n>`, sdk/rule_lines.py). While a mode of ours blocks, each sees no shots, so nothing of
    the game's lights, locks, counts or awards, unless the mode keeps it counting (``keep_rules``)."""
    text = port["text"]
    out = []
    for site in port["site"]:
        tail = site[len("block_rule_"):] if site.startswith("block_rule_") else ""
        if tail.isdigit() and int(tail) < 32:
            out.append((int(tail), text.get("block_rule_name_" + tail, "").strip() or "rule %s" % tail))
    return tuple(sorted(out))


#: PAD-690: the internal switch shot a drain closes (Godzilla Premium/LE: the trough's six positions)
DRAIN_SHOT = "Trough"


def _internal_shots(port):
    """The port's code-only switch shots (`text internal_shots`), armed only through a switch site."""
    if not ("switch_edge" in port["site"] or any(s.startswith("switch_hit") for s in port["site"])):
        return set()
    names = {n for _sw, _m, n in port.get("switch", ())}
    return {n.strip() for n in port.get("text", {}).get("internal_shots", "").split(",") if n.strip()} & names


def _shots_with_switches(port):
    """``(shots, switch_shot_names)``: the port's `shot` lines, then each `switch` line's name that
    is not a shot already, as the runtime's port reader adds them. Switch lines count only when the
    port names a switch_edge or switch_hit site (the runtime arms them only through one)."""
    shots = list(port["shot"])
    names = []
    # PAD-416: `text internal_shots` names switch shots for code only (Godzilla Premium/LE's "Trough": a drain, the
    # moment it happens) - a mode's code asks for them by name; the tab does not offer them
    internal = {n.strip() for n in port.get("text", {}).get("internal_shots", "").split(",") if n.strip()}
    if "switch_edge" in port["site"] or any(s.startswith("switch_hit") for s in port["site"]):
        known = {n for n, _m in shots} | internal
        for _sw, mask, name in port.get("switch", ()):
            if name not in known:
                known.add(name)
                shots.append((name, mask))
                names.append(name)
    return tuple(shots), tuple(names)


def port_path(p):
    """The port file behind a profile, or "" when it has none."""
    if p.port.startswith(SPIKE3_PORT_PREFIX):          # PAD-1277: a shipped Spike 3 port
        from . import mode_runtime
        return os.path.join(mode_runtime.spike3_ports_dir(), p.port[len(SPIKE3_PORT_PREFIX):])
    return os.path.join(PORTS_DIR, p.port) if p.port else ""


#: PAD-363: the hand-written profile offers the game's modes its port lets a mode hold off, as a read port does
#: PAD-394: and its magnet, scoop and held coils, judged from the port as a read port's are
try:
    _port_115 = read_port(port_path(GODZILLA_PRO_1_15))
    _key_115, _label_115 = "godzilla_pro-1.15", "Godzilla Pro 1.15"
    GODZILLA_PRO_1_15 = replace(
        GODZILLA_PRO_1_15, game_modes=_game_modes(_port_115), game_rules=_game_rules(_port_115),
        own_game=own_game_sites(_port_115["site"]) and bool(_game_modes(_port_115)),   # PAD-1400
        flippers=all(n in _port_115["site"] for n in FLIPPER_SITES),                  # PAD-1406
        pop_bumpers=_pop_bumpers(_port_115)[0], no_pops=_pop_bumpers(_port_115)[1],   # PAD-2682
        slingshots=_slingshots(_port_115),   # PAD-2741
        magnet_shot=_magnet_shot_name(_port_115),
        held_coils=tuple((n, lab) for n, lab in _held_coils(_port_115) if (_key_115, n) in HELD_COILS_PROVEN),
        game_shows=_game_shows(_port_115),
        show_numbers=_show_numbers(_port_115),               # PAD-1476
        show_lit=_show_lit(_port_115),
        show_reeled=_show_reeled(_port_115),
        show_hangs=_show_hangs(_port_115),
        roster=_roster("godzilla_pro", _port_115) if not _roster_cannot(_key_115, _label_115, _port_115) else (),
        roster_counts=bool(_port_115 and "battle_stop" in _port_115["site"]),   # PAD-706: not on Pro 1.15
        places=_places(_port_115) if not _place_cannot(_key_115, _label_115, _port_115) else (),   # PAD-710
        places_plain=_places_plain(_port_115) if _port_115 else (),         # PAD-2005
        done_modes=_done_modes(_port_115) if not _done_cannot(_key_115, _label_115, _port_115) else (),   # PAD-747
        follows=_follows(_port_115) if not _with_cannot(_key_115, _label_115, _port_115) else (),   # PAD-1537
        spare=_spare(_port_115, _key_115),                   # PAD-826
        absent=machine_absent("godzilla_pro"),
        cannot=tuple(c for c in GODZILLA_PRO_1_15.cannot
                     if c[0] not in ("magnet", "scoop", "coils", "shield", "building", "shaker", "shows", "roster",
                                     "challenge", "place", "done", "with"))
        + _place_cannot(_key_115, _label_115, _port_115) + _done_cannot(_key_115, _label_115, _port_115)
        + _with_cannot(_key_115, _label_115, _port_115)
        + _magnet_cannot(_key_115, _label_115, _port_115) + _scoop_cannot(_key_115, _label_115, _port_115)
        + _coils_cannot(_key_115, _label_115, _port_115) + _shield_cannot(_key_115, _label_115, _port_115)
        + _building_cannot(_key_115, _label_115, _port_115)
        + _roster_cannot(_key_115, _label_115, _port_115)
        + _challenge_cannot(_key_115, _label_115, _port_115)
        + _shows_cannot(_label_115, _port_115)
        + _shaker_cannot(_key_115, _label_115, _port_115)
        + tuple(_video_cannot(_key_115, _label_115, _port_115)),               # PAD-1672
        shakes=_shakes(_port_115), shake_max_ms=_shake_max_ms(_port_115))
except OSError:
    pass
PROFILES = {p.key: p for p in (GODZILLA_PRO_1_15,)}


_PROFILES_CACHE = {}


def profiles(ports_dir=None):
    """Every usable port in ``ports_dir`` as ``{key: profile}``, keyed ``<game>_<version>`` with
    the dots as underscores (``turtles_pro_1_59``). A file that is not a usable port is left
    out. By default every folder ports are read from: :data:`PORTS_DIR` (the shipped ports),
    then the ports derived on this machine (:func:`.mode_runtime.port_dirs`); a shipped port
    wins over a derived one of the same build, and the hand-written :data:`PROFILES` win over
    both (``GODZILLA_PRO_1_15``). Each folder is re-read when a port file in it changes.

    Only a port in :func:`_listed_ports` (``mode_runtime.port_paths``, the one list every
    lookup shares) is answered: a derived port no longer current (another drafting revision,
    a changed reference) is left out here exactly as ``port_file`` and ``find_port`` leave it
    out."""
    if ports_dir is None:
        return dict(once("profiles", _all_profiles))    # the caller's own dict
    return _folder_profiles(ports_dir)


def _all_profiles():
    out = {}
    from . import mode_runtime
    listed = _listed_ports()
    for d in [x for x in mode_runtime.port_dirs()[1:] if os.path.abspath(x) != os.path.abspath(PORTS_DIR)]:
        out.update({k: p for k, p in _folder_profiles(d).items() if _is_listed(p, listed)})
    out.update({k: p for k, p in _folder_profiles(PORTS_DIR).items() if _is_listed(p, listed)})
    out.update({k: p for k, p in _folder_profiles(mode_runtime.spike3_ports_dir()).items()
                if _is_listed(p, listed)})          # PAD-1277: keyed apart (SPIKE3_KEY)
    out.update(PROFILES)
    return out


def _folder_profiles(d):
    """{key: profile} of every usable port in one folder, cached until a file in it changes."""
    try:
        # one listing carries the times (on Windows), not a stat per port
        with os.scandir(d) as it:
            times = {e.name: e.stat().st_mtime for e in it if e.name.endswith(".port")}
        names = sorted(times)
        stamp = tuple((n, times[n]) for n in names)
    except OSError:
        names, stamp = [], ()
    cached = _PROFILES_CACHE.get(d)
    if cached is not None and cached[0] == stamp:
        return dict(cached[1])
    out = {}
    for n in names:
        try:
            p = profile_from_port(os.path.join(d, n))
        except ModeProjectError:
            continue
        out[p.key] = p
    _PROFILES_CACHE[d] = (stamp, out)
    return dict(out)


def version_key(version):
    """``1.16.0`` / ``1.16`` / ``1_16_0`` -> ``(1, 16)``; a patch level other than 0 is kept
    (``1.15.1`` never passes for ``1.15``). THE ONE version comparison of the mode family:
    a card's index name, a profile's port version, a port file's name and the Emulate
    card's title all go through here, so ``jaws_le`` 1.02 on the card and ``1.02`` in the
    port's name are the same build (as ints, not as strings). Empty or unreadable -> ``()``.
    """
    parts = [int(x) for x in re.findall(r"\d+", str(version or ""))]
    while len(parts) > 2 and parts[-1] == 0:
        parts.pop()
    return tuple(parts)


#: The old private name, kept for callers that still say it.
_version_key = version_key


def profile_for_card(game_dir, version, ports_dir=None, arch="arm"):
    """The profile for a card of ``game_dir`` (``turtles_pro``) at ``version``
    (``1.59.0`` or ``1.59``), or None when no port is for that build. ``arch`` is the card's
    machine (:func:`card_arch`; PAD-1277): a Spike 3 card of a build Spike 2 also has (Star
    Wars ELG 1.10) takes its Spike 3 port's profile, never the Spike 2 one."""
    game, want = (game_dir or "").lower(), _version_key(version)
    if not game or not want:
        return None
    for p in profiles(ports_dir).values():
        if p.game_dir == game and _version_key(p.version) == want and p.arch == arch:
            return p
    if ports_dir is None:
        # a port derived on this machine or found by a card's read: the Modes tab, Write
        # and Try it all resolve a card's port here, so they agree on it
        for p in _machine_profiles().values():
            if p.game_dir == game and _version_key(p.version) == want and p.arch == arch:
                return p
    return None


#: card_arch()'s answers, by (path, size, mtime)
_CARD_ARCH = {}


def card_arch(image):
    """``"a64"`` when ``image`` is a Spike 3 card, else ``"arm"``. A card on this computer is
    told by its partition table (a few sectors, read once per file); one that is not (moved,
    deleted) by Stern's name for it: ``..._spike3.Release...`` or ``....sdcard-secure.raw``."""
    if not image:
        return "arm"
    try:
        k = _probe_key(image)
    except OSError:
        n = file_name(image).lower()
        return "a64" if ("_spike3." in n or n.endswith(".sdcard-secure.raw")) else "arm"
    got = _CARD_ARCH.get(k)
    if got is None:
        from . import spike3
        got = _CARD_ARCH[k] = "a64" if spike3.is_spike3_card(image) else "arm"  # parity: dispatch, each era has its own CPU architecture
    return got


#: The tab's message for a card whose title and version have no port.
NO_PORT_HELP = ("Modes of your own can't be made for %s yet: the app has not found in its "
                "program how to run them.")
#: The details behind a no-port sentence, for a tooltip (what a person who writes C can do).
NO_PORT_DETAILS = ("A mode of your own needs to know where this game build keeps the functions "
                   "it calls (a port). tools/spike2_emu/modes/sdk/MODE_SDK.md, section "
                   "\"Making a port for another game or version\", says how to find them by "
                   "hand; a new port file shows up here by itself.")
#: What still works on a card with no port, when the game's own modes were read.
NO_PORT_STILL = "You can still change the timers and awards of its own modes (in the list)."

#: The family's one sentence for a call made with no project open: Try it, Write's set,
#: a new code mode and an example all say this, so the person reads the same fix each time.
NO_PROJECT_HELP = ("Open or extract a card project first (Extract tab). Modes are saved in "
                   "it.")

#: What each runtime name a port could not place IS, in words (:func:`no_port_words`).
_PORT_NEED_WORDS = {
    "tick": "the game's tick",
    "shot_dispatch": "where the game hands out its shots",
    "shots": "the game's shots",
    "ball_end": "the end of a ball",
    "score_add": "how the game adds points",
    "score_add32": "how the game adds points",
    "cur_player": "which player is up",
    "scores": "the players' scores",
    "scores32": "the players' scores",
    "hook_dispatch": "the game's event bus",
    # the words port_derive's PortResult.missing already uses (its _WORDS)
    "its tick": "the game's tick",
    "its shot dispatch": "where the game hands out its shots",
    "its end of ball": "the end of a ball",
    "its score function": "how the game adds points",
    "its current player": "which player is up",
    "its scores": "the players' scores",
    "its shots": "the game's shots",
    "a port that could be derived": "what a mode needs",
    "a port that passes its check": "what a mode needs",
}

#: The contract's placeholder for "nothing was tried yet" (port_derive's first version)
_NO_PORT_PLACEHOLDER = "no port for this build"


def no_port_words(label, missing=()):
    """Why modes cannot be made for the build ``label``: what its port could not place
    (``missing``, from :class:`.port_derive.PortResult`) in words, else
    :data:`NO_PORT_HELP`."""
    said = []
    for m in missing or ():
        m = str(m or "").strip()
        if not m or m == _NO_PORT_PLACEHOLDER:
            continue
        w = _PORT_NEED_WORDS.get(m, m.replace("_", " ") if re.match(r"^[a-z0-9_]+$", m) else m)
        if w.startswith("a reference port"):
            return ("Modes of your own can't be made for %s yet: the app knows no game built the "
                    "same way to work it out from." % label)
        if w not in said:
            said.append(w)
    if not said:
        return NO_PORT_HELP % label
    what = said[0] if len(said) == 1 else ", ".join(said[:-1]) + " and " + said[-1]
    return ("Modes of your own can't be made for %s yet: the app could not find %s in its "
            "program." % (label, what))


#: The tab's words for a project that names no card: which game a mode is for comes from
#: the card, and there is no default game.
NO_CARD_HELP = ("This project names no card, so the app does not know which game its modes "
                "are for. Extract a card into it (Extract tab), or pick the card under "
                "\"Try it on\" below.")

_CARD_NAME = re.compile(r"^([A-Za-z0-9]+(?:_[A-Za-z0-9]+)*)-(\d+)_(\d+)_(\d+)")


def file_name(path):
    """The last part of a path written on Windows or anywhere else (a project made on one
    system records its card's path in that system's form)."""
    return (path or "").replace("\\", "/").rsplit("/", 1)[-1]


def card_from_name(name):
    """``(game_dir, version)`` from Stern's own card or index naming
    (``godzilla_le-1_16_0_spike2.Release.8G.sdcard.raw`` -> ``godzilla_le``, ``1.16.0``),
    else ``(None, None)``."""
    m = _CARD_NAME.match(file_name(name))
    if not m:
        return None, None
    return m.group(1).lower(), "%s.%s.%s" % (m.group(2), m.group(3), m.group(4))


@dataclass(frozen=True)
class ProjectCard:
    """Which card a project is for."""
    image: str            # the card image the project names
    game_dir: str         # "" = not known yet: a renamed card, see probe_card_title
    version: str          # "1.59.0"; "" = not known
    source: str           # where the answer came from, for the tab to say

    def label(self):
        return ("%s %s" % (self.game_dir, self.version)).strip()


_PROBED = {}


def _probe_key(image):
    st = os.stat(image)
    return os.path.normcase(os.path.abspath(image)), st.st_size, int(st.st_mtime)


def probed_card_title(image):
    """The cached :func:`probe_card_title` answer for ``image``, or None if not probed."""
    try:
        return _PROBED.get(_probe_key(image))
    except OSError:
        return None


def probe_card_title(image):
    """``(game_dir, version)`` read from the card's own ``/spk/index/<game>-<version>.sidx``
    name (it survives a renamed file), else ``(None, None)``. It OPENS THE IMAGE: call it
    off the UI thread. The answer is cached per file size and time."""
    try:
        key = _probe_key(image)
    except OSError:
        return None, None
    if key in _PROBED:
        return _PROBED[key]
    answer = (None, None)
    try:
        from .explorer import CardImage
        with CardImage(image) as card:
            parts = sorted((p for p in card.partitions() if p.browsable),
                           key=lambda p: p.size, reverse=True)
            for part in parts:
                try:
                    entries = card.list_dir(part.index, "/spk/index")
                except Exception:
                    continue
                from .info import index_entries_name
                game, version = card_from_name(index_entries_name(entries))     # PAD-1100
                if game:
                    answer = (game, version)
                if answer[0]:
                    break
    except Exception:
        answer = (None, None)
    _PROBED[key] = answer
    return answer


def known_game_dir(game):
    """Is ``game`` (``uncanny_xmen_le``) a game directory the app knows: one a port is
    shipped or was worked out for, or a Spike 2 title of :data:`.games.GAME_DB`? Reads
    folder listings only."""
    game = (game or "").lower()
    if not game:
        return False
    from .games import GAME_DB
    if any(game == k or game.startswith(k + "_") for k in GAME_DB):
        return True
    dirs = [PORTS_DIR, os.path.join(PORTS_DIR, "spike3")]     # PAD-1369: a Spike 3-only title (Fallout LE, ...) too
    try:
        from . import mode_runtime
        dirs += list(mode_runtime.port_dirs())
    except Exception:                                       # noqa: BLE001 - the shipped list still answers
        pass
    for d in dirs:
        try:
            names = os.listdir(d)
        except OSError:
            continue
        if any(n.lower().startswith(game + "-") and n.lower().endswith(".port") for n in names):
            return True
    return any(p.game_dir == game for p in _REMEMBERED.values())


def _name_game(image):
    """PAD-720: ``card_from_name(image)``, unless the name is not to be trusted: a card file
    renamed in Stern's form after its own build (``Silentcorp_Animated_Series_Xmen_LE-0_98_0
    ...raw``) parses, but names a game no card has. When that file is on this computer, the
    card's own index decides instead (:func:`probe_card_title`), so ``(None, None)``."""
    game, version = card_from_name(image)
    if game and not known_game_dir(game) and os.path.isfile(image):
        probed = probed_card_title(image)
        if probed is None or probed[0]:
            return None, None          # not read yet, or the index names the real game
    return game, version


def _card_by_name_or_probe(image, exact="", source_from_record=False):
    """A :class:`ProjectCard` for *image* without opening it: its Stern name, else what
    :func:`probe_card_title` has already read of it, else ``game_dir`` "" until a probe.
    A Stern-formed name of a game the app does not know waits for the probe (PAD-720)."""
    game, version = _name_game(image)
    if game:
        if exact and source_from_record:
            return ProjectCard(image, game, exact, "the extract's record of the card")
        return ProjectCard(image, game, version, "the card's file name")
    probed = probed_card_title(image)
    if probed and probed[0]:
        return ProjectCard(image, probed[0], exact or probed[1], "the card's own index")
    return ProjectCard(image, "", exact, "")


def project_card(project):
    """Which card ``project`` was made from, or None when it names none (a bare folder:
    the tab then knows no game, :data:`NO_CARD_HELP`). Reads what the project records,
    never the image.

    THE EXTRACT'S RECORD WINS. ``.extract_source.json`` names the card every offset in the
    project was measured on (and the ``card_version`` read from that card's own index), so
    it is the answer whenever it is there - even when its file name does not parse (a
    renamed card): then ``game_dir`` is "" until :func:`probe_card_title` has read the
    card's index, off the UI thread (:func:`project_profile` with ``probe=True``). Before
    2026-09-22 a renamed record lost to the ``.pinproj`` anchor's stock image or Write
    original when one of those parsed, and a set could be prepared for a card the project
    was never measured on. The anchor's paths are read only when the record is absent.

    PAD-623: a card whose game cannot be read - its file is not on this computer any more
    (moved or deleted), or its own index was read and named no game - takes the game the
    project's saved modes were made for (:func:`modes_title`), so the tab still knows it."""
    return once(("project card", str(project)), lambda: _card_or_made_for(project))


def _card_or_made_for(project):
    card = _project_card(project)
    if card is None or card.game_dir or not card.image:
        return card
    if os.path.isfile(card.image) and probed_card_title(card.image) != (None, None):
        return card                    # not read yet: the probe answers first
    made_for = modes_title(project)
    if made_for is None:
        return card
    return ProjectCard(card.image, made_for.game_dir, made_for.version,
                       MODES_TITLE_SOURCE if not os.path.isfile(card.image)
                       else MODES_TITLE_UNREAD)


def heal_card_record(project, card, game, version):
    """PAD-1100: put right a project whose extract recorded another build than its card is.

    Before PAD-1100 the extract of a compact multi-boot card (both games in p3, the second
    under ``img1/``) could record the SECOND image's index (Brombomb's GZ 1.16 + Heisei card
    became godzilla_pro 1.13), and Load modes / Copy to then asked for a port of that build.
    ``game``/``version`` are what a read of the card's own primary index found (the Modes tab's
    title read of ``card``, :func:`project_card`'s answer for ``project``). When ``card`` is the
    card the extract recorded and names another build, the record is corrected: its
    ``card_version``, and its stock stamp's index name, with the stamp's verdict dropped (it
    was about the other image). Returns True when it changed the record."""
    from ...core import extract_source
    if card is None or not game or not version or not card.image:
        return False
    if card.game_dir == game and version_key(card.version) == version_key(version):
        return False
    rec = extract_source.read_extract_source(project) or {}
    recorded = rec.get("input_path") or ""
    if not recorded or os.path.normcase(os.path.abspath(recorded)) != os.path.normcase(
            os.path.abspath(card.image)):
        return False                  # not the extract's card (a Try it on card, the anchor's)
    extra = {"card_version": version}
    stock = rec.get("stock")
    if card.game_dir != game and not isinstance(stock, dict):
        return False                  # the game comes from the card's name: nothing here to fix
    if isinstance(stock, dict):
        name = "%s-%s.sidx" % (game, "_".join(version.split(".")))
        if stock.get("sidx") != name:
            extra["stock"] = {"sidx": name, "status": "unknown", "label": "", "text": ""}
    extract_source.amend_extract_source(project, **extra)
    look_again()
    return True


#: PAD-720: where :func:`project_card` found the game when the extract recorded the card's index
INDEX_SOURCE = "the card's own index"
#: PAD-623: where :func:`project_card` found the game when the card file is gone
MODES_TITLE_SOURCE = "the game this project's modes were made for; the card file is not there"
#: ... and when the card is there but its index names no game
MODES_TITLE_UNREAD = "the game this project's modes were made for; the card names none"


def modes_title(project):
    """PAD-623: the :class:`TitleProfile` every saved mode in ``project`` names as its game
    (a mode.json's ``title``, a code or blocks mode's assets.json ``title`` when that is a
    game this app has modes for - there it may also be the mode's screen title), or None
    when none names one, or two name different games. Reads the modes' small files only."""
    found = {}
    d = modes_dir(project)
    try:
        names = sorted(os.listdir(d))
    except OSError:
        return None
    for slug in names:
        for fname in (MODE_FILE, "assets.json"):
            try:
                with open(os.path.join(d, slug, fname), "r", encoding="utf-8") as f:
                    key = (json.load(f) or {}).get("title")
            except (OSError, ValueError, AttributeError):
                continue
            if not isinstance(key, str) or not key.strip():
                continue
            try:
                prof = profile(key.strip())
            except ModeProjectError:
                continue
            found[prof.key] = prof
    return next(iter(found.values())) if len(found) == 1 else None


def _project_card(project):
    if not project or not os.path.isdir(project):
        return None
    from ...core import extract_source, project_file
    rec = extract_source.read_extract_source(project) or {}
    exact = rec.get("card_version") or ""
    recorded = rec.get("input_path") or rec.get("input_name")
    stock = rec.get("stock")
    sidx = stock.get("sidx") if isinstance(stock, dict) else ""
    game, version = card_from_name(sidx) if isinstance(sidx, str) and sidx else (None, None)
    if recorded and game:
        # PAD-720: the extract read the card's own index (its .sidx name), and that names the
        # game whatever the file is called, and wherever the file is now
        return ProjectCard(str(recorded), game, exact or version, INDEX_SOURCE)
    if recorded:
        return _card_by_name_or_probe(str(recorded), exact, source_from_record=True)
    images = []
    if project_file.has_anchor(project):
        try:
            data = project_file.load_anchor(project)
        except (OSError, ValueError):
            data = {}
        paths = data.get("paths") or {}
        images += [data.get("stock_image") or "", paths.get("write_original") or "",
                   paths.get("extract_input") or ""]
    images = [str(i) for i in images if i]
    if not images:
        return None
    for image in images:
        game, version = _name_game(image)
        if game:
            return ProjectCard(image, game, version, "the card's file name")
    return _card_by_name_or_probe(images[0])


def project_cards(project, try_on=None):
    """``(made_for, try_on)``: the two card ROLES of a Try it (feature/emulate-prepare).

    *made_for* is the card the project's modes and edits were measured on
    (:func:`project_card`: the extract's record first, probed when its name does not
    parse, the anchor's paths only when the record is absent) - the card a set is
    PREPARED FROM. *try_on* is the image to boot, always the path handed in (the live
    Emulate card, never the anchor's lagging copy), as a :class:`ProjectCard` with its
    game and version from its Stern name or an earlier probe, else "" until probed; None
    when no path was given. Neither opens an image, so this can run on the UI thread."""
    made_for = project_card(project)
    run = _card_by_name_or_probe(str(try_on)) if try_on else None
    return made_for, run


def project_profile(project, probe=False):
    """``(card, profile)``: the card ``project`` was made from (:func:`project_card`) and
    the profile of that build's port. ``card`` is None for a project that names no card,
    and ``card.game_dir`` is "" when which game it is cannot be read; in both cases
    ``profile`` is None and each mode keeps the title it was made for. A card whose build
    has no port also gives ``profile`` None (see :data:`NO_PORT_HELP`). ``probe=True``
    reads a renamed card's own index first: it OPENS THE IMAGE, so never on the UI
    thread (a build calls it this way)."""
    card = project_card(project)
    if (probe and card is not None and not card.game_dir and card.image
            and os.path.isfile(card.image)):
        probe_card_title(card.image)
        look_again()                                    # the index names the game now
        card = project_card(project)
    if card is None or not card.game_dir:
        return card, None
    return card, profile_for_card(card.game_dir, card.version, arch=card_arch(card.image))


# ---- a mode, as the person authors it ----------------------------------------------
CLIP_KINDS = ("none", "title", "file")
CLIP_WHEN = ("start", "end")
#: PAD-314: a mode started by shots made in ORDER (``starts_on "sequence"``): how many at least and
#: at most (mode_file.c's SEQ_MAX)
SEQUENCE_MIN, SEQUENCE_MAX = 2, 8
#: PAD-314: ``end_shot`` meaning every playfield shot that is not one of the mode's own (the shots
#: that score, and in a multiball the shot that adds a ball and the one the balls come on); the
#: cabinet buttons are never "other". Bracketed so it can never be a port's shot name.
END_SHOT_OTHERS = "(any shot that does not score)"


@dataclass
class ModeSpec:
    """Everything a person decides about a mode. Field names are the JSON keys."""
    name: str = "NEW MODE"
    # A mode.json with no "title" was saved before item 148, when Godzilla Pro 1.15 was the
    # only title, so that is what a missing title means. Never a default for a NEW mode:
    # the tab makes each one with its card's title (blank_spec / examples_for).
    title: str = GODZILLA_PRO_1_15.key
    start_shot: str = "Maser target"
    start_count: int = 3
    # PAD-518: up to START_OR_MAX more shots whose hits count toward start_count with start_shot's, all together
    # (three pop bumpers, 120 hits between them); [] = start_shot alone
    start_or: list = field(default_factory=list)
    seconds: int = 30
    scoring_shots: list = field(default_factory=lambda: ["Left ramp", "Right ramp"])
    award: int = 1000000
    # the screen: a panel of our own over the game (item 131)
    screen: bool = True
    screen_title: str = ""               # "" = the mode's name
    screen_art: str = ""                 # a PNG in the mode folder; "" = a generated panel
    panel_color: str = "#146e28"
    title_color: str = "#ffe600"
    # PAD-323: where the screen goes, as laid out in the Scenes editor ({} = placed automatically;
    # mode_assets.LAYOUT_KEYS: x, y, scale, words_x, words_y, words_scale, order)
    screen_layout: dict = field(default_factory=dict)
    # the clip: played full screen on the game's video surface (item 132)
    clip: str = "none"                   # none | title | file
    clip_title: str = ""                 # "" = the mode's name
    clip_file: str = ""                  # a video in the mode folder
    clip_seconds: float = 4.0
    clip_when: str = "start"             # start | end
    # the sound
    countdown: bool = True               # the game's own voice: 10 s, then 5..1
    end_sound: str = ""                  # a WAV in the mode folder; "" = the game's time-up call
    # the lights: the game's own light runner (item 125)
    lights: bool = True
    light_color: str = "#00ff00"
    light_on_raw: str = ""               # Advanced: a whole light command instead
    light_off_raw: str = ""
    # the mode's own sounds beyond its end call (item 150): WAVs in the mode folder, each
    # carried by a stock request the game never plays (mode_sounds.py)
    sound_start: str = ""                # played when the mode starts; "" = none
    sound_shot: str = ""                 # played on scoring shots; "" = none
    sound_shot_every: int = 1            # ... on every Nth scoring shot
    music: str = ""                      # looped under the mode, stopped when it ends; "" = none
    # PAD-1637: a file of its own for MUSIC MODE 2.. for any of the four: {"music": {"2": "music_music_mode_2.wav"}},
    # WAVs in the mode folder, each on a carrier of its own; a music mode with none plays the one above
    sound_modes: dict = field(default_factory=dict)
    # cut from a film (item 142): WHERE a cut came from, never the film itself. The cut is
    # the mode's clip_file / end_sound / screen_art as usual; these only name the film and
    # the span, so the tab can say what was cut from where. Never in the runtime file.
    clip_source: str = ""                # the film the clip was cut from; "" = not a film cut
    clip_from: float = 0.0               # seconds into that film
    clip_length: float = 0.0             # seconds
    sound_source: str = ""               # the film the end sound was cut from
    sound_from: float = 0.0
    sound_length: float = 0.0
    art_source: str = ""                 # the film the screen's picture is a frame of
    art_from: float = 0.0                # that frame's time, in seconds
    clip_crop: str = ""                  # letterbox | fill: how the clip was cut, so the dialog reopens on it
    art_crop: str = ""                   # letterbox | fill: how the picture was cut
    # stacking (item 140): may it start while the game's own battle or multiball runs?
    stack: bool = True
    # PAD-363: what it does about the game's own modes. "stack": runs beside them (its screen steps aside);
    # "give_way": starts only while none runs, and one beginning ends it; "block": as give_way, and while it
    # runs the game's modes in block_modes (the title's game_modes ids; [] = every one the port names)
    # cannot start. Never a multiball (game_mode_blocks.py). PAD-398 (David, 2026-10-05: "when our custom
    # modes start, we should ONLY be in those modes unless explicitly noted"): "block" is the default, and
    # while it blocks every rule of the game's (its features: game_rules) sees no shots but the ones named in
    # keep_rules, so none of the game's jackpots, locks or multiballs light or count. PAD-1400: "own_game": the
    # mode IS the game - it starts with each game, runs through every ball and player and ends with the game,
    # holding off the game's modes as "block" does, and the game's own rules are switched off underneath it
    game_modes: str = "block"
    # PAD-1401: with my other modes - one at a time (False: the base), or over them as a layer at layer_priority
    # (0-255), the ones under it waiting (layer_pause), the shots its alone (layer_shots), inside one of my modes
    # (inside: its name; it starts only while that one runs and ends with it)
    layer: bool = False
    layer_priority: int = 10
    layer_pause: bool = False
    layer_shots: bool = False
    inside: str = ""
    block_modes: list = field(default_factory=list)
    keep_rules: list = field(default_factory=list)   # PAD-398: names from the title's game_rules
    # item 141, the Advanced section: every other parameter the runtime has
    award_ladder: str = "rising"         # rising: the Nth shot pays N x; fixed: every shot x 1
    shot_award: list = field(default_factory=list)   # [[shot name, points]]: pays instead of award
    end_shot: object = ""                # what ends the mode early: "" = nothing; a shot name; PAD-314: a
    #                                      LIST of shot names (any of them), or END_SHOT_OTHERS (any
    #                                      playfield shot that is not the mode's own)
    clip_both: dict = field(default_factory=dict)    # {} = one clip; else a second clip at the
    #                                      other end: {clip: same|title|file, title, file, seconds}
    callout_at: list = field(default_factory=list)   # [[seconds left, callout id]], on top of
    #                                      the countdown's own
    restore_after: int = 6               # seconds the screen stays up after the mode ends
    # what starts and ends it (item 147): "shot" (start_shot x start_count), "event <name>" or
    # "sequence" (PAD-314: start_sequence made in order); "drain" (its clock or the ball ending),
    # "clock" (its clock only) or "event <name>"
    starts_on: str = "shot"
    ends_on: str = "drain"
    #: keys a newer editor wrote that this one does not know - kept, never dropped
    extra: dict = field(default_factory=dict)
    # how often it can start (item 139): kept PER PLAYER by mode.so
    starts: object = "unlimited"         # unlimited | once_per_game | once_per_ball | N (1..99 a game)
    cooldown: int = 0                    # seconds after it ends before it can start again; 0 = none
    # item 157: the mode on the game's DISPLAY and on the playfield's INSERTS (MODE_SDK.md
    # "Display priority", "Lights: named inserts"); both write nothing at their defaults
    priority: int = 0                    # display priority 1-255 while it runs; 0 = none (180 a mode's)
    light_shots: str = ""                # "" = off; "#rrggbb": the inserts of every shot that scores
    light_shots_pattern: str = "blink"   # solid | blink | pulse | chase
    # item 167: a multiball of the mode's own (MODE_SDK.md "A multiball of your own"): when it starts
    # the game serves balls until `balls` are in play, with its own ball save; the mode ends when one
    # ball is left (its clock still counts when `seconds` is not 0). A shot may add a ball.
    multiball: bool = False
    balls: int = 3                       # 2-6 in play together (cut to what the machine has)
    ball_save: int = 10                  # seconds a drained ball comes back for, 0-60
    add_ball_shot: str = ""              # a shot that puts one more ball in play; "" = none
    add_ball_max: int = 1                # ... up to this many times a run, 1-6
    # PAD-225: a ball save when it starts, with no multiball: a drained ball is served back for this many
    # seconds (1-60), through the game's own ball saver; 0 = none. A multiball uses its own ball_save.
    start_ball_save: int = 0
    # PAD-228: the balls come on this shot while the mode runs (the Action button: "press it now for a
    # multiball"), not when it starts; its clock is the window to hit it. "" = when it starts
    multiball_on_shot: str = ""
    # PAD-227: more than one thing to meet before it starts (MODE_PARAMETERS.md `trigger_also`, `after`)
    start_also: list = field(default_factory=list)   # [[shot name, count]]: hit these too, in one ball
    after: str = ""                      # another mode's NAME: starts only once that one has run; "" = none
    after_when: str = "game"             # ball | game: ... this ball, or this game
    # PAD-314: with starts_on "sequence", the shots to make in THIS order, in one ball (2-8 names;
    # MODE_PARAMETERS.md `trigger_seq`). A shot of the sequence made out of turn starts the player
    # over; sequence_reset_any makes every other playfield shot do so too (`trigger_seq_reset`)
    start_sequence: list = field(default_factory=list)
    sequence_reset_any: bool = False
    # PAD-381: while it runs, every hit of the shot the magnet sits at (the profile's magnet_shot: on Godzilla
    # the Godzilla target), the one that starts it included, holds the ball on the magnet this many ms
    # (MAGNET_MIN_MS..MAGNET_MAX_MS; the runtime's own limits still apply); 0 = never
    magnet_ms: int = 0
    # PAD-381: while it runs, a ball that settles in the scoop is held there this many ms more once the game
    # is done with it (SCOOP_MIN_MS..SCOOP_MAX_MS), then the game kicks it out as always; 0 = never
    scoop_hold_ms: int = 0
    # PAD-381: other mechanisms held like the magnet: [[coil name, ms, shot]] - the shot "" holds once as the mode
    # starts, a shot name on every hit of it while the mode runs (the profile's held_coils names the coils)
    coil_holds: list = field(default_factory=list)
    # PAD-392: while it runs the shield targets face the player (Godzilla Premium/LE's platform turns 1.5 s after it
    # starts, is kept there, and turns back when it ends) - only while the game's own shield feature sees no shots
    shield: bool = False
    # PAD-589: Godzilla Premium/LE's building to one of the game's own floors (BUILDING_FLOORS: 1-3; 0 = left alone),
    # as it starts or on every hit of building_shot; the runtime puts it back where it was when the mode ends
    building_floor: int = 0
    building_shot: str = ""
    # PAD-589: with starts_on "battle", the slot of the game's battle selection (the profile's roster) the mode takes:
    # picking it there starts the mode instead of that battle; -1 = none
    roster_slot: int = -1
    # PAD-707: with it, the mode is a monster on MORE KAIJU, the list of monsters behind that slot (picking the slot
    # opens the list's own selection screen; picking the mode there starts it), not the slot's battle itself
    roster_more: bool = False
    # PAD-615: with starts_on "challenge", the game's challenge (the profile's challenges, menu order) the mode takes the
    # place of; CHALLENGE_NEW: a challenge of its own on the game's start menu, under its name (round 2)
    # place of: a Player Challenge game with that pick starts the mode at its ball's start instead; -1 = none
    challenge: int = -1
    # PAD-643: with starts_on "challenge", who launches its ball and when: 0 the runtime, once the mode's start clip is
    # over; -1 the player; a number of ms after the mode starts
    challenge_launch: int = 0
    # PAD-710: with starts_on "game_mode", the game's own mode (the profile's places: its id) the mode runs in the place
    # of: when the game starts that mode, this one starts instead and, where the game's framework is known, counts as
    # it; -1 = none
    place_mode: int = -1
    # PAD-747: with starts_on "completed", the mode starts once the player has completed done_count of the game's own
    # modes in a game - the ones in done_modes (the profile's done_modes: their ids), [] = any of them
    done_count: int = 4
    done_modes: list = field(default_factory=list)
    # PAD-1537: with starts_on "with_game", the game's own mode (the profile's follows: its id) the mode runs with: it
    # starts as the game starts that mode and ends as the game's mode ends - its start clip and sound are that mode's
    # intro, its end clip and sound its outro; -1 = none
    with_mode: int = -1
    # PAD-2107: with starts_on "select", the mode's start shot (counted as usual) opens MODE SELECT, a chooser drawn
    # on the screen that lists every mode starting on select whose count that shot met: the flippers move, Action
    # or Start picks, and the one picked starts. This is the chooser's title ("" = SELECT_TITLE); the first mode
    # listed gives it
    select_title: str = ""
    # PAD-414: the cabinet's shaker: [[when, what, strength, shot]] - when "start", "shot" (on every hit of `shot` while it
    # runs) or "end" (left to run out after the end); what is a time in ms at `strength` (0 hard .. 3 soft) or the
    # name of one of the game's own shakes (the profile's shakes; strength then unused). Up to SHAKES_MAX
    shakes: list = field(default_factory=list)
    # PAD-2074: the game's toys moved by their own commands - [[toy, move, when, shot]]: toy and move are the
    # profile's toys' (Pokemon's Meowth balloon: down, up), when "start", "shot" (every hit of `shot` while it runs)
    # or "end"; shot "" unless when is "shot". Up to TOY_MOVES_MAX. The runtime puts the toy back as it ends
    toy_moves: list = field(default_factory=list)
    # PAD-1479: online co-op counts - [[when, count, amount, shot]]: when "start", "shot" (every hit of `shot` while it
    # runs), "won" (its end shot made, or its clock run out when it has none) or "end"; amount added to the online
    # count `count` (online_coop.count_problem) in the game's report. shot "" unless when is "shot". Up to ONLINE_MAX
    online: list = field(default_factory=list)
    # PAD-418: the game's own light show at its start and at its end, by the port's name for it (the profile's
    # game_shows); "" = none. The end's is skipped when the ball is ending (the game stops every show of its own then)
    show_start: str = ""
    show_end: str = ""
    # PAD-642: and on each hit of a shot that scores (James Bond's lit-shot flash, as the game's own modes answer a lit
    # shot); it takes the place of the shot's white flash
    show_hit: str = ""
    # PAD-436: the game's own mini-wizard instead of a mode of its own, by the port's name for it (the profile's
    # game_wizards); "" = none. When it would start, the player is handed the game's mode - lit for the game's start
    # shot ("light") or started at once ("start") - and nothing of this mode's own runs (its clock, shots, screen,
    # lights, sounds and points are not used)
    game_wizard: str = ""
    wizard_how: str = "light"
    # PAD-396: the mode on the title's OTHER models (the Pro beside the Premium/LE): {model word: {field: value}}
    # of MODEL_FIELDS, as the mode last was on that model, put back when it goes back (:func:`port_model`)
    models: dict = field(default_factory=dict)
    # PAD-396: MODEL_FIELDS as the last port to this model made them, so an edit made since can be told from it
    ported: dict = field(default_factory=dict)

    # ---- JSON ----------------------------------------------------------------
    def to_json(self):
        out = {"format": FORMAT}
        for f in fields(self):
            if f.name != "extra":
                out[f.name] = getattr(self, f.name)
        for k, v in self.extra.items():
            out.setdefault(k, v)
        return out

    @classmethod
    def from_json(cls, data):
        if not isinstance(data, dict):
            raise ModeProjectError("a mode file holds a JSON object")
        if int(data.get("format", 1)) > FORMAT:
            raise ModeProjectError("this mode was saved by a newer version of the app")
        known = {f.name for f in fields(cls)} - {"extra"}
        spec = cls()
        for k, v in data.items():
            if k == "format":
                continue
            if k in known:
                setattr(spec, k, v)
            else:
                spec.extra[k] = v
        _normalize_starts(spec)
        return spec


# ---- the project folder ------------------------------------------------------------
def slugify(name):
    s = re.sub(r"[^a-z0-9]+", "_", (name or "").lower()).strip("_")
    return s or "mode"


def modes_dir(project):
    return os.path.join(project, MODES_DIRNAME)


def mode_folder(project, slug):
    return os.path.join(modes_dir(project), slug)


def list_modes(project):
    """``[(slug, ModeSpec)]`` for every mode in the project, in slug order - which is
    also the slot order a build gives them. A folder whose mode.json does not load is
    skipped, and named in the second return value rather than hidden."""
    found, broken = [], []
    d = modes_dir(project)
    try:
        names = sorted(os.listdir(d))
    except OSError:
        return found, broken
    for slug in names:
        path = os.path.join(d, slug, MODE_FILE)
        if not os.path.isfile(path):
            continue
        try:
            found.append((slug, load(path)))
        except (OSError, ValueError) as e:
            broken.append((slug, str(e)))
    return found, broken


def load(path):
    with open(path, "r", encoding="utf-8") as f:
        return ModeSpec.from_json(json.load(f))


def save(project, slug, spec):
    folder = mode_folder(project, slug)
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, MODE_FILE)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        json.dump(spec.to_json(), f, indent=2)
        f.write("\n")
    # a reader holding mode.json open (OneDrive, antivirus, the indexer)
    # makes a bare os.replace fail on Windows, and the save is lost
    from ...core.audio_slots import replace_with_retry
    replace_with_retry(tmp, path)
    return path


def new_mode(project, name=None, spec=None):
    """Create a mode: a blank one with valid defaults, or a COPY of ``spec`` (an example).
    ``name`` overrides the spec's. Returns (slug, spec)."""
    existing = {s for s, _ in list_modes(project)[0]}
    if len(existing) >= MAX_MODES:
        raise ModeProjectError("a card holds at most %d modes" % MAX_MODES)
    spec = ModeSpec(name=name or "NEW MODE") if spec is None else ModeSpec.from_json(spec.to_json())
    if name:
        spec.name = name
    base = slugify(spec.name)
    slug, n = base, 2
    while slug in existing or os.path.exists(mode_folder(project, slug)):
        slug, n = "%s_%d" % (base, n), n + 1
    save(project, slug, spec)
    return slug, spec


# ---- modes for any ported title (item 148) --------------------------------------------
def _switch_off_what_it_cannot(spec, p):
    """Turn off the parts ``p`` cannot do, so a new mode starts buildable and honest."""
    if not p.can("screen"):
        spec.screen = False
    if not p.can("clip"):
        spec.clip = "none"
    if not p.can("lights"):
        spec.lights = False
    if not p.can("countdown"):
        spec.countdown = False
    if not p.can("multiball"):
        spec.multiball = False
    if not p.can("ball_save"):
        spec.start_ball_save = 0
    if not p.can("magnet"):
        spec.magnet_ms = 0
    if not p.can("scoop"):
        spec.scoop_hold_ms = 0
    if not p.can("coils"):
        spec.coil_holds = []
    if not p.can("shield"):
        spec.shield = False
    if not p.can("building"):
        spec.building_floor, spec.building_shot = 0, ""
    if not p.can("roster") and starts_on_battle(spec):
        spec.starts_on, spec.roster_slot = "shot", -1
    if starts_on_challenge(spec) and (not p.can("challenge")
                                      or (spec.challenge == CHALLENGE_NEW and not getattr(p, "challenge_menu", 0))):
        spec.starts_on, spec.challenge = "shot", -1
    if starts_on_place(spec) and not p.can("place"):                 # PAD-710
        spec.starts_on, spec.place_mode = "shot", -1
    if starts_on_done(spec) and not p.can("done"):                   # PAD-747
        spec.starts_on = "shot"
    if starts_on_with(spec) and not p.can("with"):                   # PAD-1537
        spec.starts_on, spec.with_mode = "shot", -1
    if starts_on_select(spec) and not p.can("screen"):              # PAD-2107: the chooser is drawn on the screen
        spec.starts_on = "shot"
    if not p.can("shaker"):
        spec.shakes = []
    spec.toy_moves = _toy_moves_kept(spec.toy_moves, p)     # PAD-2074
    if not p.can("shows"):
        spec.show_start = spec.show_end = spec.show_hit = ""
    if not p.can("wizard"):
        spec.game_wizard = ""
    return spec


def start_shots_taken(project):
    """PAD-666: the shots the project's modes already start on, as a set: a form mode's start shot and the shots
    counted with it (``start_or``, ``start_also``, ``start_sequence``), and the shots a blocks mode watches while
    it is not running or lights itself at. A new mode starts on a shot of none of these when the game has one."""
    taken = set()
    for _slug, spec in list_modes(project)[0] if project else ():
        if (starts_on_event(spec) or starts_on_battle(spec) or starts_on_challenge(spec) or starts_on_place(spec)
                or starts_on_done(spec) or starts_on_with(spec)):
            continue
        shots = (spec.start_sequence if starts_on_sequence(spec) else start_shots(spec)) or []
        taken.update(s for s in shots if isinstance(s, str) and s)
        taken.update(s for s, _n in _also_rows(spec) or () if isinstance(s, str) and s)
    from . import block_modes as BM
    try:
        slugs = sorted(os.listdir(modes_dir(project))) if project else []
    except OSError:
        slugs = []
    for slug in slugs:
        if not BM.is_blocks(project, slug):
            continue
        try:
            program = BM.flat(BM.load(project, slug))
        except (OSError, BM.BlocksError):
            continue
        for script in program.get("scripts") or ():
            hat = script.get("hat") or {}
            if hat.get("kind") == "shot" and hat.get("when") == "idle" and hat.get("shot"):
                taken.add(hat["shot"])
            for b in BM._walk(script.get("do") or []):
                if b.get("op") == "light_mode" and b.get("shot"):
                    taken.add(b["shot"])
    return taken


def blank_spec(p, name="NEW MODE", taken=()):
    """A new mode for title ``p``, valid as it stands. On Godzilla Pro 1.15 it is exactly
    ``ModeSpec(name=name)``; elsewhere the port's example start shot starts it, two of its
    ramps (or its first shots) score, and the parts the title cannot do are off.
    ``taken`` (PAD-666): shots other modes of the project start on (:func:`start_shots_taken`);
    when the start shot is one, the first playfield shot of none of them that is not a ramp
    (the ramps score) starts it instead, else the first free one at all."""
    spec = ModeSpec(name=name, title=p.key)
    names = [n for n, _m in p.shots]
    if spec.start_shot not in names:
        spec.start_shot = p.example_start_shot if p.example_start_shot in names else names[0]
    if spec.start_shot in taken:
        free = [n for n in playfield_shots(p) if n not in taken]
        spec.start_shot = next((n for n in free if not n.lower().endswith("ramp")),
                               free[0] if free else spec.start_shot)
    if not all(s in names for s in spec.scoring_shots) or spec.start_shot in spec.scoring_shots:
        ramps = [n for n in names if n.lower().endswith("ramp") and n != spec.start_shot]
        others = [n for n in names if n not in ramps and n != spec.start_shot]
        spec.scoring_shots = (ramps + others)[:2]
    return _switch_off_what_it_cannot(spec, p)


def examples_for(p):
    """The ready-made modes for title ``p``, as ``[(name, ModeSpec)]``: one starter on every title, TARGET RUSH,
    built from the port's example start shot (PAD-691: no title has examples of its own)."""
    spec = blank_spec(p, "TARGET RUSH")
    return [(spec.name, spec)]


#: The model suffixes a Spike 2 game dir carries: the title behind ``godzilla_pro`` and
#: ``godzilla_le`` is ``godzilla``. ``james_bond_60th_le`` and ``james_bond_le`` stay two
#: titles, as do ``star_wars_le`` and ``star_wars_elg``, ``jurassic_park_le`` and
#: ``jurassic_park_the_pin``: only a model word comes off.
MODEL_SUFFIXES = ("_pro", "_le", "_premium", "_prem")


def title_family(game_dir):
    """The title behind a build's game dir with its model taken off (``turtles_pro`` and
    ``turtles_le`` -> ``turtles``), so the builds of one game can be told from another
    game's. A game dir with no model word is its own family (``beatles``, ``batman``)."""
    g = (game_dir or "").lower().strip()
    for s in MODEL_SUFFIXES:
        if g.endswith(s) and len(g) > len(s):
            return g[:-len(s)]
    return g


def family_of_key(key):
    """:func:`title_family` of a profile key (``godzilla_le_1_16`` -> ``godzilla``): a key
    is the game dir and the version with its dots as underscores, so the version comes off
    first. Answers for a title whose port this machine no longer has, too."""
    return title_family(re.sub(r"(_\d+)+$", "", _key_build(key)))


def same_title(a, b):
    """Are profiles ``a`` and ``b`` builds of ONE title - another version, or the Pro beside
    the Premium/LE? Such builds number their calls alike: every callout the Pro and LE ports
    of Godzilla 1.16, TMNT 1.59 and Led Zeppelin 1.22 measured has the same id on both, as
    do Godzilla Pro 1.15 and 1.16, so a callout id typed on one is kept on the other
    (:func:`retarget`). Another title's id is some other sound, and is dropped."""
    return title_family(a.game_dir) == title_family(b.game_dir)


def retarget(spec, p):
    """``spec`` for title ``p``: a COPY whose shots are matched by NAME. Returns
    ``(copy, dropped)``, ``dropped`` being the shot names ``p`` does not have. A start
    shot it lacks becomes the port's example start shot; the parts the title cannot do
    are left as they are (the tab greys them and a build leaves them out)."""
    out = ModeSpec.from_json(spec.to_json())
    names = [n for n, _m in p.shots]
    dropped = []
    model_port = _port_model(out, spec.title, p)      # PAD-396: the Pro beside the Premium/LE
    if out.start_shot not in names:
        if out.start_shot:
            dropped.append(out.start_shot)
        out.start_shot = p.example_start_shot if p.example_start_shot in names else names[0]
    dropped += [s for s in out.scoring_shots if s not in names]
    out.scoring_shots = [s for s in out.scoring_shots if s in names]
    if isinstance(out.start_or, list):               # PAD-518: matched by name, as the start shot
        dropped += [s for s in out.start_or if isinstance(s, str) and s not in names and s not in dropped]
        out.start_or = [s for s in out.start_or if s in names and s != out.start_shot]
    if isinstance(out.start_also, list):             # PAD-227: matched by name, as the start shot
        kept = []
        for row in out.start_also:
            shot = row[0] if isinstance(row, (list, tuple)) and len(row) == 2 else None
            if isinstance(shot, str) and shot not in names:
                dropped.append(shot)
                continue
            kept.append(row)
        out.start_also = kept
    if isinstance(out.start_sequence, list):         # PAD-314: the shots in order, matched by name
        gone = [s for s in out.start_sequence if isinstance(s, str) and s not in names]
        dropped += [s for s in gone if s not in dropped]
        out.start_sequence = [s for s in out.start_sequence if s not in gone]
    _retarget_advanced(out, spec.title, p, names, dropped)
    out.title = p.key
    if model_port:
        out.ported = _model_fields(out)
    return out, dropped


# ---- PAD-396: the Pro beside the Premium/LE ---------------------------------------------
#: The parts of a mode that belong to ONE model of a title: its shots and the mechanisms it holds. A
#: mode taken to another model of its title keeps these as they were in ``models[<old model>]`` and
#: takes that model's own from ``models[<new model>]`` when it has been there before, else they are
#: matched (:func:`_port_model`). Everything else - the name, clock, points, screen, clip, sounds,
#: lights - is the same mode on every model.
MODEL_FIELDS = ("start_shot", "start_or", "start_also", "start_sequence", "scoring_shots", "shot_award", "end_shot",
                "add_ball_shot", "multiball_on_shot", "magnet_ms", "scoop_hold_ms", "coil_holds",
                "shield", "building_floor", "building_shot", "shakes", "show_start", "show_end", "show_hit",
                "game_wizard", "online", "toy_moves")
#: what each model word is called in the words
MODEL_WORDS = {"pro": "Pro", "le": "Premium/LE", "premium": "Premium", "prem": "Premium"}


def model_of_key(key):
    """The model word of a profile key (``godzilla_le_1_16`` -> ``le``, ``beatles_1_0`` -> ``""``)."""
    g = re.sub(r"(_\d+)+$", "", _key_build(key)).lower()
    for s in MODEL_SUFFIXES:
        if g.endswith(s) and len(g) > len(s):
            return s[1:]
    return ""


def model_word(key):
    """``Pro`` / ``Premium/LE`` for a profile key; "" for a title with one model."""
    m = model_of_key(key)
    return MODEL_WORDS.get(m, m.upper())


def other_model(old_key, p):
    """Is title ``p`` the same game as ``old_key`` on ANOTHER model (the Pro beside the Premium/LE)?"""
    a, b = model_of_key(old_key), model_of_key(p.key)
    return bool(a and b and a != b and family_of_key(old_key) == title_family(p.game_dir))


def _model_fields(spec):
    return {f: json.loads(json.dumps(getattr(spec, f))) for f in MODEL_FIELDS}


def shot_twin(name, src, p):
    """The shot of ``p`` that ``name`` (a shot of ``src``, the same game) is: ``name`` itself when ``p``
    has it, else ``p``'s one shot on the same switches (Godzilla's Premium "Shield ramp spinner" is the
    Pro's "Right spinner"; the Premium's centre shield target is the switch the Pro calls its right one).
    None when ``p`` has neither."""
    have = dict(p.shots)
    if name in have:
        return name
    mask = dict(src.shots).get(name) if src is not None else None
    if not mask:
        return None
    same = [n for n, m in p.shots if m == mask]
    return same[0] if len(same) == 1 else None


def _map_shots(spec, fn):
    """Every shot name ``spec`` holds, put through ``fn`` (a name -> a name), lists kept free of repeats."""
    def one(n):
        return fn(n) if isinstance(n, str) and n else n

    def uniq(xs):
        out = []
        for x in xs:
            if x not in out:
                out.append(x)
        return out

    spec.start_shot = one(spec.start_shot)
    if isinstance(spec.start_or, list):                # PAD-518
        spec.start_or = uniq([one(s) for s in spec.start_or])
    if isinstance(spec.scoring_shots, list):
        spec.scoring_shots = uniq([one(s) for s in spec.scoring_shots])
    if isinstance(spec.start_sequence, list):
        spec.start_sequence = [one(s) for s in spec.start_sequence]
    for key in ("start_also", "shot_award"):
        rows = getattr(spec, key)
        if isinstance(rows, list):
            setattr(spec, key, [[one(r[0]), r[1]] if isinstance(r, (list, tuple)) and len(r) == 2 else r
                                for r in rows])
    if isinstance(spec.end_shot, list):
        spec.end_shot = uniq([one(s) for s in spec.end_shot])
    elif spec.end_shot != END_SHOT_OTHERS:
        spec.end_shot = one(spec.end_shot)
    spec.add_ball_shot = one(spec.add_ball_shot)
    spec.multiball_on_shot = one(spec.multiball_on_shot)
    if isinstance(spec.coil_holds, list):              # PAD-621: [name, ms, shot] or [name, ms, shot, wait]
        spec.coil_holds = [[r[0], r[1], one(r[2])] + list(r[3:]) if isinstance(r, (list, tuple)) and len(r) in (3, 4)
                           else r for r in spec.coil_holds]
    if isinstance(spec.shakes, list):                  # PAD-414
        spec.shakes = [[r[0], r[1], r[2], one(r[3])] if isinstance(r, (list, tuple)) and len(r) == 4 else r
                       for r in spec.shakes]
    if isinstance(spec.toy_moves, list):               # PAD-2074
        spec.toy_moves = [[r[0], r[1], r[2], one(r[3]) if r[3] else r[3]] if isinstance(r, (list, tuple))
                          and len(r) == 4 else r for r in spec.toy_moves]
    if isinstance(spec.online, list):                  # PAD-1479
        spec.online = [[r[0], r[1], r[2], one(r[3]) if r[3] else r[3]] if isinstance(r, (list, tuple)) and len(r) == 4
                       else r for r in spec.online]
    spec.building_shot = one(spec.building_shot)       # PAD-589


def _port_model(out, old_key, p):
    """Match ``out`` (a copy of a mode of ``old_key``) to title ``p`` when ``p`` is the same game, before
    :func:`retarget` matches it by name. Any version or model of it: a shot ``p`` names otherwise is
    taken by its switches (:func:`shot_twin`). Another MODEL (PAD-396): ``out``'s :data:`MODEL_FIELDS`
    are kept in ``out.models`` under the old model, and the new model's own, when the mode was there
    before, come back; else the mechanisms ``p`` cannot hold are left out. Returns True for another
    model."""
    if old_key == p.key or family_of_key(old_key) != title_family(p.game_dir):
        return False
    try:
        src = profile(old_key)
    except ModeProjectError:
        src = None
    # a copy: ``out`` came from to_json/from_json, which share the dict with the mode it was made from
    out.models = json.loads(json.dumps(out.models)) if isinstance(out.models, dict) else {}
    port = other_model(old_key, p)
    if port:
        out.models[model_of_key(old_key)] = _model_fields(out)
        mine = out.models.pop(model_of_key(p.key), None)
        if isinstance(mine, dict):
            for f in MODEL_FIELDS:
                if f in mine:
                    setattr(out, f, json.loads(json.dumps(mine[f])))
            src = p                     # its own shots: nothing to match
    _map_shots(out, lambda n: shot_twin(n, src, p) or n)
    if port:
        held = dict(p.held_coils) if p.can("coils") else {}
        if isinstance(out.coil_holds, list):
            out.coil_holds = [r for r in out.coil_holds
                              if isinstance(r, (list, tuple)) and r and r[0] in held]
        if not p.can("magnet"):
            out.magnet_ms = 0
        if not p.can("scoop"):
            out.scoop_hold_ms = 0
        if not p.can("shield"):
            out.shield = False
        if not p.can("building"):
            out.building_floor, out.building_shot = 0, ""
        if not p.can("shaker"):
            out.shakes = []
        out.toy_moves = _toy_moves_kept(out.toy_moves, p)   # PAD-2074
    return port


def port_words(old, new, p):
    """What taking ``old`` to title ``p`` did for the model (PAD-396), as phrases for
    :func:`retarget_words`: its own version for ``p`` put back, the shots it calls by another name there,
    the mechanisms ``p`` does not have; and that its old model's version is kept. [] for the same model,
    or when nothing differs."""
    if not other_model(old.title, p):
        return []
    was, now = model_word(old.title), p.label
    kept = "its %s shots and mechanisms are kept in the mode for when it goes back" % was
    try:
        src = profile(old.title)
    except ModeProjectError:
        src = None
    seen, twin = [], ModeSpec.from_json(json.loads(json.dumps(old.to_json())))
    _map_shots(twin, lambda n: seen.append(n) or shot_twin(n, src, p) or n)
    if isinstance(old.models, dict) and isinstance(old.models.get(model_of_key(p.key)), dict)             and _model_fields(new) != _model_fields(twin):
        return ["it takes back its own shots and mechanisms for %s, as you left them there" % now, kept]
    words = []
    for n in seen:
        line = "%s is %s on %s" % (n, shot_twin(n, src, p), now)
        if shot_twin(n, src, p) not in (None, n) and line not in words:
            words.append(line)
    held = dict(p.held_coils) if p.can("coils") else {}
    names = dict(getattr(src, "held_coils", ()) or ())
    gone = []
    for r in old.coil_holds if isinstance(old.coil_holds, list) else ():
        if isinstance(r, (list, tuple)) and r and r[0] not in held:
            label = "the " + names.get(r[0], str(r[0]))
            if label not in gone:
                gone.append(label)
    if _int_or_none(old.magnet_ms) and not new.magnet_ms:
        gone.append("the magnet")
    if _int_or_none(old.scoop_hold_ms) and not new.scoop_hold_ms:
        gone.append("the scoop")
    if old.shield is True and not new.shield:
        gone.append("the shield platform")
    if _int_or_none(old.building_floor) and not _int_or_none(new.building_floor):
        gone.append("the building")
    if old.shakes and not new.shakes:
        gone.append("the shaker")
    shows = [show_words(s) for s in dict.fromkeys((old.show_start, old.show_end, old.show_hit))
             if isinstance(s, str) and s and s not in (new.show_start, new.show_end, new.show_hit)]
    if gone:
        words.append("%s does not hold %s, so %s left out there" % (
            now, " or ".join(gone), "it is" if len(gone) == 1 else "they are"))
    if shows:                                        # PAD-418
        words.append("%s does not have the light show%s %s, so %s left out there" % (
            now, "" if len(shows) == 1 else "s", " or ".join(shows), "it is" if len(shows) == 1 else "they are"))
    wizard = old.game_wizard if isinstance(old.game_wizard, str) and old.game_wizard != new.game_wizard else ""
    if wizard:                                       # PAD-436
        words.append("%s does not have the mini-wizard %s, so there it is a mode of its own again" % (now, wizard))
    if gone or shows or wizard:
        words.append(kept)
    return words


#: how :func:`retarget` names a callout it dropped, in its ``dropped`` list
CALLOUT_DROPPED = "callout %s"


def dropped_callouts(dropped):
    """The callout entries (``"callout 1291"``) of a :func:`retarget` ``dropped`` list."""
    return [d for d in dropped if isinstance(d, str) and d.startswith(CALLOUT_DROPPED % "")]


def _retarget_advanced(out, old_key, p, names, dropped):
    """Item 141's Advanced fields for title ``p``, matched as :func:`retarget` matches the
    shots (family sweep, 2026-09-17). A per-shot award or an early-ending shot on a shot
    ``p`` lacks is dropped and its name added to ``dropped``: the form cannot show it, so
    kept it would block every build until the file was edited by hand. A callout id made
    on ANOTHER title is a number in that game's sound table, so it is kept only where it is
    a callout both titles measured under the same name (:func:`callout_choices`: Godzilla's
    "Ten seconds left" 1291 is 1387 on Jaws); any other id is dropped as ``"callout <id>"``
    - unless the two builds are ONE title (:func:`same_title`: another version, or the Pro
    beside the Premium/LE), whose sound table numbers its calls alike: then it is kept as it
    is. A row that is not ``[seconds, id]`` is left for :func:`validate` to name."""
    if isinstance(out.shot_award, list):
        kept = []
        for row in out.shot_award:
            shot = row[0] if isinstance(row, (list, tuple)) and len(row) == 2 else None
            if isinstance(shot, str) and shot not in names:
                if shot not in dropped:
                    dropped.append(shot)
                continue
            kept.append(row)
        out.shot_award = kept
    if isinstance(out.end_shot, list):                  # PAD-314: any of these shots, matched by name
        gone = [s for s in out.end_shot if isinstance(s, str) and s not in names]
        dropped += [s for s in gone if s not in dropped]
        out.end_shot = [s for s in out.end_shot if s not in gone]
    elif isinstance(out.end_shot, str) and out.end_shot and out.end_shot not in names \
            and out.end_shot != END_SHOT_OTHERS:        # PAD-314: "any other shot" names no shot
        if out.end_shot not in dropped:
            dropped.append(out.end_shot)
        out.end_shot = ""
    if isinstance(out.add_ball_shot, str) and out.add_ball_shot and out.add_ball_shot not in names:
        if out.add_ball_shot not in dropped:                # item 167
            dropped.append(out.add_ball_shot)
        out.add_ball_shot = ""
    if isinstance(out.multiball_on_shot, str) and out.multiball_on_shot and out.multiball_on_shot not in names:
        if out.multiball_on_shot not in dropped:            # PAD-228
            dropped.append(out.multiball_on_shot)
        out.multiball_on_shot = ""
    if old_key != p.key and isinstance(out.block_modes, list) and out.block_modes:
        # PAD-363: an id is a number in THAT game's mode table, so the list is matched by name
        try:
            was = {i: name for i, name, _on in profile(old_key).game_modes}
        except ModeProjectError:
            was = {}
        now = {}
        for i, name, _on in getattr(p, "game_modes", ()):
            now.setdefault(name, []).append(i)
        out.block_modes = sorted({j for i in out.block_modes if isinstance(i, int) for j in now.get(was.get(i), ())})
    if old_key != p.key and ((isinstance(out.done_modes, list) and out.done_modes) or starts_on_place(out)
                             or starts_on_with(out)):
        # PAD-747: the game's modes completed, and PAD-710's place, are numbers in THAT game's table: matched by name
        try:
            was_p = profile(old_key)
        except ModeProjectError:
            was_p = None
        was_names = {i: name for i, name, _on in getattr(was_p, "game_modes", ())} if was_p is not None else {}
        now_ids = {}
        for i, name, _on in getattr(p, "game_modes", ()):
            now_ids.setdefault(name, []).append(i)
        if isinstance(out.done_modes, list) and out.done_modes:
            was_done = {i: name for i, name in getattr(was_p, "done_modes", ())} if was_p is not None else {}
            now_done = {}
            for i, name in getattr(p, "done_modes", ()):
                now_done.setdefault(name, []).append(i)
            mapped = sorted({j for i in out.done_modes if isinstance(i, int) for j in now_done.get(was_done.get(i), ())})
            if mapped:                               # none there: kept, and the checks say so (never "any of them")
                out.done_modes = mapped
        n = _int_or_none(out.place_mode)
        if starts_on_place(out) and n is not None and was_names.get(n) in now_ids:
            out.place_mode = now_ids[was_names[n]][0]
        n = _int_or_none(getattr(out, "with_mode", -1))                   # PAD-1537: the same, by its name
        if starts_on_with(out) and n is not None and was_names.get(n) in now_ids:
            out.with_mode = now_ids[was_names[n]][0]
    if old_key != p.key and isinstance(out.keep_rules, list) and out.keep_rules:
        # PAD-398: kept by name; a feature the other game does not have is dropped
        have = {name for _n, name in getattr(p, "game_rules", ())}
        out.keep_rules = [r for r in out.keep_rules if r in have]
    if old_key != p.key:
        # PAD-418: a light show is the game's own, asked for by name: one the other game does not name is dropped.
        # PAD-1476: one asked for by the game's own number is that build's alone (another build numbers its own)
        have = {name for name, _k, _s in getattr(p, "game_shows", ())}
        for f in ("show_start", "show_end", "show_hit"):
            if isinstance(getattr(out, f), str) and (getattr(out, f) not in have or show_number(getattr(out, f))):
                setattr(out, f, "")
        # PAD-436: so is a mini-wizard
        if isinstance(out.game_wizard, str) and out.game_wizard not in {n for n, _f in getattr(p, "game_wizards", ())}:
            out.game_wizard = ""
    if old_key == p.key or not isinstance(out.callout_at, list):
        return
    try:
        old = profile(old_key)
    except ModeProjectError:
        old = None
    was = {n: label for label, n in callout_choices(old) if n} if old is not None else {}
    now = {label: n for label, n in callout_choices(p) if n}
    family = family_of_key(old_key) == title_family(p.game_dir)
    kept = []
    for row in out.callout_at:
        cid = _int_or_none(row[1]) if isinstance(row, (list, tuple)) and len(row) == 2 else None
        if cid is None:
            kept.append(row)
        elif was.get(cid) in now:
            new = now[was[cid]]
            kept.append(row if new == cid else [row[0], new])
        elif family:
            kept.append(row)            # the same game's sound table: the id is the same call
        else:
            dropped.append(CALLOUT_DROPPED % cid)
    out.callout_at = kept


def retarget_refusal(spec, dropped, p):
    """Why a build refuses ``spec`` on title ``p``, given :func:`retarget`'s ``dropped``."""
    calls = dropped_callouts(dropped)
    shots = [d for d in dropped if d not in calls]
    words = []
    if shots:
        words.append("names %s, which %s does not have" % (", ".join(shots), p.label))
    if calls:
        words.append("plays %s, %s on %s" % (
            ", ".join(calls), "a sound number of another game and no callout measured"
            if len(calls) == 1 else "sound numbers of another game and no callouts measured",
            p.label))
    return "%s %s: open it in the Modes tab and pick %s for this card." % (
        spec.name, " and ".join(words), "again" if calls else "its shots")


def retarget_words(old, new, dropped, p):
    """What :func:`retarget` changed taking ``old`` to title ``p`` (``new`` and ``dropped``
    are its returns), as one sentence for the person; "" when nothing changed. The Modes
    tab says it in its status line when a mode is opened on another card's project, and
    :func:`copy_modes` in its report."""
    words = port_words(old, new, p)                  # PAD-396
    if old.start_shot and new.start_shot != old.start_shot and old.start_shot in dropped:
        words.append("%s is not a shot on %s, so it starts on %s until you pick one" % (
            old.start_shot, p.label, new.start_shot))
    gone = [s for s in old.scoring_shots if s in dropped]
    if gone:
        words.append("%s %s not on %s, so %s left out of the shots that score" % (
            ", ".join(gone), "is" if len(gone) == 1 else "are", p.label,
            "it is" if len(gone) == 1 else "they are"))
    seq = old.start_sequence if isinstance(old.start_sequence, list) else []
    gone = sorted({s for s in seq if s in dropped}, key=seq.index)   # PAD-314
    if gone:
        words.append("%s %s not a shot on %s, so %s left out of the shots that start the mode in order" % (
            ", ".join(gone), "is" if len(gone) == 1 else "are", p.label,
            "it is" if len(gone) == 1 else "they are"))
    words += retarget_advanced_words(old, new, dropped, p)
    return "; ".join(words)


def retarget_advanced_words(old, new, dropped, p):
    """The Advanced part of :func:`retarget_words`: per-shot points and an early-ending shot
    on a shot the title lacks, callouts of another game left out, and the measured callouts
    that moved to the title's own ids."""
    words = []
    rows = old.shot_award if isinstance(old.shot_award, list) else []
    paid = []
    for row in rows:
        if (isinstance(row, (list, tuple)) and len(row) == 2 and row[0] in dropped
                and row[0] not in paid):
            paid.append(row[0])
    if paid:
        words.append("%s %s not on %s, so %s own points %s left out" % (
            ", ".join(paid), "is" if len(paid) == 1 else "are", p.label,
            "its" if len(paid) == 1 else "their", "are"))
    if isinstance(old.end_shot, str) and old.end_shot and not new.end_shot:
        words.append("%s is not on %s, so no shot ends the mode early until you pick one" % (
            old.end_shot, p.label))
    elif isinstance(old.end_shot, list):             # PAD-314: any of these shots
        gone = [s for s in old.end_shot if s in dropped]
        if gone:
            words.append("%s %s not on %s, so %s left out of the shots that end the mode early" % (
                ", ".join(gone), "is" if len(gone) == 1 else "are", p.label,
                "it is" if len(gone) == 1 else "they are"))
    calls = dropped_callouts(dropped)
    if calls:
        words.append("%s %s a sound number of another game and no callout measured on %s, "
                     "so %s left out" % (", ".join(calls), "is" if len(calls) == 1 else "are each",
                                          p.label, "it is" if len(calls) == 1 else "they are"))
    before = old.callout_at if isinstance(old.callout_at, list) else []
    moved = ["callout %s is %s" % (a[1], b[1]) for a, b in zip(
        [r for r in before if isinstance(r, (list, tuple)) and len(r) == 2
         and CALLOUT_DROPPED % _int_or_none(r[1]) not in calls],
        [r for r in new.callout_at if isinstance(r, (list, tuple)) and len(r) == 2])
        if _int_or_none(a[1]) != _int_or_none(b[1])]
    if moved:
        words.append("%s on %s, the same call" % (", ".join(moved), p.label))
    return words


# ---- copying modes to another card's project ----------------------------------------
#: What :func:`copy_modes` says became of each mode.
COPY_CARRIED = "carried"      # saved for the destination's card: it builds there as it is
COPY_TO_FIX = "to fix"        # copied as it was: open it there and pick what the card lacks
COPY_CODE = "code"            # a code mode, copied as it is
COPY_SKIPPED = "skipped"      # not copied; ``words`` says why


@dataclass
class CopiedMode:
    slug: str                 # in the project it came from
    name: str
    state: str                # one of the COPY_* words
    new_slug: str = ""        # in the destination; "" when it was not copied
    words: str = ""           # what changed on the way, or why it was not copied

    def line(self, label):
        """One line for the log: where it went, and what to do about it."""
        if self.state == COPY_SKIPPED:
            return "%s: not copied: %s" % (self.name, self.words)
        where = "%s -> modes/%s" % (self.name, self.new_slug)
        if self.state == COPY_CODE:
            return "%s: a code mode, copied as it is (%s)" % (where, self.words)
        if self.state == COPY_TO_FIX:
            return "%s: open it there and pick again: %s" % (where, self.words)
        return "%s: runs on %s as it is%s" % (where, label, "; " + self.words if self.words else "")

    def to_json(self):
        return {"slug": self.slug, "name": self.name, "state": self.state,
                "new_slug": self.new_slug, "words": self.words}


@dataclass
class CopyReport:
    src: str
    dest: str
    label: str                # the destination card's title, as its port names it
    modes: list = field(default_factory=list)

    def of(self, state):
        return [m for m in self.modes if m.state == state]

    def lines(self):
        return [m.line(self.label) for m in self.modes]

    def summary(self):
        """The words for a message box: the counts, then a line per mode."""
        copied = [m for m in self.modes if m.state != COPY_SKIPPED]
        parts = []
        n = len(self.of(COPY_CARRIED))
        if n:
            parts.append("%d run%s on %s as %s" % (n, "s" if n == 1 else "", self.label,
                                                  "it is" if n == 1 else "they are"))
        n = len(self.of(COPY_TO_FIX))
        if n:
            parts.append("%d need%s a look there: open %s in that project's Modes tab and pick "
                         "what %s lacks" % (n, "s" if n == 1 else "", "it" if n == 1 else "each",
                                             self.label))
        n = len(self.of(COPY_CODE))
        if n:
            parts.append("%d code mode%s copied as %s" % (n, "" if n == 1 else "s",
                                                          "it is" if n == 1 else "they are"))
        n = len(self.of(COPY_SKIPPED))
        if n:
            parts.append("%d not copied" % n)
        head = "Copied %d mode%s into %s for %s." % (len(copied), "" if len(copied) == 1 else "s",
                                                     self.dest, self.label)
        if parts:
            head += " " + "; ".join(parts) + "."
        return head + ("\n\n" + "\n".join(self.lines()) if self.modes else "")

    def to_json(self):
        return {"src": self.src, "dest": self.dest, "label": self.label,
                "modes": [m.to_json() for m in self.modes]}


def _free_slug(project, base, taken):
    """``base``, else ``base_2``, ``base_3``...: the first not in ``taken`` and not a folder
    under ``project``'s modes."""
    slug, n = base, 2
    while slug in taken or os.path.exists(mode_folder(project, slug)):
        slug, n = "%s_%d" % (base, n), n + 1
    return slug


def copy_modes(src, dest, slugs=None, replace=False):
    """Copy the modes of project ``src`` into project ``dest``, for the card ``dest`` was made
    from. Each mode goes as its whole folder (picture, clip and sounds too) and is matched
    to that card's title the way opening it there would be (:func:`retarget`: shots by
    NAME, callouts by role or within the title family). A mode that loses nothing is saved
    for the title, so it builds there as it is; one that names a shot the card lacks is
    copied as it was, so a build there keeps refusing it until it is opened and its shots
    picked - its words say which. A code mode (``modes/<slug>/<slug>.c``) is copied as it
    is. ``slugs`` picks some; None takes them all. Nothing in ``src`` changes. ``replace``
    (:func:`port_modes`) puts a mode over the one of its folder name already in ``dest``: True
    each one, else those of the folder names it holds (PAD-402).

    Returns a :class:`CopyReport`. Raises :class:`ModeProjectError` when ``dest`` is
    ``src`` itself, names no card, or is a card with no port."""
    src = os.path.normpath(str(src or ""))
    dest = os.path.normpath(str(dest or ""))
    for folder in (src, dest):
        if not folder or not os.path.isdir(folder):
            raise ModeProjectError("%s is not a folder" % (folder or "(no folder)"))
    if _norm_path(src) == _norm_path(dest):
        raise ModeProjectError("that is this project: Duplicate copies a mode within it")
    card, p = project_profile(dest)
    if card is None:
        raise ModeProjectError("%s names no card, so the app does not know which game its modes "
                               "would be for: extract a card into it first (Extract tab)." % dest)
    if not card.game_dir:
        raise ModeProjectError("the app has not read which game the card of %s is: open that "
                               "project in the Extract tab first." % dest)
    if p is None:
        raise ModeProjectError(NO_PORT_HELP % card.label())
    from . import code_modes as CM
    from . import video_mode_build as VMB
    found, broken = list_modes(src)
    specs, why_broken = dict(found), dict(broken)
    codes = CM.code_slugs(src)
    # PAD-1670: a video mode not built yet (video_mode.json, no C made from it) travels as its folder too
    videos = [s for s in VMB.video_slugs(src) if s not in codes]
    want = list(slugs) if slugs is not None else [s for s, _ in found] + codes + videos
    report = CopyReport(src=src, dest=dest, label=p.label)
    there = list_modes(dest)[0]
    taken = {s for s, _ in there} | set(CM.code_slugs(dest)) | set(VMB.video_slugs(dest))
    room = MAX_MODES - len(there)
    there_specs = dict(there)
    for slug in want:
        if slug in specs:
            spec = specs[slug]
            over = there_specs.get(slug) if _replaces(replace, slug) else None
            if over is not None:
                spec = _keep_their_model(spec, over, p)
            elif room <= 0:
                report.modes.append(CopiedMode(slug, spec.name, COPY_SKIPPED, words=(
                    "a card holds at most %d modes, and %s has them" % (MAX_MODES, dest))))
                continue
            new, dropped = retarget(spec, p)
            if over is not None:
                new_slug = slug
                shutil.rmtree(mode_folder(dest, slug))
            else:
                new_slug = _free_slug(dest, slug, taken)
                room -= 1
            shutil.copytree(mode_folder(src, slug), mode_folder(dest, new_slug))
            taken.add(new_slug)
            words = retarget_words(spec, new, dropped, p)
            if dropped:
                report.modes.append(CopiedMode(slug, spec.name, COPY_TO_FIX, new_slug, words))
            else:
                save(dest, new_slug, new)
                # PAD-432: every shot carried, but the card may still not build it (an event its game
                # does not report, a ball save it has not, a picture or clip the copy lacks)
                problems = validate(new, mode_folder(dest, new_slug))
                if problems:
                    words = "; ".join(w for w in (words, "a build there refuses it until then: "
                                                  + " ".join(problems)) if w)
                report.modes.append(CopiedMode(slug, spec.name, COPY_TO_FIX if problems else COPY_CARRIED,
                                               new_slug, words))
        elif slug in codes:
            try:
                name = CM.load(src, slug).name
            except (OSError, ValueError):
                name = slug.upper()
            if _replaces(replace, slug) and slug in CM.code_slugs(dest):
                new_slug = slug
                shutil.rmtree(mode_folder(dest, slug))
            else:
                new_slug = _free_slug(dest, slug, taken)
            shutil.copytree(mode_folder(src, slug), mode_folder(dest, new_slug))
            if new_slug != slug:
                # a code mode is modes/<slug>/<slug>.c: the file follows its folder's new name
                os.replace(os.path.join(mode_folder(dest, new_slug), slug + ".c"),
                           os.path.join(mode_folder(dest, new_slug), new_slug + ".c"))
                from . import block_modes as BM   # PAD-232: a blocks mode's C names its folder
                try:
                    BM.regenerate(dest, new_slug)
                except (OSError, ValueError):
                    pass                            # its old C, renamed, still builds
            taken.add(new_slug)
            report.modes.append(CopiedMode(slug, name, COPY_CODE, new_slug,
                                           "a build says if %s lacks a shot it names" % p.label))
        elif slug in videos:
            # PAD-1670: a video mode is the same game on any card that runs modes: its folder as it is (its
            # pictures, sounds and clips with it), not the build's generated files, which the next build makes
            name = video_title(mode_folder(src, slug)) or slug
            if _replaces(replace, slug) and os.path.isdir(mode_folder(dest, slug)):
                new_slug = slug
                shutil.rmtree(mode_folder(dest, slug))
            else:
                new_slug = _free_slug(dest, slug, taken)
            top = os.path.normcase(os.path.normpath(mode_folder(src, slug)))
            shutil.copytree(mode_folder(src, slug), mode_folder(dest, new_slug),
                            ignore=lambda d, names: [VMB.GEN_DIR] if (
                                os.path.normcase(os.path.normpath(d)) == top and VMB.GEN_DIR in names) else [])
            taken.add(new_slug)
            report.modes.append(CopiedMode(slug, name, COPY_CARRIED, new_slug,
                                           "a video mode: it plays the same on any card that runs modes"))
        elif slug in why_broken:
            report.modes.append(CopiedMode(slug, slug, COPY_SKIPPED,
                                           words="its mode file does not load: %s" % why_broken[slug]))
        else:
            report.modes.append(CopiedMode(slug, slug, COPY_SKIPPED,
                                           words="no mode called %s in %s" % (slug, src)))
    # PAD-2264: each copied mode keeps its folder of the list
    MG.carry(modes_dir(src), modes_dir(dest), {m.slug: m.new_slug for m in report.modes if m.new_slug})
    return report


def video_title(folder):
    """PAD-1670: a video mode's title, from its ``video_mode.json`` ("" when it has none or does not read)."""
    try:
        with open(os.path.join(folder, "video_mode.json"), encoding="utf-8") as f:
            t = json.load(f).get("title")
    except (OSError, ValueError, AttributeError):
        return ""
    return t.strip() if isinstance(t, str) else ""


def _replaces(replace, slug):
    return replace is True or (not isinstance(replace, bool) and slug in (replace or ()))


def _keep_their_model(spec, over, p):
    """PAD-396: ``spec``, about to be put over ``over`` (the mode of its name already in a project of
    title ``p``), carrying ``over``'s shots and mechanisms as its version for ``p`` when they are the
    person's own: changed since the last port made them, or never a port's. A port's, unchanged, is
    made again from ``spec``."""
    if not other_model(spec.title, p) or model_of_key(over.title) != model_of_key(p.key):
        return spec
    theirs = _model_fields(over)
    if over.ported and theirs == over.ported:
        return spec
    out = ModeSpec.from_json(json.loads(json.dumps(spec.to_json())))
    out.models = dict(out.models) if isinstance(out.models, dict) else {}
    out.models[model_of_key(p.key)] = theirs
    return out


def port_modes(src, dest, slugs=None):
    """One click from a card's project to its game's other model (PAD-396, "port to Pro"): every mode of
    ``src`` into ``dest`` as :func:`copy_modes` copies them, but a mode already in ``dest`` under its
    folder name is REPLACED - the port made before - keeping the shots and mechanisms set for ``dest``'s
    model there. So porting again after an edit carries the edit, and the other model's choices stay."""
    return copy_modes(src, dest, slugs, replace=True)


def port_replaces(src, dest):
    """The names of ``src``'s modes :func:`port_modes` would put over modes already in ``dest``."""
    from . import code_modes as CM
    there = {s for s, _ in list_modes(dest)[0]}
    codes_there = set(CM.code_slugs(dest))
    return ([sp.name for s, sp in list_modes(src)[0] if s in there]
            + [s.upper() for s in CM.code_slugs(src) if s in codes_there])


def port_targets(project, folders):
    """``[(folder, words, model)]``: of ``folders`` (the app's known projects), those whose card is this
    project's game on ANOTHER model, with words like ``Godzilla Pro 1.16 (GZ Pro)`` and the model's word
    (``Pro``, :func:`model_word`). Reads only the
    projects' own files; a folder gone or naming no card is left out."""
    try:
        card, p = project_profile(project)
    except Exception:                                   # noqa: BLE001
        return []
    if p is None:
        return []
    out, seen = [], {_norm_path(project)}
    for folder in folders or ():
        key = _norm_path(folder)
        if not folder or key in seen or not os.path.isdir(folder):
            continue
        seen.add(key)
        try:
            _c, q = project_profile(folder)
        except Exception:                               # noqa: BLE001
            continue
        if q is not None and other_model(p.key, q):
            out.append((folder, "%s (%s)" % (q.label, os.path.basename(os.path.normpath(folder))),
                        model_word(q.key)))
    return out


# ---- a file of modes to share or keep (PAD-281) --------------------------------------
SHARE_MANIFEST = "pad_modes.json"
SHARE_KIND = "pad-modes"
#: PAD-432: that file's name on a card a Write put modes on, beside ``mode.so``
CARD_BUNDLE = "pad_modes.zip"


def card_about(project):
    """PAD-432: ``{"title", "label", "card"}`` for the manifest of a file of ``project``'s modes:
    the title key and words of the card it was made from, and that card's file name. ``{}`` when
    the project names no card the app can read."""
    try:
        card, p = project_profile(project)
    except Exception:                                   # noqa: BLE001
        return {}
    out = {}
    if p is not None:
        out.update(title=p.key, label=p.label)
    if card is not None and card.image:
        out["card"] = os.path.basename(card.image)
    return out


#: PAD-432: the files of a mode folder that are its pictures, clips and sounds - what a file of
#: modes with a ``media_budget`` leaves out first (everything else is its settings and sources)
MEDIA_EXTS = (".mp4", ".mov", ".m4v", ".mkv", ".webm", ".avi", ".wav", ".mp3", ".ogg", ".flac",
              ".png", ".jpg", ".jpeg", ".bmp", ".gif", ".webp")


def export_modes(project, zip_path, slugs=None, about=None, media_budget=None):
    """Write modes of ``project`` (``slugs``; None: every form and code mode) to a zip: each
    mode's whole folder (picture, clip and sounds too) under ``modes/<slug>/``. Anyone loads
    it with :func:`import_modes`. ``about`` (PAD-432, :func:`card_about`) goes in its manifest
    as ``"from"``. ``media_budget`` (PAD-432, bytes): every settings and source file goes in,
    and the pictures, clips and sounds (:data:`MEDIA_EXTS`) smallest first while they fit in it;
    the ones that do not are named in the manifest's ``"left_out"`` (``modes/<slug>/<file>``).
    That one goes on a card, so its files carry one fixed date: the same modes make the same card (PAD-2343).
    Returns the slugs written."""
    import zipfile
    one_date = (2026, 1, 1, 0, 0, 0) if media_budget is not None else None
    from . import code_modes as CM
    from . import video_mode_build as VMB
    have = [s for s, _ in list_modes(project)[0]] + CM.code_slugs(project)
    have += [s for s in VMB.video_slugs(project) if s not in have]     # PAD-1660: a video mode not built yet too
    want = [s for s in (have if slugs is None else slugs) if s in have]
    if not want:
        raise ModeProjectError("there are no modes to save")
    files = []                                  # (arc name, path, size, is media)
    for slug in want:
        top = mode_folder(project, slug)
        video = VMB.is_video(project, slug)
        for root, dirs, names in os.walk(top):
            if video and os.path.normcase(root) == os.path.normcase(top) and VMB.GEN_DIR in dirs:
                dirs.remove(VMB.GEN_DIR)             # PAD-1660: the build makes it again from the source
            if video:
                # PAD-1671: a video mode's working files stay at home: its undo history (every step ever made) and
                # the versions kept (.video_mode_history.jsonl, .versions/) are the maker's, not part of the mode
                dirs[:] = [d for d in dirs if not d.startswith(".")]
            for name in sorted(names):
                if name.endswith(".tmp") or (video and (name.startswith(".") or name.endswith(".part"))):
                    continue
                path = os.path.join(root, name)
                rel = os.path.relpath(path, top).replace(os.sep, "/")
                files.append(("%s/%s/%s" % (MODES_DIRNAME, slug, rel), path, os.path.getsize(path),
                              name.lower().endswith(MEDIA_EXTS)))
    left = []
    if media_budget is not None:
        room = media_budget
        for arc, _p, size, media in sorted(files, key=lambda f: f[2]):
            if not media:
                continue
            if size <= room:
                room -= size
            else:
                left.append(arc)
        left.sort()
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as z:
        head = {"format": FORMAT, "kind": SHARE_KIND, "modes": want}
        groups = MG.only(MG.load(modes_dir(project)), want)
        if groups:                                     # PAD-2264: the folders of the list they sit in
            head["groups"] = groups
        if about:
            head["from"] = dict(about)
        if left:
            head["left_out"] = left

        def put(arc, data):
            if one_date:
                info = zipfile.ZipInfo(arc, one_date)
                info.compress_type, info.external_attr = zipfile.ZIP_DEFLATED, 0o644 << 16
                arc = info
            z.writestr(arc, data)
        put(SHARE_MANIFEST, json.dumps(head, indent=1))
        skip = set(left)
        for arc, path, _size, _media in files:
            if arc in skip:
                continue
            if one_date:
                with open(path, "rb") as f:
                    put(arc, f.read())
            else:
                z.write(path, arc)
        # PAD-1794: a mode carries its maker's public id, so a machine that shares crashes with makers can tell
        # them; one made here gets this PC's when its maker turned that on (a mode loaded from someone keeps theirs)
        from ...core import machine_cloud as _MC
        own = _MC.maker_id()
        if own:
            for slug in want:
                if not _MC.read_maker_id(mode_folder(project, slug)):
                    put("%s/%s/%s" % (MODES_DIRNAME, slug, _MC.MAKER_FILE), own + "\n")
    return want


def import_modes(zip_path, project, replace=(), skip=()):
    """Load a file :func:`export_modes` wrote into ``project``: each mode is added beside the
    ones there (a clash of names gets ``_2``) and matched to the project's card the way
    :func:`copy_modes` matches a copy. PAD-402: a mode of a folder name in ``replace`` goes
    over the one of that name there instead, and one in ``skip`` is left out. Returns its
    :class:`CopyReport`, or None when every mode of the file is skipped."""
    import tempfile
    import zipfile
    bad = ModeProjectError("%s is not a file of modes saved by PAD" % os.path.basename(zip_path))
    try:
        z = zipfile.ZipFile(zip_path)
    except (OSError, zipfile.BadZipFile):
        raise bad from None
    with z, tempfile.TemporaryDirectory(prefix="pad-modes-") as tmp:
        try:
            data = json.loads(z.read(SHARE_MANIFEST).decode("utf-8"))
        except (KeyError, ValueError):
            if "pad_game.json" in z.namelist():            # PAD-1408: core.game_file's
                raise ModeProjectError(
                    "%s is a mod pack with modes, not a file of modes: import it on the Mod Pack "
                    "tab with Import Mod Pack..." % os.path.basename(zip_path)) from None
            raise bad from None
        if not isinstance(data, dict) or data.get("kind") != SHARE_KIND:
            raise bad
        if data.get("format", FORMAT) > FORMAT:
            raise ModeProjectError("%s was saved by a newer PAD: update to load it"
                                   % os.path.basename(zip_path))
        slugs = [s for s in data.get("modes") or () if isinstance(s, str)
                 and re.match(r"^[A-Za-z0-9_-]+$", s)]
        root = os.path.realpath(modes_dir(tmp))
        for info in z.infolist():
            parts = info.filename.replace("\\", "/").split("/")
            if (info.is_dir() or len(parts) < 3 or parts[0] != MODES_DIRNAME
                    or parts[1] not in slugs or any(p in ("", ".", "..") for p in parts)
                    or ":" in info.filename):
                continue
            dest = os.path.realpath(os.path.join(tmp, *parts))
            if not dest.startswith(root + os.sep):
                continue
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            with z.open(info) as src, open(dest, "wb") as out:
                shutil.copyfileobj(src, out)
            _tidy(dest)  # Simon (2026-12-04): no hidden personal data
        if not slugs:
            raise bad
        slugs = [s for s in slugs if s not in set(skip)]
        if not slugs:
            return None
        groups = MG.only(data.get("groups"), slugs)       # PAD-2264: copy_modes takes them from there
        if groups and os.path.isdir(modes_dir(tmp)):
            MG.save(modes_dir(tmp), groups)
        return copy_modes(tmp, project, slugs, replace=set(replace))


def share_conflicts(zip_path, project):
    """PAD-402 (DragonRR): what loading a file :func:`export_modes` wrote would do to the modes
    of ``project``. Returns ``(conflicts, same)``: each mode of the file whose folder name is a
    mode here with other contents, ``{"slug", "here", "file", "changed", "saved"}`` (its name
    here and in the file; the time of the newest file of it here, and in the file, as
    ``YYYY-MM-DD HH:MM``), and the folder names of the file's modes already here file for file.
    A file that is not one is ``([], [])``: :func:`import_modes` says why."""
    import time
    import zipfile
    from . import code_modes as CM
    try:
        z = zipfile.ZipFile(zip_path)
    except (OSError, zipfile.BadZipFile):
        return [], []
    conflicts, same = [], []
    with z:
        try:
            data = json.loads(z.read(SHARE_MANIFEST).decode("utf-8"))
        except (KeyError, ValueError):
            return [], []
        if not isinstance(data, dict) or data.get("kind") != SHARE_KIND:
            return [], []
        specs = dict(list_modes(project)[0])
        codes = set(CM.code_slugs(project))
        from . import video_mode_build as VMB
        videos = set(VMB.video_slugs(project))         # PAD-1670: a video mode not built yet
        for slug in data.get("modes") or ():
            if not isinstance(slug, str) or (slug not in specs and slug not in codes and slug not in videos):
                continue
            top = "%s/%s/" % (MODES_DIRNAME, slug)
            theirs = {i.filename[len(top):]: i for i in z.infolist()
                      if i.filename.startswith(top) and not i.is_dir()}
            folder = mode_folder(project, slug)
            mine = {}
            for root, _dirs, files in os.walk(folder):
                for name in files:
                    if not name.endswith(".tmp"):
                        path = os.path.join(root, name)
                        mine[os.path.relpath(path, folder).replace(os.sep, "/")] = path
            if set(mine) == set(theirs) and all(
                    _read_bytes(mine[r]) == z.read(theirs[r]) for r in mine):
                same.append(slug)
                continue
            if slug in specs:
                here = specs[slug].name
            elif slug in videos or VMB.is_video(project, slug):
                here = video_title(folder) or slug
            else:
                try:
                    here = CM.load(project, slug).name
                except (OSError, ValueError):
                    here = slug.upper()
            try:
                there = json.loads(z.read(top + MODE_FILE).decode("utf-8")).get("name") or here
            except (KeyError, ValueError, AttributeError):
                try:
                    there = json.loads(z.read(top + "video_mode.json").decode("utf-8")).get("title") or here
                except (KeyError, ValueError, AttributeError):
                    there = here
            changed = max((os.path.getmtime(p) for p in mine.values()), default=0)
            saved = max((i.date_time for i in theirs.values()), default=None)
            conflicts.append({
                "slug": slug, "here": here, "file": str(there),
                "changed": time.strftime("%Y-%m-%d %H:%M", time.localtime(changed))
                if changed else "",
                "saved": "%04d-%02d-%02d %02d:%02d" % saved[:5] if saved else ""})
    return conflicts, same


def _read_bytes(path):
    with open(path, "rb") as f:
        return f.read()


#: PAD-402: where a load that replaces the user's own edits saves them first, in the project
BACKUP_DIR = "Backups"


def backup_path(project, loading):
    """A new zip path in ``project``'s :data:`BACKUP_DIR` for what is there before the file
    ``loading`` is loaded: ``Before loading <its name> <date time>.zip``."""
    import time
    stem = os.path.splitext(os.path.basename(str(loading)))[0]
    stem = re.sub(r'[\\/:*?"<>|]+', "_", stem).strip(" .") or "a file"
    folder = os.path.join(project, BACKUP_DIR)
    os.makedirs(folder, exist_ok=True)
    base = "Before loading %s %s" % (stem, time.strftime("%Y-%m-%d %H.%M.%S"))
    path, n = os.path.join(folder, base + ".zip"), 2
    while os.path.exists(path):
        path, n = os.path.join(folder, "%s (%d).zip" % (base, n)), n + 1
    return path


def duplicate_mode(project, slug):
    """Copy a mode's whole folder (its art, clip and sound too) under a new name."""
    specs = dict(list_modes(project)[0])
    if slug not in specs:
        raise ModeProjectError("no mode called %r" % slug)
    if len(specs) >= MAX_MODES:
        raise ModeProjectError("a card holds at most %d modes" % MAX_MODES)
    spec = specs[slug]
    new_name = spec.name + " COPY"
    base = slugify(new_name)
    new_slug, n = base, 2
    while new_slug in specs or os.path.exists(mode_folder(project, new_slug)):
        new_slug, n = "%s_%d" % (base, n), n + 1
    shutil.copytree(mode_folder(project, slug), mode_folder(project, new_slug))
    spec.name = new_name
    save(project, new_slug, spec)
    MG.add_beside(modes_dir(project), slug, new_slug)
    return new_slug, spec


def delete_mode(project, slug):
    folder = mode_folder(project, slug)
    if os.path.isfile(os.path.join(folder, MODE_FILE)):
        shutil.rmtree(folder)
        MG.drop(modes_dir(project), slug)


# ---- checking it -------------------------------------------------------------------
_COLOR = re.compile(r"^#[0-9a-fA-F]{6}$")


def validate(spec, folder=None):
    """Every reason this mode cannot be built, as sentences. Empty = buildable."""
    out = []
    try:
        p = profile(spec.title)
    except ModeProjectError as e:
        return [str(e)]
    names = dict(p.shots)
    if not spec.name.strip():
        out.append("The mode needs a name.")
    if spec.start_shot not in names:
        out.append("Pick the shot that starts the mode.")
    if int(spec.start_count) < 1:
        out.append("It has to take at least one shot to start.")
    elif int(spec.start_count) > START_COUNT_MAX:
        out.append("It can take up to %d shots to start." % START_COUNT_MAX)
    out += validate_start_or(spec, names)
    if spec.game_wizard:                               # PAD-436: the game's mode, nothing of its own to check
        return out + validate_starts(spec) + _validate_starts_ends(spec, p, ends=False) + \
            validate_more_to_start(spec, p) + validate_wizard(spec, p)
    follows = starts_on_with(spec)                     # PAD-1537: an intro and an outro, nothing to score
    if follows and with_ends(spec, p) == "stop":
        if int(spec.seconds) < 0:
            out.append("Its longest run is 0 seconds (until the game's mode ends) or more.")
    elif int(spec.seconds) < 1 and not (spec.multiball and int(spec.seconds) == 0):
        out.append("It has to run for at least a second." if not follows else
                   "The app cannot see %s's mode end, so give it a clock: the outro plays when it runs out%s." % (
                       p.label, " or the player completes the game's mode" if with_ends(spec, p) == "completed" else ""))
    if not spec.scoring_shots and not follows:
        out.append("Pick at least one shot that scores while it runs.")
    for s in spec.scoring_shots:
        if s not in names:
            out.append("%s has no shot called %r." % (p.label, s))
    if int(spec.award) < 1 and not (follows and not spec.scoring_shots):
        out.append("The first shot has to be worth something.")
    for label, value in (("panel color", spec.panel_color), ("title color", spec.title_color),
                         ("light color", spec.light_color)):
        if not _COLOR.match(value or ""):
            out.append("The %s is not a color like #00ff00." % label)
    if spec.clip not in CLIP_KINDS:
        out.append("The clip is none, a title card, or a video file.")
    if spec.clip_when not in CLIP_WHEN:
        out.append("The clip plays at the start or at the end.")
    if spec.clip == "title" and not 1 <= float(spec.clip_seconds) <= 30:
        out.append("A title-card clip runs 1 to 30 seconds.")
    for label, name, used in (("screen art", spec.screen_art, spec.screen),
                              ("clip", spec.clip_file, spec.clip == "file"),
                              ("end sound", spec.end_sound, bool(spec.end_sound))):
        if used and folder is not None and name and not os.path.isfile(os.path.join(folder, name)):
            out.append("The %s file %s is not in the mode's folder." % (label, name))
    if spec.clip == "file" and not spec.clip_file:
        out.append("Choose the video file for the clip.")
    from .mode_assets import layout_problems             # PAD-323
    out += ["The mode's screen cannot be placed: %s." % w for w in layout_problems(spec.screen_layout)]
    out += _validate_own_sounds(spec, folder)
    out += validate_starts(spec)
    out += _validate_film_cut(spec, folder)
    out += validate_parameters(spec, p, folder)
    out += _validate_starts_ends(spec, p)
    out += validate_display_lights(spec)
    out += validate_multiball(spec, p)
    out += validate_ball_save(spec, p)
    out += validate_magnet(spec, p)                    # PAD-381
    out += validate_scoop(spec, p)                     # PAD-381
    out += validate_coils(spec, p)                     # PAD-381
    out += validate_shield(spec, p)                    # PAD-392
    out += validate_building(spec, p)                  # PAD-589
    out += validate_shakes(spec, p)                    # PAD-414
    out += validate_toy_moves(spec, p)                 # PAD-2074
    out += validate_online(spec, p)                    # PAD-1479
    out += validate_shows(spec, p)                     # PAD-418
    out += validate_more_to_start(spec, p)
    if not follows:                          # PAD-1537: it always stacks, as a layer of its own (mode_file.c)
        out += validate_game_modes(spec, p)
        out += validate_layer(spec)          # PAD-1401
    return out


# ---- PAD-363: the game's own modes while it runs -----------------------------------------
GAME_MODES = ("stack", "give_way", "block", "own_game")
def holds_game_modes(spec):
    """PAD-363 / PAD-1400: True when *spec* keeps the game's modes from starting while it runs ("block", and
    "own_game", which holds them off the same way for the whole game)."""
    return (getattr(spec, "game_modes", None) or "block") in ("block", "own_game")


def held_off(spec, p):
    """The ids of *p*'s modes *spec* keeps from starting: its own list, else the port's checked defaults
    (what pad_mode_runtime.c does with an empty `block_modes`); () unless it blocks."""
    if not holds_game_modes(spec):
        return ()
    if spec.block_modes:
        return tuple(sorted({int(i) for i in spec.block_modes if isinstance(i, int)}))
    return tuple(i for i, _name, on in getattr(p, "game_modes", ()) if on)


def validate_game_modes(spec, p):
    if spec.game_modes not in GAME_MODES:
        return ["What it does about the game's own modes is stack, give_way, block or own_game."]
    if spec.game_modes == "own_game" and not getattr(p, "own_game", False):            # PAD-1400
        return ["Being the whole game is not on %s yet: the app has not found where it adds its own points, "
                "makes its calls and starts its modes, so it could not switch them off." % p.label]
    if not holds_game_modes(spec):
        return []
    have = {i: name for i, name, _on in getattr(p, "game_modes", ())}
    if not have:
        return []         # the tab says why; the runtime gives way on a port that cannot hold them off
    out = []
    for i in spec.block_modes or ():
        if not isinstance(i, int) or isinstance(i, bool) or i not in have:
            out.append("%s has no mode the app can hold off numbered %r." % (p.label, i))
    if not out and not held_off(spec, p):
        out.append("Tick at least one of %s's modes to hold off." % p.label)
    rules = {name for _n, name in getattr(p, "game_rules", ())}            # PAD-398
    keep = spec.keep_rules if isinstance(spec.keep_rules, list) else None
    if keep is None:
        out.append("The game's features it keeps counting are a list of their names.")
    else:
        for r in keep:
            if r not in rules:
                out.append("%s has no feature called %r to keep counting." % (p.label, r))
    return out


def keep_rule_ids(spec, p):
    """PAD-398: the port's numbers (block_rule_<n>) of the features *spec* keeps counting while it blocks."""
    by = {name: n for n, name in getattr(p, "game_rules", ())}
    keep = spec.keep_rules if isinstance(spec.keep_rules, list) else []
    return sorted({by[r] for r in keep if r in by})


LAYER_PRIORITY = 10


def layered(spec):
    """PAD-1401: the mode runs over my other modes, as a layer (a mode inside another does; the whole game never)."""
    return bool(getattr(spec, "layer", False) or str(getattr(spec, "inside", "") or "").strip()) \
        and getattr(spec, "game_modes", "block") != "own_game"


def layer_lines(spec):
    """PAD-1401: its ``layer`` and ``inside`` lines (none: one at a time, as every mode before)."""
    if not layered(spec):
        return []
    try:
        prio = max(0, min(255, int(getattr(spec, "layer_priority", LAYER_PRIORITY))))
    except (TypeError, ValueError):
        prio = LAYER_PRIORITY
    words = (" pause" if getattr(spec, "layer_pause", False) else "") + (" shots" if getattr(spec, "layer_shots", False) else "")
    out = ["layer          %d%s" % (prio, words)]
    inside = str(getattr(spec, "inside", "") or "").strip()
    if inside:
        out.append("inside         " + inside)
    return out


def validate_layer(spec):
    """PAD-1401: what is wrong with its With my other modes choice."""
    out = []
    if getattr(spec, "game_modes", "block") == "own_game" and getattr(spec, "layer", False):
        out.append("A mode that is the whole game is the one your other modes run over: it cannot run over them too.")
    try:
        prio = int(getattr(spec, "layer_priority", LAYER_PRIORITY))
    except (TypeError, ValueError):
        prio = -1
    if layered(spec) and not 0 <= prio <= 255:
        out.append("Its layer's priority is a whole number from 0 to 255.")
    inside = str(getattr(spec, "inside", "") or "").strip()
    if inside and inside.lower() == str(getattr(spec, "name", "") or "").strip().lower():
        out.append("It cannot run inside itself.")
    return out


def game_modes_lines(spec, p=None):
    """The mode file's lines: what differs from the runtime's default. PAD-398: that default is "block" (a file
    that says nothing runs alone), so "stack" is written out and "block" is not."""
    if spec.game_modes == "give_way":
        return ["game_modes     give_way"]
    if not holds_game_modes(spec):
        return ["game_modes     stack"]
    out = ["game_modes     own_game"] if spec.game_modes == "own_game" else []     # PAD-1400
    ids = sorted({i for i in spec.block_modes or () if isinstance(i, int) and 0 <= i < 128})
    if ids:
        out.append("block_modes    " + " ".join(str(i) for i in ids))
    keep = keep_rule_ids(spec, p) if p is not None else []
    if keep:
        out.append("keep_rules     " + " ".join(str(n) for n in keep))
    return out


# ---- item 167: a multiball of the mode's own -------------------------------------------
MULTIBALL_BALLS = (2, 6)
BALL_SAVE_MAX = 60
ADD_BALL_MAX = 6


def validate_multiball(spec, p):
    """Every reason the multiball part cannot be built; nothing when the mode is not one."""
    out = []
    if not spec.multiball:
        return out
    if not p.can("multiball"):
        out.append("A multiball of the mode's own is not on %s yet (Mode says why)." % p.label)
    balls = _int_or_none(spec.balls)
    if balls is None or not MULTIBALL_BALLS[0] <= balls <= MULTIBALL_BALLS[1]:
        out.append("A multiball puts %d to %d balls in play." % MULTIBALL_BALLS)
    save = _int_or_none(spec.ball_save)
    if save is None or not 0 <= save <= BALL_SAVE_MAX:
        out.append("The multiball's ball save is 0 to %d seconds." % BALL_SAVE_MAX)
    if spec.add_ball_shot:
        if spec.add_ball_shot not in dict(p.shots):
            out.append("%s has no shot called %r to add a ball." % (p.label, spec.add_ball_shot))
        n = _int_or_none(spec.add_ball_max)
        if n is None or not 1 <= n <= ADD_BALL_MAX:
            out.append("A shot adds a ball 1 to %d times a multiball." % ADD_BALL_MAX)
    if spec.multiball_on_shot:                                       # PAD-228
        if spec.multiball_on_shot not in dict(p.shots):
            out.append("%s has no shot called %r to start the multiball on." % (p.label, spec.multiball_on_shot))
        if not _int_or_none(spec.seconds):
            out.append("A multiball that starts on a shot needs Runs for: its seconds are the time to hit the shot.")
    return out


def multiball_lines(spec, p):
    """The runtime lines of the multiball part: nothing unless the mode is one and the title can."""
    if not spec.multiball or not p.can("multiball"):
        return []
    lines = ["multiball      %d %d" % (int(spec.balls), int(spec.ball_save))]
    if spec.add_ball_shot:
        lines.append("add_ball       0x%08x %d" % (p.mask([spec.add_ball_shot]), int(spec.add_ball_max)))
    if spec.multiball_on_shot:                                       # PAD-228
        lines.append("multiball_on   0x%08x" % p.mask([spec.multiball_on_shot]))
    return lines


# ---- PAD-225: a ball save when the mode starts -----------------------------------------
def validate_ball_save(spec, p):
    """Every reason the ball save cannot be built; nothing when the mode has none (or is a multiball,
    which has its own)."""
    save = _int_or_none(spec.start_ball_save)
    if spec.multiball or save == 0:
        return []
    out = []
    if save is None or not 1 <= save <= BALL_SAVE_MAX:
        out.append("The ball save when the mode starts is 1 to %d seconds." % BALL_SAVE_MAX)
    if not p.can("ball_save"):
        out.append("A ball save of the mode's own is not on %s yet (Mode says why)." % p.label)
    return out


def ball_save_lines(spec, p):
    """The runtime line of the ball save: nothing without one, for a multiball, or where the title cannot."""
    if spec.multiball or not p.can("ball_save") or not _int_or_none(spec.start_ball_save):
        return []
    return ["ball_save      %d" % int(spec.start_ball_save)]


# ---- PAD-381: holding the ball on the magnet --------------------------------------------
def validate_magnet(spec, p):
    """Every reason the magnet part cannot be built; nothing when the mode has none."""
    ms = _int_or_none(spec.magnet_ms)
    if ms == 0:
        return []
    out = []
    if ms is None or not MAGNET_MIN_MS <= ms <= MAGNET_MAX_MS:
        out.append("The magnet holds the ball %g to %g seconds." % (MAGNET_MIN_MS / 1000, MAGNET_MAX_MS / 1000))
    if not p.can("magnet"):
        out.append("Holding the ball on the magnet is not on %s yet (Mode says why)." % p.label)
    return out


def magnet_lines(spec, p):
    """The runtime line of the magnet: nothing without one or where the title cannot. The shot is written
    out (the profile's magnet_shot), so the line does not lean on the port at run time."""
    ms = _int_or_none(spec.magnet_ms)
    if not ms or not p.can("magnet") or not p.magnet_shot:
        return []
    return ["magnet         %d 0x%08x" % (ms, p.mask([p.magnet_shot]))]


# ---- PAD-381: holding a ball in the scoop ---------------------------------------------
def validate_scoop(spec, p):
    """Every reason the scoop part cannot be built; nothing when the mode has none."""
    ms = _int_or_none(spec.scoop_hold_ms)
    if ms == 0:
        return []
    out = []
    if ms is None or not SCOOP_MIN_MS <= ms <= SCOOP_MAX_MS:
        out.append("The scoop holds a ball %g to %g seconds." % (SCOOP_MIN_MS / 1000, SCOOP_MAX_MS / 1000))
    if not p.can("scoop"):
        out.append("Holding a ball in the scoop is not on %s yet (Mode says why)." % p.label)
    return out


def scoop_lines(spec, p):
    """The runtime line of the scoop hold: nothing without one or where the title cannot."""
    ms = _int_or_none(spec.scoop_hold_ms)
    if not ms or not p.can("scoop"):
        return []
    return ["scoop_hold     %d" % ms]


# ---- PAD-381: other mechanisms held like the magnet ---------------------------------------
def validate_coils(spec, p):
    """Every reason the mechanisms part cannot be built; nothing when the mode holds none."""
    out = []
    held = dict(p.held_coils)
    shots = dict(p.shots)
    for row in spec.coil_holds or ():
        name, ms, shot = (list(row) + ["", 0, ""])[:3]
        label = held.get(name, name)
        if name not in held:
            out.append("%s has no mechanism called %r a mode can hold." % (p.label, name))
            continue
        n = _int_or_none(ms)
        top = coil_max_ms(p, name)              # PAD-420: the game's own longest; PAD-621: longer for a post it keeps up
        if n is None or not COIL_MIN_MS <= n <= top:
            out.append("The %s holds %g to %g seconds." % (label, COIL_MIN_MS / 1000, top / 1000))
        if shot and shot not in shots:
            out.append("%s has no shot called %r to hold the %s on." % (p.label, shot, label))
    if spec.coil_holds and not p.can("coils"):
        out.append("Holding the game's other mechanisms is not on %s yet (Mode says why)." % p.label)
    return out


def coil_lines(spec, p):
    """The runtime lines of the held mechanisms: ``coil_hold <name> <ms> [mask] [wait]`` (PAD-621: ``wait``, the
    row's fourth item - the mode's clock stands still while it holds)."""
    if not p.can("coils"):
        return []
    held, out = dict(p.held_coils), []
    for row in spec.coil_holds or ():
        name, ms, shot, wait = (list(row) + ["", 0, "", False])[:4]
        if name in held and _int_or_none(ms):
            out.append("coil_hold      %s %d%s%s" % (name, int(ms), " 0x%08x" % p.mask([shot]) if shot else "",
                                                     " wait" if wait else ""))
    return out


# ---- PAD-392: the shield targets toward the player -----------------------------------------
def validate_shield(spec, p):
    """Every reason the shield part cannot be built; nothing when the mode leaves the platform alone. The
    platform stays turned only while the game's own shield feature sees no shots: the game's modes cannot
    start (``game_modes`` block) and that feature is not kept counting - else the game turns it back about 2 s
    after every move (emulator, PAD-392)."""
    if spec.shield is not True:
        return [] if spec.shield in (False, None) else ["The shield is on or off (true or false)."]
    if not p.can("shield"):
        return ["Turning the shield targets is not on %s yet (Mode says why)." % p.label]
    feature = p.shield_rule or "shield"
    if not holds_game_modes(spec):
        return ["The shield targets stay toward the player only while the game's modes cannot start: otherwise "
                "the game's own %s feature turns them back." % feature]
    if p.shield_rule and p.shield_rule in (spec.keep_rules or []):
        return ["The shield targets stay toward the player only while %s does not keep counting: it turns them "
                "back." % p.shield_rule]
    return []


def shield_lines(spec, p):
    """The runtime line of the shield: nothing unless it turns the platform, and only where the title can."""
    return ["shield         toward"] if spec.shield is True and p.can("shield") else []


# ---- PAD-589: the building to a floor -----------------------------------------------------
def validate_building(spec, p):
    """Every reason the building part cannot be built; nothing when the mode leaves the building alone. The
    building moves only while the game's modes cannot start (``game_modes`` block) and its own building locks see
    no shots, so the game never lights or makes a lock while the building is off the floor it keeps it on."""
    floor = _int_or_none(spec.building_floor)
    if floor is None or floor not in (0,) + tuple(BUILDING_FLOORS):
        return ["The building goes to floor 1, 2 or 3 (0 leaves it where it is)."]
    if not floor:
        return []
    if not p.can("building"):
        return ["Moving the building is not on %s yet (Mode says why)." % p.label]
    out = []
    shot = spec.building_shot or ""
    if shot and shot not in dict(p.shots):
        out.append("%s has no shot called %r to move the building on." % (p.label, shot))
    feature = p.building_rule or "building locks"
    if not holds_game_modes(spec):
        out.append("The building moves only while the game's modes cannot start: otherwise the game's own %s "
                   "may want it." % feature)
    elif p.building_rule and p.building_rule in (spec.keep_rules or []):
        out.append("The building moves only while %s does not keep counting." % p.building_rule)
    return out


def building_lines(spec, p):
    """The runtime line of the building: ``building <floor> [mask]``, only where the title can."""
    floor = _int_or_none(spec.building_floor)
    if not floor or floor not in BUILDING_FLOORS or not p.can("building"):
        return []
    shot = spec.building_shot or ""
    return ["building       %d%s" % (floor, " 0x%08x" % p.mask([shot]) if shot else "")]


# ---- PAD-414: the cabinet's shaker -----------------------------------------------------------
def shake_max_ms(p, strength):
    """The longest shake title ``p``'s game itself runs at ``strength`` (0 when it never uses it)."""
    m = tuple(getattr(p, "shake_max_ms", ()) or ())
    return m[strength] if isinstance(strength, int) and 0 <= strength < len(m) else 0


def validate_shakes(spec, p):
    """Every reason the shaker part cannot be built; nothing when the mode shakes nothing."""
    rows = spec.shakes
    if rows in (None, []):
        return []
    if not isinstance(rows, list):
        return ["The shakes are a list."]
    if not p.can("shaker"):
        return ["Shaking the cabinet is not on %s yet (Mode says why)." % p.label]
    out = []
    if len(rows) > SHAKES_MAX:
        out.append("A mode shakes the cabinet at most %d ways." % SHAKES_MAX)
    games, shots = dict(p.shakes), dict(p.shots)
    for row in rows:
        if not isinstance(row, (list, tuple)) or len(row) != 4:
            out.append("A shake is [when, what, strength, shot].")
            continue
        when, what, strength, shot = row
        if when not in SHAKE_WHEN:
            out.append("A shake comes as the mode starts, on a shot, or as it ends.")
        if isinstance(what, str):
            if what not in games:
                out.append("%s has no shake of its own called %r." % (p.label, what))
        else:
            top = shake_max_ms(p, strength if isinstance(strength, int) and not isinstance(strength, bool) else -1)
            n = _int_or_none(what)
            if not top:                                       # PAD-474: the strengths this game uses
                out.append("A shake's strength is %s." % ", ".join(
                    "%d %s" % kv for kv in SHAKE_STRENGTHS.items() if shake_max_ms(p, kv[0])))
            elif n is None or not SHAKE_MIN_MS <= n <= top:
                out.append("A %s shake lasts %g to %g seconds: the game's own longest at that strength." % (
                    SHAKE_STRENGTHS[strength], SHAKE_MIN_MS / 1000, top / 1000))
        if when == "shot" and shot not in shots:
            out.append("%s has no shot called %r to shake the cabinet on." % (p.label, shot))
    return out


def shake_lines(spec, p):
    """The runtime lines of the shaker: ``shake start|shot|end <ms> <strength> | game <name> [mask]``."""
    if not p.can("shaker") or not isinstance(spec.shakes, list):
        return []
    out = []
    for when, what, strength, shot in (r for r in spec.shakes if isinstance(r, (list, tuple)) and len(r) == 4):
        body = "game %s" % what if isinstance(what, str) else "%d %d" % (int(what), int(strength))
        out.append("shake          %s %s%s" % (when, body, " 0x%08x" % p.mask([shot]) if when == "shot" else ""))
    return out
# ---- PAD-2074: the game's toys, moved by an ordinary mode -------------------------------------
#: the runtime's limit (mode_file.c): `toy` lines a mode may have
TOY_MOVES_MAX = 4
TOY_MOVE_WHEN = ("start", "shot", "end")


def _toy_moves_kept(rows, p):
    """*rows* (a spec's toy_moves) without the rows title *p* has no toy or move for."""
    if not isinstance(rows, list):
        return rows
    acts = {n: set(a) for n, _l, a in (getattr(p, "mode_toys", ()) or ())}
    return [r for r in rows if isinstance(r, (list, tuple)) and len(r) == 4 and r[1] in acts.get(r[0], ())]


def validate_toy_moves(spec, p):
    """Every reason the toy moves cannot be built; nothing when the mode moves none."""
    rows = spec.toy_moves if isinstance(spec.toy_moves, list) else []
    if not rows:
        return []
    out = []
    toys = {n: (lab, set(a)) for n, lab, a in (getattr(p, "mode_toys", ()) or ())}
    shots = dict(p.shots)
    if len(rows) > TOY_MOVES_MAX:
        out.append("A mode moves the game's toys at most %d times." % TOY_MOVES_MAX)
    for r in rows:
        name, move, when, shot = (list(r) + ["", "", "", ""])[:4] if isinstance(r, (list, tuple)) else ("", "", "", "")
        if name not in toys:
            out.append("%s has no toy called %r a mode can move." % (p.label, name))
            continue
        if move not in toys[name][1]:
            out.append("The %s has no move called %r." % (toys[name][0], move))
        if when not in TOY_MOVE_WHEN:
            out.append("The %s moves as the mode starts, on a shot or as it ends." % toys[name][0])
        elif when == "shot" and shot not in shots:
            out.append("%s has no shot called %r to move the %s on." % (p.label, shot, toys[name][0]))
    return out


def toy_move_lines(spec, p):
    """The runtime lines of the toy moves: ``toy start|shot|end <toy> <move> [mask]``."""
    out = []
    for name, move, when, shot in _toy_moves_kept(spec.toy_moves if isinstance(spec.toy_moves, list) else [], p):
        if when in TOY_MOVE_WHEN and (when != "shot" or shot in dict(p.shots)):
            out.append("toy            %s %s %s%s" % (when, name, move, " 0x%08x" % p.mask([shot]) if when == "shot" else ""))
    return out


# ---- PAD-1479: online co-op counts -------------------------------------------------------------
#: the runtime's ONLINE_MAX (mode_file.c): `online` lines a mode may have
ONLINE_MAX = 4
ONLINE_WHEN = {"start": "as the mode starts", "shot": "on every hit of a shot while it runs",
               "won": "when it is won (its end shot, or its clock run out when it has none)", "end": "as it ends"}
ONLINE_AMOUNT_MAX = 1000000


def validate_online(spec, p):
    """Every reason the online co-op counts cannot be built; nothing when the mode counts none."""
    from . import online_coop as OC
    rows = spec.online
    if rows in (None, []):
        return []
    if not isinstance(rows, list):
        return ["The online counts are a list."]
    out = []
    if len(rows) > ONLINE_MAX:
        out.append("A mode adds to up to %d online counts." % ONLINE_MAX)
    shots = dict(p.shots) if p is not None else {}
    for r in rows:
        if not isinstance(r, (list, tuple)) or len(r) != 4:
            out.append("An online count is when, its name, how much and (on a shot) which shot.")
            continue
        when, name, amount, shot = r
        if when not in ONLINE_WHEN:
            out.append("An online count is added as the mode starts, on a shot, when it is won, or as it ends.")
        why = OC.count_problem(name)
        if why:
            out.append(why)
        if isinstance(amount, bool) or not isinstance(amount, int) or not 1 <= amount <= ONLINE_AMOUNT_MAX:
            out.append("An online count adds 1 to %d at a time." % ONLINE_AMOUNT_MAX)
        if when == "shot" and shot not in shots:
            out.append("%s has no shot called %r to count on." % (getattr(p, "label", "This game"), shot))
    return out


def online_lines(spec, p):
    """The runtime lines of the online counts: ``online start|shot|won|end <count> <n> [mask]``."""
    if not isinstance(spec.online, list):
        return []
    out = []
    for when, name, amount, shot in (r for r in spec.online if isinstance(r, (list, tuple)) and len(r) == 4):
        out.append("online         %s %s %d%s" % (when, name, int(amount),
                                                  " 0x%08x" % p.mask([shot]) if when == "shot" else ""))
    return out


# ---- PAD-418: the game's own light shows at the start and the end ---------------------------
def validate_shows(spec, p):
    """Every reason the light-show part cannot be built; nothing when the mode plays none."""
    out = []
    for f, when in (("show_start", "at its start"), ("show_end", "at its end"), ("show_hit", "on its shots")):
        v = getattr(spec, f)
        if v in ("", None):
            continue
        if not isinstance(v, str):
            out.append("The light show %s is a show's name." % when)
        elif not p.can("shows"):
            out.append("A light show of the game's is not on %s (Lights says why)." % p.label)
        elif show_number(v) and not game_show_ok(p, v):     # PAD-1476
            out.append("%s cannot play the game's light show %d %s: %s." % (
                p.label, show_number(v), when.replace("its", "the mode's"),
                "it stops the game when one of ours starts it" if show_number(v) in (p.show_hangs or ())
                else "its numbers are 1-%d" % (p.show_numbers - 1) if p.show_numbers
                else "this build cannot play the game's shows by number"))
        elif not game_show_ok(p, v):
            out.append("%s has no light show called %r to play %s." % (p.label, v, when.replace("its", "the mode's")))
    return out


def show_lines(spec, p):
    """The runtime lines of the light shows: nothing unless the mode plays one, and only where the title can."""
    if not p.can("shows"):
        return []
    return ["%-14s %s" % (f, getattr(spec, f)) for f in ("show_start", "show_end", "show_hit")
            if game_show_ok(p, getattr(spec, f))]


# ---- PAD-436: the game's own mini-wizard instead of a mode of its own -----------------------
def validate_wizard(spec, p):
    """Every reason the mini-wizard part cannot be built; nothing when the mode is a mode of its own."""
    v = spec.game_wizard
    if v in ("", None):
        return []
    if not isinstance(v, str):
        return ["The game's mini-wizard is one of its mini-wizards' names."]
    if not p.can("wizard"):
        return ["A mini-wizard of the game's is not on %s (Mode says why)." % p.label]
    if v not in {n for n, _f in p.game_wizards}:
        return ["%s has no mini-wizard called %r." % (p.label, v)]
    if spec.wizard_how not in WIZARD_HOW:
        return ["The game's mini-wizard is lit for its start shot, or started at once."]
    return []


def hands_over(spec, p):
    """The game's mini-wizard ``spec`` hands the player instead of running a mode of its own, or "" (PAD-436)."""
    v = spec.game_wizard
    return v if isinstance(v, str) and v and p.can("wizard") and v in {n for n, _f in p.game_wizards} else ""


def wizard_cfg(spec, slug, p):
    """The file of a mode that hands over: its name, what starts it and how often - and the game's mini-wizard. None
    of a mode's own run (clock, shots, screen, clip, lights, sounds, points) is written: mode_file.c runs none of it."""
    lines = [
        "# GENERATED by the Modes tab from modes/%s/mode.json - edit the mode there." % slug,
        "name           %s" % spec.name.strip(),
        "trigger        0x%08x %d" % (p.mask(start_shots(spec)), int(spec.start_count)),
    ]
    lines += starts_cfg_lines(spec)
    lines += more_to_start_lines(spec, p)
    name = hands_over(spec, p)
    # PAD-473: one the game lights for no start shot of its own is started
    lines.append("%-14s %s %s" % ("game_wizard", spec.wizard_how if name in p.wizard_lights else "start", name))
    return "\n".join(_starts_ends_lines(spec, lines, p, ends=False)) + "\n"


# ---- item 142: cuts from a film ------------------------------------------------------
FILM_CUT_MAX_SECONDS = 30


def _validate_film_cut(spec, folder=None):
    """Item 142: what is wrong with where a mode's cuts from a film came from, as
    sentences. A mode keeps the CUT and only names the film, so a film copied into the
    mode's folder is refused: a card holds seconds, not reels."""
    out, films = [], set()

    def num(value):
        try:
            return float(value)
        except (TypeError, ValueError):
            return None

    for label, source, start, length in (
            ("clip", spec.clip_source, spec.clip_from, spec.clip_length),
            ("sound", spec.sound_source, spec.sound_from, spec.sound_length),
            ("picture", spec.art_source, spec.art_from, None)):
        if not source:
            continue
        s = num(start)
        if s is None or s < 0:
            out.append("The %s's time in the film is 0:00 or later." % label)
        if length is not None:
            n = num(length)
            if n is None or not 0 < n <= FILM_CUT_MAX_SECONDS:
                out.append("A %s cut from a film runs up to %d seconds." % (label, FILM_CUT_MAX_SECONDS))
        name = os.path.basename(str(source).replace("\\", "/"))
        if (folder is not None and name and name not in films
                and name not in (spec.clip_file, spec.end_sound, spec.screen_art)
                and os.path.isfile(os.path.join(folder, name))):
            films.add(name)
            out.append("The film %s is in the mode's folder; a mode keeps only the cut." % name)
    for label, crop in (("clip", spec.clip_crop), ("picture", spec.art_crop)):
        if crop not in ("", "letterbox", "fill"):
            out.append("The %s's crop is letterbox or fill." % label)
    return out


def starts_on_event(spec):
    """The event name a mode starts on, or None when it starts on its shot (item 147)."""
    words = (spec.starts_on or "shot").split()
    return words[1] if len(words) >= 2 and words[0] == "event" else None


def starts_on_battle(spec):
    """True when the mode starts when the player picks its battle slot (``roster_slot``, PAD-589)."""
    words = (spec.starts_on or "shot").split()
    return bool(words) and words[0] == "battle"


def starts_on_challenge(spec):
    """True when a Player Challenge game with the mode's challenge picked starts it (``challenge``, PAD-615)."""
    words = (spec.starts_on or "shot").split()
    return bool(words) and words[0] == "challenge"


def starts_on_place(spec):
    """True when the game starting one of its own modes (``place_mode``) starts the mode in its place (PAD-710)."""
    words = (spec.starts_on or "shot").split()
    return bool(words) and words[0] == "game_mode"


def starts_on_with(spec):
    """True when the mode runs WITH one of the game's own modes (``with_mode``): its intro and outro (PAD-1537)."""
    words = (spec.starts_on or "shot").split()
    return bool(words) and words[0] == "with_game"


def with_ends(spec, p):
    """PAD-1537: how the game's mode *spec* runs with is seen ending on *p*: "stop", "completed", "clock", or ""."""
    n = _int_or_none(getattr(spec, "with_mode", -1))
    return next((e for i, _nm, e in getattr(p, "follows", ()) or () if i == n), "")


def starts_on_done(spec):
    """True when the mode starts once the player has completed ``done_count`` of the game's own modes (PAD-747)."""
    words = (spec.starts_on or "shot").split()
    return bool(words) and words[0] == "completed"


def done_ids(spec, p):
    """PAD-747: the ids of *p*'s modes whose completion counts toward starting *spec*, in id order: its own list (the
    ones *p* sees), else every one *p* sees."""
    have = [i for i, _nm in getattr(p, "done_modes", ()) or ()]
    picked = [i for i in spec.done_modes if isinstance(i, int) and not isinstance(i, bool)] \
        if isinstance(spec.done_modes, list) else []
    return sorted(set(picked) & set(have)) if picked else have


#: PAD-2107: the title MODE SELECT shows when no mode on it names one (mode_file.c SEL_HEAD)
SELECT_TITLE = "CHOOSE A MODE"
#: PAD-2107: the slug MODE SELECT's screens are named by: PadMode_modeselect_Menu1 (mode_file.c SEL_NODE)
SELECT_SLUG = "modeselect"


def starts_on_select(spec):
    """True when the mode's start shot opens MODE SELECT and the mode starts when the player picks it (PAD-2107)."""
    words = (spec.starts_on or "shot").split()
    return bool(words) and words[0] == "select"


def select_title(spec):
    """The title MODE SELECT shows for ``spec`` (PAD-2107): its own, upper case and cut to fit, or SELECT_TITLE."""
    from .mode_menus import TITLE_MAX
    t = " ".join(str(getattr(spec, "select_title", "") or "").split()).upper()
    t = "".join(c for c in t if 32 <= ord(c) < 127)[:TITLE_MAX].strip()
    return t or SELECT_TITLE


def starts_on_sequence(spec):
    """True when the mode starts on its ``start_sequence`` made in order (PAD-314)."""
    words = (spec.starts_on or "shot").split()
    return bool(words) and words[0] == "sequence"


def playfield_shots(p):
    """The title's shot names that are shots on the playfield: the cabinet buttons are left out. A port's
    `switch` lines are not all buttons (PAD-2607): on most titles they are the ramps, orbits and targets."""
    buttons = {n for n in getattr(p, "switch_shots", ()) or () if n.lower().endswith("button")}
    buttons |= set(getattr(p, "button_shots", ()) or ())                                              # PAD-1403
    return [n for n, _m in p.shots if n not in buttons]


def other_shots(spec, p):
    """The shots :data:`END_SHOT_OTHERS` means on title ``p``: every playfield shot that is not
    one of the mode's own - the shots that score and, in a multiball, the shot that adds a ball
    and the one the balls come on. The shots that start it are not its own: once it runs they are
    shots like any other."""
    own = set(spec.scoring_shots if isinstance(spec.scoring_shots, list) else ())
    if spec.multiball:
        own |= {spec.add_ball_shot, spec.multiball_on_shot}
    return [n for n in playfield_shots(p) if n not in own]


def end_shot_list(spec):
    """The shot names ``spec.end_shot`` picks: ``[]`` for none (or for :data:`END_SHOT_OTHERS`,
    which names no shot), a single name as a list of one, a list as it is (PAD-314)."""
    v = spec.end_shot
    if isinstance(v, list):
        return list(v)
    return [v] if isinstance(v, str) and v and v != END_SHOT_OTHERS else []


def ends_on_parts(spec):
    """``("drain" | "clock" | "event", event name or None)`` (item 147)."""
    words = (spec.ends_on or "drain").split()
    if words and words[0] == "event":
        return "event", words[1] if len(words) >= 2 else None
    return (words[0] if words else "drain"), None


def _validate_starts_ends(spec, p, ends=True):
    out = []
    words = (spec.starts_on or "shot").split()
    events = tuple(getattr(p, "events", ()) or ())
    if words[0] not in ("shot", "event", "sequence", "battle", "challenge", "game_mode", "completed", "with_game",
                        "select"):
        out.append("A mode starts on a shot, on shots made in order, on one of the game's events, on a battle "
                   "picked on the game's selection screen, as a challenge picked in the game's Challenge mode, "
                   "in the place of one of the game's own modes, once some of the game's modes are completed, "
                   "with one of the game's own modes, or when the player picks it on Mode Select.")
    elif words[0] == "select":                      # PAD-2107
        if not p.can("screen"):
            out.append("Mode Select needs the game's screen, which the app cannot draw on for %s yet." % p.label)
        elif not start_shots(spec):
            out.append("Pick the shot that opens Mode Select.")
    elif words[0] == "with_game":                   # PAD-1537
        n = _int_or_none(getattr(spec, "with_mode", -1))
        if not p.can("with"):
            out.append("Running with one of the game's own modes is not on %s yet (Mode says why)." % p.label)
        elif n is None or n not in {i for i, _nm, _e in getattr(p, "follows", ()) or ()}:
            out.append("Pick the game's mode this one runs with.")
    elif words[0] == "completed":                   # PAD-747
        have = {i for i, _nm in getattr(p, "done_modes", ()) or ()}
        picked = spec.done_modes if isinstance(spec.done_modes, list) else None
        n = _int_or_none(spec.done_count)
        if not p.can("done"):
            out.append("Starting once some of the game's own modes are completed is not on %s yet (Mode says why)."
                       % p.label)
        elif picked is None or not all(isinstance(i, int) and not isinstance(i, bool) for i in picked):
            out.append("The game's modes that count toward starting it are a list of their numbers.")
        elif [i for i in picked if i not in have]:
            out.append("%s has no mode the app sees completed numbered %s." % (
                p.label, ", ".join(str(i) for i in picked if i not in have)))
        elif n is None or not 1 <= n <= len(done_ids(spec, p)):
            out.append("It starts once 1 to %d of the game's modes ticked are completed." % len(done_ids(spec, p)))
    elif words[0] == "game_mode":                   # PAD-710
        n = _int_or_none(spec.place_mode)
        if not p.can("place"):
            out.append("Starting in the place of one of the game's own modes is not on %s yet (Mode says why)." % p.label)
        elif n is None or n not in {i for i, _nm, _c in p.places}:
            out.append("Pick the game's mode this one runs in the place of.")
    elif words[0] == "challenge":                   # PAD-615
        n = _int_or_none(spec.challenge)
        if not p.can("challenge"):
            out.append("Starting as one of the game's challenges is not on %s yet (Mode says why)." % p.label)
        elif n == CHALLENGE_NEW and not getattr(p, "challenge_menu", 0):
            out.append("A challenge of its own is not on %s: its start menu is not one the app can add to." % p.label)
        elif n != CHALLENGE_NEW and (n is None or not 0 <= n < len(p.challenges)):
            out.append("Pick the game's challenge the mode takes the place of.")
    elif words[0] == "battle":                      # PAD-589
        slot = _int_or_none(spec.roster_slot)
        if not p.can("roster"):
            out.append("Starting on a battle picked on the selection screen is not on %s yet (Mode says why)."
                       % p.label)
        elif slot is None or not 0 <= slot < len(p.roster):
            out.append("Pick the battle on the selection screen that starts the mode.")
    elif words[0] == "sequence":                    # PAD-314
        seq = spec.start_sequence
        names = dict(p.shots)
        if not isinstance(seq, list) or not all(isinstance(s, str) for s in seq):
            out.append("The shots that start the mode in order are a list of shot names.")
        elif len(seq) < SEQUENCE_MIN:
            out.append("Pick at least two shots, in order, that start the mode.")
        elif len(seq) > SEQUENCE_MAX:
            out.append("A mode starts on at most %d shots in order." % SEQUENCE_MAX)
        else:
            for s in seq:
                if s not in names:
                    out.append("%s has no shot called %r in the shots that start it." % (p.label, s))
    elif words[0] == "event":
        name = starts_on_event(spec)
        if not name:
            out.append("Pick the event that starts the mode.")
        elif name not in events:
            out.append("%s has no event %r to start on." % (p.label, name))
    if not ends:                                    # PAD-436: a mode that hands over never runs, so never ends
        return out
    kind, name = ends_on_parts(spec)
    if kind not in ("drain", "clock", "event"):
        out.append("A mode ends on the drain, on its clock only, or on one of the game's events.")
    elif kind == "event":
        if not name:
            out.append("Pick the event that ends the mode.")
        elif name not in events:
            out.append("%s has no event %r to end on." % (p.label, name))
    return out


# ---- what the build generates, and the runtime file --------------------------------
def asset_names(slug):
    """The names a build gives this mode's assets. Derived from the SLUG, not the slot,
    so reordering modes never renames anything; prefixed so they cannot collide with a
    stock node or clip."""
    stem = "PadMode_" + re.sub(r"[^A-Za-z0-9]", "_", slug)
    return {
        "screen_node": stem + "_Screen",
        "screen_text": stem + "_Screen." + stem + "_Screen_Words",
        "info_node": stem + "_Info",                     # PAD-547: its info line ("SUPER JACKPOT = 53,200,000")
        "info_text": stem + "_Info." + stem + "_Info_Words",
        "total_name_node": stem + "_TotalName",           # PAD-574: its TOTAL as the game's own: the word...
        "total_name_text": stem + "_TotalName." + stem + "_TotalName_Words",
        "total_node": stem + "_Total",                   # ...and under it the number, large
        "total_text": stem + "_Total." + stem + "_Total_Words",
        "points_node": stem + "_Points",                 # PAD-709: a scored shot's number, large under its bar
        "points_text": stem + "_Points." + stem + "_Points_Words",
        "clip": stem + "_Clip",
    }


def light_commands(spec, p):
    """(on, off) in the game's own light language. The colour sweep and the fade are
    tesla strike's own award pair (proven on the lamps, item 125) with our colour."""
    if spec.light_on_raw.strip() or spec.light_off_raw.strip():
        return spec.light_on_raw.strip(), spec.light_off_raw.strip()
    r, g, b = (int(spec.light_color[i:i + 2], 16) for i in (1, 3, 5))
    on = ("blele --sweep 0 --lts %d --red %d --green %d --blue %d --freq 10 --use_alpha 1 --alpha 255"
          % (p.light_lts, r, g, b))
    off = "blele --sweep 1 --lts %d --fade 20 --rgb 0 --freq 10 --delay_start 15 --end 1" % p.light_lts
    return on, off


def runtime_cfg(spec, slug, sound_key=None, own_sounds=None, own_sound_ms=None):
    """The file ``mode.so`` reads, generated. ``sound_key`` is the 16-hex container key of
    the mode's own end sound once a build has appended it; without one the game's own
    time-up callout plays. ``own_sounds`` is this mode's carriers once a build has put its
    sounds in the bank (``mode_sounds.assign_specs``): ``{"sound_start": request, ...}``.
    ``own_sound_ms`` is the calls' own lengths (``mode_sounds.call_ms``), so mode.so stops a
    carrier when its sound is over instead of holding the voice bus through the silence."""
    problems = validate(spec)
    if problems:
        raise ModeProjectError(" ".join(problems))
    p = profile(spec.title)
    if hands_over(spec, p):                  # PAD-436: the game's mini-wizard, nothing of its own
        return wizard_cfg(spec, slug, p)
    names = asset_names(slug)
    lines = [
        "# GENERATED by the Modes tab from modes/%s/mode.json - edit the mode there." % slug,
        "name           %s" % spec.name.strip(),
        "trigger        0x%08x %d" % (p.mask(start_shots(spec)), int(spec.start_count)),
        "seconds        %d" % int(spec.seconds),
        "shots          0x%08x" % p.mask(spec.scoring_shots),
        "award          %d" % int(spec.award),
    ]
    lines += multiball_lines(spec, p)       # item 167: nothing unless the mode is a multiball
    lines += ball_save_lines(spec, p)       # PAD-225: nothing unless it has a ball save (and no multiball)
    lines += magnet_lines(spec, p)          # PAD-381: nothing unless it holds the ball on the magnet
    lines += scoop_lines(spec, p)           # PAD-381: nothing unless it holds a ball in the scoop
    lines += coil_lines(spec, p)            # PAD-381: the other mechanisms it holds
    lines += shield_lines(spec, p)          # PAD-392: the shield targets toward the player while it runs
    lines += building_lines(spec, p)        # PAD-589: the building to a floor as it starts or on a shot
    lines += shake_lines(spec, p)           # PAD-414: the cabinet's shaker
    lines += toy_move_lines(spec, p)        # PAD-2074: the game's toys
    lines += online_lines(spec, p)          # PAD-1479: online co-op counts
    lines += show_lines(spec, p)            # PAD-418: the game's own light shows at its start and end
    if spec.screen and p.can("screen"):
        lines += [
            "screen_scene   %s" % ("hud" if p.drawn_screens else p.hud_scene),   # PAD-2152: hud = the drawn set
            "screen_node    %s" % names["screen_node"],
            "screen_text    %s" % names["screen_text"],
            "restore_after  %d" % int(spec.restore_after),
        ]
        from . import mode_boxes as MX
        if (p.drawn_screens and MX.clean_boxes(spec.screen_layout).get("timer_at")
                and MX.has_clock("", slug, spec)):              # PAD-2507: its seconds left, where they were put
            lines.append("screen_timer   %s" % MX.timer_path(slug))
    if spec.clip != "none" and p.can("clip"):
        lines.append("%-14s %s" % ("clip_start" if spec.clip_when == "start" else "clip_end", names["clip"]))
    if spec.lights and p.can("lights") and p.light_route == "inserts":
        lines.append("light_all      %s pulse" % spec.light_color.lstrip("#").lower())
    elif spec.lights and p.can("lights"):
        on, off = light_commands(spec, p)
        lines.append("light_owner    %d" % p.light_owner)
        if on:
            lines.append("light_on       %s" % on)
        if off:
            lines.append("light_off      %s" % off)
    follows = starts_on_with(spec)          # PAD-1537: an intro and an outro - none of the game's time-up calls
    if spec.countdown and p.can("countdown") and not follows:
        if p.callout_ten_seconds:             # a title may have the 5..1 count and no ten-seconds call
            lines.append("callout_at     10 %d" % p.callout_ten_seconds)
        lines.append("callout_count  %d" % p.callout_countdown)
    if spec.end_sound and sound_key and p.can("own_sound"):
        lines += ["sound_key      %s" % sound_key, "sound_callout  %d" % p.callout_time_up]
    elif p.callout_time_up and not follows:
        lines.append("callout_end    %d" % p.callout_time_up)
    lines += starts_cfg_lines(spec)
    lines += own_sound_lines(spec, own_sounds, own_sound_ms)
    if follows:                             # PAD-1537: it stacks, a layer of its own (mode_file.c makes it so)
        lines += ["game_modes     stack", "layer          0"]
    else:
        if not spec.stack:                  # item 140: only when off, so older files are unchanged
            lines.append("stack          no")
        lines += game_modes_lines(spec, p)   # PAD-363 / PAD-398
        lines += layer_lines(spec)           # PAD-1401
    lines += parameter_lines(spec, slug, p)
    lines += display_light_lines(spec)
    lines += more_to_start_lines(spec, p)    # PAD-227: nothing unless the mode has them
    lines = _starts_ends_lines(spec, lines, p)
    if starts_on_battle(spec) and p.can("roster") and getattr(spec, "roster_more", False):   # PAD-707
        at = next((i for i, line in enumerate(lines) if line.startswith("roster_slot ")), len(lines) - 1)
        lines.insert(at + 1, "roster_more    %s" % more_page(slug))
    return "\n".join(lines) + "\n"


def more_page(slug):
    """PAD-707: the stem of a new monster's nodes on the battle selection screen (the card build adds them)."""
    from . import battle_select
    return battle_select.page_of(slug)


# ---- PAD-518: more than one shot counted toward its start --------------------------------
#: the shots the `trigger` line's count may be made on besides the start shot (mode_file.c counts every hit of any
#: shot in its bits, so this is the tab's own limit: three, the most a title's pop bumpers come to)
START_OR_MAX = 2
#: the most hits a start shot (or an "and also" shot) can ask for; mode_file.c's count is an unsigned int
START_COUNT_MAX = 999


def start_shots(spec):
    """The shots whose hits count toward starting ``spec``: its start shot and its ``start_or`` ones, each once."""
    out = [spec.start_shot]
    for s in spec.start_or if isinstance(spec.start_or, list) else ():
        if isinstance(s, str) and s and s not in out:
            out.append(s)
    return out


def validate_start_or(spec, names):
    """The reasons ``start_or`` cannot be built, as sentences (``names``: the title's shots)."""
    rows = spec.start_or
    if not isinstance(rows, list) or len(rows) > START_OR_MAX:
        return ["A mode can count up to %d more shots toward its start." % START_OR_MAX]
    return ["%r is not a shot this game has." % s for s in rows if s not in names]


# ---- PAD-227: more than one thing to meet before it starts ---------------------------------
#: ``start_also`` rows mode_file.c takes (its ALSO_MAX)
START_ALSO_MAX = 3
AFTER_WHEN = ("ball", "game")


def _also_rows(spec):
    """``spec.start_also`` as ``[(shot, count)]``; None when it is not a list of pairs."""
    rows = spec.start_also
    if not isinstance(rows, list):
        return None
    out = []
    for row in rows:
        if not isinstance(row, (list, tuple)) or len(row) != 2:
            return None
        out.append((row[0], row[1]))
    return out


def validate_more_to_start(spec, p):
    """The reasons ``start_also`` / ``after`` cannot be built, as sentences."""
    out = []
    names = dict(p.shots)
    rows = _also_rows(spec)
    if rows is None or len(rows) > START_ALSO_MAX:
        out.append("A mode can also wait for up to %d other shots." % START_ALSO_MAX)
        rows = []
    for shot, count in rows:
        if shot not in names:
            out.append("%s has no shot called %r." % (p.label, shot))
        if isinstance(count, bool) or not isinstance(count, int) or not 1 <= count <= START_COUNT_MAX:
            out.append("Each other shot it waits for is hit 1 to %d times." % START_COUNT_MAX)
    after = spec.after if isinstance(spec.after, str) else None
    if after is None:
        out.append("The mode it starts after is a mode's name.")
    elif after.strip():
        if after.strip() == spec.name.strip():
            out.append("A mode cannot wait for itself to run first.")
        if spec.after_when not in AFTER_WHEN:
            out.append("The mode it starts after has run this ball or this game.")
    return out


def more_to_start_lines(spec, p):
    """The ``trigger_also`` and ``after`` lines (nothing at the defaults, so every file made
    before PAD-227 stays byte-identical)."""
    lines = ["%-14s 0x%08x %d" % ("trigger_also", p.mask([shot]), int(count))
             for shot, count in _also_rows(spec) or ()]
    if isinstance(spec.after, str) and spec.after.strip():
        lines.append("%-14s %s %s" % ("after", spec.after_when, spec.after.strip()))
    return lines


def own_challenge_problems(entries, room):
    """PAD-615 round 3: ``{key: [sentence]}`` for the project's modes that are new challenges of their own on the
    game's start menu. ``entries`` is ``[(key, name, what)]`` - one per such mode, form or blocks (``what``: "the
    blocks mode" / "the form mode", for the sentence) - and ``room`` how many the menu holds. Two under one name would
    be listed twice (the menu shows names in capitals, so case does not tell them apart); more than ``room`` would
    leave some off the menu, which ones depending on the order the card loads them."""
    out = {}
    by_name = {}
    for key, name, what in entries:
        by_name.setdefault(name.strip().upper(), []).append((key, name.strip(), what))
    for same in by_name.values():
        if len(same) < 2:
            continue
        for key, name, _what in same:
            others = ", ".join(w for k, _n, w in same if k != key)
            out.setdefault(key, []).append(
                "Another mode (%s) is also a new challenge of its own called %s: the game's start menu would list it "
                "twice. One mode per challenge is enough: set the other one's start back, or delete it." % (others, name))
    if room and len(entries) > room:
        for key, _name, _what in entries:
            out.setdefault(key, []).append(
                "%d modes in this project are new challenges of their own, and the game's start menu has room for "
                "%d: take one off." % (len(entries), room))
    return out


def after_problems(modes):
    """``{slug: [sentence]}`` for each of ``modes`` (``[(slug, ModeSpec)]``, one project's)
    whose ``after`` names no mode of the project: on the card it would never start."""
    have = {spec.name.strip() for _slug, spec in modes}
    out = {}
    for slug, spec in modes:
        after = spec.after.strip() if isinstance(spec.after, str) else ""
        if after and after not in have:
            out[slug] = ["%s starts only after %s, and no mode is called that." % (spec.name.strip(), after)]
    return out


# ---- item 157: the display priority and the lit shots ------------------------------------
#: ``light_shots_pattern`` values: what mode_file.c's ``light_shots`` takes
LIGHT_PATTERNS = ("solid", "blink", "pulse", "chase")
#: the display priority the tab suggests: a mode's (MODE_SDK.md "Display priority")
DISPLAY_PRIORITY_MODE = 180


def _priority_value(spec):
    """``spec.priority`` as an int 0..255; None when it is not one."""
    v = spec.priority
    if isinstance(v, bool):
        return None
    if isinstance(v, str) and v.strip().isdigit():
        v = int(v.strip())
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    return v if isinstance(v, int) and 0 <= v <= 255 else None


def validate_display_lights(spec):
    """The reasons ``priority`` / ``light_shots`` cannot be built, as sentences."""
    out = []
    if _priority_value(spec) is None:
        out.append("The display priority is 0 (none) to 255.")
    colour = spec.light_shots
    if colour and not (isinstance(colour, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", colour)):
        out.append("The color of the lit shots is not a color like #ff6000.")
    if spec.light_shots_pattern not in LIGHT_PATTERNS:
        out.append("The lit shots are solid, blink, pulse or chase.")
    return out


def display_light_lines(spec):
    """The mode-file lines for the display priority and the lit shots (mode_file.c's
    ``priority`` and ``light_shots``). Nothing at the defaults, so every file generated
    before item 157 stays byte-identical; an older mode.so logs the keys and skips them."""
    lines = []
    prio = _priority_value(spec)
    if prio:
        lines.append("%-14s %d" % ("priority", prio))
    if spec.light_shots:
        lines.append("%-14s %s %s" % ("light_shots", spec.light_shots.lstrip("#").lower(), spec.light_shots_pattern))
    return lines


# ---- a mode's own sounds (item 150) ---------------------------------------------------
def _validate_own_sounds(spec, folder):
    out = []
    for label, name in (("start sound", spec.sound_start), ("shot sound", spec.sound_shot),
                        ("music", spec.music)):
        if name and folder is not None and not os.path.isfile(os.path.join(folder, name)):
            out.append("The %s file %s is not in the mode's folder." % (label, name))
    try:
        every = int(spec.sound_shot_every)
    except (TypeError, ValueError):
        every = 0
    if spec.sound_shot and every < 1:
        out.append("The shot sound plays on every shot, or every 2nd, 3rd...")
    return out


#: PAD-1637: the own sounds a music mode can have a file of its own for, and the highest music mode
OWN_MODE_KEYS = ("sound_start", "sound_shot", "sound_end", "music")
OWN_MODE_MAX = 8


def alt_key(key, m):
    """PAD-1637: the own-sound key of *key*'s file for music mode *m* (``music@2``)."""
    return "%s@%d" % (key, int(m))


def split_key(key):
    """PAD-1637: ``(key, music mode)`` of an own-sound key: ``music@2`` -> ``("music", 2)``, ``music`` -> 1."""
    k, _sep, m = str(key).partition("@")
    return (k, int(m)) if m.isdigit() else (str(key), 1)


def own_mode_files(spec):
    """PAD-1637: ``[(key, music mode, file name)]`` of the files *spec* has for music modes 2.., in key then mode
    order (junk dropped)."""
    got = getattr(spec, "sound_modes", None)
    out = []
    if not isinstance(got, dict):
        return out
    for key in OWN_MODE_KEYS:
        files = got.get(key)
        if not isinstance(files, dict):
            continue
        for m, name in files.items():
            try:
                m = int(m)
            except (TypeError, ValueError):
                continue
            if 2 <= m <= OWN_MODE_MAX and name:
                out.append((key, m, str(name)))
    return sorted(out, key=lambda t: (OWN_MODE_KEYS.index(t[0]), t[1]))


def own_mode_file_name(key, m, ext=".wav"):
    """PAD-1637: the mode folder's name for *key*'s file in music mode *m*."""
    return "%s_music_mode_%d%s" % (key, int(m), ext)


def set_own_mode_file(spec, key, m, name):
    """PAD-1637: *spec*'s file for *key* in music mode *m* is *name* ("" forgets it)."""
    if key not in OWN_MODE_KEYS or not 2 <= int(m) <= OWN_MODE_MAX:
        raise ModeProjectError("%s in music mode %s is not one a mode can have" % (key, m))
    got = {k: dict(v) for k, v in (spec.sound_modes or {}).items() if isinstance(v, dict)}
    files = got.setdefault(key, {})
    if name:
        files[str(int(m))] = name
    else:
        files.pop(str(int(m)), None)
    spec.sound_modes = {k: v for k, v in got.items() if v}


def own_sound_lines(spec, own_sounds, ms=None):
    """The mode-file lines for the sounds this mode has a WAV for AND a carrier: the
    ``sound_start`` / ``sound_shot`` / ``sound_end`` / ``music`` keys mode_file.c reads. The
    end call's WAV is ``end_sound``. Older mode.so files skip these keys and play the stock
    calls, which ``callout_end`` above still names. *ms* is the calls' own lengths
    (``mode_sounds.call_ms``), written after each call's request."""
    if not own_sounds:
        return []
    from . import mode_sounds as MS
    have = {"sound_start": spec.sound_start, "sound_shot": spec.sound_shot,
            "sound_end": spec.end_sound, "music": spec.music}
    picked = {k: r for k, r in own_sounds.items() if have.get(k)}
    if "music" in picked and own_sounds.get("music_sid"):
        picked["music_sid"] = own_sounds["music_sid"]      # item 150 follow-up: its own bed
    lines = MS.cfg_lines(picked, shot_every=int(spec.sound_shot_every or 1), ms=ms)
    carried = {int(r) for k, r in picked.items() if k in MS.SOUND_KEYS}
    # PAD-1637: a music mode's own file for a sound, on its own carrier: `<key>@<m> <request> ...`
    for key, r in sorted(own_sounds.items()):
        base, m = split_key(key)
        if m < 2 or base not in MS.SOUND_KEYS or not isinstance(r, int):
            continue
        one = {base: r}
        if base == "music" and own_sounds.get(key + "_sid"):
            one["music_sid"] = own_sounds[key + "_sid"]
        for ln in MS.cfg_lines(one, shot_every=int(spec.sound_shot_every or 1), ms={base: (ms or {}).get(key)}):
            lines.append("%s@%d %s" % (base, m, ln[len(base):].strip()))
        carried.add(int(r))
    # item 163: the carriers whose own record key the mode swaps for its appended record's
    lines += ["swap           %d %s %s" % (int(r), stock, ours)
              for r, stock, ours in own_sounds.get("swaps") or () if int(r) in carried]
    # PAD-595: the carriers pointed at a sound id of a sound bank of the mode's own, per play
    lines += ["sid            %d %d" % (int(r), int(sid))
              for r, sid in own_sounds.get("sids") or () if int(r) in carried]
    return lines


# ---- how often a mode can start (item 139) -------------------------------------------
#: ``starts`` values other than a count. A count N (1..99) means "up to N times a game".
STARTS_POLICIES = ("unlimited", "once_per_game", "once_per_ball")
STARTS_MAX = 99
COOLDOWN_MAX = 3600


def _normalize_starts(spec):
    """A count or a cooldown typed as text ("3") becomes a number; anything else is left
    as it is, for :func:`validate_starts` to name."""
    for name in ("starts", "cooldown"):
        v = getattr(spec, name)
        if isinstance(v, str) and v.strip().isdigit():
            setattr(spec, name, int(v.strip()))
        elif isinstance(v, float) and v.is_integer():
            setattr(spec, name, int(v))


def _starts_value(spec):
    """``spec.starts`` as a policy name or an int 1..99; None when it is neither."""
    v = spec.starts
    if isinstance(v, bool):
        return None
    if isinstance(v, str):
        s = v.strip()
        if s in STARTS_POLICIES:
            return s
        if not s.isdigit():
            return None
        v = int(s)
    if isinstance(v, int) and 1 <= v <= STARTS_MAX:
        return v
    return None


def _cooldown_value(spec):
    """``spec.cooldown`` as an int 0..3600; None when it is not one."""
    v = spec.cooldown
    if isinstance(v, bool):
        return None
    if isinstance(v, str) and v.strip().isdigit():
        v = int(v.strip())
    if isinstance(v, int) and 0 <= v <= COOLDOWN_MAX:
        return v
    return None


def validate_starts(spec):
    """The reasons ``starts`` / ``cooldown`` cannot be built, as sentences."""
    out = []
    if _starts_value(spec) is None:
        out.append("How often it can start is once a game, once a ball, any number of times, "
                   "or up to 1 to %d times a game." % STARTS_MAX)
    if _cooldown_value(spec) is None:
        out.append("The wait after it ends is 0 to %d seconds." % COOLDOWN_MAX)
    return out


def starts_cfg_lines(spec):
    """The mode-file lines for ``starts`` and ``cooldown``. Nothing for the defaults
    (any number of times, no wait), so every file generated before item 139 - the one
    KAIJU RUSH ran on a real machine with included - stays byte-identical, and an older
    ``mode.so`` never meets a key it would skip."""
    lines = []
    starts, cooldown = _starts_value(spec), _cooldown_value(spec)
    if starts is not None and starts != "unlimited":
        lines.append("%-14s %s" % ("starts", starts))
    if cooldown:
        lines.append("%-14s %d" % ("cooldown", cooldown))
    return lines


def starts_words(spec):
    """How often the mode can start, in words - what the Modes tab shows."""
    starts, cooldown = _starts_value(spec), _cooldown_value(spec)
    if starts is None:
        words = "Can start: (choose how often)"
    elif starts == "unlimited":
        words = "Can start: any number of times"
    elif starts == "once_per_game":
        words = "Can start: once a game, for each player"
    elif starts == "once_per_ball":
        words = "Can start: once a ball, for each player"
    elif starts == 1:
        words = "Can start: once a game, for each player"
    else:
        words = "Can start: up to %d times a game, for each player" % starts
    if cooldown:
        words += "; not again until %d s after it ends" % cooldown
    return words


# ---- item 141: the Advanced section's parameters ---------------------------------------
AWARD_LADDERS = ("rising", "fixed")
SECOND_CLIP_KINDS = ("same", "title", "file")
#: the runtime's limits (sdk/mode_file.c): SHOT_AWARD_MAX, and CALLOUT_AT_MAX less the one
#: the countdown uses
SHOT_AWARD_MAX = 16
CALLOUT_AT_MAX = 8
RESTORE_AFTER_MAX = 60
#: how many sound requests (callout ids) each title's game has: read from the game ELF's
#: request table (sound_requests.locate_sound_requests; item 141 on the Pro 1.15 card, where
#: request 1295 chains to sid 1998 as item 130 found). An id at or past it is no callout.
CALLOUT_REQUESTS = {"godzilla_pro_1_15": 2030}


def second_clip_name(slug):
    """The bank name of a mode's SECOND clip (clip_both title or file)."""
    return asset_names(slug)["clip"] + "2"


def callout_choices(p):
    """``[(label, id)]``: the title's callouts a mode can play at a chosen second. Only ids
    measured to play are named (item 125 on Godzilla Pro 1.15: the ten-seconds call and the
    time-up call); any other id is typed by hand."""
    return [("Ten seconds left", p.callout_ten_seconds), ("Time is up", p.callout_time_up)]


def _int_or_none(v):
    try:
        return int(str(v).replace(",", "").strip())
    except (TypeError, ValueError):
        return None


#: The most one award may be on a title with 32-bit scores (TitleProfile.score_bits 32): the
#: game multiplies it by a byte multiplier and adds it with no carry check, so this is what 255x
#: still fits in 32 bits. pad_mode_runtime.c also cuts each award to the room left in the score.
SCORE32_AWARD_MAX = 0xffffffff // 255


def validate_parameters(spec, p, folder=None):
    """The Advanced section's reasons this mode cannot be built, as sentences."""
    out = []
    names = dict(p.shots)
    if getattr(p, "score_bits", 64) == 32:
        big = _int_or_none(spec.award)
        if big is not None and big > SCORE32_AWARD_MAX:
            out.append("%s keeps its scores in 32 bits, so a shot can pay at most %s points."
                       % (p.label, format(SCORE32_AWARD_MAX, ",")))
    if spec.award_ladder not in AWARD_LADDERS:
        out.append("The award ladder is rising or fixed.")
    if not isinstance(spec.shot_award, list):
        out.append("The per-shot awards are a list of [shot, points].")
    else:
        if len(spec.shot_award) > SHOT_AWARD_MAX:
            out.append("A mode can set its own points on at most %d shots." % SHOT_AWARD_MAX)
        seen = set()
        for row in spec.shot_award:
            if not isinstance(row, (list, tuple)) or len(row) != 2:
                out.append("A per-shot award is [shot, points].")
                continue
            shot, points = row
            if not isinstance(shot, str):               # hand-edited JSON: a list is no name
                out.append("A per-shot award is [shot, points].")
                continue
            if shot not in names:
                out.append("%s has no shot called %r to pay its own points." % (p.label, shot))
            elif shot in seen:
                out.append("%s has its own points twice." % shot)
            seen.add(shot)
            n = _int_or_none(points)
            if n is None or n == 0:                  # PAD-314: a minus number is a penalty
                out.append("%s's own points must be a whole number, not 0 (a minus number takes points away)." % shot)
            elif n < 0 and shot in spec.scoring_shots:
                out.append("%s scores, so it cannot take points away too: untick it under Shots that score." % shot)
            elif getattr(p, "score_bits", 64) == 32 and abs(n) > SCORE32_AWARD_MAX:
                out.append("%s's own points can be at most %s: %s keeps its scores in 32 bits."
                           % (shot, format(SCORE32_AWARD_MAX, ","), p.label))
    if spec.end_shot == END_SHOT_OTHERS:             # PAD-314
        if not other_shots(spec, p):
            out.append("Every shot scores, so no shot is left to end the mode.")
    elif isinstance(spec.end_shot, list):            # PAD-314: any of these shots
        if not all(isinstance(s, str) for s in spec.end_shot):
            out.append("The shots that end the mode are a list of shot names.")
        elif not spec.end_shot:
            out.append("Tick a shot that ends the mode, or pick (no shot).")
        else:
            for s in spec.end_shot:
                if s not in names:
                    out.append("%s has no shot called %r to end the mode." % (p.label, s))
    elif spec.end_shot and (not isinstance(spec.end_shot, str) or spec.end_shot not in names):
        out.append("%s has no shot called %r to end the mode." % (p.label, spec.end_shot))
    both = spec.clip_both
    if not isinstance(both, dict):
        out.append("The second clip is not set up right.")
    elif both:
        kind = both.get("clip")
        if kind not in SECOND_CLIP_KINDS:
            out.append("The second clip is the same clip, a title card, or a video file.")
        if spec.clip == "none":
            out.append("A second clip plays at the other end from the first: choose the first clip.")
        if kind == "title":
            secs = both.get("seconds", 4.0)
            try:
                ok = 1 <= float(secs) <= 30
            except (TypeError, ValueError):
                ok = False
            if not ok:
                out.append("A title-card second clip runs 1 to 30 seconds.")
        if kind == "file":
            name = both.get("file") or ""
            if not name:
                out.append("Choose the video file for the second clip.")
            elif folder is not None and not os.path.isfile(os.path.join(folder, name)):
                out.append("The second clip file %s is not in the mode's folder." % name)
    if not isinstance(spec.callout_at, list):
        out.append("The callouts at chosen seconds are a list of [seconds left, id].")
    else:
        room = CALLOUT_AT_MAX - (1 if spec.countdown else 0)
        if len(spec.callout_at) > room:
            out.append("A mode can make at most %d callouts at chosen seconds%s." %
                       (room, " besides the countdown's" if spec.countdown else ""))
        for row in spec.callout_at:
            if not isinstance(row, (list, tuple)) or len(row) != 2:
                out.append("A callout at a chosen second is [seconds left, id].")
                continue
            secs, cid = _int_or_none(row[0]), _int_or_none(row[1])
            if secs is None or not 0 <= secs < max(1, _int_or_none(spec.seconds) or 0):
                out.append("A callout at %s seconds left must be under the mode's %s seconds."
                           % (row[0], spec.seconds))
            limit = CALLOUT_REQUESTS.get(p.key, 0x10000)
            if cid is None or not 1 <= cid < limit:
                out.append("Callout id %r is not a callout number (%s has 1 to %d)."
                           % (row[1], p.label, limit - 1))
    # restore_after is written only with the mode's own screen (runtime_cfg), so it is
    # checked only then: a value that does nothing never blocks a build
    ra = _int_or_none(spec.restore_after)
    if spec.screen and (ra is None or not 1 <= ra <= RESTORE_AFTER_MAX):
        out.append("The screen stays up 1 to %d seconds after the mode ends." % RESTORE_AFTER_MAX)
    return out


def parameter_lines(spec, slug, p):
    """The runtime lines for the Advanced section. Nothing at its defaults, so a mode that
    never opens it generates the same bytes as before item 141."""
    lines = []
    names = asset_names(slug)
    if spec.award_ladder == "fixed":
        lines.append("award_ladder   fixed")
    for shot, points in spec.shot_award:
        n = _int_or_none(points)
        if n < 0:                                    # PAD-314: a minus number takes points away
            lines.append("shot_penalty   0x%08x %d" % (p.mask([shot]), -n))
        else:
            lines.append("shot_award     0x%08x %d" % (p.mask([shot]), n))
    if spec.end_shot == END_SHOT_OTHERS:      # PAD-314: one mask of every shot that is not the mode's own
        lines.append("end_shot       0x%08x" % p.mask(other_shots(spec, p)))
    elif end_shot_list(spec):                 # one shot, or (PAD-314) any of a list: one mask
        lines.append("end_shot       0x%08x" % p.mask(end_shot_list(spec)))
    if spec.clip_both and spec.clip != "none" and p.can("clip"):   # item 148 (j): no clip, no second
        other = "clip_end" if spec.clip_when == "start" else "clip_start"
        name = names["clip"] if spec.clip_both.get("clip") == "same" else second_clip_name(slug)
        lines.append("%-14s %s" % (other, name))
    for secs, cid in spec.callout_at:
        lines.append("callout_at     %d %d" % (_int_or_none(secs), _int_or_none(cid)))
    return lines


def _starts_ends_lines(spec, lines, p, ends=True):
    """Item 147: an event start REPLACES the trigger line (so a mode.so older than events
    logs the file NOT VALID rather than starting it on a shot); a start on a shot and an
    end on the drain write exactly what they wrote before. PAD-314: a start on shots in
    order replaces it the same way, with one ``trigger_seq`` line per shot and, when any
    other shot starts the sequence over, a ``trigger_seq_reset`` of every playfield shot
    not in it."""
    event = starts_on_event(spec)
    out = list(lines)
    if event:
        out = [line for line in out if not line.startswith("trigger ")]
        out.insert(2, "starts_on      event %s" % event)
    elif starts_on_battle(spec) and p.can("roster"):   # PAD-589: only the pick starts it (no trigger line)
        out = [line for line in out if not line.startswith("trigger ")]
        out.insert(2, "roster_slot    %d" % int(spec.roster_slot))
    elif starts_on_place(spec) and p.can("place"):   # PAD-710: only the game starting its mode starts it
        out = [line for line in out if not line.startswith("trigger ")]
        out.insert(2, "in_place_of    %d" % int(spec.place_mode))
    elif starts_on_with(spec) and p.can("with"):     # PAD-1537: with one of the game's own modes (no trigger line)
        out = [line for line in out if not line.startswith("trigger ")]
        out.insert(2, "starts_on      with_game %d" % int(spec.with_mode))
    elif starts_on_done(spec) and p.can("done"):     # PAD-747: the game's modes completed (no trigger line)
        out = [line for line in out if not line.startswith("trigger ")]
        ids = done_ids(spec, p)
        everyone = len(ids) == len(getattr(p, "done_modes", ()) or ())
        out.insert(2, ("starts_on      completed %d" % int(spec.done_count))
                   + ("" if everyone else " " + " ".join(str(i) for i in ids)))
    elif starts_on_challenge(spec) and p.can("challenge"):   # PAD-615: only the challenge game's pick starts it
        out = [line for line in out if not line.startswith("trigger ")]
        n = int(spec.challenge)
        out.insert(2, "challenge      %s" % ("new" if n == CHALLENGE_NEW else n))
        launch = _int_or_none(getattr(spec, "challenge_launch", 0)) or 0              # PAD-643
        if launch:
            out.insert(3, "challenge_launch %s" % ("player" if launch < 0 else max(1, min(60, launch // 1000))))
    elif starts_on_sequence(spec):
        out = [line for line in out if not line.startswith("trigger ")]
        seq = ["%-14s 0x%08x" % ("trigger_seq", p.mask([s])) for s in spec.start_sequence]
        if spec.sequence_reset_any:
            others = [n for n in playfield_shots(p) if n not in spec.start_sequence]
            if others:
                seq.append("%-14s 0x%08x" % ("trigger_seq_reset", p.mask(others)))
        out[2:2] = ["starts_on      sequence"] + seq
    elif starts_on_select(spec) and p.can("screen"):  # PAD-2107: its trigger opens MODE SELECT, the pick starts it
        at = next((i + 1 for i, line in enumerate(out) if line.startswith("trigger ")), 2)
        out[at:at] = ["starts_on      select", "select_title   %s" % select_title(spec)]
    if not ends or starts_on_with(spec):                                     # PAD-436: a mode that hands over never runs
        return out
    kind, name = ends_on_parts(spec)
    if kind == "clock":
        out.append("ends_on        clock")
    elif kind == "event" and name:
        out.append("ends_on        event %s" % name)
    return out
