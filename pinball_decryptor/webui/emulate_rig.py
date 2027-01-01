"""The Spike 2 rig's helpers, as the web Emulate tab calls them.

The rig's module-level functions (``setup_state``, ``state_text``,
``watch_cmd``, ``kill_cmd``, ``parse_cache_list``...) live in
:mod:`pinball_decryptor.webui.emulate_core`, which is Tk-free; this module
re-exports the ones the tab calls, under the names it calls them by.

The tab's word lists and numbers (the countries, the power choices, the
tooltips, the poll periods) and three small helpers were class attributes
of the Tk ``EmulatePanel`` until the cut-over.  They are defined HERE now,
word for word, as plain module constants and functions: nothing in this
module needs a window.

``runtime_prompt`` (the old ``_runtime_ui``) is imported for ``notice``,
``ensure``, its state sets and ``ask_before_replacing`` (the consent that
names the save states: ONE wording, asked on the page).  Only
``offer_from_file`` is not called, because it runs ``runtime.install`` on
the calling thread; its question sentence is below as
:func:`from_file_question`.
"""

import json
import os

from ..core import runtime
from pinball_decryptor.webui import runtime_prompt as _runtime_ui  # noqa: F401  (re-exported)
from .emulate_core import (  # noqa: F401  (re-exported)
    colima_resource_args, colima_start_argv, mac_pacer_env,
    FIRST_SET_NOTE, FIRST_SET_WORDS, MULTI_IMAGE_NOTE, _ADVANCING_HINT, _CARD_COPY_RE, _COPY_EXPLAIN,
    box_build_line, box_explain,
    _CREATE_FLAGS as CREATE_FLAGS, _MODES_EXPLAIN, _MULTIBOOT_PROBE_S,
    _NEEDS_WSL_RESTART, _OVERRIDE_EXPLAIN, _WSL_BOOT_TEXT, _WSL_BOOT_TICKS,
    DOCKER_URL, assets_fingerprint, cache_boot_text, card_copy_progress,
    docker_cli, docker_engine, docker_state, engine_setup_plan, human_size,
    kill_cmd, load_cmd, multiboot_cmd, overrides_dir, overrides_reason, spike3_overrides_dir,
    linux_root_head, restart_cmd, savestates_possible,
    override_base_card, parse_cache_list, parse_cache_meta, parse_multiboot,
    parse_spike3, cache_last_used, cache_unused, CACHE_UNUSED_DAYS,
    parse_status,
    playfield_launch, preview_modes_reason, renderer_text, rig_available,
    spike3_cmd, spike3_check_cmd, spike3_setup_cmd, spike3_launch_cmd, spike3_menushot_cmd, spike3_stop_cmd, spike3_see_cmd, spike3_watch_cmd, spike3_live_cmd, spike3_room_cmd, spike3_bot_cmd, spike3_pad_cmd, spike3_load_cmd, spike3_slots_cmd, spike3_keyfile,
    spike3_rig_present, spike3_here, parse_s3check,
    rig_cmd, rig_cmd_root, rig_dir, setup_fix_steps, setup_fixable,
    setup_notice,
    setup_ok, setup_report, setup_report_darwin, setup_settled, setup_state,
    menushot_cmd, slot_up_cmd, state_text, status_cmd, watch_cmd, which_tool,
    windows_python, wsl_home,
)
from .emulate_core import _wsl_path as wsl_path  # noqa: F401

#: Wall-clock cap handed to ``watch.sh``: 0 is none.  A run started here
#: goes on until it is stopped or its window is closed (PAD-585: David does
#: not want the emulator stopping itself after so many minutes).  Runs
#: started by hand or by a rig job keep ``watch.sh``'s own default cap.
BACKSTOP_MIN = 0

#: Status poll period.  Each poll is one ``wsl.exe`` round trip, so this is
#: slow enough to cost nothing and fast enough to feel live.
POLL_MS = 2000

#: Poll period when the rig is IDLE.  A run in progress is worth a
#: two-second heartbeat; a machine with no emulator on it is not worth a
#: `wsl.exe` spawn every two seconds for as long as the app is open — that
#: is 1,800 WSL round trips an hour to be told "off" each time, and after
#: a Windows reboot the first of them boots the whole WSL VM.  A run this
#: app starts flips to POLL_MS immediately (the status says so), so the
#: only thing this delays is noticing a run somebody started in a
#: terminal, by a few seconds.
POLL_IDLE_MS = 10000

#: The game's own country table, IN ITS ORDER, because the position is the
#: number: a Spike 2 CPU board's DIP bank (SW1) reports an index into this
#: list, and the game's country init reads ``(switches >> 8) & 0x7f`` off
#: the cabinet word.  Decoded from stranger_things 1.12.0 (message ids
#: 1421..1450, table 0x731aac); the names are the game's, written in
#: ordinary case.  Index 0 is all switches OFF - a US machine from the
#: factory, and what the emulator has always reported.
#:
#: The same number goes into the country the machine is SET to (the
#: shim's PAD_COUNTRY, EEPROM 0x140), because that - not the switches - is
#: what the game shows on its boot screen: David picked Denmark and D&D
#: still said U.S.A., since the switches only ever flag the stored country
#: for an operator to confirm.
COUNTRIES = (
    "U.S.A.", "Austria", "Belgium", "Canada 1", "Netherlands", "Finland",
    "France", "Germany", "Italy", "Denmark", "Norway", "Sweden",
    "Switzerland", "Australia", "U.K.", "Greece", "New Zealand",
    "Portugal", "Spain", "Chuck E. Cheese", "South Africa", "Japan",
    "Croatia", "Middle East", "Taiwan", "Russia", "Canada 2", "Lithuania",
    "China", "Indonesia")

#: The row's untouched choice, and it is NOT "U.S.A.": the country is
#: saved in the machine, so a U.S.A. that sent nothing could never undo a
#: Denmark picked last week.  This one sends nothing and leaves the
#: machine as the game has it - including a country changed in the game's
#: own setup - which is how the emulator ran before the row existed.
COUNTRY_GAME = "As set in the game"

#: (label, what Start adds).  A Spike 2 CPU board was made in a 60 Hz
#: version for US games and a 50 Hz version for European ones, and the
#: game refuses to run a 60 Hz board on 50 Hz mains.  PAD_MAINS_HZ is the
#: mains (run_game.sh), PAD_FACTORY_HZ the board (hwshim.c).  The first
#: choice adds nothing: it is the bench the emulator has always been.
POWER_CHOICES = (
    ("60 Hz mains", ()),
    ("50 Hz mains, European machine",
     ("PAD_MAINS_HZ=50", "PAD_FACTORY_HZ=50")),
    ("50 Hz mains, US machine",
     ("PAD_MAINS_HZ=50", "PAD_FACTORY_HZ=60")),
)

COUNTRY_TIP = (
    "The country the machine is set to: the one on the boot screen, and "
    "the coin settings that go with it. A real Spike 2 CPU board also has "
    "a bank of eight DIP switches (SW1) for the country, and those are set "
    "to match.\n\n“As set in the game” leaves both alone, which "
    "is how the emulator has always run: the game keeps the country it "
    "has stored, U.S.A. unless it was changed in its own setup. A country "
    "picked here stays set in the machine. Takes effect at the next Start.")

POWER_TIP = (
    "Spike 2 CPU boards were made in a 60 Hz version for US games and a "
    "50 Hz version for European ones, and a US board on 50 Hz mains "
    "refuses to run: “this machine will not operate in this "
    "country”.\n\n60 Hz is how the emulator has always run. "
    "European machine is a 50 Hz board on 50 Hz mains. US machine is the "
    "refusal a US game gives on European power, and the emulator leaves "
    "it on screen rather than pressing past it. Takes effect at the next "
    "Start.\n\nNot every game refuses: the newer code asks about the mains "
    "once at power-up and answers itself when its own reading is not ready "
    "yet, and the home machines carry no mains check at all. When the card "
    "you picked is one of those, it says so under this row.")

EDITION_TIP = (
    "Which model the machine is: Premium, LE, on some titles SLE, and the "
    "named editions a game has a title of its own for (Godzilla 70th "
    "Anniversary, Elvira's Blood Red Kiss LE...). One Premium/LE card runs "
    "all of them, and the machine tells the game which one it is with a "
    "model code on its CPU board. This sets that code.\n\n"
    "The game names the machine by it in the service menu (BATMAN SLE) and "
    "goes by it for its Pro or Premium/LE check, the LE number and a title's "
    "own feature here and there. The boot screen is part of the card's game "
    "program, so it stays the same.\n\nThe list is what the picked "
    "card's own game program takes, read off the card. A Pro card runs as a "
    "Pro whatever the board says, so it has nothing to pick. The first "
    "choice is the model the card was built as, which is how the emulator "
    "has always run. Takes effect at the next Start.")


def edition_own_label(built):
    """The Edition row's first choice: the model the card was built as."""
    return "%s (the card's own)" % built if built else "The card's own"


def edition_note(editions, built):
    """The line under the machine row once the card has been read, or "":
    nothing while the probe runs, and nothing on a card with choices (the
    list says it)."""
    if editions is None or editions.get("choices"):
        return ""
    if built == "Pro":
        return ("This card is a Pro build: it runs as a Pro whatever the "
                "machine says. Pick its Premium/LE card to choose an edition.")
    if built:
        return ("This card's game program runs one model only (%s), so there "
                "is no edition to pick." % built)
    return ""


#: The cost, spelled out beside the section it belongs to.
#:
#: IT WAS A CHECKBOX UNTIL 2026-08-10, and David removed it: "remove the
#: checkbox for 'enable save state' and just keep the tooltip, but put it
#: on the save states title with a blue (i) button to the right of it like
#: we normally do."  So the feature is simply ON, and this text stopped
#: being a warning attached to a choice and became a description of what
#: the section does — the cost is still stated, because a save really does
#: freeze the game for a few seconds and every slot really is disk.
STATES_TIP = (
    "Save states snapshot the WHOLE running game so you can jump back "
    "to that exact moment later - including in a future session, or "
    "after replacing assets, to compare how a mode looks.\n\n"
    "The cost:\n"
    "• each slot stores roughly 50-150 MB on the emulator's disk "
    "(snapshots compress ~20x; a save briefly needs ~1.5 GB free "
    "while it packs)\n"
    "• saving freezes the game and its sound for a few seconds "
    "while the snapshot is written\n"
    "• slots stay on disk until deleted below\n\n"
    "The virtual playfield window carries the Save/Load state controls "
    "for these 10 slots, and Launch above starts the emulator straight "
    "into one.")

#: The Launch button's honest timeline — from cold, the boot comes
#: first and the save takes over only once the game is up.
LAUNCH_TIP = (
    "Starts the emulator straight into the selected slot.\n\n"
    "From cold, the emulator has to boot first: the game comes up on "
    "screen and runs for a little while (roughly half a minute with "
    "everything warm) before the save state takes over. If the "
    "emulator is already running, the slot loads into it right away — "
    "a load takes about 10–15 seconds either way.")

#: What the box says before any card has been looked at — the same
#: sentence it carried when it was a plain switch.
SELECT_TIP_IDLE = (
    "A multi-image card carries a boot menu: the machine shows it at "
    "power-up and you pick which build to boot with the flipper "
    "buttons.\n\nPick a card and this box fills itself in — ticked when "
    "the card carries a menu, and left alone when it does not.")

#: While the answer is on its way.  Said out loud because the box is
#: showing the PREVIOUS card's answer until it lands.
SELECT_TIP_BUSY = "Looking at the card for a boot menu…"

#: What the opt-in says when it is off, and when it is on.  Two sentences
#: each, and the ON one names the cost: preparing the edits happens at
#: Start and a re-encode is not instant, so a user who ticks this and then
#: waits should have been told that it would happen.
OVR_OFF = ("The card runs exactly as it is. Tick the box to hear and see "
           "the edits in your assets folder without building a new card "
           "image first.")

OVR_ON = ("Your edits are patched into copies of just the card files they "
          "live in, and the emulator reads those instead — the card image "
          "is never written to and nothing is rebuilt. Start prepares "
          "them first, which takes as long as the edits need to be "
          "re-encoded; a set that is already current is reused. A "
          "replacement you picked on a Replace tab counts as an edit "
          "here: Start applies it to your project folder exactly as a "
          "build would, so you do not have to build a card image first.")

#: PAD-251: what the opt-in carries, said outright (DragonRR could not tell whether his scene
#: edits reached the emulator).  The mode maker's part is only named while its preview is on.
OVR_CARRIES = ("It carries everything a Write would put on the card: replaced files, text, "
               "and the scene edits made on the Scenes tab{modes}.")
OVR_CARRIES_NO_SCENES = ("It carries what a Write would put on the card{modes2}, except the "
                         "Scenes tab's edits (their tick is off).")
OVR_CARRIES_MODES = ", and this project's modes"


def ovr_carries(scene_edits=0, scenes=0, modes_on=False, scenes_on=True):
    """The line under the opt-in naming what Start applies, with this project's scene edit
    count when it has any."""
    if not scenes_on:
        return OVR_CARRIES_NO_SCENES.format(
            modes2=" (replaced files, text%s)" % (OVR_CARRIES_MODES if modes_on else ""))
    text = OVR_CARRIES.format(modes=OVR_CARRIES_MODES if modes_on else "")
    if scene_edits:
        text += " This project has %d scene edit%s in %d scene%s." % (
            scene_edits, "" if scene_edits == 1 else "s", scenes, "" if scenes == 1 else "s")
    return text


OVR_NO_ASSETS = ("There is no assets folder set. Extract the card on the "
                 "Extract tab (or point the Write tab at an existing "
                 "extract) and the edits in it can be run here.")

#: Item 149: where the rig preloads a set's mode runtime from (modes/tryit.sh install).
OVERRIDE_MODE_OBJECT = "/lib/pad_mode.so"

#: playfield.py's own state file, by the same rule playfield.py builds it
#: (``~/.pad_playfield.json``).  Named here rather than imported because
#: that module is a rig script the app never loads - it runs as its own
#: process, on the other side of an interop hop.
PF_STATE = os.path.join(os.path.expanduser("~"), ".pad_playfield.json")


def human(n):
    try:
        n = int(n)
    except (TypeError, ValueError):
        return "?"
    if n >= 1 << 30:
        return "%.1f GB" % (n / float(1 << 30))
    if n >= 1 << 20:
        return "%d MB" % (n // (1 << 20))
    return "%d KB" % max(1, n // (1 << 10))


def plan_sentence(plan):
    """What “Set up emulator…” will do, in one sentence for the notice.

    Built from the plan and not typed out beside it, so the words under the
    button cannot promise something other than what the button runs.
    """
    return ("\nPress “Set up emulator…” and this app will install %s with "
            "%s and start it%s. Colima is the Linux machine that runs the "
            "container, and it works on the macOS versions Docker Desktop "
            "no longer supports."
            % (plan["label"], plan["manager"],
               ", asking for your password once" if plan["admin"] else ""))


def forget_playfield_pos():
    """Drop ``playfield_pos`` from the WINDOWS-side playfield state.

    THE HALF winreset.sh CANNOT REACH, and the split is a property of the
    machine rather than a choice.  Under WSL there is no Tk inside the
    distro at all, so watch.sh launches playfield.py as a *Windows*
    process through interop - its ``~`` is the Windows profile, a home no
    script running inside WSL can see.  On a Linux desktop and in the
    macOS container the playfield is a local Tk process instead, its state
    file sits in the rig's own home, and winreset.sh clears it there; this
    then finds a file that does not exist and does nothing.  So exactly
    one side acts on each platform, and neither has to know which.

    Only that one key: the file holds other playfield state, and taking it
    all would be a second reset nobody asked for.  Returns a line for the
    log, or None when there was nothing to forget.
    """
    try:
        with open(PF_STATE) as f:
            st = json.load(f)
    except Exception:                                   # noqa: BLE001
        return None      # absent, unreadable, or not JSON: leave it alone
    if not isinstance(st, dict):
        return None
    pos = st.pop("playfield_pos", None)
    if pos is None:
        return None
    try:
        with open(PF_STATE, "w") as f:
            json.dump(st, f, indent=1)
    except Exception as exc:                            # noqa: BLE001
        return "could not rewrite %s: %s" % (PF_STATE, exc)
    return "forgot the playfield window position %s" % (pos,)


#: The topper tooltip (a literal in the Tk panel's ``_build_source``).
REWIND_TIP = (
    "Lets you take the game back 10 seconds and try again. Press F8 or the "
    "playfield window's Rewind button, up to six times in a row. On by "
    "default. Untick it to save memory on a small PC. Takes effect at the "
    "next Start.")


LAUNCH_HOLD_TIP = (
    "For testing: a ball the game serves waits in the shooter lane until "
    "you plunge it (Plunge, the plunger key, or the launch button on a game "
    "that has one).\n\nWhat it stops is the game's own TIMED PLUNGER "
    "setting, which launches a waiting ball by itself after a set number of "
    "idle seconds. It is held at Off while the game runs; your machine's "
    "own setting is kept and comes back at the next Start without this "
    "tick. A launch the game makes on purpose (a ball save, a multiball) "
    "still goes. Takes effect at the next Start.")

TOPPER_TIP = (
    "The second screen a topper adds — a Mandalorian's hologram, "
    "a Venom's, a Stranger Things projector. Untick it to run the "
    "machine without one: the window stays shut, and the game "
    "behaves as it does on a cabinet where the topper is not "
    "fitted, which on some titles also takes its topper-only "
    "modes out of play.")

#: The Stern ladder under the notebook while this tab shows
#: (the Tk ``MainWindow.EMULATE_PHASES``).
EMULATE_PHASES = ("Copy card", "Boot", "Node boards", "Ready")


def from_file_question(exc):
    """``runtime_prompt.offer_from_file``'s question and its picker title (the
    same words; that function also installs on the calling thread, so the
    web tab asks with these and installs on a worker)."""
    return ("Install the runtime from a file",
            "%s\n\nIf you can copy %s onto this machine another way, choose "
            "it now - it is checked against the same checksum before "
            "anything is installed.\n\nChoose a file?"
            % (exc, runtime.IMAGE.filename),
            "Choose the downloaded %s" % runtime.IMAGE.filename,
            runtime.IMAGE.filename)
